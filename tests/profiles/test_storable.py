# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Test that profile content written as JSON is read back as it was."""

import json
from typing import Any

import pytest

from aioespweaver.profiles.storable import restored_content, storable_content


def _through_json(content: Any) -> Any:
    """Store content the way an application does, and read it back."""
    return restored_content(json.loads(json.dumps(storable_content(content))))


def _attribute(mapping: dict[Any, Any], **fields: Any) -> dict[str, Any]:
    """Build a profile attribute whose ``map`` is one mapping."""
    return {"param": "Mode", "map": mapping, **fields}


class TestRoundTrip:
    """Every mapping comes back with the keys it had."""

    @pytest.mark.parametrize(
        "mapping",
        [
            {0: "off", 1: "low", 2: "high"},
            {True: "on", False: "off"},
            {1.5: "half"},
            {"auto": "auto", 1: "one"},
            {"1": "text one", 1: "number one"},
        ],
        ids=["integers", "booleans", "floats", "mixed", "text beside number"],
    )
    def test_keys_that_are_not_text_survive(self, mapping: dict[Any, Any]) -> None:
        """JSON alone would have made every one of them text."""
        content = {"entities": [{"attributes": [_attribute(mapping)]}]}

        back = _through_json(content)

        restored = back["entities"][0]["attributes"][0]["map"]
        assert restored == mapping
        assert [type(key) for key in restored] == [type(key) for key in mapping]

    def test_content_keyed_by_text_is_written_as_it_is(self) -> None:
        """Nothing is rewritten that JSON already holds faithfully."""
        content = {"schema_version": 1, "devices": [{"type": "esp.device.light"}]}

        assert storable_content(content) == content
        assert _through_json(content) == content

    def test_a_mapping_whose_only_key_is_the_marker_survives(self) -> None:
        """A profile may use the marker's name as a key of its own."""
        content = {"map": {"__pairs__": "pairs"}}

        assert _through_json(content) == content

    @pytest.mark.parametrize("value", [None, 3, 2.5, "text", True])
    def test_a_value_that_is_no_container_is_left_alone(self, value: Any) -> None:
        """Scalars pass through both ways."""
        assert storable_content(value) == value
        assert restored_content(value) == value

    def test_lists_are_walked(self) -> None:
        """A mapping inside a list inside a list is still found."""
        content = [[{1: "one"}], {"plain": [{2: "two"}]}]

        assert _through_json(content) == content


class TestStoredPairs:
    """Only what was written as pairs is read as pairs."""

    @pytest.mark.parametrize(
        "node",
        [
            {"__pairs__": "not a list"},
            {"__pairs__": [["only one"]]},
            {"__pairs__": [[["a list"], "as key"]]},
            {"__pairs__": [["key", "value"]], "other": 1},
        ],
        ids=["no list", "no pair", "unusable key", "another key beside it"],
    )
    def test_something_else_under_the_marker_is_kept_as_it_is(
        self, node: dict[str, Any]
    ) -> None:
        """It was a mapping of the profile's own, and stays one."""
        assert restored_content(node) == node


class TestRecordsFromBeforePairs:
    """A record written with every key as text gets the keys its type has."""

    @pytest.mark.parametrize(
        ("data_type", "stored", "expected"),
        [
            ("int", {"0": "off", "1": "on"}, {0: "off", 1: "on"}),
            ("float", {"0.5": "half"}, {0.5: "half"}),
            ("bool", {"true": "on", "false": "off"}, {True: "on", False: "off"}),
            ("bool", {"maybe": "unknown"}, {"maybe": "unknown"}),
            ("int", {"auto": "auto"}, {"auto": "auto"}),
            ("string", {"1": "one"}, {"1": "one"}),
            (None, {"1": "one"}, {"1": "one"}),
        ],
        ids=[
            "integers",
            "floats",
            "booleans",
            "text that is no boolean",
            "text that is no number",
            "text declared as text",
            "no declared type",
        ],
    )
    def test_map_keys_follow_the_declared_type(
        self, data_type: str | None, stored: dict[str, Any], expected: dict[Any, Any]
    ) -> None:
        """What the device reports is found in the map again."""
        attribute = _attribute(stored)
        if data_type is not None:
            attribute["data_type"] = data_type

        restored = restored_content(attribute)["map"]

        assert restored == expected
        assert [type(key) for key in restored] == [type(key) for key in expected]

    def test_state_when_is_keyed_by_value_too(self) -> None:
        """Both fields keyed by what the device reports are retyped."""
        attribute = {"param": "Mode", "data_type": "int", "state_when": {"2": "heat"}}

        assert restored_content(attribute)["state_when"] == {2: "heat"}

    def test_a_mapping_that_is_no_attribute_is_not_retyped(self) -> None:
        """Without ``param`` there is no parameter whose values key anything."""
        node = {"data_type": "int", "map": {"1": "one"}}

        assert restored_content(node) == node

    def test_keys_that_are_already_typed_are_kept(self) -> None:
        """A record written as pairs has nothing left to retype."""
        attribute = _attribute({1: "one"}, data_type="int")

        assert _through_json(attribute)["map"] == {1: "one"}
