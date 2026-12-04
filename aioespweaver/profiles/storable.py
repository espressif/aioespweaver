# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""A profile's content in a form JSON holds, and back.

An application that keeps the profile a device was set up with keeps it as
JSON. JSON keys are text, and a profile's are not always: what is written
here is read back with the keys it had.
"""

from typing import Any, Final

from .schema import INTEGER_DATA_TYPES

# JSON keys are text, and a profile's ``map`` and ``state_when`` are keyed by
# what the device reports: a number or a boolean as often as text. A mapping
# with such a key is written as its pairs under this name, so that it is read
# back with the keys it had.
_PAIRS: Final = "__pairs__"
# The attribute fields keyed by a value of the attribute's parameter.
_VALUE_KEYED: Final = ("map", "state_when")
_BOOLEAN_KEYS: Final = {"true": True, "false": False}


def storable_content(node: Any) -> Any:
    """Return content in a form JSON holds without changing a mapping's keys."""
    if isinstance(node, list):
        return [storable_content(item) for item in node]
    if not isinstance(node, dict):
        return node
    if all(isinstance(key, str) for key in node) and set(node) != {_PAIRS}:
        return {key: storable_content(item) for key, item in node.items()}
    return {_PAIRS: [[key, storable_content(item)] for key, item in node.items()]}


def restored_content(node: Any) -> Any:
    """Return stored content with every mapping keyed as it was when stored."""
    if isinstance(node, list):
        return [restored_content(item) for item in node]
    if not isinstance(node, dict):
        return node
    pairs = _stored_pairs(node)
    if pairs is not None:
        return {key: restored_content(item) for key, item in pairs}
    restored = {key: restored_content(item) for key, item in node.items()}
    if "param" in restored:
        _retype_keys(restored)
    return restored


def _stored_pairs(node: dict[Any, Any]) -> list[list[Any]] | None:
    """Return the pairs a mapping was written as, or None if it was not."""
    pairs = node.get(_PAIRS)
    if set(node) != {_PAIRS} or not isinstance(pairs, list):
        return None
    for pair in pairs:
        usable = isinstance(pair, list) and len(pair) == 2
        if not usable or not isinstance(pair[0], (str, int, float, bool)):
            return None
    return pairs


def _retype_keys(attribute: dict[str, Any]) -> None:
    """Give a stored attribute's value-keyed mappings the keys its type has.

    Records written before mappings were stored as pairs hold every key as
    text, so a number the device reports was no longer found in ``map`` once
    Home Assistant had restarted. The declared ``data_type`` says what the
    keys were; without one they are left as they are.
    """
    data_type = attribute.get("data_type")
    for field in _VALUE_KEYED:
        mapping = attribute.get(field)
        if isinstance(mapping, dict):
            attribute[field] = {
                _typed_key(key, data_type): item for key, item in mapping.items()
            }


def _typed_key(key: Any, data_type: Any) -> Any:
    """Read a text key as the data type its parameter declares."""
    if not isinstance(key, str):
        return key
    try:
        if data_type in INTEGER_DATA_TYPES:
            return int(key)
        if data_type == "float":
            return float(key)
    except ValueError:
        return key
    if data_type == "bool":
        return _BOOLEAN_KEYS.get(key, key)
    return key
