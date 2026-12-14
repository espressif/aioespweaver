# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for profile schema validation and the registry a product is read into."""

from typing import Any

import probatio
import pytest
import yaml

from aioespweaver.profiles.product import ProductCandidate
from aioespweaver.profiles.registry import ProfileRegistry
from aioespweaver.profiles.schema import (
    IMPLEMENTED_PLATFORMS,
    MODEL_GENERIC,
    PLATFORM_UNMAPPED,
    DeviceProfile,
    EntitySpec,
    ProfileError,
    content_hash,
    parse_profile_document,
    validate_profile,
    validate_service_layer,
)


def _minimal_profile(
    device_type: str,
    entity_name: str = "State",
    device_name: str | None = None,
) -> dict[str, Any]:
    """Build the smallest valid profile document."""
    device: dict[str, Any] = {"type": device_type}
    if device_name is not None:
        device["name"] = device_name
    return {
        "version": 1,
        "model": "T1",
        "vendor": "acme",
        "product": "thing",
        "devices": [
            {
                **device,
                "entities": [
                    {
                        "platform": "switch",
                        "name": entity_name,
                        "key": "state",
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


def _implemented_entities(
    registry: ProfileRegistry,
    device_type: str,
    device_name: str | None = None,
) -> list[EntitySpec]:
    """Mirror the filter the resolver applies before it builds a binding."""
    profile = registry.get_device(device_type, device_name)
    if profile is None:
        return []
    return [entity for entity in profile.entities if entity.implemented]


def _device(
    device_type: str, source: str, entity_name: str, name: str | None = None
) -> DeviceProfile:
    """Return one validated device block as a profile."""
    doc = validate_profile(_minimal_profile(device_type, entity_name, name), source)
    return DeviceProfile.from_dict(doc["devices"][0], source)


class TestSchema:
    """Schema validation of profile documents."""

    def test_the_product_fields_survive_validation(self) -> None:
        """Vendor, product and label are what the list is built from."""
        doc = {
            **_minimal_profile("esp.device.x"),
            "vendor": "acme",
            "product": "bulb-2",
            "product_label": "Acme Bulb 2",
            "product_labels": {"zh-Hans": "Acme 灯泡 2"},
            "vendor_label": "Acme",
            "vendor_labels": {"zh-Hans": "阿克米"},
        }

        validated = validate_profile(doc, "ok.yaml")

        assert validated["vendor"] == "acme"
        assert validated["product"] == "bulb-2"
        assert validated["product_label"] == "Acme Bulb 2"
        assert validated["product_labels"] == {"zh-Hans": "Acme 灯泡 2"}
        assert validated["vendor_label"] == "Acme"
        assert validated["vendor_labels"] == {"zh-Hans": "阿克米"}
        candidate = ProductCandidate.from_parsed(
            parse_profile_document(doc, "ok.yaml"), source="local"
        )
        assert candidate.localized_name("zh-Hans") == "Acme 灯泡 2-T1"
        assert candidate.localized_name("en") == "Acme Bulb 2-T1"
        assert candidate.localized_vendor("zh-Hans") == "阿克米"
        assert candidate.localized_vendor("en") == "Acme"

    def test_a_label_keyed_by_a_language_that_does_not_exist_is_refused(
        self,
    ) -> None:
        """A code Home Assistant never reports would silently never match."""
        doc = {
            **_minimal_profile("esp.device.x"),
            "product_labels": {"en-Hans": "Acme Thing"},
        }
        with pytest.raises(ProfileError, match="is not a Home Assistant language code"):
            validate_profile(doc, "bad.yaml")

    def test_a_regional_language_uses_the_base_language_label(self) -> None:
        """en-GB has no entry of its own; the en translation serves it."""
        doc = {
            **_minimal_profile("esp.device.x"),
            "product_label": "Acme Thing",
            "product_labels": {"en": "Acme Thing (EN)"},
            "vendor_label": "Acme",
            "vendor_labels": {"en": "Acme (EN)"},
        }
        candidate = ProductCandidate.from_parsed(
            parse_profile_document(doc, "ok.yaml"), source="local"
        )
        assert candidate.localized_label("en-GB") == "Acme Thing (EN)"
        assert candidate.localized_vendor("en-GB") == "Acme (EN)"

    def test_the_generic_model_is_spelled_with_a_star(self) -> None:
        """Writing "*" is what a per-type reference profile names, and what its devices report."""
        doc = {**_minimal_profile("esp.device.x"), "model": "*"}
        validated = validate_profile(doc, "any.yaml")
        assert validated["model"] == "*"
        candidate = ProductCandidate.from_parsed(
            parse_profile_document(doc, "any.yaml"), source="local"
        )
        assert candidate.model == MODEL_GENERIC
        assert candidate.name == f"{candidate.label}-*"

    def test_an_empty_model_is_refused(self) -> None:
        """An empty string names no model; the error says what to write."""
        doc = {**_minimal_profile("esp.device.x"), "model": ""}
        with pytest.raises(ProfileError, match=r"write the model the device reports"):
            validate_profile(doc, "empty.yaml")

    def test_a_product_without_a_model_key_is_refused(self) -> None:
        """The file has to name the model its devices report. Silence names none."""
        doc = _minimal_profile("esp.device.x")
        del doc["model"]
        with pytest.raises(ProfileError, match="required key not provided at 'model'"):
            validate_profile(doc, "bad.yaml")

    def test_the_service_layer_names_no_product(self) -> None:
        """The built-in service layer is not a product: it has its own schema."""
        doc = {"version": 1, "services": _minimal_profile("esp.service.x")["devices"]}
        validated = validate_service_layer(doc, "service_layer.yaml")
        assert "model" not in validated
        with pytest.raises(ProfileError, match="required key not provided"):
            validate_profile(doc, "service_layer.yaml")

    def test_a_product_must_name_its_vendor_and_product(self) -> None:
        """The id a device is bound under is never read off a file's path."""
        for key in ("vendor", "product"):
            doc = _minimal_profile("esp.device.x")
            del doc[key]
            with pytest.raises(
                ProfileError, match=f"required key not provided at '{key}'"
            ):
                validate_profile(doc, "bad.yaml")

    def test_the_hash_covers_the_model(self) -> None:
        """A corrected model number is a change every bound device must hear of."""
        a = _minimal_profile("esp.device.x")
        b = {**_minimal_profile("esp.device.x"), "model": "B2"}
        parse_profile_document(a, "a.yaml")
        parse_profile_document(b, "b.yaml")
        assert content_hash(a) != content_hash(b)

    def test_nothing_in_the_file_steers_the_choice(self) -> None:
        """A firmware hint would be the start of choosing for the user; there is none."""
        doc = {**_minimal_profile("esp.device.x"), "match": {"project_name": "x"}}
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    @pytest.mark.parametrize("vendor", ["Acme", "acme/x", "", "acme bulb"])
    def test_a_vendor_that_cannot_be_a_path_is_refused(self, vendor: str) -> None:
        """The id is a path in the repository and a key in an option."""
        doc = {**_minimal_profile("esp.device.x"), "vendor": vendor}
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_a_vendor_written_as_a_name_is_told_what_an_id_is(self) -> None:
        """A display name in the id field gets the fix, not a regular expression."""
        doc = {**_minimal_profile("esp.device.x"), "vendor": "Acme Bulb"}
        with pytest.raises(ProfileError, match="cannot be a vendor/product id"):
            validate_profile(doc, "bad.yaml")

    def test_two_blocks_for_one_type_in_one_file_are_refused(self) -> None:
        """Within a file there is nothing to choose between them."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"].append(dict(doc["devices"][0]))
        with pytest.raises(ProfileError, match="twice"):
            validate_profile(doc, "bad.yaml")

    def test_two_blocks_narrowed_to_different_names_are_fine(self) -> None:
        """Narrowing is how one type maps two devices differently."""
        doc = _minimal_profile("esp.device.x", device_name="A")
        doc["devices"].append({**doc["devices"][0], "name": "B"})
        validate_profile(doc, "ok.yaml")

    def test_the_hash_ignores_presentation_and_key_order(self) -> None:
        """Only the mapping is versioned; a new label must not read as an update."""
        base = _minimal_profile("esp.device.x")
        relabelled = {
            **_minimal_profile("esp.device.x"),
            "product_label": "New",
            "product_labels": {"zh-Hans": "新名称"},
            "vendor": "acme",
            "vendor_label": "Acme",
            "vendor_labels": {"zh-Hans": "阿克米"},
        }
        reordered = yaml.safe_load(yaml.safe_dump(_minimal_profile("esp.device.x")))
        changed = _minimal_profile("esp.device.x", entity_name="Other")
        for doc, name in (
            (base, "a.yaml"),
            (relabelled, "b.yaml"),
            (reordered, "c.yaml"),
            (changed, "d.yaml"),
        ):
            parse_profile_document(doc, name)

        assert content_hash(base) == content_hash(relabelled) == content_hash(reordered)
        assert content_hash(changed) != content_hash(base)
        assert len(content_hash(base)) == 16

    def test_a_map_mixing_key_types_still_hashes(self) -> None:
        """YAML reads ``0:`` as an int and ``on:`` as a string; both must hash.

        ``json.dumps`` cannot sort the two against each other, so the keys are
        spelled the way it would spell them first. A mapping whose keys share
        a type hashes as it always did.
        """
        typed = yaml.safe_load("devices:\n- type: x\n  map: {0: 'a', 1: 'b'}\n")
        spelled = {"devices": [{"type": "x", "map": {"0": "a", "1": "b"}}]}
        mixed = yaml.safe_load("devices:\n- type: x\n  map: {0: 'a', on: 'b'}\n")

        assert content_hash(typed) == content_hash(spelled)
        assert content_hash(mixed) != content_hash(typed)
        assert len(content_hash(mixed)) == 16

    def test_spelling_out_a_default_changes_the_hash(self) -> None:
        """The hash is of what was written; the schema's defaults do not enter it."""
        omitted = _minimal_profile("esp.device.x")
        # optional defaults to false; writing it is a different file.
        spelled = _minimal_profile("esp.device.x")
        spelled["devices"][0]["entities"][0]["attributes"]["state"]["optional"] = False
        parse_profile_document(omitted, "a.yaml")
        parse_profile_document(spelled, "b.yaml")
        assert content_hash(omitted) != content_hash(spelled)
        assert parse_profile_document(omitted, "a.yaml").hash == content_hash(omitted)

    def test_rejects_non_mapping(self) -> None:
        """A top-level list is not a profile."""
        with pytest.raises(ProfileError):
            validate_profile([], "bad.yaml")

    def test_rejects_unknown_version(self) -> None:
        """Only version 1 is understood."""
        doc = _minimal_profile("esp.device.x")
        doc["version"] = 99
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_rejects_unknown_entity_key(self) -> None:
        """Typos in entity keys fail loudly rather than being ignored."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["devcie_class"] = "switch"
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_rejects_entity_without_attributes(self) -> None:
        """An entity with no attributes cannot be bound to any parameter."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"] = {}
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_rejects_entity_without_key(self) -> None:
        """Key anchors unique_id, so omitting it must fail rather than default."""
        doc = _minimal_profile("esp.device.x")
        del doc["devices"][0]["entities"][0]["key"]
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_rejects_an_alert_on_an_attribute_that_is_not_read(self) -> None:
        """An alert watching nothing would be silently dead."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["alert"] = {
            "attribute": "alert_level",
            "levels": {"low": {"title": "T", "message": "M"}},
        }
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_accepts_an_alert_on_an_extra_attribute(self) -> None:
        """Alert levels usually ride along as detail, not as the state."""
        doc = _minimal_profile("esp.device.x")
        entity = doc["devices"][0]["entities"][0]
        entity["extra_attributes"] = {"alert_level": {"param": "Alert Level"}}
        entity["alert"] = {
            "attribute": "alert_level",
            "levels": {"low": {"title": "T", "message": "M"}},
        }

        spec = EntitySpec.from_dict(
            validate_profile(doc, "ok.yaml")["devices"][0]["entities"][0]
        )

        assert spec.alert is not None
        assert spec.alert.levels["low"].title == "T"

    def test_rejects_an_alert_with_no_levels(self) -> None:
        """An alert that can never fire is a mistake, not a no-op."""
        doc = _minimal_profile("esp.device.x")
        entity = doc["devices"][0]["entities"][0]
        entity["extra_attributes"] = {"alert_level": {"param": "Alert Level"}}
        entity["alert"] = {"attribute": "alert_level", "levels": {}}
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_auto_reset_survives_into_the_spec(self) -> None:
        """A momentary reading declares where and when it lapses back to."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["auto_reset"] = {"to": "idle", "after": 2.0}

        spec = EntitySpec.from_dict(
            validate_profile(doc, "ok.yaml")["devices"][0]["entities"][0]
        )

        assert spec.auto_reset is not None
        assert spec.auto_reset.to == "idle"
        assert spec.auto_reset.after == 2.0

    def test_rejects_a_negative_auto_reset_delay(self) -> None:
        """Resetting before the value arrives is not a thing."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["auto_reset"] = {"to": "idle", "after": -1}
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")

    def test_an_entity_declares_neither_by_default(self) -> None:
        """Both behaviours are opt-in; the plain sensors must stay plain."""
        doc = _minimal_profile("esp.device.x")

        spec = EntitySpec.from_dict(
            validate_profile(doc, "ok.yaml")["devices"][0]["entities"][0]
        )

        assert spec.auto_reset is None
        assert spec.alert is None

    def test_accepts_unimplemented_platform(self) -> None:
        """Platforms without an implementation still validate."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["platform"] = "camera"
        validated = validate_profile(doc, "ok.yaml")
        entity = EntitySpec.from_dict(validated["devices"][0]["entities"][0])
        assert entity.platform not in IMPLEMENTED_PLATFORMS
        assert entity.implemented is False
        # Pending a platform, not a decision never to map it.
        assert entity.mapped is True

    def test_unmapped_platform_is_not_merely_pending(self) -> None:
        """An unmapped declaration is distinguishable from a missing platform."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["platform"] = PLATFORM_UNMAPPED
        validated = validate_profile(doc, "ok.yaml")
        entity = EntitySpec.from_dict(validated["devices"][0]["entities"][0])
        assert entity.mapped is False
        assert entity.implemented is False

    def test_unmapped_entity_may_omit_attributes(self) -> None:
        """Device types with no fixed parameter set have nothing to declare."""
        doc = _minimal_profile("esp.device.x")
        entity = doc["devices"][0]["entities"][0]
        entity["platform"] = PLATFORM_UNMAPPED
        del entity["attributes"]

        validated = validate_profile(doc, "ok.yaml")
        spec = EntitySpec.from_dict(validated["devices"][0]["entities"][0])
        assert spec.attributes == {}

    def test_structured_data_types_are_accepted(self) -> None:
        """RainMaker really reports array params, so the schema must allow them."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"]["state"]["data_type"] = "array"
        validate_profile(doc, "ok.yaml")

    def test_the_64_bit_integer_is_accepted(self) -> None:
        """RainMaker Neo reports ``int64``, so a profile may state it."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"]["state"]["data_type"] = "int64"
        validate_profile(doc, "ok.yaml")

    def test_a_device_type_may_declare_no_entities(self) -> None:
        """``entities: []`` records a type whose parameters are all unmapped."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"] = []
        validated = validate_profile(doc, "ok.yaml")
        assert DeviceProfile.from_dict(validated["devices"][0], "ok").entities == ()

    def test_attribute_string_shorthand_expands(self) -> None:
        """``state: "Power"`` is shorthand for a param mapping."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"] = {"state": "Power"}
        validated = validate_profile(doc, "ok.yaml")
        entity = EntitySpec.from_dict(validated["devices"][0]["entities"][0])
        assert entity.attributes["state"].param == "Power"
        assert entity.attributes["state"].properties is None

    def test_properties_left_out_are_unsaid(self) -> None:
        """An attribute without properties states no access; the device's counts.

        Until the resolver has heard from the device, it is not writable.
        """
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"]["state"].pop("properties")
        validated = validate_profile(doc, "ok.yaml")
        entity = EntitySpec.from_dict(validated["devices"][0]["entities"][0])
        assert entity.attributes["state"].properties is None
        assert entity.attributes["state"].writable is False

    def test_storage_flags_are_not_profile_properties(self) -> None:
        """How the SDK stores a value is the firmware's business, not the profile's."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"]["state"]["properties"] = [
            "read",
            "persist",
        ]
        with pytest.raises(ProfileError):
            validate_profile(doc, "ok.yaml")

    def test_attributes_are_required_unless_declared_optional(self) -> None:
        """Optional is opt-in, so a plain attribute stays mandatory."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"]["extra"] = {
            "param": "Brightness",
            "optional": True,
        }
        validated = validate_profile(doc, "ok.yaml")
        entity = EntitySpec.from_dict(validated["devices"][0]["entities"][0])

        assert entity.attributes["state"].optional is False
        assert entity.attributes["extra"].optional is True

    def test_scale_requires_two_bounds(self) -> None:
        """A scale target must be exactly [low, high]."""
        doc = _minimal_profile("esp.device.x")
        doc["devices"][0]["entities"][0]["attributes"]["state"]["scale"] = {"to": [0]}
        with pytest.raises(ProfileError):
            validate_profile(doc, "bad.yaml")


class TestProductRegistry:
    """A registry is one product plus the service layer, and nothing else."""

    def test_a_product_supplies_its_devices(self) -> None:
        """The product's own blocks are what a device resolves against."""
        registry = ProfileRegistry.for_product(
            "acme/bulb", [_device("esp.device.fan", "acme/bulb", "A")], [], []
        )

        profile = registry.get_device("esp.device.fan")
        assert profile is not None
        assert profile.source == "acme/bulb"
        assert registry.product_id == "acme/bulb"

    def test_the_service_layer_fills_in_what_the_product_did_not_declare(self) -> None:
        """No product should have to restate the ten standard services."""
        registry = ProfileRegistry.for_product(
            "acme/bulb",
            [],
            [],
            [_device("esp.service.time", "service_layer.yaml", "Layer")],
        )

        service = registry.get_service("esp.service.time")
        assert service is not None
        assert service.source == "service_layer.yaml"

    def test_a_product_that_declares_a_service_supplies_it_itself(self) -> None:
        """Fill-in, not override: the product's block is the one found."""
        registry = ProfileRegistry.for_product(
            "acme/bulb",
            [],
            [_device("esp.service.time", "acme/bulb", "Mine")],
            [_device("esp.service.time", "service_layer.yaml", "Layer")],
        )

        service = registry.get_service("esp.service.time")
        assert service is not None
        assert service.source == "acme/bulb"
        assert service.entities[0].name == "Mine"

    def test_the_layer_never_supplies_devices(self) -> None:
        """A service type does not collide with a device type of the same name."""
        registry = ProfileRegistry.for_product(
            "acme/bulb",
            [],
            [],
            [_device("esp.shared.name", "service_layer.yaml", "Layer")],
        )

        assert registry.get_device("esp.shared.name") is None
        assert registry.get_service("esp.shared.name") is not None

    def test_describe_names_the_product(self) -> None:
        """Diagnostics has to say which product built the entities."""
        registry = ProfileRegistry.for_product(
            "acme/bulb", [_device("esp.device.fan", "acme/bulb", "A")], [], []
        )

        described = registry.describe()
        assert described["product"] == "acme/bulb"
        assert described["device_types"] == ["esp.device.fan"]


class TestNameScopedProfiles:
    """A profile entry may narrow itself to one device name."""

    @staticmethod
    def _registry(
        *devices: DeviceProfile, services: tuple[DeviceProfile, ...] = ()
    ) -> ProfileRegistry:
        return ProfileRegistry.for_product("p", list(devices), list(services), [])

    def test_named_entry_wins_for_that_name(self) -> None:
        """The device the entry names gets the narrowed mapping."""
        registry = self._registry(
            _device("esp.device.fan", "p", "Generic"),
            _device("esp.device.fan", "p", "Special", "Fan 2"),
        )

        profile = registry.get_device("esp.device.fan", "Fan 2")
        assert profile is not None
        assert profile.entities[0].name == "Special"

    def test_other_names_fall_back_to_the_nameless_entry(self) -> None:
        """A name nothing claims still resolves against the type."""
        registry = self._registry(
            _device("esp.device.fan", "p", "Generic"),
            _device("esp.device.fan", "p", "Special", "Fan 2"),
        )

        profile = registry.get_device("esp.device.fan", "Fan 1")
        assert profile is not None
        assert profile.entities[0].name == "Generic"

    def test_a_named_entry_alone_still_applies_to_that_name(self) -> None:
        """Narrowing does not require a nameless entry to exist as well."""
        registry = self._registry(_device("esp.device.fan", "p", "Special", "Fan 2"))

        assert registry.get_device("esp.device.fan", "Fan 2") is not None
        assert registry.get_device("esp.device.fan", "Fan 1") is None

    def test_lookup_without_a_name_uses_the_nameless_entry(self) -> None:
        """Callers that have no device name in hand get the general mapping."""
        registry = self._registry(
            _device("esp.device.fan", "p", "Generic"),
            _device("esp.device.fan", "p", "Special", "Fan 2"),
        )

        profile = registry.get_device("esp.device.fan")
        assert profile is not None
        assert profile.entities[0].name == "Generic"

    def test_implemented_entities_honours_the_name(self) -> None:
        """The filtered view resolves the same profile a binding would."""
        registry = self._registry(
            _device("esp.device.fan", "p", "Generic"),
            _device("esp.device.fan", "p", "Special", "Fan 2"),
        )

        entities = _implemented_entities(registry, "esp.device.fan", "Fan 2")
        assert [e.name for e in entities] == ["Special"]

    def test_services_are_narrowed_the_same_way(self) -> None:
        """Service lookups take a name too, since services have one."""
        registry = self._registry(
            services=(
                _device("esp.service.x", "p", "Generic"),
                _device("esp.service.x", "p", "Special", "X 2"),
            )
        )

        narrowed = registry.get_service("esp.service.x", "X 2")
        assert narrowed is not None
        assert narrowed.entities[0].name == "Special"

        general = registry.get_service("esp.service.x", "X 1")
        assert general is not None
        assert general.entities[0].name == "Generic"


def test_schema_is_reusable() -> None:
    """Validation does not mutate the schema between calls."""
    doc = _minimal_profile("esp.device.x")
    validate_profile(dict(doc), "a.yaml")
    validate_profile(dict(doc), "b.yaml")


def test_bounds_reject_missing_max() -> None:
    """Bounds must declare both ends of the range."""
    doc = _minimal_profile("esp.device.x")
    doc["devices"][0]["entities"][0]["attributes"]["state"]["bounds"] = {"min": 0}
    with pytest.raises(ProfileError):
        validate_profile(doc, "bad.yaml")


def test_voluptuous_error_is_wrapped() -> None:
    """Schema failures surface as ProfileError, not probatio.Invalid."""
    with pytest.raises(ProfileError):
        validate_profile({"version": 1, "model": "T1", "devices": [{}]}, "bad.yaml")
    assert not isinstance(ProfileError("x"), probatio.Invalid)


@pytest.mark.parametrize("category", ["config", "diagnostic"])
def test_an_entity_category_is_one_of_the_two(category: str) -> None:
    """What an application may turn into its own enumeration without checking."""
    doc = _minimal_profile("esp.device.x")
    doc["devices"][0]["entities"][0]["entity_category"] = category

    validated = validate_profile(doc, "ok.yaml")

    assert validated["devices"][0]["entities"][0]["entity_category"] == category


def test_any_other_entity_category_is_refused() -> None:
    """A misspelt category stops the profile rather than reaching an entity."""
    doc = _minimal_profile("esp.device.x")
    doc["devices"][0]["entities"][0]["entity_category"] = "diagnostics"

    with pytest.raises(ProfileError, match="entity_category"):
        validate_profile(doc, "bad.yaml")
