# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""The repository's index: which files it lists, and how it is read back."""

from typing import Any

import pytest
import yaml

from aioespweaver.profiles.index import (
    index_document,
    index_products,
    is_profile_path,
    parse_index,
    render_index,
)
from aioespweaver.profiles.product import SOURCE_REPO
from aioespweaver.profiles.schema import ProfileError, content_hash
from tests.index_files import product_doc, product_file


class TestProfilePaths:
    """Which paths in the repository are product files."""

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("vendors/acme/classic/plug.yaml", True),
            ("vendors/acme/classic/plug.yml", True),
            ("vendors/acme/neo/plug.yaml", True),
            ("vendors/neo/classic/plug.yaml", True),
            ("vendors/acme/plug.yaml", False),
            ("vendors/acme/plug.yml", False),
            ("vendors/neo/plug.yaml", False),
            ("vendors/.gitkeep", False),
            ("vendors/acme/.plug.yaml.swp", False),
            ("vendors/acme/README.md", False),
            ("vendors/acme/deeper/plug.yaml", False),
            ("vendors/acme/neo/.plug.yaml.swp", False),
            ("vendors/acme/neo/README.md", False),
            ("vendors/acme/neo/deeper/plug.yaml", False),
            ("index.json", False),
            ("README.md", False),
        ],
    )
    def test_only_a_yaml_under_classic_or_neo_counts(
        self, path: str, expected: bool
    ) -> None:
        """A product is a YAML file under its vendor's classic or neo set.

        Not a file directly under the vendor, not a dotfile, and not under
        any other directory. A vendor may itself be named like a set: the set
        is the directory below the vendor.
        """
        assert is_profile_path(path) is expected


class TestIndexing:
    """The rules a repository's files have to meet, as the index tool applies them."""

    def test_each_file_becomes_a_product_with_its_content(self) -> None:
        """The index lists what the list needs, and the candidate holds the file."""
        plug = product_doc(
            labels={"zh-Hans": "Acme 插头"},
            vendor_label="Acme",
            vendor_labels={"zh-Hans": "阿克米"},
        )
        other = product_doc(product="other", label="Acme Other")

        [first, second] = index_products([product_file(other), product_file(plug)])

        assert (first.id, second.id) == ("acme/other", "acme/plug")
        assert first.source == SOURCE_REPO
        assert first.location == "vendors/acme/classic/other.yaml"
        assert first.content is not None
        assert first.hash == content_hash(other)
        document = index_document([first, second])
        assert document["version"] == 1
        assert document["products"][1] == {
            "vendor": "acme",
            "product": "plug",
            "product_label": "Acme Plug",
            "product_labels": {"zh-Hans": "Acme 插头"},
            "vendor_label": "Acme",
            "vendor_labels": {"zh-Hans": "阿克米"},
            "model": "T1",
            "category": second.category,
            "path": "vendors/acme/classic/plug.yaml",
            "hash": second.hash,
        }
        assert render_index(document).endswith("}\n")

    @pytest.mark.parametrize(
        "path", ["vendors/acme/deeper/plug.yaml", "vendors/acme/plug.yaml"]
    )
    def test_a_file_outside_the_layout_is_refused(self, path: str) -> None:
        """Only vendors/<vendor>/<group>/<product>.yaml is a product.

        A file directly under its vendor is refused like one in any other
        directory: it does not say which SDK's devices it is for.
        """
        with pytest.raises(
            ProfileError,
            match="expected vendors/<vendor>/<group>/<product>.yaml, "
            "<group> being one of classic, neo",
        ):
            index_products([(path, yaml.safe_dump(product_doc()))])

    @pytest.mark.parametrize("group", ["classic", "neo"])
    def test_a_file_under_a_set_is_the_vendors_product(self, group: str) -> None:
        """The set says which SDK the product is for; it is no part of the id."""
        doc = product_doc()
        path = f"vendors/acme/{group}/plug.yaml"

        [plug] = index_products([(path, yaml.safe_dump(doc))])

        assert plug.id == "acme/plug"
        assert plug.location == path
        assert plug.group == group
        assert index_document([plug])["products"][0]["path"] == path

    def test_one_product_has_a_file_in_each_set(self) -> None:
        """One id and one name in the list; the directory alone tells the files apart."""
        text = yaml.safe_dump(product_doc())

        products = index_products(
            [
                ("vendors/acme/classic/plug.yaml", text),
                ("vendors/acme/neo/plug.yaml", text),
            ]
        )

        assert {p.id for p in products} == {"acme/plug"}
        assert {p.group for p in products} == {"classic", "neo"}

    def test_a_products_files_are_listed_in_path_order(self) -> None:
        """Every file is an entry of its own; none stands for another."""
        text = yaml.safe_dump(product_doc())

        products = index_products(
            [
                ("vendors/acme/neo/plug.yaml", text),
                ("vendors/acme/classic/plug.yaml", text),
            ]
        )

        assert [p.location for p in products] == [
            "vendors/acme/classic/plug.yaml",
            "vendors/acme/neo/plug.yaml",
        ]

    def test_two_products_in_different_sets_may_not_show_one_name(self) -> None:
        """They would be two lines of the list reading the same."""
        with pytest.raises(ProfileError, match="both show as 'Acme Plug-T1'"):
            index_products(
                [
                    ("vendors/acme/classic/plug.yaml", yaml.safe_dump(product_doc())),
                    (
                        "vendors/acme/neo/socket.yaml",
                        yaml.safe_dump(product_doc(product="socket")),
                    ),
                ]
            )

    def test_the_file_has_to_agree_with_its_path(self) -> None:
        """The path is the identity the repository is organised by."""
        with pytest.raises(ProfileError, match="declares acme/plug but sits under"):
            index_products(
                [("vendors/acme/classic/socket.yaml", yaml.safe_dump(product_doc()))]
            )

    def test_an_invalid_file_is_refused_with_the_schema_s_words(self) -> None:
        """What the integration would refuse, the index refuses."""
        with pytest.raises(ProfileError):
            index_products([("vendors/acme/classic/plug.yaml", "vendor: acme\n")])

    @pytest.mark.parametrize("key", ["product_label", "model", "vendor_label"])
    def test_blanks_at_an_end_are_refused(self, key: str) -> None:
        """Invisible in the list, but a model is compared byte for byte."""
        doc = product_doc()
        doc[key] = " padded "

        with pytest.raises(ProfileError, match=f"{key} ' padded ' starts or ends"):
            index_products([product_file(doc)])

    def test_blanks_in_a_localized_label_are_refused(self) -> None:
        """Localized labels follow the same visible-name rules as the default."""
        doc = product_doc(labels={"zh-Hans": " 有空格 "})

        with pytest.raises(
            ProfileError, match=r"product_labels\.zh-Hans .* starts or ends"
        ):
            index_products([product_file(doc)])

        doc = product_doc(vendor_labels={"zh-Hans": " 有空格 "})
        with pytest.raises(
            ProfileError, match=r"vendor_labels\.zh-Hans .* starts or ends"
        ):
            index_products([product_file(doc)])

    def test_two_files_showing_the_same_name_are_refused(self) -> None:
        """The list is where products are told apart."""
        files = [
            product_file(product_doc()),
            product_file(product_doc(product="plug2", label="Acme  Plug")),
        ]

        with pytest.raises(ProfileError, match="both show as 'Acme Plug-T1'"):
            index_products(files)

    def test_two_files_with_one_id_are_refused(self) -> None:
        """plug.yaml and plug.yml in one directory are the same product twice."""
        files = [
            product_file(product_doc()),
            (
                "vendors/acme/classic/plug.yml",
                yaml.safe_dump(product_doc(label="Other name")),
            ),
        ]

        with pytest.raises(ProfileError, match="are both acme/plug"):
            index_products(files)

    @staticmethod
    def _reading(param: str, **block: Any) -> str:
        """Return the product's text with its one parameter named as given."""
        doc = product_doc()
        doc["devices"][0].update(block)
        doc["devices"][0]["entities"][0]["attributes"]["state"]["param"] = param
        return yaml.safe_dump(doc)

    @pytest.mark.parametrize(
        ("param", "problem"),
        [
            ("Setpoint Temperature", "is 20 bytes long, over the 15"),
            ("Fire Alarm State", "is 16 bytes long, over the 15"),
            ("目标温度设定值", "is 21 bytes long, over the 15"),
            ("Temp.Setpoint", "contains '.'"),
        ],
    )
    def test_a_neo_file_cannot_name_a_parameter_neo_cannot_have(
        self, param: str, problem: str
    ) -> None:
        """Neo's SDK refuses the id, so the entity would be on no device."""
        files = [("vendors/acme/neo/plug.yaml", self._reading(param))]

        with pytest.raises(ProfileError, match="reads the parameter") as refused:
            index_products(files)

        assert problem in str(refused.value)
        assert "on ESP RainMaker Neo" in str(refused.value)

    @pytest.mark.parametrize("param", ["Setpoint Temp", "Light Mode", "目标温度"])
    def test_a_neo_file_names_an_id_of_up_to_fifteen_bytes(self, param: str) -> None:
        """Fifteen bytes is the limit, not over it."""
        [plug] = index_products([("vendors/acme/neo/plug.yaml", self._reading(param))])

        assert plug.group == "neo"

    def test_the_classic_sdk_has_no_such_limit(self) -> None:
        """Classic firmware may report the name, so its file may read it."""
        path = "vendors/acme/classic/plug.yaml"

        [plug] = index_products([(path, self._reading("Setpoint Temperature"))])

        assert plug.id == "acme/plug"

    def test_a_neo_file_cannot_narrow_to_a_device_neo_cannot_have(self) -> None:
        """A device's id has the same limit as a parameter's."""
        text = self._reading("Power", name="Living Room Switch")

        with pytest.raises(ProfileError, match="narrowed to the name"):
            index_products([("vendors/acme/neo/plug.yaml", text)])
        assert index_products([("vendors/acme/classic/plug.yaml", text)])


class TestTheIndexDocument:
    """What the tool writes, read back."""

    def test_the_index_locates_files_by_the_base_it_came_from(self) -> None:
        """The files sit where the index was read."""
        text = render_index(
            index_document(
                index_products(
                    [
                        product_file(
                            product_doc(
                                labels={"zh-Hans": "Acme 插头"},
                                vendor_label="Acme",
                                vendor_labels={"zh-Hans": "阿克米"},
                            )
                        )
                    ]
                )
            )
        )

        parsed = parse_index(text, "https://example.com/profiles/")

        [plug] = parsed
        assert plug.url == "https://example.com/profiles/vendors/acme/classic/plug.yaml"
        assert plug.content is None
        assert plug.labels == {"zh-Hans": "Acme 插头"}
        assert plug.localized_vendor("zh-Hans") == "阿克米"

    @pytest.mark.parametrize(
        "text",
        [
            "not json",
            '{"version": 2, "products": []}',
            '{"version": 1}',
        ],
    )
    def test_what_is_not_an_index_is_refused(self, text: str) -> None:
        """The schema is the contract with the tool."""
        with pytest.raises(ProfileError, match="not usable as an index"):
            parse_index(text, "https://example.com/")
