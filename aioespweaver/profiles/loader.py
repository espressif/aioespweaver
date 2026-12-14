# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Reads profiles off disk: one file, or every product under a directory.

Each file names its own vendor and product; where it sits says nothing,
except that a ``classic`` or ``neo`` directory says which RainMaker SDK it is
for. Which directories hold profiles is the application's to say; the
service layer, which follows the RainMaker SDKs and not a vendor, ships
with this package (``data/service_layer.yaml``). Everything here blocks:
an asyncio application calls it from a thread.
"""

import logging
from pathlib import Path
from typing import Any, Final

from .product import ProductCandidate, ProfileProblem
from .schema import (
    YAML_SUFFIXES,
    DeviceProfile,
    ProfileError,
    Validator,
    parse_profile,
    parse_profile_text,
    profile_blocks,
    validate_profile,
    validate_service_layer,
)

_LOGGER = logging.getLogger(__name__)

# The service layer: every RainMaker node's services, mapped once so that no
# product has to restate them. No vendor writes one: the services are made
# by the SDK's own functions, which fix their types and parameter names.
SERVICE_LAYER_FILE: Final[str] = "service_layer.yaml"
SERVICE_LAYER_PATH: Final[Path] = Path(__file__).parent / "data" / SERVICE_LAYER_FILE

PROBLEM_INVALID: Final[str] = "invalid"


def read_profile_file(
    path: Path, shown: str | None = None, validator: Validator = validate_profile
) -> dict[str, Any]:
    """Parse and validate a single profile file. Blocking.

    Raises:
        ProfileError: The file cannot be read, parsed or validated.
    """
    name = shown or path.name
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as err:
        raise ProfileError(f"Cannot read profile {name}: {err}") from err
    except UnicodeDecodeError as err:
        # The shipped profiles carry comments in Chinese, so a copy re-saved by
        # an editor that defaults to a local codepage is a likely mistake.
        raise ProfileError(
            f"Profile {name} is not UTF-8 encoded: {err}. Re-save the file as UTF-8."
        ) from err

    return parse_profile_text(raw, name, validator)


def _yaml_files(directory: Path) -> list[Path]:
    """Return the YAML files under a directory, recursively, in path order. Blocking."""
    try:
        if not directory.is_dir():
            return []
        return sorted(
            p
            for p in directory.rglob("*")
            if p.is_file()
            and p.suffix in YAML_SUFFIXES
            # A leading dot is an editor's backup or the importer's temporary
            # file, never a profile someone meant to offer.
            and not p.name.startswith(".")
        )
    except OSError as err:
        _LOGGER.error("Cannot list profiles in %s: %s", directory, err)
        return []


def _load_product(
    path: Path,
    root: Path,
    source: str,
    problems: list[ProfileProblem],
) -> ProductCandidate | None:
    """Read one file as a product, recording a problem instead of raising.

    One unusable file costs only the product it is; an exception here would
    fail every device's setup.
    """
    shown = str(path.relative_to(root))
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as err:
        detail = f"Cannot read profile {shown}: {err}"
        _LOGGER.error("%s", detail)
        problems.append(ProfileProblem(kind=PROBLEM_INVALID, path=path, detail=detail))
        return None
    except UnicodeDecodeError as err:
        detail = (
            f"Profile {shown} is not UTF-8 encoded: {err}. Re-save the file as UTF-8."
        )
        _LOGGER.error("%s", detail)
        problems.append(ProfileProblem(kind=PROBLEM_INVALID, path=path, detail=detail))
        return None

    try:
        parsed = parse_profile(raw, shown)
    except ProfileError as err:
        _LOGGER.error("%s", err)
        problems.append(
            ProfileProblem(kind=PROBLEM_INVALID, path=path, detail=str(err))
        )
        return None
    except Exception:  # pylint: disable=broad-exception-caught
        _LOGGER.exception("Unexpected failure reading profile %s", shown)
        problems.append(
            ProfileProblem(
                kind=PROBLEM_INVALID,
                path=path,
                detail=f"Could not read profile {shown}; see the log for details.",
            )
        )
        return None

    return ProductCandidate.from_parsed(
        parsed, path=path, location=shown, source=source
    )


def load_service_layer() -> list[DeviceProfile]:
    """Read the service layer that ships with this package. Blocking.

    Raises:
        ProfileError: The shipped file is unreadable (a packaging fault).
    """
    return read_service_layer(SERVICE_LAYER_PATH)


def read_service_layer(path: Path) -> list[DeviceProfile]:
    """Read a service layer: the services every product has. Blocking.

    Raises:
        ProfileError: The file cannot be read, parsed or validated.
    """
    validated = read_profile_file(path, validator=validate_service_layer)
    _, services = profile_blocks(validated, path.name)
    return services


def scan_directory(
    directory: Path, source: str
) -> tuple[list[ProductCandidate], list[ProfileProblem]]:
    """Read every product under a directory, in path order. Blocking.

    A directory that is not there holds no products. A file that cannot be
    offered is returned as a problem and logged, and the others are read.
    """
    products: list[ProductCandidate] = []
    problems: list[ProfileProblem] = []
    for path in _yaml_files(directory):
        loaded = _load_product(path, directory, source, problems)
        if loaded is not None:
            products.append(loaded)
    return products, problems
