# -*- Mode:Python; indent-tabs-mode:nil; tab-width:4 -*-
#
# Copyright (C) 2021,2024 Canonical Ltd
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License version 3 as
# published by the Free Software Foundation.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import datetime as dt
import os
import subprocess
import warnings
from pathlib import Path
from typing import Any, cast

import pydantic
import pytest
import yaml
from craft_application.errors import CraftValidationError
from craft_application.models.constraints import MESSAGE_INVALID_NAME
from craft_platforms import DebianArchitecture
from craft_providers.bases import ubuntu
from rockcraft.models import Project
from rockcraft.models.project import Platform
from rockcraft.pebble import LogTarget, Service
from rockcraft.services.project import APT_UPGRADE_PART, RockcraftProjectService

_ARCH_MAPPING = {"x86": "amd64", "x64": "amd64"}
try:
    _RUNNER_ARCH = os.environ["RUNNER_ARCH"].lower()
except KeyError:
    # When not running as a GitHub workflow,
    # it can only run on Linux
    _RUNNER_ARCH = (
        subprocess.check_output(["dpkg", "--print-architecture"])
        .decode()
        .strip()
        .lower()
    )
BUILD_ON_ARCH = _ARCH_MAPPING.get(_RUNNER_ARCH, _RUNNER_ARCH)


ROCKCRAFT_YAML = f"""---
name: mytest
title: My Test
version: latest
base: ubuntu@20.04
summary: "example for unit tests"
description: "this is an example of a rockcraft.yaml for the purpose of testing rockcraft"
license: Apache-2.0
environment:
    BAZ: value1
    FOO: value3
    BAR: value2

package-repositories:
    - type: apt
      ppa: ppa/ppa

platforms:
    {BUILD_ON_ARCH}:
        build-on: [{BUILD_ON_ARCH}]
        build-for: [{BUILD_ON_ARCH}]
    some-text:
        build-on: [{BUILD_ON_ARCH}]
        build-for: [{BUILD_ON_ARCH}]
    same-with-different-syntax:
        build-on: [{BUILD_ON_ARCH}]
        build-for: [{BUILD_ON_ARCH}]
services:
    test-service:
        override: replace
        command: echo [ foo ]
        on-failure: restart
    empty-args-command-service:
        override: replace
        command: echo [ ]
        on-failure: restart
    no-args-command-service:
        override: replace
        command: echo
        on-failure: restart
parts:
    foo:
        plugin: nil
        overlay-script: ls

entrypoint-service: test-service
"""

pytestmark = [pytest.mark.usefixtures("enable_overlay_feature")]


class DevelProject(Project):
    """A Project subclass that always accepts devel bases as a "base".

    Needed because we might not have a currently supported base that is still in
    "development", but we want to test the behavior anyway.
    """

    base: str  # ty: ignore[incompatible-attribute-override]


@pytest.fixture
def yaml_data():
    return ROCKCRAFT_YAML


@pytest.fixture
def yaml_loaded_data():
    return yaml.safe_load(ROCKCRAFT_YAML)


def load_project_yaml(yaml_loaded_data) -> Project:
    return Project.from_yaml_data(yaml_loaded_data, Path("rockcraft.yaml"))


def test_project_unmarshal(check, yaml_loaded_data):
    project = Project.unmarshal(yaml_loaded_data)

    for attr, v in yaml_loaded_data.items():
        if attr == "platforms":
            # platforms get mutated at validation time
            assert getattr(project, attr).keys() == v.keys()
            assert all(
                hasattr(platform, "build_on")
                for platform in getattr(project, attr).values()
            )
            assert all(
                hasattr(platform, "build_for")
                for platform in getattr(project, attr).values()
            )
            continue
        if attr == "services":
            # Services are classes and not Dicts upfront
            v["test-service"] = Service(**v["test-service"])
            v["no-args-command-service"] = Service(**v["no-args-command-service"])
            v["empty-args-command-service"] = Service(**v["empty-args-command-service"])

        check.equal(getattr(project, attr.replace("-", "_")), v)


def test_unmarshal_no_repositories(yaml_loaded_data):
    yaml_loaded_data["package-repositories"] = None

    project = Project.unmarshal(yaml_loaded_data)

    assert project.package_repositories is None


def test_unmarshal_undefined_repositories(yaml_loaded_data):
    del yaml_loaded_data["package-repositories"]

    project = Project.unmarshal(yaml_loaded_data)

    assert project.package_repositories is None


def test_unmarshal_invalid_repositories(yaml_loaded_data):
    yaml_loaded_data["package-repositories"] = [{}]

    with pytest.raises(CraftValidationError) as error:
        load_project_yaml(yaml_loaded_data)

    assert error.value.args[0] == (
        "Bad rockcraft.yaml content:\n"
        "- field 'type' required in 'package-repositories[0]' configuration\n"
        "- field 'url' required in 'package-repositories[0]' configuration\n"
        "- field 'key-id' required in 'package-repositories[0]' configuration"
    )


@pytest.mark.parametrize(
    "unsupported_field",
    [{"entrypoint": ["/bin/hello"]}, {"cmd": ["world"]}, {"env": ["foo=bar"]}],
)
def test_project_unmarshal_with_unsupported_fields(unsupported_field, yaml_loaded_data):
    loaded_data_with_unsupported_fields = {**yaml_loaded_data, **unsupported_field}
    with pytest.raises(CraftValidationError) as err:
        _ = load_project_yaml(loaded_data_with_unsupported_fields)

    expected = (
        "Bad rockcraft.yaml content:\n"
        "- the fields 'entrypoint', 'cmd' and 'env' are not supported in Rockcraft. "
        "All rocks have Pebble as their entrypoint, so you must use 'services' to define "
        "your container application and respective environment."
    )
    assert str(err.value) == expected


@pytest.mark.parametrize(
    ("variable", "is_forbidden"),
    [("$BAR", True), ("BAR_$BAZ", True), ("BAR$", False)],
)
def test_forbidden_env_var_interpolation(
    check, yaml_loaded_data, variable, is_forbidden
):
    yaml_loaded_data["environment"]["foo"] = variable

    if is_forbidden:
        with pytest.raises(CraftValidationError) as err:
            load_project_yaml(yaml_loaded_data)
        expected = (
            "Bad rockcraft.yaml content:\n"
            f"- string interpolation not allowed for: {variable} "
            f"(in field 'environment', input: {{'BAZ': 'value1', 'FOO': 'value3', 'BAR': 'value2', 'foo': '{variable}'}})"
        )
        check.equal(str(err.value), expected)
    else:
        project = Project.unmarshal(yaml_loaded_data)
        check.is_in("foo", project.environment)


@pytest.mark.parametrize("base", ["ubuntu@22.04", "ubuntu@20.04"])
def test_project_base(yaml_loaded_data, base):
    yaml_loaded_data["base"] = base

    project = Project.unmarshal(yaml_loaded_data)
    assert project.base == base
    assert project.build_base == base


def test_project_base_invalid(yaml_loaded_data):
    yaml_loaded_data["base"] = "ubuntu@19.04"

    match = (
        r"^Bad rockcraft\.yaml content:\n"
        r"- input should be 'bare', ('ubuntu@\d\d\.(04|10)'(, | or )?)+ "
        r"\(in field 'base', input: 'ubuntu@19.04'\)"
    )

    with pytest.raises(CraftValidationError, match=match):
        load_project_yaml(yaml_loaded_data)


def test_project_license_invalid(yaml_loaded_data):
    yaml_loaded_data["license"] = "apache 0.x"

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    expected = (
        "Bad rockcraft.yaml content:\n"
        f"- license {yaml_loaded_data['license']} not valid. "
        "It must be either 'proprietary' or in SPDX format. (in field 'license', input: 'apache 0.x')"
    )
    assert str(err.value) == expected


def test_project_license_clean_name(yaml_loaded_data):
    yaml_loaded_data["license"] = "mIt"

    project = Project.unmarshal(yaml_loaded_data)
    assert project.license == "MIT"


def test_project_license_empty(yaml_loaded_data):
    del yaml_loaded_data["license"]

    project = Project.unmarshal(yaml_loaded_data)
    assert project.license is None


def test_project_title_empty(yaml_loaded_data):
    yaml_loaded_data.pop("title")

    project = Project.unmarshal(yaml_loaded_data)
    assert project.title == project.name


def test_project_title_empty_invalid_name(yaml_loaded_data):
    """Test that an invalid name doesn't break the validation of the title."""
    yaml_loaded_data.pop("title")
    yaml_loaded_data["name"] = "my@rock"
    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    expected = (
        "Bad rockcraft.yaml content:\n"
        "- invalid name: Names can only use ASCII lowercase letters, numbers, and hyphens. They must have at least one letter, may not start or end with a hyphen, and may not have two hyphens in a row. "
        r"\(in field 'name', input: 'my@rock'\)"
    )
    assert err.match(expected)


@pytest.mark.parametrize("entrypoint_service", [""])
def test_project_entrypoint_service_empty(yaml_loaded_data, entrypoint_service):
    yaml_loaded_data["entrypoint-service"] = entrypoint_service
    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)
    expected = (
        "Bad rockcraft.yaml content:\n"
        "- the provided entrypoint-service '' is not a valid Pebble service. "
        "(in field 'entrypoint-service', input: '')"
    )
    assert str(err.value) == expected


@pytest.mark.parametrize(
    "entrypoint_service", ["test-service", "empty-args-command-service"]
)
def test_project_entrypoint_service_valid(
    yaml_loaded_data, emitter, entrypoint_service
):
    yaml_loaded_data["entrypoint-service"] = entrypoint_service
    project = Project.unmarshal(yaml_loaded_data)
    assert project.entrypoint_service == entrypoint_service
    emitter.assert_message(
        "Warning: 'entrypoint-service' is defined. This operation will result in a rock with "
        "an atypical OCI Entrypoint. While that might be acceptable for "
        "testing and personal use, it shall require prior approval before "
        "submitting to a Canonical registry namespace."
    )


@pytest.mark.parametrize(
    ("entrypoint_service", "expected_msg"),
    [
        ("baz", "the provided entrypoint-service 'baz' is not a valid Pebble service."),
        (
            "no-args-command-service",
            "the Pebble service 'no-args-command-service' has a command echo without default arguments and thus cannot be used as the entrypoint-service.",
        ),
    ],
)
def test_project_entrypoint_service_invalid(
    yaml_loaded_data, entrypoint_service, expected_msg
):
    yaml_loaded_data["entrypoint-service"] = entrypoint_service
    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    expected = f"Bad rockcraft.yaml content:\n- {expected_msg} (in field 'entrypoint-service', input: '{entrypoint_service}')"
    assert str(err.value) == expected


def test_project_entrypoint_service_absent(yaml_loaded_data):
    yaml_loaded_data.pop("entrypoint-service")
    project = Project.unmarshal(yaml_loaded_data)
    assert project.entrypoint_service is None


@pytest.mark.parametrize("entrypoint_command", ["echo foo"])
def test_project_entrypoint_command_conflict(yaml_loaded_data, entrypoint_command):
    yaml_loaded_data["entrypoint-command"] = entrypoint_command
    yaml_loaded_data["entrypoint-service"] = "test-service"

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)
    expected = (
        "Bad rockcraft.yaml content:\n"
        "- the option 'entrypoint-command' cannot be used along 'entrypoint-service'. "
        f"(in field 'entrypoint-command', input: '{entrypoint_command}')"
    )
    assert str(err.value) == expected


@pytest.mark.parametrize(
    ("entrypoint_command", "expected_msg", "expected_input"),
    [
        (
            "entrypoint [ cmd [ nested ] ]",
            "cannot nest [ ... ] groups.",
            "input: 'entrypoint [ cmd [ nested ] ]'",
        ),
        (
            "entrypoint [ cmd ] [ extra ]",
            "cannot have any arguments after [ ... ] group.",
            "input: 'entrypoint [ cmd ] [ extra ]'",
        ),
        (
            "entrypoint 'unclosed string",
            "no closing quotation",
            'input: "entrypoint \'unclosed string"',
        ),
    ],
)
def test_project_entrypoint_command_invalid(
    yaml_loaded_data, entrypoint_command, expected_msg, expected_input
):
    yaml_loaded_data.pop("entrypoint-service")  # Avoid conflict
    yaml_loaded_data["entrypoint-command"] = entrypoint_command
    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)
    expected = f"Bad rockcraft.yaml content:\n- {expected_msg} (in field 'entrypoint-command', {expected_input})"
    assert str(err.value) == expected


@pytest.mark.parametrize(
    "entrypoint_command",
    [
        "",
        "echo foo",
        "echo [ foo ]",
        "[ echo foo ]",
        "echo 'happy :-]'",
        "echo 'sad :-['",
        "echo '[ foo ]' [ bar ]",
    ],
)
def test_project_entrypoint_command_valid(
    yaml_loaded_data, emitter, entrypoint_command
):
    yaml_loaded_data.pop("entrypoint-service")  # Avoid conflict
    yaml_loaded_data["entrypoint-command"] = entrypoint_command
    project = Project.unmarshal(yaml_loaded_data)
    assert project.entrypoint_command == entrypoint_command
    emitter.assert_message(
        "Warning: 'entrypoint-command' is defined. This operation will result in a rock with "
        "an atypical OCI Entrypoint. While that might be acceptable for "
        "testing and personal use, it shall require prior approval before "
        "submitting to a Canonical registry namespace."
    )


def test_project_entrypoint_command_absent(yaml_loaded_data):
    project = Project.unmarshal(yaml_loaded_data)
    assert project.entrypoint_command is None


def test_project_log_targets_absent(yaml_loaded_data):
    project = Project.unmarshal(yaml_loaded_data)
    assert project.log_targets is None
    assert "log-targets" not in project.marshal()


def test_project_log_targets(yaml_loaded_data):
    log_targets = {
        "loki-target": {
            "override": "merge",
            "type": "loki",
            "location": "http://10.0.0.1:3100/loki/api/v1/push",
            "services": ["all", "-no-args-command-service"],
            "labels": {"env": "production"},
        },
        "otel-target": {
            "override": "replace",
            "type": "opentelemetry",
            "location": "http://10.0.0.1:4318",
            "services": ["test-service"],
        },
        "syslog-target": {
            "override": "merge",
            "type": "syslog",
            "location": "udp://10.0.0.1:514",
        },
    }
    yaml_loaded_data["log-targets"] = log_targets

    project = load_project_yaml(yaml_loaded_data)

    assert project.log_targets == {
        name: LogTarget.model_validate(target) for name, target in log_targets.items()
    }
    assert project.marshal()["log-targets"] == log_targets


@pytest.mark.parametrize(
    ("log_target", "expected_msg"),
    [
        pytest.param(
            {"override": "merge", "type": "loki"},
            "- field 'location' required in 'log-targets.my-target' configuration",
            id="missing-location",
        ),
        pytest.param(
            {"override": "merge", "type": "bad", "location": "http://localhost"},
            "- input should be 'loki', 'opentelemetry' or 'syslog' "
            "(in field 'log-targets.my-target.type', input: 'bad')",
            id="bad-type",
        ),
        pytest.param(
            {"override": "merge", "type": "syslog", "location": "http://localhost:514"},
            "- invalid location 'http://localhost:514' for 'syslog' log target: "
            "must be a URL with scheme 'tcp' or 'udp' "
            "(in field 'log-targets.my-target'",
            id="bad-location",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "labels": {"pebble_service": "foo"},
            },
            "- label 'pebble_service' uses reserved prefix 'pebble_' "
            "(in field 'log-targets.my-target.labels'",
            id="reserved-label",
        ),
    ],
)
def test_project_log_targets_invalid(yaml_loaded_data, log_target, expected_msg):
    yaml_loaded_data["log-targets"] = {"my-target": log_target}

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    assert str(err.value).startswith("Bad rockcraft.yaml content:\n")
    assert expected_msg in str(err.value)


def test_project_build_base(yaml_loaded_data):
    yaml_loaded_data["build-base"] = "ubuntu@22.04"

    project = Project.unmarshal(yaml_loaded_data)
    assert project.base == "ubuntu@20.04"
    assert project.build_base == "ubuntu@22.04"


@pytest.mark.parametrize(
    ("base", "build_base", "expected_base", "expected_build_base"),
    [
        ("ubuntu:22.04", None, "ubuntu@22.04", "ubuntu@22.04"),
        ("ubuntu:22.04", "ubuntu:20.04", "ubuntu@22.04", "ubuntu@20.04"),
    ],
)
def test_project_base_colon(
    yaml_loaded_data, emitter, base, build_base, expected_base, expected_build_base
):
    """Test converting ":" to "@" in supported bases, and that warnings are emitted."""
    yaml_loaded_data["base"] = base
    yaml_loaded_data["build-base"] = build_base

    project = Project.unmarshal(yaml_loaded_data)

    assert project.base == expected_base
    assert project.build_base == expected_build_base

    emitter.assert_message(
        f'Warning: use of ":" in field "base" is deprecated. Prefer "{expected_base}" instead.'
    )
    if build_base is not None:
        emitter.assert_message(
            f'Warning: use of ":" in field "build-base" is deprecated. Prefer "{expected_build_base}" instead.'
        )


def test_project_platform_invalid():
    def load_platform(platform):
        with pytest.raises(pydantic.ValidationError) as err:
            Platform(**platform)

        return str(err.value)

    # lists must be unique
    mock_platform = {"build-on": ["amd64", "amd64"]}
    assert "duplicate values in" in load_platform(mock_platform)

    # build-for must be only 1 element (NOTE: this may change)
    mock_platform = {"build-on": ["amd64"], "build-for": ["amd64", "arm64"]}
    assert "List should have at most 1 item" in load_platform(mock_platform)

    # If build_for is provided, then build_on must also be
    mock_platform = {"build-for": ["arm64"]}
    assert "Field required" in load_platform(mock_platform)


def test_project_all_platforms_invalid(yaml_loaded_data):
    def reload_project_platforms(new_platforms=None):
        if new_platforms:
            yaml_loaded_data["platforms"] = mock_platforms
        with pytest.raises(CraftValidationError) as err:
            load_project_yaml(yaml_loaded_data)

        return str(err.value)

    # A platform validation error must have an explicit prefix indicating
    # the platform entry for which the validation has failed
    mock_platforms = {"foo": {"build-for": ["amd64"]}}

    expected = (
        "Bad rockcraft.yaml content:\n"
        "- field 'build-on' required in 'platforms.foo' configuration"
    )

    assert reload_project_platforms(mock_platforms) == expected

    # If the label maps to a valid architecture and
    # `build-for` is present, then both need to have the same value    mock_platforms = {"mock": {"build-on": "amd64"}}
    mock_platforms = {"arm64": {"build-on": ["arm64"], "build-for": ["amd64"]}}
    assert "arm64 != amd64" in reload_project_platforms(mock_platforms)

    # Both build and target architectures must be supported
    mock_platforms = {
        "mock": {"build-on": ["arm64a", "noarch"], "build-for": ["amd64"]}
    }
    assert "'arm64a' is not a valid Debian architecture" in reload_project_platforms(
        mock_platforms
    )

    mock_platforms = {"mock": {"build-on": ["arm64", "arm64"], "build-for": ["noarch"]}}
    assert "'noarch' is not a valid Debian architecture" in reload_project_platforms(
        mock_platforms
    )


@pytest.mark.parametrize(
    "valid_name",
    [
        "aaa",
        "a00",
        "0aaa",
        "a",
        "a-00",
        "a-a-a",
        "a-000-bbb",
        "this-has-exactly-40-chars-so-it-is-valid",
    ],
)
def test_project_name_valid(yaml_loaded_data, valid_name):
    yaml_loaded_data["name"] = valid_name

    project = Project.unmarshal(yaml_loaded_data)
    assert project.name == valid_name


@pytest.mark.parametrize(
    ("invalid_name", "expected_message"),
    [
        ("", MESSAGE_INVALID_NAME),
        ("AAA", MESSAGE_INVALID_NAME),
        ("a--a", MESSAGE_INVALID_NAME),
        ("aa-", MESSAGE_INVALID_NAME),
        ("a:a", MESSAGE_INVALID_NAME),
        ("a/a", MESSAGE_INVALID_NAME),
        ("a@a", MESSAGE_INVALID_NAME),
        ("a_a", MESSAGE_INVALID_NAME),
        (
            "this-name-has-more-than-40-characters-and-then-is-invalid",
            "value should have at most 40 items after validation, not 57",
        ),
    ],
)
def test_project_name_invalid(yaml_loaded_data, invalid_name, expected_message):
    yaml_loaded_data["name"] = invalid_name

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    expected_message += f" (in field 'name', input: '{invalid_name}')"
    assert expected_message in str(err.value)


def test_project_version_invalid(yaml_loaded_data):
    yaml_loaded_data["version"] = "invalid_version"

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    # We don't want to be completely tied to the formatting of the message here,
    # because it comes from craft-application and might change slightly. We just
    # want to ensure that the message refers to the version.
    expected_contents = "invalid version: Valid versions consist of"
    expected_suffix = "(in field 'version', input: 'invalid_version')"

    message = str(err.value)
    assert expected_contents in message
    assert message.endswith(expected_suffix)


@pytest.mark.parametrize("field", ["name", "base", "parts", "description", "summary"])
def test_project_missing_field(yaml_loaded_data, field):
    del yaml_loaded_data[field]

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)
    assert str(err.value) == (
        "Bad rockcraft.yaml content:\n"
        f"- field '{field}' required in top-level configuration"
    )


def test_project_extra_field(yaml_loaded_data):
    yaml_loaded_data["extra"] = "invalid"

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)
    assert str(err.value) == (
        "Bad rockcraft.yaml content:\n"
        "- extra inputs are not permitted (in field 'extra', input: 'invalid')"
    )


def test_project_parts_validation(yaml_loaded_data):
    yaml_loaded_data["parts"]["foo"]["invalid"] = True

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)
    assert str(err.value) == (
        "Bad rockcraft.yaml content:\n"
        "- extra inputs are not permitted (in field 'parts.foo.invalid', input: True)"
    )


@pytest.mark.parametrize(
    ("packages", "script"),
    [
        (["pkg"], None),
        ([], "ls"),
    ],
)
def test_project_bare_overlay(yaml_loaded_data, packages, script):
    """Test that the combination of 'bare' base with an overlay-using part is blocked."""
    yaml_loaded_data["base"] = "bare"
    yaml_loaded_data["build-base"] = "ubuntu@22.04"

    foo_part = yaml_loaded_data["parts"]["foo"]
    foo_part["overlay-packages"] = packages
    foo_part["overlay-script"] = script

    with pytest.raises(CraftValidationError) as err:
        load_project_yaml(yaml_loaded_data)

    expected = (
        "Bad rockcraft.yaml content:\n"
        "- part 'foo' cannot use overlays with a 'bare' base"
        " (there is no system to overlay). (in field 'parts', "
        f"input: {{'foo': {{'plugin': 'nil', 'overlay-script': {script!r}, 'overlay-packages': {packages}}}}})"
    )
    assert str(err.value) == expected


@pytest.mark.usefixtures("fake_project_file", "configured_project")
@pytest.mark.parametrize(
    "fake_project_yaml", [pytest.param(ROCKCRAFT_YAML, id="default")]
)
def test_project_load(check, yaml_loaded_data, fake_services):
    pebble_part = {
        "pebble": {
            "plugin": "nil",
            "stage-snaps": ["pebble/latest/stable"],
            "stage": ["bin/pebble"],
            "override-prime": (
                "craftctl default\n"
                "/bin/mkdir -p var/lib/pebble/default/layers\n"
                "/bin/chmod 1777 var/lib/pebble/default"
            ),
        }
    }
    apt_upgrade_part = {"_apt-upgrade": APT_UPGRADE_PART}
    project_service = cast(RockcraftProjectService, fake_services.get("project"))

    project_yaml = project_service.get().marshal()
    # The Pebble part should be added to the loaded data
    yaml_loaded_data["parts"].update(pebble_part)
    yaml_loaded_data["parts"].update(apt_upgrade_part)

    assert project_yaml == yaml_loaded_data

    check.equal(project_yaml, yaml_loaded_data)

    # Test that the environment variables are loaded in the right order
    expected_ordered_environment = {"BAZ": "value1", "FOO": "value3", "BAR": "value2"}
    check.equal(project_yaml["environment"], expected_ordered_environment)


def pebble_project(pebble_spec) -> str:
    yaml_data = yaml.safe_load(
        """
        name: pebble-part
        title: Rock with Pebble
        version: latest
        base: ubuntu@24.04
        build-base: devel
        summary: Rock with Pebble
        description: Rock with Pebble
        license: Apache-2.0
        platforms:
            amd64:

        parts:
            foo:
                plugin: nil
                overlay-script: ls
            pebble:
                plugin: go
                source: https://github.com/fork/pebble.git
                source-branch: new-pebble-work
    """
    )
    yaml_data["parts"]["pebble"] = pebble_spec
    return yaml.dump(yaml_data)


def test_project_generate_metadata(yaml_loaded_data):
    project = Project.unmarshal(yaml_loaded_data)
    now = dt.datetime.now(dt.UTC).isoformat()

    digest = "a1b2c3"  # mock digest
    oci_annotations, rock_metadata = project.generate_metadata(
        now, bytes.fromhex(digest), DebianArchitecture.from_host()
    )
    assert oci_annotations == {
        "org.opencontainers.image.version": yaml_loaded_data["version"],
        "org.opencontainers.image.title": yaml_loaded_data["title"],
        "org.opencontainers.image.licenses": yaml_loaded_data["license"],
        "org.opencontainers.image.created": now,
        "org.opencontainers.image.base.digest": digest,
        "org.opencontainers.image.description": f"{yaml_loaded_data['summary']}\n\n{yaml_loaded_data['description']}",
    }
    assert rock_metadata == {
        "name": yaml_loaded_data["name"],
        "summary": yaml_loaded_data["summary"],
        "title": yaml_loaded_data["title"],
        "version": yaml_loaded_data["version"],
        "created": now,
        "base": yaml_loaded_data["base"],
        "base-digest": digest,
        "architecture": str(DebianArchitecture.from_host()),
    }

    # Regression test for https://github.com/canonical/rockcraft/issues/992
    assert rock_metadata["architecture"].__class__ is str

    # Redo test with multi-line summary
    multi_line_summary = "one\n\ntwo\n\n\n\n\nthree"
    project = Project.unmarshal({**yaml_loaded_data, **{"summary": multi_line_summary}})
    sanitized_summary = "one\ntwo\nthree"

    oci_annotations, rock_metadata = project.generate_metadata(
        now, bytes.fromhex(digest), DebianArchitecture.from_host()
    )
    assert oci_annotations["org.opencontainers.image.description"] == (
        f"{sanitized_summary}\n\n{yaml_loaded_data['description']}"
    )

    assert rock_metadata["summary"] == multi_line_summary


def test_metadata_base_devel(yaml_loaded_data):
    yaml_loaded_data["base"] = "ubuntu@24.04"
    yaml_loaded_data["build-base"] = "devel"
    project = Project.unmarshal(yaml_loaded_data)

    now = dt.datetime.now(dt.UTC).isoformat()
    digest = "a1b2c3"  # mock digest

    _, rock_metadata = project.generate_metadata(
        now, bytes.fromhex(digest), DebianArchitecture.from_host()
    )
    assert rock_metadata["grade"] == "devel"


def test_metadata_base_bare(yaml_loaded_data):
    yaml_loaded_data["base"] = "bare"
    yaml_loaded_data["build-base"] = "ubuntu@24.04"
    yaml_loaded_data["parts"]["foo"] = {
        "plugin": "nil",
        "stage-packages": ["hello"],
    }  # Avoid validation error for no overlay with bare base
    project = Project.unmarshal(yaml_loaded_data)

    now = dt.datetime.now(dt.UTC).isoformat()
    digest = "a1b2c3"  # mock digest

    oci_annotations, rock_metadata = project.generate_metadata(
        now, bytes.fromhex(digest), DebianArchitecture.from_host()
    )
    assert "base-digest" not in rock_metadata
    assert "org.opencontainers.image.base.digest" not in oci_annotations


EXPECTED_DUMPED_YAML = f"""\
name: mytest
title: My Test
version: latest
summary: example for unit tests
description: this is an example of a rockcraft.yaml for the purpose of testing rockcraft
base: ubuntu@20.04
platforms:
  {BUILD_ON_ARCH}:
    build-on:
    - {BUILD_ON_ARCH}
    build-for:
    - {BUILD_ON_ARCH}
  some-text:
    build-on:
    - {BUILD_ON_ARCH}
    build-for:
    - {BUILD_ON_ARCH}
  same-with-different-syntax:
    build-on:
    - {BUILD_ON_ARCH}
    build-for:
    - {BUILD_ON_ARCH}
license: Apache-2.0
parts:
  foo:
    plugin: nil
    overlay-script: ls
package-repositories:
- type: apt
  ppa: ppa/ppa
environment:
  BAZ: value1
  FOO: value3
  BAR: value2
services:
  test-service:
    override: replace
    command: echo [ foo ]
    on-failure: restart
  empty-args-command-service:
    override: replace
    command: echo [ ]
    on-failure: restart
  no-args-command-service:
    override: replace
    command: echo
    on-failure: restart
entrypoint-service: test-service
"""


def test_project_yaml(yaml_loaded_data):
    project = Project.unmarshal(yaml_loaded_data)
    assert project.to_yaml_string() == EXPECTED_DUMPED_YAML


@pytest.mark.parametrize(
    ("base", "expected_base"),
    [
        ("bare", None),
        ("ubuntu@20.04", ubuntu.BuilddBaseAlias.FOCAL),
        ("ubuntu@22.04", ubuntu.BuilddBaseAlias.JAMMY),
        ("ubuntu@24.04", ubuntu.BuilddBaseAlias.NOBLE),
        ("devel", ubuntu.BuilddBaseAlias.DEVEL),
    ],
)
def test_provider_base(base, expected_base):
    actual_base = Project._providers_base(base)  # pylint: disable=protected-access

    assert actual_base == expected_base


def test_project_marshal_exec_check_emits_no_pydantic_warning():
    yaml_data = {
        "name": "gubernator",
        "version": "3.0.0",
        "summary": "High-performance, distributed rate-limiting service",
        "description": "example",
        "base": "ubuntu@24.04",
        "platforms": {"amd64": None},
        "parts": {"foo": {"plugin": "nil"}},
        "checks": {
            "online": {
                "override": "replace",
                "period": "3s",
                "exec": {"command": "/bin/healthcheck"},
            }
        },
    }

    project = Project.unmarshal(yaml_data)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        dumped = project.marshal()

    checks = cast(dict[str, Any], dumped["checks"])
    assert checks["online"]["exec"]["command"] == "/bin/healthcheck"
    assert not any(
        "PydanticSerializationUnexpectedValue" in str(w.message) for w in caught
    )


def test_provider_base_error():
    with pytest.raises(ValueError, match="Unknown base 'unknown'"):
        Project._providers_base("unknown")  # pylint: disable=protected-access
