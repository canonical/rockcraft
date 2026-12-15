# -*- Mode:Python; indent-tabs-mode:nil; tab-width:4 -*-
#
# Copyright 2026 Canonical Ltd.
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License version 3 as
# published by the Free Software Foundation.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU General
# Public License for more details.
#
# You should have received a copy of the GNU General Public License along with
# this program.  If not, see <http://www.gnu.org/licenses/>.
"""Integration tests for the Python plugin v2, used by Ubuntu 25.10 and newer."""

from pathlib import Path

import pytest
from craft_cli import EmitterMode, emit
from craft_parts.errors import OsReleaseVersionIdError
from craft_parts.utils.os_utils import OsRelease
from rockcraft import plugins
from rockcraft.models.project import Project

from tests.testing.project import create_project

# When the interpreter path in a script's shebang is longer than this, pip writes
# a "#!/bin/sh" header that execs the interpreter instead of a plain shebang.
PIP_SHEBANG_LIMIT = 127


def python_v2_host() -> str | None:
    """Return the base name of the host if it uses the Python plugin v2, else None."""
    release = OsRelease()
    try:
        distro_id, version_id = release.id(), release.version_id()
    except OsReleaseVersionIdError:
        return None
    if distro_id != "ubuntu":
        return None
    year, _, month = version_id.partition(".")
    if not (year.isdigit() and month.isdigit()):
        return None
    # The Python plugin v2 is used by 25.10 and newer
    if (int(year), int(month)) < (25, 10):
        return None
    return f"ubuntu@{version_id}"


HOST_BASE = python_v2_host()

pytestmark = [
    pytest.mark.skipif(
        HOST_BASE is None,
        reason="host must be Ubuntu 25.10 or newer (Python plugin v2)",
    ),
    pytest.mark.slow,
]


@pytest.fixture(autouse=True)
def setup_python_v2_test(monkeypatch):
    # Keep craft-parts from trying to refresh apt's cache, so that we can run
    # this test as regular users.
    monkeypatch.setenv("CRAFT_PARTS_PACKAGE_REFRESH", "0")
    assert HOST_BASE is not None
    plugins.register(HOST_BASE)
    emit.set_mode(EmitterMode.VERBOSE)


@pytest.fixture
def project_path(tmp_path: Path) -> Path:
    """A project directory with a path long enough to make pip use a long shebang."""
    path = tmp_path / ("p" * 120)
    path.mkdir()
    return path


def create_python_v2_project() -> Project:
    # The interpreter comes from a stage-package of its own part, as in the
    # "python-in-stage-bare" spread test. The bare base keeps this test free of
    # overlays, which need superuser privileges.
    source = Path(__file__).parent / "python_source" / "python"
    parts = {
        "python-part": {"plugin": "nil", "stage-packages": ["python3"]},
        "my-part": {
            "plugin": "python",
            "source": str(source),
            "after": ["python-part"],
        },
    }
    return create_project(base="bare", parts=parts)


def test_python_v2_plugin_long_build_path(fake_services, in_project_path: Path):
    """Console scripts keep a usable shebang when the build path is very long.

    The build-time path of the interpreter does not exist in the rock. When it is
    too long for a plain shebang, pip writes a "#!/bin/sh" header that execs it, and
    the script then fails to run in the rock.
    """
    # The interpreter path is the longest path pip would put in a shebang. If this
    # fails, the project path is not long enough to exercise the test.
    build_interpreter = in_project_path / "stage/usr/bin/python3"
    assert len(f"#!{build_interpreter}") > PIP_SHEBANG_LIMIT

    project = create_python_v2_project()
    project.to_yaml_file(in_project_path / "rockcraft.yaml")
    fake_services.get("project").configure(build_for=None, platform=None)

    fake_services.get("lifecycle").run("prime", part_names=["python-part", "my-part"])

    bin_dir = in_project_path / "prime/usr/bin"
    scripts = [
        path
        for path in bin_dir.iterdir()
        if path.is_file()
        and not path.is_symlink()
        and path.read_bytes().startswith(b"#!")
    ]

    # The "hello" script is the console script of the project
    hello = bin_dir / "hello"
    assert hello in scripts
    assert hello.read_text().splitlines()[0] == "#!/usr/bin/python3"

    # No script in the rock refers to the build directory
    for script in scripts:
        assert str(in_project_path) not in script.read_text(), script
