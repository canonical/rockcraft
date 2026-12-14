# -*- Mode:Python; indent-tabs-mode:nil; tab-width:4 -*-
#
# Copyright 2023 Canonical Ltd.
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

import os
import stat
from pathlib import Path
from typing import Any

import pydantic
import pytest
import yaml
from craft_application.errors import CraftValidationError
from rockcraft.pebble import (
    Check,
    ExecCheckOptions,
    HttpCheckOptions,
    LogTarget,
    Pebble,
    Service,
    TcpCheckOptions,
    add_pebble_part,
)

import tests


@tests.linux_only
class TestPebble:
    """Pebble-specific metadata and operations."""

    def test_attributes(self):
        assert Pebble.PEBBLE_PATH == "var/lib/pebble/default"
        assert Pebble.PEBBLE_LAYERS_PATH == "var/lib/pebble/default/layers"
        assert Pebble.PEBBLE_BINARY_PATH == "usr/bin/pebble"
        assert Pebble.PEBBLE_BINARY_PATH_PREVIOUS == "bin/pebble"
        assert all(
            field in Pebble.PEBBLE_PART_SPEC
            for field in [
                "plugin",
                "stage-snaps",
                "stage",
                "override-prime",
            ]
        )

    @pytest.mark.parametrize(
        (
            "existing_layers",
            "expected_new_layer_prefix",
            "layer_content",
            "expected_layer_yaml",
        ),
        [
            # Test Case 1:
            # Without any previous layers, the default layer prefix is 001.
            (
                [],
                "001-rockcraft",
                {
                    "summary": "mock summary",
                    "description": "mock description",
                    "services": {
                        "mockServiceOne": Service.unmarshal(
                            {
                                "override": "replace",
                                "command": "foo",
                                "on_success": "shutdown",
                            }
                        ).marshal()
                    },
                },
                (
                    "summary: mock summary"
                    f"{os.linesep}"
                    "description: mock description"
                    f"{os.linesep}"
                    "services:"
                    f"{os.linesep}"
                    "  mockServiceOne:"
                    f"{os.linesep}"
                    "    override: replace"
                    f"{os.linesep}"
                    "    command: foo"
                    f"{os.linesep}"
                    "    on-success: shutdown"
                    f"{os.linesep}"
                ),
            ),
            # Test Case 2:
            # With existing layers, the default layer prefix is an increment.
            # Also make sure it works with multiple services.
            (
                ["001-existing-layer1.yml", "003-existing-layer3.yaml"],
                "004-rockcraft",
                {
                    "summary": "mock summary",
                    "description": "mock description",
                    "services": {
                        "mockServiceOne": {"override": "replace", "command": "foo"},
                        "mockServiceTwo": {"override": "merge", "command": "bar"},
                    },
                },
                (
                    "summary: mock summary"
                    f"{os.linesep}"
                    "description: mock description"
                    f"{os.linesep}"
                    "services:"
                    f"{os.linesep}"
                    "  mockServiceOne:"
                    f"{os.linesep}"
                    "    override: replace"
                    f"{os.linesep}"
                    "    command: foo"
                    f"{os.linesep}"
                    "  mockServiceTwo:"
                    f"{os.linesep}"
                    "    override: merge"
                    f"{os.linesep}"
                    "    command: bar"
                    f"{os.linesep}"
                ),
            ),
            # Test Case 3:
            # If there are more files that are not layers, they are ignored.
            (
                ["2-bad-layer.yaml", "001-good-layer.yml", "not-a-layer"],
                "002-rockcraft",
                {
                    "summary": "mock summary",
                    "description": "mock description",
                    "services": {
                        "mockServiceOne": {"override": "replace", "command": "foo"}
                    },
                },
                (
                    "summary: mock summary"
                    f"{os.linesep}"
                    "description: mock description"
                    f"{os.linesep}"
                    "services:"
                    f"{os.linesep}"
                    "  mockServiceOne:"
                    f"{os.linesep}"
                    "    override: replace"
                    f"{os.linesep}"
                    "    command: foo"
                    f"{os.linesep}"
                ),
            ),
        ],
    )
    def test_define_pebble_layer(
        self,
        check,
        tmp_path,
        existing_layers,
        expected_new_layer_prefix,
        layer_content,
        expected_layer_yaml,
    ):
        # Mock the base layer dir just to test the detection of existing
        # Pebble layers
        mock_base_layer_dir = tmp_path / "base"
        tmp_base_layer_dir = mock_base_layer_dir / "var/lib/pebble/default/layers/"
        tmp_base_layer_dir.mkdir(parents=True)
        for layer in existing_layers:
            (tmp_base_layer_dir / layer).touch()

        pebble_obj = Pebble()
        pebble_obj.define_pebble_layer(
            tmp_path,
            mock_base_layer_dir,
            layer_content,
            "my-rock",
        )

        out_pebble_layer = (
            tmp_path
            / pebble_obj.PEBBLE_LAYERS_PATH
            / f"{expected_new_layer_prefix}-my-rock.yaml"
        )

        check.is_true(out_pebble_layer.exists())
        check.equal(
            stat.S_IMODE((tmp_path / pebble_obj.PEBBLE_PATH).stat().st_mode),
            0o1777,
        )
        check.equal(
            stat.S_IMODE(Path(out_pebble_layer).stat().st_mode),
            0o777,
        )
        with out_pebble_layer.open() as f:
            content = f.read()
            check.equal(content, expected_layer_yaml)
            content = yaml.safe_load(content)
            for service_fields in content["services"].values():
                for field in service_fields:
                    check.is_not_in("_", field)

    @pytest.mark.parametrize(
        "service",
        [
            pytest.param(
                {
                    "override": "merge",
                    "command": "foo cmd",
                    "summary": "mock summary",
                    "description": "mock description",
                    "startup": "enabled",
                    "after": ["foo"],
                    "before": ["bar"],
                    "requires": ["some-other"],
                    "environment": {"envVar": "value"},
                    "user": "ubuntu",
                    "user-id": 1000,
                    "group": "ubuntu",
                    "group-id": 1000,
                    "working-dir": "/tmp",
                    "on-success": "ignore",
                    "on-failure": "restart",
                    "on-check-failure": {"check": "restart"},
                    "backoff-delay": "10ms",
                    "backoff-factor": 1.2,
                    "backoff-limit": "1m",
                    "kill-delay": "5s",
                },
                id="full-service",
            ),
            pytest.param(
                {"override": "merge", "command": "foo cmd"},
                id="minimal-service",
            ),
        ],
    )
    def test_full_service(self, service):
        _ = Service(**service)

    @pytest.mark.parametrize(
        ("bad_service", "error"),
        [
            pytest.param(
                {},
                r"^2 validation errors[\s\S]*override[\s\S]*command",
                id="missing-fields",
            ),
            pytest.param(
                {
                    "override": "bad value",
                    "command": "free text allowed",
                    "startup": "bad value",
                    "on-success": "bad value",
                    "on-failure": "bad value",
                    "on-check-failure": {"check": "bad value"},
                },
                r"^5 validation errors[\s\S]*"
                r"override[\s\S]*Input should be[\s\S]*'merge' or 'replace'[\s\S]*"
                r"startup[\s\S]*Input should be[\s\S]*'enabled' or 'disabled'[\s\S]*"
                r"on-success[\s\S]*Input should be[\s\S]*"
                r"'restart', 'shutdown', 'failure-shutdown' or 'ignore'[\s\S]*"
                r"on-failure[\s\S]*Input should be[\s\S]*"
                r"'restart', 'shutdown', 'success-shutdown' or 'ignore'[\s\S]*"
                r"on-check-failure[\s\S]*Input should be[\s\S]*"
                r"'restart', 'shutdown', 'success-shutdown' or 'ignore'[\s\S]*",
                id="bad-values",
            ),
            pytest.param(
                {
                    "override": ["merge"],
                    "command": ["not a string"],
                    "summary": {"foo": "bar"},
                    "after": "not a List",
                    "environment": "not a Dict",
                    "user-id": "not an int",
                    "on-check-failure": {"check": ["not a Literal"]},
                    "backoff-factor": "not a float",
                },
                r"^8 validation errors[\s\S]*"
                r"Input should be 'merge' or 'replace'[\s\S]*"
                r"Input should be a valid string[\s\S]*"
                r"Input should be a valid string[\s\S]*"
                r"Input should be a valid list[\s\S]*"
                r"Input should be a valid dictionary[\s\S]*"
                r"Input should be a valid integer[\s\S]*"
                r"Input should be 'restart', 'shutdown', 'success-shutdown' or 'ignore'[\s\S]*"
                r"Input should be a valid number[\s\S]*",
                id="bad-types",
            ),
        ],
    )
    def test_bad_services(self, bad_service, error):
        with pytest.raises(pydantic.ValidationError, match=error):
            Service.model_validate(bad_service)

    @pytest.mark.parametrize(
        ("bad_http_check", "error"),
        [
            # Missing fields
            ({}, r"^1 validation error[\s\S]*url[\s\S]"),
            # Bad attributes types
            (
                {
                    "url": [1],
                    "headers": "not a dict",
                },
                (
                    r"^2 validation errors[\s\S]*"
                    r"URL input should be a string or URL[\s\S]*"
                    r"Input should be a valid dictionary[\s\S]*"
                ),
            ),
        ],
    )
    def test_bad_http_checks(self, bad_http_check, error):
        with pytest.raises(pydantic.ValidationError, match=error):
            HttpCheckOptions.model_validate(bad_http_check)

    @pytest.mark.parametrize(
        ("bad_tcp_check", "error"),
        [
            # Missing fields
            ({}, r"^1 validation error[\s\S]*port[\s\S]"),
            # Bad attributes types
            (
                {
                    "port": "not an int",
                    "host": ["string list"],
                },
                (
                    r"^2 validation errors[\s\S]*"
                    r"port[\s\S]*Input should be a valid integer[\s\S]*"
                    r"host[\s\S]*Input should be a valid string[\s\S]*"
                ),
            ),
        ],
    )
    def test_bad_tcp_checks(self, bad_tcp_check, error):
        with pytest.raises(pydantic.ValidationError, match=error):
            TcpCheckOptions.model_validate(bad_tcp_check)

    @pytest.mark.parametrize(
        ("bad_exec_check", "error"),
        [
            # Missing fields
            ({}, r"^1 validation error[\s\S]*command[\s\S]"),
            # Bad attributes types
            (
                {
                    "command": ["string list"],
                    "service-context": ["string list"],
                    "environment": "not a dict",
                    "user": ["string list"],
                    "user-id": "not an int",
                    "group": ["string list"],
                    "group-id": "not an int",
                    "working-dir": ["string list"],
                },
                (
                    r"^8 validation errors[\s\S]*"
                    r"command[\s\S]*Input should be a valid string[\s\S]*"
                    r"service-context[\s\S]*Input should be a valid string[\s\S]*"
                    r"environment[\s\S]*Input should be a valid dictionary[\s\S]*"
                    r"user[\s\S]*Input should be a valid string[\s\S]*"
                    r"user-id[\s\S]*Input should be a valid integer[\s\S]*"
                    r"group[\s\S]*Input should be a valid string[\s\S]*"
                    r"group-id[\s\S]*Input should be a valid integer[\s\S]*"
                    r"working-dir[\s\S]*Input should be a valid string[\s\S]*"
                ),
            ),
        ],
    )
    def test_bad_exec_checks(self, bad_exec_check, error):
        with pytest.raises(pydantic.ValidationError, match=error):
            ExecCheckOptions.model_validate(bad_exec_check)

    @pytest.mark.parametrize(
        "additional_fields",
        [
            {"http": {"url": "http://foo.bar"}},
            {"tcp": {"port": 1}},
            {"exec": {"command": "/bin/true"}},
        ],
    )
    def test_full_check(self, additional_fields: dict[str, dict[str, Any]]):
        full_check = {
            "override": "merge",
            "level": "alive",
            "period": "1s",
            "timeout": "10s",
            "threshold": 3,
        } | additional_fields
        adapter = pydantic.TypeAdapter(Check)
        adapter.validate_python(full_check)

    @pytest.mark.parametrize(
        "additional_fields",
        [
            {"http": {"url": "http://foo.bar"}},
            {"tcp": {"port": 1}},
            {"exec": {"command": "/bin/true"}},
        ],
    )
    @pytest.mark.parametrize("override", ["merge", "replace"])
    def test_minimal_check(
        self, override: str, additional_fields: dict[str, dict[str, Any]]
    ):
        adapter = pydantic.TypeAdapter(Check)
        adapter.validate_python({"override": override} | additional_fields)

    @pytest.mark.parametrize(
        ("bad_check", "exception", "error"),
        [
            # Missing check type fields
            pytest.param(
                {},
                CraftValidationError,
                r"Must specify exactly one of http, tcp, exec for each check.",
                id="missing-check-type",
            ),
            # Missing mandatory fields
            pytest.param(
                {"exec": {"command": "foo"}},
                pydantic.ValidationError,
                r"^1 validation error[\s\S]*override[\s\S]*",
                id="missing-mandatory-fields",
            ),
            # Too many check types
            pytest.param(
                {"override": "merge", "exec": {"command": "foo"}, "tcp": {"port": 1}},
                CraftValidationError,
                r"Multiple check types specified ([\s\S]*). "
                r"Each check must have exactly one type.",
                id="multiple-check-types",
            ),
            # Bad attributes values
            pytest.param(
                {
                    "override": "bad value",
                    "level": "bad value",
                    "tcp": {"port": 1},
                },
                pydantic.ValidationError,
                r"^2 validation errors[\s\S]*"
                r"override[\s\S]*Input should be 'merge' or 'replace'[\s\S]*"
                r"level[\s\S]*Input should be 'alive' or 'ready'[\s\S]*",
                id="bad-attribute-values",
            ),
            # Bad attribute types
            pytest.param(
                {
                    "override": ["merge"],
                    "level": ["alive"],
                    "period": [1],
                    "timeout": [1],
                    "threshold": "not an int",
                    "http": "not a dict",
                },
                pydantic.ValidationError,
                r"^6 validation errors[\s\S]*"
                r"Input should be 'merge' or 'replace'[\s\S]*"
                r"Input should be 'alive' or 'ready'[\s\S]*"
                r"Input should be a valid string[\s\S]*"
                r"Input should be a valid string[\s\S]*"
                r"Input should be a valid integer[\s\S]*"
                r"Input should be a valid dictionary[\s\S]*",
                id="bad-attribute-types",
            ),
        ],
    )
    def test_bad_checks(self, bad_check, exception, error):
        adapter = pydantic.TypeAdapter(Check)
        with pytest.raises(exception, match=error):
            adapter.validate_python(bad_check)

    def test_http_check_dump(self):
        check = HttpCheckOptions.model_validate({"url": "http://www.example.com"})
        dump = check.model_dump(exclude_none=True, mode="json")

        assert dump["url"] == "http://www.example.com/"
        assert isinstance(dump["url"], str)


@pytest.mark.parametrize(
    "log_target",
    [
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://10.0.0.1:3100/loki/api/v1/push",
                "services": ["all", "-svc1"],
                "labels": {"env": "production", "owner": "$OWNER"},
            },
            id="full-loki",
        ),
        pytest.param(
            {
                "override": "replace",
                "type": "opentelemetry",
                "location": "https://otel.example.com:4318",
                "services": ["svc1", "svc2"],
                "labels": {"env": "dev"},
            },
            id="full-opentelemetry",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "opentelemetry",
                "location": "http://localhost:4318",
                "labels": {"service.name": "foo"},
            },
            id="opentelemetry-service-name-label",
        ),
        pytest.param(
            {"override": "merge", "type": "syslog", "location": "tcp://10.0.0.1:514"},
            id="minimal-syslog-tcp",
        ),
        pytest.param(
            {"override": "merge", "type": "syslog", "location": "udp://[::1]:514"},
            id="minimal-syslog-udp",
        ),
    ],
)
def test_log_target(log_target):
    target = LogTarget.model_validate(log_target)

    assert target.marshal() == log_target


@pytest.mark.parametrize(
    ("bad_log_target", "error"),
    [
        pytest.param(
            {},
            r"^3 validation errors[\s\S]*override[\s\S]*type[\s\S]*location",
            id="missing-fields",
        ),
        pytest.param(
            {
                "override": "bad value",
                "type": "bad value",
                "location": "http://localhost:3100",
            },
            r"^2 validation errors[\s\S]*"
            r"override[\s\S]*Input should be 'merge' or 'replace'[\s\S]*"
            r"type[\s\S]*Input should be 'loki', 'opentelemetry' or 'syslog'",
            id="bad-values",
        ),
        pytest.param(
            {
                "override": ["merge"],
                "type": ["loki"],
                "location": ["http://localhost"],
                "services": "not a list",
                "labels": "not a dict",
            },
            r"^5 validation errors[\s\S]*"
            r"Input should be 'merge' or 'replace'[\s\S]*"
            r"Input should be 'loki', 'opentelemetry' or 'syslog'[\s\S]*"
            r"Input should be a valid string[\s\S]*"
            r"Input should be a valid list[\s\S]*"
            r"Input should be a valid dictionary",
            id="bad-types",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "services": ["svc1", "-"],
            },
            r"services[\s\S]*invalid service name '-'",
            id="bad-service-name",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "services": [""],
            },
            r"services[\s\S]*invalid service name ''",
            id="empty-service-name",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "labels": {"pebble_service": "foo"},
            },
            r"labels[\s\S]*label 'pebble_service' uses reserved prefix 'pebble_'",
            id="reserved-label-prefix",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "labels": {"": "foo"},
            },
            r"labels[\s\S]*label names cannot be empty or whitespace",
            id="empty-label-name",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "labels": {"  ": "foo"},
            },
            r"labels[\s\S]*label names cannot be empty or whitespace",
            id="whitespace-label-name",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "http://localhost:3100",
                "services": ["- "],
            },
            r"services[\s\S]*invalid service name '- '",
            id="whitespace-service-name",
        ),
        pytest.param(
            {"override": "merge", "type": "loki", "location": "http://[::1"},
            r"invalid location 'http://\[::1' for 'loki' log target: "
            r"Invalid IPv6 URL",
            id="unparseable-url",
        ),
        pytest.param(
            {"override": "merge", "type": "loki", "location": "http://x:abc"},
            r"invalid location 'http://x:abc' for 'loki' log target: "
            r"Port could not be cast",
            id="non-numeric-port",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "opentelemetry",
                "location": "http://x:99999",
            },
            r"invalid location 'http://x:99999' for 'opentelemetry' log target: "
            r"Port out of range",
            id="port-out-of-range",
        ),
        pytest.param(
            {"override": "merge", "type": "loki", "location": "http://:3100"},
            r"invalid location 'http://:3100' for 'loki' log target: "
            r"must be a URL with scheme",
            id="port-no-host",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "loki",
                "location": "tcp://localhost:3100",
            },
            r"invalid location 'tcp://localhost:3100' for 'loki' log target: "
            r"must be a URL with scheme 'http' or 'https'",
            id="loki-bad-scheme",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "opentelemetry",
                "location": "localhost:4318",
            },
            r"invalid location 'localhost:4318' for 'opentelemetry' log target: "
            r"must be a URL with scheme 'http' or 'https'",
            id="otel-no-scheme",
        ),
        pytest.param(
            {
                "override": "merge",
                "type": "syslog",
                "location": "http://localhost:514",
            },
            r"invalid location 'http://localhost:514' for 'syslog' log target: "
            r"must be a URL with scheme 'tcp' or 'udp'",
            id="syslog-bad-scheme",
        ),
        pytest.param(
            {"override": "merge", "type": "syslog", "location": "udp://localhost"},
            r"invalid location 'udp://localhost' for 'syslog' log target: "
            r"must include a port",
            id="syslog-no-port",
        ),
        pytest.param(
            {"override": "merge", "type": "loki", "location": "http://"},
            r"invalid location 'http://' for 'loki' log target",
            id="no-host",
        ),
    ],
)
def test_bad_log_target(bad_log_target, error):
    with pytest.raises(pydantic.ValidationError, match=error):
        LogTarget.model_validate(bad_log_target)


def test_project_unmarshal_existing_pebble_different():
    """Test that loading a project that already has a "pebble" part fails if that
    part is different from what we'd create."""
    build_base = "ubuntu@24.04"
    yaml_data = {
        "build-base": build_base,
        "parts": {
            "pebble": {
                "plugin": "go",
                "source": "https://github.com/fork/pebble.git",
                "source-branch": "new-pebble-work",
            }
        },
    }

    with pytest.raises(
        CraftValidationError, match='Cannot change the default "pebble" part'
    ):
        add_pebble_part(yaml_data)


def test_project_unmarshal_existing_pebble_same():
    """Test that loading a project that already has a "pebble" part works if that
    part is the same as what we'd create."""

    build_base = "ubuntu@24.04"
    yaml_data = {
        "build-base": build_base,
        "parts": {"pebble": Pebble.get_part_spec(build_base)},
    }

    # Must not raise any errors
    add_pebble_part(yaml_data)


@pytest.mark.parametrize(
    ("enabled_services", "expected_channel"),
    [
        (set(), "pebble/latest/stable"),
        ({"fips"}, "pebble/fips/stable"),
        ({"fips-updates"}, "pebble/fips/stable"),
        ({"esm-apps", "fips-preview"}, "pebble/fips/stable"),
        ({"esm-apps"}, "pebble/latest/stable"),
    ],
    ids=["no_pro_services", "fips", "fips_updates", "mixed", "not_fips"],
)
def test_add_pebble_part_snap(mocker, enabled_services, expected_channel):
    """Test that FIPS pebble snap is used when FIPS services are enabled."""

    mocker.patch(
        "craft_application.util.ProServices.get_pro_services",
        return_value=enabled_services,
    )

    yaml_data = {"build-base": "ubuntu@24.04", "parts": {}}
    add_pebble_part(yaml_data)
    assert yaml_data["parts"]["pebble"]["stage-snaps"] == [expected_channel]
