"""Tests for the CLI: --file resolution (relative to CWD) and --out."""

from pathlib import Path

import pytest

from config import OUTPUT_EXTENSION
from main import main, resolve_output
from settings import Settings


def test_resolve_output_default_xlsx_stays_put():
    path = Path("D:/work/data/book.xlsx")
    assert resolve_output(path, None) == path


@pytest.mark.parametrize("ext", [".xlsb", ".csv"])
def test_resolve_output_default_non_xlsx_becomes_xlsx(ext):
    path = Path("D:/work/data/book" + ext)
    assert resolve_output(path, None) == Path("D:/work/data/book.xlsx")


def test_resolve_output_explicit_file():
    path = Path("D:/work/data/book.csv")
    assert resolve_output(path, Path("D:/work/out/result.xlsx")) == Path("D:/work/out/result.xlsx")


def test_resolve_output_explicit_file_forces_xlsx():
    path = Path("D:/work/data/book.csv")
    assert resolve_output(path, Path("D:/work/out/result.xlsb")) == Path("D:/work/out/result.xlsx")


def test_resolve_output_no_suffix_is_a_directory():
    """A bare path is a directory (per spec), so the input stem is used."""
    path = Path("D:/work/data/book.csv")
    assert resolve_output(path, Path("D:/work/out/result")) == Path("D:/work/out/result/book.xlsx")


def test_resolve_output_directory_gets_original_stem(tmp_path):
    path = Path("D:/work/data/book.csv")
    directory = tmp_path / "results"
    directory.mkdir()
    result = resolve_output(path, directory)
    assert result == directory / "book.xlsx"
    assert result.suffix == OUTPUT_EXTENSION


def test_resolve_output_nonexistent_directory_no_suffix(tmp_path):
    """A path without a suffix is treated as a directory to be created."""
    path = Path("D:/work/data/book.xlsx")
    result = resolve_output(path, tmp_path / "new_dir")
    assert result == tmp_path / "new_dir" / "book.xlsx"


def test_resolve_output_creates_nonexistent_directory(tmp_path):
    path = Path("D:/work/data/book.xlsx")
    target = tmp_path / "a" / "b"
    result = resolve_output(path, target)
    assert target.is_dir()
    assert result == target / "book.xlsx"


def test_resolve_output_uses_input_stem_not_out_name_for_dir(tmp_path):
    path = Path("D:/work/data/Выгрузка.csv")
    result = resolve_output(path, tmp_path / "somewhere")
    assert result.name == "Выгрузка.xlsx"


def test_main_reports_missing_config(tmp_path, capsys):
    assert main(["--config", str(tmp_path / "missing.yaml")]) == 1
    assert "Config error" in capsys.readouterr().out


def test_main_reports_no_input_files(monkeypatch, capsys):
    settings = Settings(
        accounts=[],
        sheets={"raw": "raw", "queries": "queries", "dadata": "dadata", "comparison": "comparison"},
        fields={"data.inn": "inn"},
    )
    monkeypatch.setattr("main.load_settings", lambda path: settings)
    monkeypatch.setattr("main.list_data_files", list)

    assert main([]) == 1
    assert "No .xlsx/.xlsb/.csv files in data/" in capsys.readouterr().out
