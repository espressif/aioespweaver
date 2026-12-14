# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""What an installation has stored, held to fixed values.

A config entry keeps the id and the content hash of the product it is bound
to, and the entity registry keeps every entity's unique_id. All three are
computed by this code from a profile file, so a change to how they are
computed, or to a shipped file, silently detaches existing installations from
their product or orphans their entities. The other tests compute the expected
value with the code under test and cannot see that; these compare against
values written down.

``fixtures/shipped_profiles.json`` is that record for the shipped profiles. A
failure here is not fixed by regenerating the file: a changed hash or key is a
change every existing installation sees, and needs a decision first. A new
profile or a new entity adds lines; existing lines do not change.
"""

from aioespweaver.identity import entity_unique_id
from aioespweaver.profiles.product import (
    SOURCE_BUILTIN,
    SOURCE_CACHED,
    SOURCE_LOCAL,
    SOURCE_ORDER,
    SOURCE_REPO,
    product_id,
)
from aioespweaver.profiles.schema import HASH_LENGTH, content_hash


class TestContentHash:
    """The algorithm itself, on documents small enough to check by hand."""

    def test_an_empty_profile(self) -> None:
        """No devices, no services, no model."""
        assert content_hash({}) == "3b4e49869bdb1b73"

    def test_a_small_profile(self) -> None:
        """One device with one entity."""
        document = {
            "version": 1,
            "vendor": "acme",
            "product": "bulb",
            "model": "B1",
            "devices": [
                {
                    "type": "esp.device.lightbulb",
                    "entities": [
                        {"key": "light", "platform": "light", "param": "Power"}
                    ],
                }
            ],
        }
        assert content_hash(document) == "700a99d1cf9fe23f"

    def test_what_is_not_hashed(self) -> None:
        """Vendor, product, labels and version identify or describe; they are not content."""
        base = {"model": "B1", "devices": [{"type": "t"}]}
        described = {
            **base,
            "version": 2,
            "vendor": "acme",
            "product": "bulb",
            "label": "Bulb",
            "product_labels": {"zh-Hans": "灯泡"},
        }
        assert content_hash(base) == content_hash(described) == "1ed12fe8b1a36117"

    def test_key_order_does_not_enter(self) -> None:
        """Two spellings of the same mapping hash alike."""
        one = {"model": "B1", "devices": [{"type": "t", "entities": []}]}
        other = {"devices": [{"entities": [], "type": "t"}], "model": "B1"}
        assert content_hash(one) == content_hash(other) == "da96108c8427e8aa"

    def test_yaml_scalars_that_json_spells_differently(self) -> None:
        """A YAML boolean or number used as a mapping key hashes as JSON spells it."""
        document = {
            "model": 42,
            "devices": [{"type": "t", "map": {True: "on", False: "off", 1.5: "x"}}],
        }
        assert content_hash(document) == "d3972041b28fa9c3"

    def test_the_length(self) -> None:
        """Sixteen hexadecimal characters."""
        assert HASH_LENGTH == 16
        assert len(content_hash({})) == 16


def test_product_id() -> None:
    """Vendor and product joined by a slash."""
    assert product_id("espressif", "lightbulb") == "espressif/lightbulb"


def test_entity_unique_id() -> None:
    """Node id and profile key joined by an underscore."""
    assert entity_unique_id("AbCdEf123456", "light") == "AbCdEf123456_light"
    assert entity_unique_id("node", "fan_speed") == "node_fan_speed"


def test_the_stored_source_names() -> None:
    """The four values an entry's binding stores for where its product came from."""
    assert (SOURCE_LOCAL, SOURCE_BUILTIN, SOURCE_CACHED, SOURCE_REPO) == (
        "local",
        "builtin",
        "cached",
        "repo",
    )
    assert SOURCE_ORDER == ("local", "builtin", "cached", "repo")
