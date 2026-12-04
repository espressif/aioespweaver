# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Builds the ``index.json`` of a profile repository.

A profile repository (``espressif/esp-weaver-profiles``) holds one YAML per
product and RainMaker SDK under ``vendors/<vendor>/classic/<product>.yaml``
and ``vendors/<vendor>/neo/<product>.yaml``. The index lists them with
everything a list of products needs - vendor, product, label, model,
category - and the content hash a copy of the file is checked against.

Every file is judged by the code that later loads it, so a file this accepts
is one that will be listed and loaded. Point it at the repository's root::

    python -m aioespweaver.profiles.build_index .
    python -m aioespweaver.profiles.build_index . --validate
    python -m aioespweaver.profiles.build_index . --check

Without a flag the index is written. ``--validate`` writes nothing and judges
only the files. ``--check`` writes nothing and exits non-zero if the index on
disk is not what would be written.
"""

import argparse
from collections.abc import Sequence
from pathlib import Path
import sys
from typing import Any

from .index import (
    INDEX_FILE,
    PROFILE_PATH_SHAPE,
    VENDORS_DIR,
    index_document,
    index_products,
    render_index,
)
from .product import PROFILE_GROUPS
from .schema import YAML_SUFFIXES, ProfileError


def _yaml_files(directory: Path, shown: str) -> list[Path]:
    """Return the product files in a group ``directory``; it may hold no directory."""
    files: list[Path] = []
    for path in directory.iterdir():
        if path.suffix in YAML_SUFFIXES and path.is_file():
            files.append(path)
        elif path.is_dir():
            raise ProfileError(f"{shown}/{path.name}: expected {PROFILE_PATH_SHAPE}")
    return files


def _profile_files(vendors: Path) -> list[Path]:
    """Return every product file under ``vendors``.

    ``vendors/<vendor>/<group>/<product>.yaml``, the group being ``classic``
    or ``neo``. A product file directly under its vendor is refused, as is a
    directory anywhere else; what else a vendor keeps beside the two
    directories (a document) is not a product file and is left alone.
    """
    files: list[Path] = []
    for vendor_dir in vendors.iterdir():
        if vendor_dir.name.startswith("."):
            continue  # .gitkeep, holding the directory while it is empty
        if not vendor_dir.is_dir():
            raise ProfileError(f"{vendor_dir.name}: expected {PROFILE_PATH_SHAPE}")
        for path in vendor_dir.iterdir():
            if path.is_dir() and path.name in PROFILE_GROUPS:
                files.extend(_yaml_files(path, f"{vendor_dir.name}/{path.name}"))
            elif path.is_dir() or (path.suffix in YAML_SUFFIXES and path.is_file()):
                # Another directory, or a product file that is in neither.
                raise ProfileError(
                    f"{vendor_dir.name}/{path.name}: expected {PROFILE_PATH_SHAPE}"
                )
    return files


def build_index(root: Path) -> dict[str, Any]:
    """Return the index for the repository at ``root``.

    Raises:
        ProfileError: A file is refused; see ``index_products`` for the rules.
    """
    files = [
        (path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
        for path in _profile_files(root / VENDORS_DIR)
    ]
    return index_document(index_products(files))


def main(argv: Sequence[str] | None = None) -> int:
    """Build or check the index."""
    parser = argparse.ArgumentParser(
        prog="python -m aioespweaver.profiles.build_index",
        description="Build, validate or check the index.json of a profile repository.",
    )
    parser.add_argument("root", type=Path, help="repository root (holds vendors/)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--validate", action="store_true", help="validate the files only; write nothing"
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="verify that the index is current; write nothing",
    )
    args = parser.parse_args(argv)
    if not (args.root / VENDORS_DIR).is_dir():
        parser.error(f"{args.root} has no {VENDORS_DIR}/ directory")

    try:
        text = render_index(build_index(args.root))
    except ProfileError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    if args.validate:
        print(f"{args.root / VENDORS_DIR}: all profiles are valid")
        return 0

    target = args.root / INDEX_FILE
    if args.check:
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if current != text:
            print(f"{target} is out of date; run without --check", file=sys.stderr)
            return 1
        print(f"{target} is up to date")
        return 0

    target.write_text(text, encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
