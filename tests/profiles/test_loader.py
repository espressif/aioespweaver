# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for reading profiles off disk: one file, and a directory of products."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from aioespweaver.profiles import loader as loader_module
from aioespweaver.profiles.loader import (
    PROBLEM_INVALID,
    SERVICE_LAYER_PATH,
    load_service_layer,
    read_profile_file,
    read_service_layer,
    scan_directory,
)
from aioespweaver.profiles.product import SOURCE_LOCAL
from aioespweaver.profiles.schema import (
    ProfileError,
    parse_profile,
    validate_service_layer,
)
from tests.index_files import product_doc

_BROKEN = "version: 1\nvendor: acme\nproduct: plug\nmodel: T1\ndevices: [{nope: 1}]\n"


def _write(path: Path, doc: dict[str, Any]) -> Path:
    """Write a document as the YAML file a vendor would keep."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return path


def _service_layer() -> dict[str, Any]:
    """Return a service layer with one service."""
    service = product_doc()["devices"][0] | {"type": "esp.service.time"}
    return {"version": 1, "services": [service]}


class TestReadProfileFile:
    """One file, read and validated, or refused with its name in the error."""

    def test_a_product_file_is_returned_validated(self, tmp_path: Path) -> None:
        """What comes back is the document, checked against the product schema."""
        path = _write(tmp_path / "plug.yaml", product_doc())

        validated = read_profile_file(path)

        assert (validated["vendor"], validated["product"]) == ("acme", "plug")

    def test_another_schema_can_be_asked_for(self, tmp_path: Path) -> None:
        """The service layer is not a product and is read with its own schema."""
        path = _write(tmp_path / "service_layer.yaml", _service_layer())

        validated = read_profile_file(path, validator=validate_service_layer)

        assert [s["type"] for s in validated["services"]] == ["esp.service.time"]
        with pytest.raises(ProfileError, match="required key not provided"):
            read_profile_file(path)

    def test_a_missing_file_is_refused_by_name(self, tmp_path: Path) -> None:
        """The caller is told which file, not handed an OSError."""
        with pytest.raises(ProfileError, match="Cannot read profile gone.yaml"):
            read_profile_file(tmp_path / "gone.yaml")

    def test_the_name_shown_can_be_given(self, tmp_path: Path) -> None:
        """A path relative to what the user knows reads better than a file name."""
        with pytest.raises(ProfileError, match="Cannot read profile acme/gone.yaml"):
            read_profile_file(tmp_path / "gone.yaml", shown="acme/gone.yaml")

    def test_a_file_that_is_not_utf8_says_what_to_do(self, tmp_path: Path) -> None:
        """A profile re-saved in a local codepage is a likely mistake."""
        doc = product_doc(label="插座")
        path = tmp_path / "gbk.yaml"
        path.write_bytes(yaml.safe_dump(doc, allow_unicode=True).encode("gbk"))

        with pytest.raises(ProfileError, match="Re-save the file as UTF-8"):
            read_profile_file(path)

    def test_a_file_that_is_not_a_profile_is_refused(self, tmp_path: Path) -> None:
        """Validation errors name the file too."""
        path = tmp_path / "broken.yaml"
        path.write_text(_BROKEN, encoding="utf-8")

        with pytest.raises(ProfileError, match=r"broken\.yaml"):
            read_profile_file(path)


class TestReadServiceLayer:
    """The services every product has, as device profiles."""

    def test_the_services_are_returned_named_after_the_file(
        self, tmp_path: Path
    ) -> None:
        """Each profile says which file it came from."""
        path = _write(tmp_path / "service_layer.yaml", _service_layer())

        services = read_service_layer(path)

        assert [s.type for s in services] == ["esp.service.time"]
        assert services[0].source == "service_layer.yaml"

    def test_a_product_file_is_not_a_service_layer(self, tmp_path: Path) -> None:
        """A file of the wrong kind is refused rather than read as empty."""
        path = _write(tmp_path / "plug.yaml", product_doc())

        with pytest.raises(ProfileError):
            read_service_layer(path)


class TestShippedServiceLayer:
    """The service layer that ships with the package."""

    def test_it_sits_inside_the_package(self) -> None:
        """A wheel carries it: it is a file of the package, not of the repository."""
        package = Path(loader_module.__file__).parent

        assert SERVICE_LAYER_PATH.is_file()
        assert SERVICE_LAYER_PATH.is_relative_to(package)

    def test_it_maps_the_ten_standard_services(self) -> None:
        """Every RainMaker node has these, so every product gets them."""
        layer = load_service_layer()

        assert sorted(s.type for s in layer) == [
            "esp.service.connectivity",
            "esp.service.groups",
            "esp.service.local_control",
            "esp.service.ota",
            "esp.service.rmaker-controller",
            "esp.service.rmaker-user-auth",
            "esp.service.scenes",
            "esp.service.schedule",
            "esp.service.system",
            "esp.service.time",
        ]
        assert {s.source for s in layer} == {SERVICE_LAYER_PATH.name}


class TestScanDirectory:
    """Every product under a directory; a bad file costs only itself."""

    def test_an_absent_directory_holds_nothing(self, tmp_path: Path) -> None:
        """Not there is not an error, and nothing is created."""
        missing = tmp_path / "profiles"

        assert scan_directory(missing, SOURCE_LOCAL) == ([], [])
        assert not missing.exists()

    def test_a_file_is_a_product_of_the_vendor_it_names(self, tmp_path: Path) -> None:
        """The file names its vendor and product; the file name says nothing."""
        path = _write(tmp_path / "mine.yaml", product_doc())

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert problems == []
        assert [p.id for p in products] == ["acme/plug"]
        assert products[0].source == SOURCE_LOCAL
        assert products[0].location == "mine.yaml"
        assert products[0].path == path

    def test_subdirectories_are_read_in_path_order(self, tmp_path: Path) -> None:
        """Files may be sorted into folders; the folder is not read as a vendor."""
        _write(tmp_path / "b" / "classic" / "bulb.yaml", product_doc(product="bulb"))
        _write(tmp_path / "a" / "neo" / "plug.yaml", product_doc())

        products, _ = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.location for p in products] == [
            "a/neo/plug.yaml",
            "b/classic/bulb.yaml",
        ]
        assert [p.id for p in products] == ["acme/plug", "acme/bulb"]
        assert [p.group for p in products] == ["neo", "classic"]

    def test_yml_is_read_too(self, tmp_path: Path) -> None:
        """The extension a vendor happens to type must not decide anything."""
        _write(tmp_path / "mine.yml", product_doc())

        products, _ = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.id for p in products] == ["acme/plug"]

    def test_other_files_are_left_alone(self, tmp_path: Path) -> None:
        """Notes next to a profile, and a half-written copy, are not parsed."""
        (tmp_path / "notes.md").write_text("not a profile")
        (tmp_path / ".mine.yaml.123.tmp").write_text("half written")
        (tmp_path / ".hidden.yaml").write_text("half written")
        (tmp_path / "folder.yaml").mkdir()
        _write(tmp_path / "mine.yaml", product_doc())

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.id for p in products] == ["acme/plug"]
        assert problems == []

    def test_a_broken_file_does_not_take_the_others_down(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """One bad file costs its own product, not the list."""
        (tmp_path / "a_broken.yaml").write_text(_BROKEN, encoding="utf-8")
        _write(tmp_path / "b_good.yaml", product_doc())

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.id for p in products] == ["acme/plug"]
        assert [(p.kind, p.filename) for p in problems] == [
            (PROBLEM_INVALID, "a_broken.yaml")
        ]
        assert "a_broken.yaml" in problems[0].detail
        assert "a_broken.yaml" in caplog.text

    def test_a_file_without_a_vendor_or_product_is_refused(
        self, tmp_path: Path
    ) -> None:
        """Nothing is inferred from the path; the file has to say what it is."""
        for key in ("vendor", "product"):
            doc = product_doc()
            del doc[key]
            _write(tmp_path / f"no_{key}.yaml", doc)

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert products == []
        assert [(p.kind, p.filename) for p in problems] == [
            (PROBLEM_INVALID, "no_product.yaml"),
            (PROBLEM_INVALID, "no_vendor.yaml"),
        ]
        assert "required key not provided at 'product'" in problems[0].detail
        assert "required key not provided at 'vendor'" in problems[1].detail

    def test_a_file_that_is_not_utf8_does_not_take_the_others_down(
        self, tmp_path: Path
    ) -> None:
        """A profile re-saved in a local codepage raises UnicodeDecodeError."""
        (tmp_path / "a_gbk.yaml").write_bytes(
            yaml.safe_dump(product_doc(label="插座"), allow_unicode=True).encode("gbk")
        )
        _write(tmp_path / "b_good.yaml", product_doc())

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.id for p in products] == ["acme/plug"]
        assert [(p.kind, p.filename) for p in problems] == [
            (PROBLEM_INVALID, "a_gbk.yaml")
        ]
        assert "UTF-8" in problems[0].detail

    def test_a_file_that_cannot_be_read_does_not_take_the_others_down(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A file whose permissions keep it shut is one problem, not a failure."""
        locked = _write(tmp_path / "a_locked.yaml", product_doc())
        _write(tmp_path / "b_good.yaml", product_doc(product="bulb"))
        read_text = Path.read_text

        def refuse(self: Path, *args: Any, **kwargs: Any) -> str:
            if self == locked:
                raise PermissionError(13, "Permission denied")
            return read_text(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", refuse)

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.id for p in products] == ["acme/bulb"]
        assert [(p.kind, p.filename) for p in problems] == [
            (PROBLEM_INVALID, "a_locked.yaml")
        ]
        assert problems[0].detail.startswith("Cannot read profile a_locked.yaml")

    def test_an_unforeseen_read_failure_is_contained(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Whatever the readers did not anticipate must not reach the caller."""
        _write(tmp_path / "a_odd.yaml", product_doc())
        _write(tmp_path / "b_good.yaml", product_doc(product="bulb"))

        def explode(raw: str, name: str) -> Any:
            if name.endswith("a_odd.yaml"):
                raise MemoryError("out of nowhere")
            return parse_profile(raw, name)

        monkeypatch.setattr(loader_module, "parse_profile", explode)

        products, problems = scan_directory(tmp_path, SOURCE_LOCAL)

        assert [p.id for p in products] == ["acme/bulb"]
        assert [(p.kind, p.filename) for p in problems] == [
            (PROBLEM_INVALID, "a_odd.yaml")
        ]
        assert "see the log" in problems[0].detail

    def test_a_directory_that_cannot_be_listed_holds_nothing(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The failure is logged; the caller gets an empty list, not an OSError."""
        _write(tmp_path / "mine.yaml", product_doc())

        def refuse(self: Path, pattern: str) -> Any:
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(Path, "rglob", refuse)

        assert scan_directory(tmp_path, SOURCE_LOCAL) == ([], [])
        assert "Cannot list profiles" in caplog.text
