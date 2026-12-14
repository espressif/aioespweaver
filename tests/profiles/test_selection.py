# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for the binding of a device to a product, and what follows from it."""

from typing import Any

import pytest

from aioespweaver.profiles.loader import load_service_layer
from aioespweaver.profiles.product import (
    SOURCE_BUILTIN,
    SOURCE_CACHED,
    SOURCE_LOCAL,
    ProductCandidate,
)
from aioespweaver.profiles.schema import parse_profile_document
from aioespweaver.profiles.selection import (
    BINDING_HASH,
    BINDING_ID,
    BINDING_SOURCE,
    DeviceIdentity,
    ProfileBinding,
    RegistryCache,
)
from tests.index_files import product_doc


def _candidate(source: str = SOURCE_LOCAL, **doc: Any) -> ProductCandidate:
    """Return a product a user could choose."""
    parsed = parse_profile_document(product_doc(**doc), "plug.yaml")
    return ProductCandidate.from_parsed(parsed, source=source)


class TestProfileBinding:
    """Product id, source and hash, in the form an application stores."""

    def test_the_stored_form_reads_back(self) -> None:
        """Three plain strings under three fixed keys."""
        binding = ProfileBinding("acme/plug", SOURCE_LOCAL, "abc")

        stored = binding.as_stored()

        assert stored == {
            BINDING_ID: "acme/plug",
            BINDING_SOURCE: SOURCE_LOCAL,
            BINDING_HASH: "abc",
        }
        assert ProfileBinding.from_stored(stored) == binding

    @pytest.mark.parametrize(
        "stored",
        [None, "acme/plug", [], {}, {BINDING_ID: "acme/plug", BINDING_HASH: "abc"}],
        ids=["nothing", "text", "list", "empty", "no source"],
    )
    def test_what_is_not_a_whole_binding_is_none(self, stored: object) -> None:
        """A device set up before bindings, or with a damaged one, has none."""
        assert ProfileBinding.from_stored(stored) is None

    def test_choosing_a_candidate_names_its_source_and_hash(self) -> None:
        """The binding says where the content was chosen from."""
        candidate = _candidate(SOURCE_BUILTIN)

        assert ProfileBinding.for_candidate(candidate) == ProfileBinding(
            candidate.id, SOURCE_BUILTIN, candidate.hash
        )

    def test_choosing_a_kept_copy_names_the_source_it_was_kept_from(self) -> None:
        """So the device goes on hearing about updates to that source."""
        candidate = _candidate(SOURCE_BUILTIN)
        copy = ProductCandidate(
            vendor=candidate.vendor,
            product=candidate.product,
            label=candidate.label,
            source=SOURCE_CACHED,
            hash=candidate.hash,
            content=candidate.content,
            origin=SOURCE_BUILTIN,
        )

        assert ProfileBinding.for_candidate(copy).source == SOURCE_BUILTIN


class TestDeviceIdentity:
    """What a device is shown as: the product's side of it."""

    def test_the_product_gives_manufacturer_and_model(self) -> None:
        """The vendor as the language has it, and the product label."""
        product = _candidate(
            label="Acme Plug", vendor_label="Acme", vendor_labels={"zh-Hans": "顶点"}
        )

        assert DeviceIdentity.of("node1", product) == DeviceIdentity(
            "node1", "Acme", "Acme Plug"
        )
        assert DeviceIdentity.of("node1", product, "zh-Hans").manufacturer == "顶点"

    def test_no_product_leaves_only_the_serial_number(self) -> None:
        """Nothing is made up for a device with no binding."""
        assert DeviceIdentity.of("node1", None) == DeviceIdentity("node1")


class TestRegistryCache:
    """One registry per product and content, over the service layer."""

    def test_a_registry_is_built_once(self) -> None:
        """Content never changes under a hash, so the first build is kept."""
        cache = RegistryCache([])
        candidate = _candidate()

        registry = cache.for_candidate(candidate)

        assert registry.device_types == ["esp.device.switch"]
        assert cache.for_candidate(candidate) is registry

    def test_two_products_sharing_a_mapping_get_their_own(self) -> None:
        """A registry is stamped with the product it was built for."""
        cache = RegistryCache([])
        plug = _candidate(product="plug")
        socket = _candidate(product="socket")

        assert cache.for_candidate(plug) is not cache.for_candidate(socket)

    def test_every_product_gets_the_service_layer(self) -> None:
        """The services the SDK makes are mapped whatever the product says."""
        cache = RegistryCache(load_service_layer())

        registry = cache.for_candidate(_candidate())

        assert "esp.service.system" in registry.service_types

    def test_the_shipped_cache_reads_the_packaged_service_layer(self) -> None:
        """What an application gets without saying where the layer is."""
        registry = RegistryCache.shipped().for_candidate(_candidate())

        assert "esp.service.time" in registry.service_types

    def test_a_candidate_without_content_is_refused(self) -> None:
        """A repository entry that was only listed cannot be resolved against."""
        listed = ProductCandidate(
            vendor="acme", product="plug", label="Plug", source="repo", hash="0" * 16
        )

        with pytest.raises(ValueError, match="no content"):
            RegistryCache([]).for_candidate(listed)
