#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Check CHANGELOG.md against pyproject.toml and extract release notes.

Usage:
    python tools/ci/release_notes.py --check
    python tools/ci/release_notes.py --repo owner/name --output release_notes.md
"""

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tomllib

REPOSITORY = Path(__file__).resolve().parents[2]
HEADING_RE = re.compile(
    r"^##\s+\[?([0-9]+(?:\.[0-9]+)+(?:[A-Za-z0-9._+-]*)?)\]?(?:\s+-\s+.*)?$"
)


def _project_version() -> str:
    """Return project.version from pyproject.toml."""
    data = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))
    version = data["project"]["version"]
    if not isinstance(version, str) or not version:
        raise ValueError("pyproject.toml has no non-empty project.version")
    return version


def _changelog_sections() -> list[tuple[str, str]]:
    """Return (version, body) pairs in the order they appear in CHANGELOG.md."""
    changelog = REPOSITORY / "CHANGELOG.md"
    if not changelog.is_file():
        raise FileNotFoundError("CHANGELOG.md is missing")

    sections: list[tuple[str, list[str]]] = []
    for line in changelog.read_text(encoding="utf-8").splitlines():
        if match := HEADING_RE.match(line):
            sections.append((match.group(1), []))
        elif sections:
            sections[-1][1].append(line)

    return [(ver, "\n".join(lines).strip()) for ver, lines in sections]


def _previous_tag(current_tag: str) -> str | None:
    """Return the newest existing v* git tag other than current_tag, if any."""
    result = subprocess.run(
        ["git", "tag", "--list", "v*", "--sort=-v:refname"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    for tag in result.stdout.splitlines():
        tag = tag.strip()
        if tag and tag != current_tag:
            return tag
    return None


def _extract(version: str, repo: str | None) -> str:
    """Validate and return the release notes for version."""
    sections = _changelog_sections()
    if not sections:
        raise ValueError("CHANGELOG.md has no version section")
    newest_version, _ = sections[0]
    if newest_version != version:
        raise ValueError(
            f"pyproject.toml says {version}, but the newest CHANGELOG.md section is {newest_version}"
        )

    body = next((text for ver, text in sections if ver == version), "")
    if not body:
        raise ValueError(f"CHANGELOG.md section for {version} is empty")

    if repo:
        current_tag = f"v{version}"
        if prev_tag := _previous_tag(current_tag):
            body = (
                f"{body}\n\n"
                f"**Full Changelog**: https://github.com/{repo}/compare/{prev_tag}...{current_tag}"
            )
    return f"{body}\n"


def main() -> int:
    """Run --check or write the extracted release notes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify CHANGELOG.md matches pyproject.toml",
    )
    parser.add_argument(
        "--repo",
        help="GitHub repository (owner/name) for the Full Changelog compare link",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="write extracted release notes to this file",
    )
    args = parser.parse_args()

    try:
        version = _project_version()
        notes = _extract(version, args.repo)
    except (FileNotFoundError, KeyError, ValueError) as err:
        sys.stderr.write(f"release_notes: {err}\n")
        return 1

    if args.output is not None:
        args.output.write_text(notes, encoding="utf-8")
    elif args.check:
        sys.stdout.write(f"CHANGELOG.md ok for version {version}\n")
    else:
        sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
