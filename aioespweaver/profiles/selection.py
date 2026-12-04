# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Which product a device is bound to, and what follows from the choice.

The binding is what an application stores per device: product id, source, and
the hash of the content chosen. ``kept`` holds that content, so the device
keeps resolving against what the user confirmed whatever happens to the file.
"""

from dataclasses import dataclass
from typing import Any, Final

from .loader import load_service_layer
from .product import ProductCandidate
from .registry import ProfileRegistry
from .schema import DeviceProfile, profile_blocks

# The keys of a binding in the form an application stores.
BINDING_ID: Final = "id"
BINDING_SOURCE: Final = "source"
BINDING_HASH: Final = "hash"


@dataclass(frozen=True, slots=True)
class ProfileBinding:
    """What one device's settings say about the product it resolves against."""

    id: str
    source: str
    hash: str

    @classmethod
    def from_stored(cls, stored: object) -> ProfileBinding | None:
        """Read a binding back from its stored form, or None if it is not usable."""
        if not isinstance(stored, dict):
            return None
        try:
            return cls(
                id=str(stored[BINDING_ID]),
                source=str(stored[BINDING_SOURCE]),
                hash=str(stored[BINDING_HASH]),
            )
        except KeyError:
            return None

    @classmethod
    def for_candidate(cls, candidate: ProductCandidate) -> ProfileBinding:
        """Return the binding that choosing this candidate produces.

        For a kept copy, the source is the one it was kept from.
        """
        return cls(
            id=candidate.id, source=candidate.watched_source, hash=candidate.hash
        )

    def as_stored(self) -> dict[str, Any]:
        """Return the binding in the form an application stores."""
        return {
            BINDING_ID: self.id,
            BINDING_SOURCE: self.source,
            BINDING_HASH: self.hash,
        }


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """What a device is shown as, from the product it is bound to.

    The serial number is the node id. Manufacturer and model are the bound
    product's vendor and label: what the application treats the device as,
    which its entities are built from. They follow the binding, so a rebind
    changes them. The model id is not here: it is the device's own word
    (``info.model``, when the firmware set one), read from the node config
    (``parsers.property_parser.model_id_from_config``), so both what the user
    picked and what the device says it is can be shown.
    """

    serial_number: str
    manufacturer: str | None = None
    model: str | None = None

    @classmethod
    def of(
        cls,
        node_id: str,
        product: ProductCandidate | None,
        language: str = "en",
    ) -> DeviceIdentity:
        """Return what is shown about a node bound to this product."""
        if product is None:
            return cls(node_id)
        return cls(
            serial_number=node_id,
            manufacturer=product.localized_vendor(language),
            model=product.label,
        )


class RegistryCache:
    """The registry of each product in use, built once.

    Keyed by product as well as hash: a registry is stamped with the product
    id it was built for, and two products can share a mapping. Content never
    changes under a hash, so an entry never goes stale.
    """

    def __init__(self, service_layer: list[DeviceProfile]) -> None:
        """Start empty, over the service layer every product gets."""
        self._service_layer = service_layer
        self._registries: dict[tuple[str, str], ProfileRegistry] = {}

    @classmethod
    def shipped(cls) -> RegistryCache:
        """Return a cache over the service layer that ships with the package. Blocking.

        Raises:
            ProfileError: The shipped file is unreadable (a packaging fault).
        """
        return cls(load_service_layer())

    def for_candidate(self, candidate: ProductCandidate) -> ProfileRegistry:
        """Return the registry a device bound to this candidate resolves against.

        Raises:
            ValueError: The candidate has not been fetched.
        """
        if candidate.content is None:
            raise ValueError(f"{candidate.id} has no content to build a registry from")

        cache_key = (candidate.id, candidate.hash)
        if (cached := self._registries.get(cache_key)) is not None:
            return cached

        devices, services = profile_blocks(candidate.content, candidate.id)
        registry = ProfileRegistry.for_product(
            candidate.id, devices, services, self._service_layer
        )
        self._registries[cache_key] = registry
        return registry
