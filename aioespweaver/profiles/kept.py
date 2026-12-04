# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Keeps the exact profile each device was bound to, by product and content.

A device binds to a product id and a content hash, not to a file: editing or
deleting the file changes nothing until the user says so. Records are keyed by
product id and hash together, since two products can share a mapping (and so a
hash) while differing in label and manufacturer.

Where the records are persisted is the application's: it hands what it read to
:meth:`KeptProfiles.load` and writes :meth:`KeptProfiles.snapshot` whenever a
change says there is something to write. Both are plain JSON.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
import logging
from typing import Any, Final, cast

from .product import SOURCE_CACHED, ProductCandidate, category_of
from .schema import ProfileError, validate_profile
from .storable import restored_content, storable_content

_LOGGER = logging.getLogger(__name__)

KEY_PRODUCTS: Final = "products"
KEY_ID: Final = "id"
KEY_VENDOR: Final = "vendor"
KEY_PRODUCT: Final = "product"
KEY_PRODUCT_LABEL: Final = "product_label"
KEY_PRODUCT_LABELS: Final = "product_labels"
KEY_VENDOR_LABEL: Final = "vendor_label"
KEY_VENDOR_LABELS: Final = "vendor_labels"
KEY_CONTENT: Final = "content"
# Where the content was chosen from, so that a binding made from this copy
# later is told about updates to that source rather than to no source.
KEY_SOURCE: Final = "source"
# Which RainMaker SDK's devices the file chosen from was for (``classic``,
# ``neo``), or nothing for a file for either; see ``product.profile_group``.
KEY_GROUP: Final = "group"
KEY_STORED_AT: Final = "stored_at"

_KEY_SEPARATOR: Final = "@"

# A record younger than this is never pruned: content is kept a moment
# before whatever points at it exists.
PRUNE_GRACE: Final = timedelta(minutes=5)


def record_key(product_id: str, content_hash: str) -> str:
    """Return the key one product's content is kept under."""
    return f"{product_id}{_KEY_SEPARATOR}{content_hash}"


class KeptProfiles:
    """The profiles devices are bound to, as records an application persists."""

    def __init__(self) -> None:
        """Start with nothing kept."""
        self._records: dict[str, dict[str, Any]] = {}
        # Records the current schema refuses, kept so a save does not lose them.
        self._rejected: dict[str, Any] = {}

    def load(self, saved: Mapping[str, Any] | None) -> None:
        """Take over what was persisted, revalidating every record against today's schema.

        The schema moves between releases. A record that no longer passes is
        not offered, with a WARNING; a device bound to it then cannot be set
        up until the user chooses the product again. The record itself stays
        in every later snapshot - a later release may read it.
        """
        products = (saved or {}).get(KEY_PRODUCTS)
        stored = products if isinstance(products, dict) else {}
        self._records = {}
        self._rejected = {}
        for key, record in stored.items():
            content = record.get(KEY_CONTENT) if isinstance(record, dict) else None
            try:
                validated = validate_profile(
                    restored_content(content), f"stored profile {key}"
                )
            except ProfileError as err:
                _LOGGER.warning(
                    "Stored profile %s no longer passes the profile schema and is "
                    "not offered; choose the product again for any device bound "
                    "to it: %s",
                    key,
                    err,
                )
                self._rejected[key] = record
                continue
            self._records[key] = {**record, KEY_CONTENT: validated}

    def snapshot(self) -> dict[str, Any]:
        """Return everything kept as JSON, the records the schema refused as they were."""
        kept = {
            key: {**record, KEY_CONTENT: storable_content(record[KEY_CONTENT])}
            for key, record in self._records.items()
        }
        return {KEY_PRODUCTS: {**self._rejected, **kept}}

    def get(self, product_id: str, content_hash: str) -> ProductCandidate | None:
        """Return the kept profile for this product and content, or None."""
        record = self._records.get(record_key(product_id, content_hash))
        if record is None:
            return None
        return _candidate(content_hash, record)

    def candidates(self) -> list[ProductCandidate]:
        """Return everything kept, each as a candidate a device could choose."""
        return [
            _candidate(key.rsplit(_KEY_SEPARATOR, 1)[-1], record)
            for key, record in self._records.items()
        ]

    def put(self, candidate: ProductCandidate, now: datetime) -> bool:
        """Keep a candidate's content by product id and hash; existing keys stay.

        Returns:
            True if the snapshot changed and is to be persisted.

        Raises:
            ValueError: The candidate has not been fetched.
        """
        if candidate.content is None:
            raise ValueError(f"{candidate.id} has no content to store")
        key = record_key(candidate.id, candidate.hash)
        if (record := self._records.get(key)) is not None:
            # The same content chosen from a file for the other SDK: the copy
            # is for either, as the content is.
            if record.get(KEY_GROUP) in (None, "", candidate.group):
                return False
            record[KEY_GROUP] = ""
            return True
        self._records[key] = {
            KEY_ID: candidate.id,
            KEY_VENDOR: candidate.vendor,
            KEY_PRODUCT: candidate.product,
            KEY_PRODUCT_LABEL: candidate.label,
            KEY_PRODUCT_LABELS: candidate.labels,
            KEY_VENDOR_LABEL: candidate.vendor_label,
            KEY_VENDOR_LABELS: candidate.vendor_labels,
            KEY_CONTENT: candidate.content,
            KEY_SOURCE: candidate.watched_source,
            KEY_GROUP: candidate.group,
            KEY_STORED_AT: now.isoformat(),
        }
        _LOGGER.debug("Stored profile %s as %s", candidate.id, candidate.hash)
        return True

    def prune(self, keep: set[tuple[str, str]], now: datetime) -> bool:
        """Drop every kept profile not among the ``(product id, hash)`` pairs given.

        Content kept within ``PRUNE_GRACE`` stays regardless.

        Returns:
            True if the snapshot changed and is to be persisted.
        """
        wanted = {record_key(product_id, hash_) for product_id, hash_ in keep}
        cutoff = now - PRUNE_GRACE
        stale = [
            key
            for key, record in self._records.items()
            if key not in wanted and _stored_before(record, cutoff)
        ]
        for key in stale:
            del self._records[key]
        if stale:
            _LOGGER.debug("Pruned %d unreferenced profiles from the store", len(stale))
        return bool(stale)


def _candidate(content_hash: str, record: dict[str, Any]) -> ProductCandidate:
    """Rebuild a candidate from a kept record."""
    group = record.get(KEY_GROUP)
    return ProductCandidate(
        vendor=record[KEY_VENDOR],
        product=record[KEY_PRODUCT],
        label=record.get(KEY_PRODUCT_LABEL) or record[KEY_ID],
        labels=dict(record.get(KEY_PRODUCT_LABELS) or {}),
        vendor_label=record.get(KEY_VENDOR_LABEL) or record[KEY_VENDOR],
        vendor_labels=dict(record.get(KEY_VENDOR_LABELS) or {}),
        model=str(record[KEY_CONTENT].get("model", "")),
        source=SOURCE_CACHED,
        hash=content_hash,
        content=cast(dict[str, Any], record[KEY_CONTENT]),
        category=category_of(record[KEY_CONTENT]),
        origin=record.get(KEY_SOURCE, ""),
        kept_group=group if isinstance(group, str) else "",
    )


def _stored_before(record: dict[str, Any], cutoff: datetime) -> bool:
    """Say whether a record is old enough to prune; one with no date is."""
    try:
        return datetime.fromisoformat(record[KEY_STORED_AT]) < cutoff
    except KeyError, TypeError, ValueError:
        return True
