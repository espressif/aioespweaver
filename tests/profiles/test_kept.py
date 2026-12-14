# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for the profiles devices are bound to, as records an application persists."""

from datetime import UTC, datetime, timedelta
import json
from typing import Any

import pytest

from aioespweaver.profiles.kept import (
    KEY_CONTENT,
    KEY_GROUP,
    KEY_PRODUCTS,
    KEY_SOURCE,
    KEY_STORED_AT,
    PRUNE_GRACE,
    KeptProfiles,
    record_key,
)
from aioespweaver.profiles.product import (
    SOURCE_BUILTIN,
    SOURCE_CACHED,
    SOURCE_LOCAL,
    ProductCandidate,
)
from aioespweaver.profiles.schema import parse_profile_document
from tests.index_files import product_doc

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
LATER = NOW + PRUNE_GRACE + timedelta(minutes=1)


def _candidate(
    source: str = SOURCE_LOCAL, location: str = "", **doc: Any
) -> ProductCandidate:
    """Return a product a user could choose."""
    document = product_doc(**doc)
    parsed = parse_profile_document(document, "plug.yaml")
    return ProductCandidate.from_parsed(parsed, source=source, location=location)


def _reloaded(kept: KeptProfiles) -> KeptProfiles:
    """Return what an application reads back after writing the snapshot as JSON."""
    fresh = KeptProfiles()
    fresh.load(json.loads(json.dumps(kept.snapshot())))
    return fresh


class TestPutAndGet:
    """Content is kept by product id and hash, and comes back as it was."""

    def test_nothing_is_kept_at_first(self) -> None:
        """A store nobody wrote to offers nothing."""
        kept = KeptProfiles()
        kept.load(None)

        assert kept.candidates() == []
        assert kept.get("acme/plug", "0" * 16) is None
        assert kept.snapshot() == {KEY_PRODUCTS: {}}

    def test_a_kept_candidate_comes_back_as_a_cached_copy(self) -> None:
        """Same content and hash; the source it was kept from is remembered."""
        candidate = _candidate(SOURCE_BUILTIN, label="Acme Plug", vendor_label="Acme")
        kept = KeptProfiles()

        assert kept.put(candidate, NOW) is True
        back = _reloaded(kept).get(candidate.id, candidate.hash)

        assert back is not None
        assert back.source == SOURCE_CACHED
        assert back.origin == SOURCE_BUILTIN
        assert back.watched_source == SOURCE_BUILTIN
        assert (back.id, back.hash, back.label) == (
            candidate.id,
            candidate.hash,
            "Acme Plug",
        )
        assert back.vendor_label == "Acme"
        assert back.content == candidate.content
        assert back.model == candidate.model

    def test_keeping_the_same_content_again_changes_nothing(self) -> None:
        """The first record stays; there is nothing new to persist."""
        candidate = _candidate()
        kept = KeptProfiles()
        kept.put(candidate, NOW)
        before = kept.snapshot()

        assert kept.put(candidate, LATER) is False
        assert kept.snapshot() == before

    def test_two_products_with_the_same_mapping_are_kept_apart(self) -> None:
        """The hash is of the mapping alone, so the product id is part of the key."""
        plug = _candidate(product="plug", label="Plug")
        socket = _candidate(product="socket", label="Socket")
        kept = KeptProfiles()
        kept.put(plug, NOW)
        kept.put(socket, NOW)

        assert plug.hash == socket.hash
        assert {c.id for c in kept.candidates()} == {"acme/plug", "acme/socket"}
        assert [
            found.label
            for found in (kept.get(plug.id, plug.hash), kept.get(socket.id, plug.hash))
            if found is not None
        ] == ["Plug", "Socket"]

    def test_a_candidate_without_content_is_refused(self) -> None:
        """A repository entry that was only listed has nothing to keep."""
        listed = ProductCandidate(
            vendor="acme", product="plug", label="Plug", source="repo", hash="0" * 16
        )

        with pytest.raises(ValueError, match="no content"):
            KeptProfiles().put(listed, NOW)

    def test_the_group_of_the_file_is_kept(self) -> None:
        """A copy says which SDK's devices the file chosen from was for."""
        neo = _candidate(location="vendors/acme/neo/plug.yaml")
        kept = KeptProfiles()
        kept.put(neo, NOW)

        back = _reloaded(kept).get(neo.id, neo.hash)

        assert back is not None
        assert back.group == "neo"

    def test_the_same_content_from_both_groups_is_for_either(self) -> None:
        """The copy stops saying which SDK it is for, and that is persisted."""
        neo = _candidate(location="vendors/acme/neo/plug.yaml")
        classic = _candidate(location="vendors/acme/classic/plug.yaml")
        kept = KeptProfiles()
        kept.put(neo, NOW)

        assert kept.put(classic, NOW) is True
        back = kept.get(neo.id, neo.hash)

        assert back is not None
        assert back.group == ""
        assert kept.put(classic, NOW) is False


class TestLoad:
    """What was persisted is checked against today's schema."""

    def test_a_record_the_schema_refuses_is_not_offered_but_stays(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A later release may read it, so a save must not lose it."""
        good = _candidate()
        kept = KeptProfiles()
        kept.put(good, NOW)
        saved = json.loads(json.dumps(kept.snapshot()))
        saved[KEY_PRODUCTS]["acme/old@abc"] = {KEY_CONTENT: {"devices": "nope"}}
        saved[KEY_PRODUCTS]["acme/odd@def"] = "not a record"

        fresh = KeptProfiles()
        fresh.load(saved)

        assert [c.id for c in fresh.candidates()] == [good.id]
        assert "acme/old@abc" in caplog.text
        written = fresh.snapshot()[KEY_PRODUCTS]
        assert written["acme/old@abc"] == {KEY_CONTENT: {"devices": "nope"}}
        assert written["acme/odd@def"] == "not a record"

    def test_something_that_is_not_a_store_holds_nothing(self) -> None:
        """A file of another shape is read as empty rather than raised on."""
        kept = KeptProfiles()
        kept.load({KEY_PRODUCTS: ["not", "a", "mapping"]})

        assert kept.candidates() == []

    def test_a_record_names_the_source_it_was_chosen_from(self) -> None:
        """So a binding made from the copy watches that source."""
        kept = KeptProfiles()
        candidate = _candidate(SOURCE_LOCAL)
        kept.put(candidate, NOW)

        record = kept.snapshot()[KEY_PRODUCTS][record_key(candidate.id, candidate.hash)]

        assert record[KEY_SOURCE] == SOURCE_LOCAL
        assert record[KEY_GROUP] == ""
        assert record[KEY_STORED_AT] == NOW.isoformat()


class TestPrune:
    """Content nothing is bound to goes, once it is old enough."""

    def test_what_is_not_wanted_goes(self) -> None:
        """Only the pairs given are kept."""
        keep = _candidate(product="keep")
        drop = _candidate(product="drop")
        kept = KeptProfiles()
        kept.put(keep, NOW)
        kept.put(drop, NOW)

        assert kept.prune({(keep.id, keep.hash)}, LATER) is True
        assert [c.id for c in kept.candidates()] == [keep.id]

    def test_content_just_kept_is_left_alone(self) -> None:
        """It is kept a moment before the entry pointing at it exists."""
        fresh = _candidate()
        kept = KeptProfiles()
        kept.put(fresh, NOW)

        assert kept.prune(set(), NOW + timedelta(minutes=1)) is False
        assert kept.get(fresh.id, fresh.hash) is not None

    @pytest.mark.parametrize("stored_at", [None, 5, "yesterday"])
    def test_a_record_with_no_usable_date_is_old(self, stored_at: Any) -> None:
        """Nothing says it is young, so it is not protected."""
        candidate = _candidate()
        kept = KeptProfiles()
        kept.put(candidate, NOW)
        saved = kept.snapshot()
        record = saved[KEY_PRODUCTS][record_key(candidate.id, candidate.hash)]
        if stored_at is None:
            del record[KEY_STORED_AT]
        else:
            record[KEY_STORED_AT] = stored_at
        kept.load(saved)

        assert kept.prune(set(), NOW) is True
        assert kept.candidates() == []

    def test_nothing_to_drop_is_nothing_to_persist(self) -> None:
        """A prune that finds everything wanted reports no change."""
        candidate = _candidate()
        kept = KeptProfiles()
        kept.put(candidate, NOW)

        assert kept.prune({(candidate.id, candidate.hash)}, LATER) is False
