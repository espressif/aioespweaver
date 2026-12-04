# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
#
# SPDX-License-Identifier: Apache-2.0

"""The tool a profile repository's CI runs, in the modes it is run in."""

import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from aioespweaver.profiles.build_index import build_index, main
from aioespweaver.profiles.index import parse_index
from aioespweaver.profiles.schema import ProfileError, content_hash
from tests.index_files import product_doc


def _repository(root: Path, *docs: dict) -> Path:
    """Lay the documents out as a repository under ``root``, as classic products."""
    for doc in docs:
        path = root / "vendors" / doc["vendor"] / "classic" / f"{doc['product']}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    (root / "vendors").mkdir(parents=True, exist_ok=True)
    return root


class TestWritingTheIndex:
    """Without a flag the index is written beside ``vendors/``."""

    def test_the_index_lists_every_product_and_reads_back(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """What is written is what the reader accepts."""
        plug = product_doc()
        lamp = product_doc(product="lamp", label="Acme Lamp", model="L1")
        root = _repository(tmp_path, plug, lamp)

        assert main([str(root)]) == 0

        text = (root / "index.json").read_text(encoding="utf-8")
        assert f"wrote {root / 'index.json'}" in capsys.readouterr().out
        listed = parse_index(text, "https://example.com/")
        assert [(c.id, c.hash, c.location) for c in listed] == [
            ("acme/lamp", content_hash(lamp), "vendors/acme/classic/lamp.yaml"),
            ("acme/plug", content_hash(plug), "vendors/acme/classic/plug.yaml"),
        ]

    def test_the_index_is_stable_json(self, tmp_path: Path) -> None:
        """Sorted keys, two-space indent, a final newline: diffs stay small."""
        root = _repository(tmp_path, product_doc())

        main([str(root)])

        text = (root / "index.json").read_text(encoding="utf-8")
        document = json.loads(text)
        assert (
            text
            == json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        )
        assert document["version"] == 1

    def test_a_directory_holding_only_a_placeholder_is_no_vendor(
        self, tmp_path: Path
    ) -> None:
        """``.gitkeep`` keeps an empty ``vendors/`` in git."""
        root = _repository(tmp_path)
        (root / "vendors" / ".gitkeep").touch()

        assert build_index(root)["products"] == []

    def test_a_file_directly_under_vendors_is_refused(self, tmp_path: Path) -> None:
        """A product belongs to a vendor."""
        root = _repository(tmp_path)
        (root / "vendors" / "stray.yaml").write_text("version: 1\n", encoding="utf-8")

        with pytest.raises(
            ProfileError, match="expected vendors/<vendor>/<group>/<product>"
        ):
            build_index(root)

    def test_a_directory_under_a_vendor_is_refused(self, tmp_path: Path) -> None:
        """Products are not nested any deeper."""
        root = _repository(tmp_path, product_doc())
        (root / "vendors" / "acme" / "old").mkdir()

        with pytest.raises(ProfileError, match="acme/old"):
            build_index(root)


class TestValidating:
    """``--validate`` judges the files and writes nothing."""

    def test_files_that_validate_pass(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """What CI runs on a pull request."""
        root = _repository(tmp_path, product_doc())

        assert main([str(root), "--validate"]) == 0

        assert "all profiles are valid" in capsys.readouterr().out
        assert not (root / "index.json").exists()

    def test_a_refused_file_fails_and_says_why(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The reason goes to stderr, the exit code to CI."""
        bad = product_doc()
        bad["version"] = 2
        root = _repository(tmp_path, bad)

        assert main([str(root), "--validate"]) == 1

        assert "error: " in capsys.readouterr().err

    def test_a_root_without_vendors_is_a_usage_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Pointing the tool at the wrong directory is said at once."""
        with pytest.raises(SystemExit) as exited:
            main([str(tmp_path), "--validate"])

        assert exited.value.code == 2
        assert "has no vendors/ directory" in capsys.readouterr().err


class TestChecking:
    """``--check`` says whether the index on disk is current."""

    def test_a_current_index_passes(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Written, then checked."""
        root = _repository(tmp_path, product_doc())
        main([str(root)])

        assert main([str(root), "--check"]) == 0

        assert "is up to date" in capsys.readouterr().out

    def test_an_index_behind_its_files_fails(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A product added without regenerating the index."""
        root = _repository(tmp_path, product_doc())
        main([str(root)])
        before = (root / "index.json").read_text(encoding="utf-8")
        _repository(root, product_doc(product="lamp", label="Acme Lamp"))

        assert main([str(root), "--check"]) == 1

        assert "is out of date" in capsys.readouterr().err
        assert (root / "index.json").read_text(encoding="utf-8") == before

    def test_a_missing_index_fails(self, tmp_path: Path) -> None:
        """Nothing on disk is not what would be written."""
        root = _repository(tmp_path, product_doc())

        assert main([str(root), "--check"]) == 1

    def test_the_two_modes_exclude_each_other(self, tmp_path: Path) -> None:
        """One run does one thing."""
        root = _repository(tmp_path, product_doc())

        with pytest.raises(SystemExit) as exited:
            main([str(root), "--check", "--validate"])

        assert exited.value.code == 2


class TestSetsOfProducts:
    """A vendor files every product under ``classic`` or ``neo``."""

    def _grouped(self, root: Path, *files: tuple[str, dict]) -> Path:
        """Lay documents out under the directories named, below their vendor."""
        for directory, doc in files:
            path = root / "vendors" / doc["vendor"] / directory
            path.mkdir(parents=True, exist_ok=True)
            (path / f"{doc['product']}.yaml").write_text(
                yaml.safe_dump(doc), encoding="utf-8"
            )
        return root

    def test_both_sets_are_indexed_with_their_paths(self, tmp_path: Path) -> None:
        """The set is in the path; the id is the vendor and the file, as ever.

        One product, a file in each set, an entry for each.
        """
        root = self._grouped(
            tmp_path / "repo", ("classic", product_doc()), ("neo", product_doc())
        )

        assert main([str(root)]) == 0

        index = (root / "index.json").read_text(encoding="utf-8")
        products = json.loads(index)["products"]
        assert [(p["vendor"], p["product"], p["path"]) for p in products] == [
            ("acme", "plug", "vendors/acme/classic/plug.yaml"),
            ("acme", "plug", "vendors/acme/neo/plug.yaml"),
        ]

    @pytest.mark.parametrize("directory", ["other", "neo/deeper"])
    def test_any_other_directory_is_refused(
        self, tmp_path: Path, directory: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A file the index would silently leave out is a mistake to be told of."""
        root = self._grouped(tmp_path / "repo", (directory, product_doc()))

        assert main([str(root), "--validate"]) == 1

        assert "expected vendors/<vendor>" in capsys.readouterr().err

    @pytest.mark.parametrize("suffix", [".yaml", ".yml"])
    def test_a_product_file_directly_under_the_vendor_is_refused(
        self, tmp_path: Path, suffix: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Every product file says which SDK it is for by where it is filed."""
        root = self._grouped(tmp_path / "repo", ("classic", product_doc()))
        (root / "vendors" / "acme" / f"socket{suffix}").write_text(
            yaml.safe_dump(product_doc(product="socket", label="Acme Socket")),
            encoding="utf-8",
        )

        assert main([str(root), "--validate"]) == 1

        assert (
            f"acme/socket{suffix}: expected vendors/<vendor>/<group>/<product>.yaml, "
            "<group> being one of classic, neo"
        ) in capsys.readouterr().err

    def test_a_document_beside_the_two_directories_is_left_alone(
        self, tmp_path: Path
    ) -> None:
        """A vendor's notes are not product files; only YAML is judged."""
        root = self._grouped(
            tmp_path / "repo", ("classic", product_doc()), ("neo", product_doc())
        )
        (root / "vendors" / "acme" / "CONVENTIONS.md").write_text(
            "# Notes\n", encoding="utf-8"
        )

        assert main([str(root), "--validate"]) == 0


class TestRunAsAModule:
    """How a profile repository's CI invokes it."""

    def test_python_m_runs_the_tool(self, tmp_path: Path) -> None:
        """``python -m aioespweaver.profiles.build_index``."""
        root = _repository(tmp_path, product_doc())

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "aioespweaver.profiles.build_index",
                str(root),
                "--validate",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

        assert result.returncode == 0, result.stderr
        assert "all profiles are valid" in result.stdout
