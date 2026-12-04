# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for a product as something that is listed: its group, names and ids."""

from pathlib import Path
from typing import Any

import pytest

from aioespweaver.profiles.index import NEO_ID_MAX_BYTES, neo_id_problem
from aioespweaver.profiles.product import (
    CATEGORY_CLIMATE,
    CATEGORY_COVERS,
    CATEGORY_LIGHTING,
    CATEGORY_MULTI,
    CATEGORY_ORDER,
    CATEGORY_OTHER,
    CATEGORY_SENSORS,
    CATEGORY_SWITCHES,
    GROUP_NEO,
    SOURCE_BUILTIN,
    SOURCE_CACHED,
    SOURCE_LOCAL,
    SOURCE_ORDER,
    SOURCE_REPO,
    ProductCandidate,
    category_of,
    category_rank,
)
from aioespweaver.profiles.schema import parse_profile_document


def _doc_with(*platform_sets: list[str]) -> dict[str, Any]:
    """Return a document with one device block per platform list."""
    return {
        "version": 1,
        "model": "T1",
        "vendor": "acme",
        "product": "thing",
        "devices": [
            {
                "type": f"esp.device.t{i}",
                "entities": [{"platform": p} for p in platforms],
            }
            for i, platforms in enumerate(platform_sets)
        ],
    }


def _candidate(source: str = SOURCE_LOCAL, **fields: Any) -> ProductCandidate:
    """Return a candidate parsed from a one-switch product."""
    document = {
        "version": 1,
        "model": "S1",
        "vendor": "acme",
        "vendor_label": "Acme",
        "vendor_labels": {"zh-Hans": "顶点"},
        "product": "plug",
        "product_label": "Plug",
        "product_labels": {"zh-Hans": "插座", "es": "Enchufe"},
        "devices": [
            {
                "type": "esp.device.switch",
                "entities": [
                    {
                        "platform": "switch",
                        "name": "Switch",
                        "key": "power",
                        "attributes": {
                            "state": {
                                "param": "Power",
                                "data_type": "bool",
                                "properties": ["read", "write"],
                            }
                        },
                    }
                ],
            }
        ],
    }
    return ProductCandidate.from_parsed(
        parse_profile_document(document, "acme/plug"), source=source, **fields
    )


class TestCategory:
    """Which group of a vendor's list a product sits in, read off its entities."""

    def test_one_type_is_grouped_by_its_defining_platform(self) -> None:
        """The platform that gives the product its purpose decides, not the extras."""
        assert category_of(_doc_with(["light"])) == CATEGORY_LIGHTING
        assert category_of(_doc_with(["cover", "lock"])) == CATEGORY_COVERS
        assert category_of(_doc_with(["switch", "humidifier"])) == CATEGORY_CLIMATE
        assert category_of(_doc_with(["number", "sensor", "switch"])) == (
            CATEGORY_SWITCHES
        )
        assert category_of(_doc_with(["number", "sensor"])) == CATEGORY_SENSORS

    def test_several_types_are_a_multi_device_product(self) -> None:
        """Whatever the types are: the user has a node made of several things."""
        assert category_of(_doc_with(["light"], ["switch"])) == CATEGORY_MULTI

    def test_nothing_that_places_it_is_other(self) -> None:
        """No entities, or only helpers such as numbers and selects."""
        assert category_of(_doc_with([])) == CATEGORY_OTHER
        assert category_of(_doc_with(["number", "select"])) == CATEGORY_OTHER
        assert (
            category_of({"version": 1, "model": "T1", "devices": []}) == CATEGORY_OTHER
        )

    def test_every_category_has_a_fixed_place(self) -> None:
        """One that is not known is listed after all that are."""
        assert category_rank(CATEGORY_LIGHTING) == 0
        assert category_rank(CATEGORY_SWITCHES) == CATEGORY_ORDER.index(
            CATEGORY_SWITCHES
        )
        assert category_rank("odd") == len(CATEGORY_ORDER)

    def test_a_parsed_product_carries_its_category(self) -> None:
        """Read from the content, so the list need not parse it again."""
        candidate = _candidate()

        assert candidate.category == CATEGORY_SWITCHES
        assert candidate.category_rank == CATEGORY_ORDER.index(CATEGORY_SWITCHES)
        unplaced = ProductCandidate("v", "p", "P", SOURCE_REPO, "1", category="odd")
        assert unplaced.category_rank == len(CATEGORY_ORDER)


class TestCandidate:
    """What a candidate says of itself to the forms and to diagnostics."""

    def test_names(self) -> None:
        """Vendor, label and model, in the forms the lists use."""
        candidate = _candidate()

        assert candidate.id == "acme/plug"
        assert candidate.name == "Plug-S1"
        assert candidate.title == "acme › Plug-S1"
        assert candidate.localized_title("en") == "Acme › Plug-S1"

    def test_a_label_is_found_for_a_regional_language(self) -> None:
        """The exact tag first, then its base language, then the default."""
        candidate = _candidate()

        assert candidate.localized_label("zh-Hans") == "插座"
        assert candidate.localized_label("es-419") == "Enchufe"
        assert candidate.localized_label("de") == "Plug"
        assert candidate.localized_vendor("zh-Hans") == "顶点"
        assert candidate.localized_name("zh-Hans") == "插座-S1"

    def test_a_product_without_a_model_is_named_by_its_label(self) -> None:
        """No dash with nothing after it."""
        candidate = ProductCandidate("acme", "plug", "Plug", SOURCE_LOCAL, "1")

        assert candidate.name == "Plug"
        assert candidate.localized_name("en") == "Plug"
        # No display form of the vendor was given: the id stands in.
        assert candidate.localized_vendor("en") == "acme"

    @pytest.mark.parametrize("source", SOURCE_ORDER)
    def test_the_source_decides_the_rank(self, source: str) -> None:
        """Equal products are listed in the order of ``SOURCE_ORDER``."""
        assert _candidate(source).rank == SOURCE_ORDER.index(source)

    def test_a_kept_copy_watches_where_it_was_kept_from(self) -> None:
        """Updates to a binding come from the source of the file, not the copy."""
        kept = ProductCandidate(
            "acme",
            "plug",
            "Plug",
            SOURCE_CACHED,
            "abc",
            origin=SOURCE_REPO,
            kept_group=GROUP_NEO,
        )

        assert kept.watched_source == SOURCE_REPO
        assert _candidate(SOURCE_BUILTIN).watched_source == SOURCE_BUILTIN
        # A copy has no location to read its set from; it was written down.
        assert kept.group == GROUP_NEO
        assert kept.key == "cached:acme/plug@abc"

    def test_a_file_is_told_apart_by_where_it_is(self) -> None:
        """Two files claiming one product are two entries."""
        candidate = _candidate(location="acme/classic/plug.yaml")

        assert candidate.key == "local:acme/classic/plug.yaml"

    def test_a_candidate_describes_itself_without_its_content(self) -> None:
        """Diagnostics show what it is and where it came from, not the document."""
        candidate = _candidate(
            location="acme/neo/plug.yaml",
            path=Path("profiles/acme/neo/plug.yaml"),
            url="https://example.invalid/plug.yaml",
        )

        described = candidate.describe()

        assert "content" not in described
        assert described["id"] == "acme/plug"
        assert described["model"] == "S1"
        assert described["source"] == SOURCE_LOCAL
        assert described["group"] == GROUP_NEO
        assert described["category"] == CATEGORY_SWITCHES
        assert described["hash"] == candidate.hash
        assert described["path"] == str(Path("profiles/acme/neo/plug.yaml"))
        assert described["url"] == "https://example.invalid/plug.yaml"
        assert _candidate().describe()["path"] is None


class TestNeoIds:
    """What ESP RainMaker Neo firmware can name a device or a parameter."""

    @pytest.mark.parametrize(
        "name",
        ["Power", "a" * NEO_ID_MAX_BYTES, "Color Temp", "温度温度温"],
    )
    def test_an_id_within_the_limit_is_fine(self, name: str) -> None:
        """Up to fifteen bytes, counted as the firmware stores them."""
        assert neo_id_problem(name) is None

    @pytest.mark.parametrize(
        ("name", "problem"),
        [
            ("a" * (NEO_ID_MAX_BYTES + 1), "is 16 bytes long"),
            # Six characters, eighteen bytes.
            ("温度温度温度", "is 18 bytes long"),
            ("esp.param", "contains '.'"),
        ],
    )
    def test_an_id_neo_cannot_have_is_named(self, name: str, problem: str) -> None:
        """Too long in bytes, or holding the separator of a Neo path."""
        found = neo_id_problem(name)

        assert found is not None
        assert problem in found
