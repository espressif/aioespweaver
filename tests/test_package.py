# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""What the package as a whole promises."""

import ast
import importlib
from pathlib import Path
import subprocess
import sys

import pytest

import aioespweaver

PACKAGE = Path(aioespweaver.__file__).parent


def _imported_roots(path: Path) -> set[str]:
    """Return the top-level names a module imports absolutely."""
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.partition(".")[0])
    return roots


def test_no_module_imports_home_assistant() -> None:
    """The library is usable by, and does not depend on, Home Assistant."""
    offenders = sorted(
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob("*.py")
        if _imported_roots(path) & {"homeassistant", "custom_components"}
    )
    assert offenders == []


@pytest.mark.parametrize("package", ["aioespweaver", "aioespweaver.profiles"])
def test_every_name_a_package_exports_exists(package: str) -> None:
    """What an application imports from the package is what the package says it has."""
    module = importlib.import_module(package)

    assert [name for name in module.__all__ if not hasattr(module, name)] == []


def test_every_module_imports_where_home_assistant_cannot_be() -> None:
    """Importing ``homeassistant`` is made to fail; every module still loads."""
    modules = sorted(
        ".".join(
            ("aioespweaver", *path.relative_to(PACKAGE).with_suffix("").parts)
        ).removesuffix(".__init__")
        for path in PACKAGE.rglob("*.py")
    )
    script = (
        "import importlib, sys\n"
        "sys.modules['homeassistant'] = None\n"
        f"for name in {modules!r}:\n"
        "    importlib.import_module(name)\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert len(modules) > 40


def test_the_package_is_typed() -> None:
    """``py.typed`` tells type checkers to read the annotations."""
    assert (PACKAGE / "py.typed").is_file()


def test_importing_the_package_leaves_the_interpreter_alone() -> None:
    """No path is added and no top-level module appears that is not a package.

    The security schemes come from esp-rainmaker-cli. Releases of it that
    looked for a top-level ``proto`` module added a directory to ``sys.path``
    and left ``proto``, ``sec0_pb2`` and others importable by those names;
    this fails on them.
    """
    script = (
        "import sys\n"
        "path = list(sys.path)\n"
        "import aioespweaver.client.client\n"
        "import aioespweaver.local_ctrl.security\n"
        "assert sys.path == path, sorted(set(sys.path) - set(path))\n"
        "stray = sorted(\n"
        "    name for name in sys.modules\n"
        "    if name in {'proto', 'security', 'transport', 'utils'}\n"
        "    or (name.endswith('_pb2') and '.' not in name)\n"
        ")\n"
        "assert not stray, stray\n"
    )

    result = subprocess.run(
        [sys.executable, "-W", "error", "-c", script],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
