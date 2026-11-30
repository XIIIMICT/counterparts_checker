"""Tests for reading raw as text: .xlsx, .xlsb, .csv and writing .xlsx."""

import shutil
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook
from python_calamine import CalamineWorkbook

from excel import add_validity_flags, normalize_key, output_path, read_raw, read_source, validate_key, write_sheets
from settings import Settings

#: A tiny real .xlsb checked in so the suite is hermetic on CI (Linux included).
XLSB_SAMPLE = Path(__file__).parent / "fixtures" / "any_sheets.xlsb"

SETTINGS = Settings(
    accounts=[],
    sheets={"raw": "raw", "queries": "queries", "dadata": "dadata", "comparison": "comparison"},
    fields={"data.inn": "inn"},
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (7707083893, "7707083893"),
        (7.707083893e09, "7707083893"),
        (" 7707083893 ", "7707083893"),
        ("0770123456789", "0770123456789"),
        ("", None),
        (None, None),
        (float("nan"), None),
        ("abc", "abc"),
    ],
)
def test_normalize_key(value, expected):
    assert normalize_key(value) == expected


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("inn", "7707083893", True),
        ("inn", "077012345678", True),
        ("inn", "123", True),
        ("inn", "", False),
        ("inn", None, False),
        ("inn", "abc", False),
        ("inn", "1234567890123", False),
        ("ogrn", "1027700132195", True),
        ("ogrn", "", True),
        ("ogrn", None, True),
        ("ogrn", "abc", False),
        ("ogrn", "1234567890123456", False),
        ("kpp", "770301001", True),
        ("kpp", "", False),
        ("kpp", None, False),
        ("kpp", "12345678", False),
    ],
)
def test_validate_key(kind, value, expected):
    assert validate_key(kind, value) == expected


def test_add_validity_flags_positions():
    raw = pd.DataFrame(
        [
            {"id": 1, "inn": "7707083893", "kpp": "770301001", "shortname": "Alfa"},
            {"id": 2, "inn": "abc", "kpp": "12345678", "shortname": "Beta"},
            {"id": 3, "inn": "", "kpp": "", "shortname": "Gamma"},
        ]
    )
    flagged = add_validity_flags(raw)
    assert flagged.columns.tolist() == ["id", "inn", "is_inn_valid", "kpp", "is_kpp_valid", "shortname"]
    assert flagged["is_inn_valid"].tolist() == [True, False, False]
    assert flagged["is_kpp_valid"].tolist() == [True, False, None]


def test_add_validity_flags_blank_ogrn_and_kpp():
    raw = pd.DataFrame(
        [
            {"inn": "111", "ogrn": "", "kpp": ""},
            {"inn": "222", "ogrn": "1027700132195", "kpp": "770301001"},
            {"inn": "333", "ogrn": "abc", "kpp": "12345678"},
        ]
    )
    flagged = add_validity_flags(raw)
    assert flagged["is_ogrn_valid"].tolist() == [None, True, False]
    assert flagged["is_kpp_valid"].tolist() == [None, True, False]
    assert flagged["is_inn_valid"].tolist() == [True, True, True]


def test_add_validity_flags_overwrites_existing():
    raw = pd.DataFrame([{"inn": "7707083893", "is_inn_valid": False}])
    flagged = add_validity_flags(raw)
    assert flagged.columns.tolist() == ["inn", "is_inn_valid"]
    assert flagged["is_inn_valid"].tolist() == [True]


def test_add_validity_flags_without_key_columns():
    raw = pd.DataFrame([{"id": 1}])
    flagged = add_validity_flags(raw)
    assert flagged.columns.tolist() == ["id"]


# --- reading .xlsx ---------------------------------------------------------


def test_read_raw_copies_first_visible_sheet(tmp_path):
    path = tmp_path / "in.xlsx"
    pd.DataFrame({"id": ["1"], "inn": ["7707083893"]}).to_excel(path, sheet_name="Лист1", index=False)
    raw = read_raw(path, SETTINGS)
    assert raw.columns.tolist() == ["id", "inn", "is_inn_valid"]
    assert bool(raw.iloc[0]["is_inn_valid"]) is True
    assert "raw" in load_workbook(path).sheetnames


def test_read_raw_skips_hidden_sheets(tmp_path):
    path = tmp_path / "in.xlsx"
    workbook = Workbook()
    first = workbook.active
    first.title = "Скрытый"
    first.append(["inn"])
    first.append(["111"])
    first.sheet_state = "hidden"
    second = workbook.create_sheet("Видимый")
    second.append(["inn"])
    second.append(["222"])
    workbook.save(path)
    raw = read_raw(path, SETTINGS)
    assert raw.iloc[0]["inn"] == "222"


def test_read_raw_uses_existing_raw_sheet(tmp_path):
    path = tmp_path / "in.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame({"inn": ["111"]}).to_excel(writer, sheet_name="raw", index=False)
        pd.DataFrame({"inn": ["222"]}).to_excel(writer, sheet_name="Лист1", index=False)
    raw = read_raw(path, SETTINGS)
    assert raw.iloc[0]["inn"] == "111"


def test_read_raw_keeps_text_leading_zeros(tmp_path):
    """Text cells with leading zeros stay text (the only supported format)."""
    path = tmp_path / "in.xlsx"
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Лист1"
    ws.append(["inn", "ogrn", "kpp"])
    ws.append(["0770123456789", "001027700132195", "770301001"])
    workbook.save(path)
    raw = read_raw(path, SETTINGS)
    assert raw.iloc[0]["inn"] == "0770123456789"
    assert raw.iloc[0]["ogrn"] == "001027700132195"
    assert raw.iloc[0]["kpp"] == "770301001"
    assert isinstance(raw.iloc[0]["inn"], str)


def test_read_raw_numbers_become_text_without_padding(tmp_path):
    """Numeric cells are read as text too — without any format-based padding."""
    path = tmp_path / "in.xlsx"
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Лист1"
    ws.append(["inn", "ogrn"])
    ws.cell(row=2, column=1, value=7707083893)
    ws.cell(row=2, column=2, value=1027700132195)
    workbook.save(path)
    raw = read_raw(path, SETTINGS)
    assert raw.iloc[0]["inn"] == "7707083893"  # number -> text, no leading zeros
    assert raw.iloc[0]["ogrn"] == "1027700132195"
    assert isinstance(raw.iloc[0]["inn"], str)


def test_read_raw_empty_cells_are_none(tmp_path):
    path = tmp_path / "in.xlsx"
    pd.DataFrame({"inn": ["111"], "ogrn": [None]}).to_excel(path, index=False)
    raw = read_raw(path, SETTINGS)
    assert raw.iloc[0]["ogrn"] is None
    assert raw.iloc[0]["is_ogrn_valid"] is None


def test_read_raw_uses_renamed_raw_sheet(tmp_path):
    """config.yaml sheets.raw renames the sheet the pipeline reads."""
    path = tmp_path / "in.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame({"inn": ["111"]}).to_excel(writer, sheet_name="Исходные", index=False)
        pd.DataFrame({"inn": ["222"]}).to_excel(writer, sheet_name="Лист1", index=False)
    settings = Settings(
        accounts=[],
        sheets={"raw": "Исходные", "queries": "", "dadata": "", "comparison": "Итог"},
        fields={"data.inn": "inn"},
    )
    raw = read_raw(path, settings)
    assert raw.iloc[0]["inn"] == "111"


def test_read_raw_skips_writing_when_raw_is_empty(tmp_path):
    """sheets.raw empty => no `raw` sheet is written at all."""
    path = tmp_path / "in.csv"
    path.write_text("inn,kpp\n111,770301001\n", encoding="utf-8-sig")
    settings = Settings(
        accounts=[],
        sheets={"raw": "", "queries": "", "dadata": "", "comparison": "Итог"},
        fields={"data.inn": "inn"},
    )
    raw = read_raw(path, settings)
    assert raw.iloc[0]["inn"] == "111"
    assert not (tmp_path / "in.xlsx").exists()


# --- reading .csv ----------------------------------------------------------


def test_read_source_csv_comma(tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("inn;ogrn;kpp\n0770123456789;1027700132195;770301001\n", encoding="utf-8-sig")
    frame, sheet = read_source(path, "raw")
    assert sheet == ""
    assert frame.columns.tolist() == ["inn", "ogrn", "kpp"]
    assert frame.iloc[0].tolist() == ["0770123456789", "1027700132195", "770301001"]
    assert all(isinstance(v, str) for v in frame.iloc[0])


def test_read_source_csv_semicolon_and_bom(tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("id,inn,kpp\nДО-1,0770123456789,770301001\n", encoding="utf-8-sig")
    frame, _ = read_source(path, "raw")
    assert frame.columns.tolist() == ["id", "inn", "kpp"]
    assert frame.iloc[0]["inn"] == "0770123456789"


def test_read_raw_csv_writes_sibling_xlsx(tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("inn,ogrn,kpp\n111,222,770301001\n", encoding="utf-8-sig")
    raw = read_raw(path, SETTINGS)
    assert raw.iloc[0]["inn"] == "111"
    produced = tmp_path / "in.xlsx"
    assert produced.exists()
    assert "raw" in CalamineWorkbook.from_path(str(produced)).sheet_names


def test_read_source_csv_empty_cells(tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("inn,ogrn\n111,\n", encoding="utf-8-sig")
    frame, _ = read_source(path, "raw")
    assert frame.iloc[0]["inn"] == "111"
    assert frame.iloc[0]["ogrn"] is None


# --- output path -----------------------------------------------------------


def test_output_path_xlsx_unchanged():
    assert output_path(Path("data/Книга.xlsx")) == Path("data/Книга.xlsx")


@pytest.mark.parametrize("ext", [".xlsb", ".csv"])
def test_output_path_non_xlsx_becomes_xlsx(ext):
    assert output_path(Path("data/Книга" + ext)) == Path("data/Книга.xlsx")


def test_existing_output_xlsx_is_overwritten(tmp_path):
    """A pre-existing <stem>.xlsx is rewritten, not duplicated."""
    csv = tmp_path / "in.csv"
    csv.write_text("inn,kpp\n111,770301001\n", encoding="utf-8-sig")
    out = tmp_path / "in.xlsx"
    out.write_bytes(b"stale")
    read_raw(csv, SETTINGS)
    assert out.stat().st_size > 100
    assert "raw" in load_workbook(out).sheetnames


# --- .xlsb -----------------------------------------------------------------


def test_read_source_xlsb_first_visible_sheet(tmp_path):
    path = tmp_path / "book.xlsb"
    shutil.copy(XLSB_SAMPLE, path)
    frame, sheet = read_source(path, "raw")
    assert sheet == "Visible"
    assert frame.columns.tolist() == ["1", "2"]  # numbers become text
    assert frame.iloc[0].tolist() == ["3", "4"]


def test_read_raw_xlsb_writes_raw_into_sibling_xlsx(tmp_path):
    path = tmp_path / "book.xlsb"
    shutil.copy(XLSB_SAMPLE, path)
    raw = read_raw(path, SETTINGS)
    assert raw.columns.tolist() == ["1", "2"]
    assert (tmp_path / "book.xlsx").exists()
    assert "raw" in CalamineWorkbook.from_path(str(tmp_path / "book.xlsx")).sheet_names


# --- writing ---------------------------------------------------------------


def test_write_sheets_creates_tables(tmp_path):
    path = tmp_path / "out.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    write_sheets(path, {"raw": pd.DataFrame({"inn": ["111"]})})
    workbook = load_workbook(path)
    ws = workbook["raw"]
    assert "raw" in ws.tables
    assert ws.tables["raw"].ref == "A1:A2"


def test_write_sheets_writes_text_values(tmp_path):
    path = tmp_path / "out.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    frame = pd.DataFrame({"inn": [7707083893.0], "found_count": [5], "empty": [None], "flag": [True]})
    write_sheets(path, {"queries": frame})
    ws = load_workbook(path)["queries"]
    assert ws["A2"].value == "7707083893"
    assert ws["B2"].value == "5"
    assert ws["C2"].value is None
    assert ws["D2"].value is True


def test_write_sheets_writes_booleans_as_booleans(tmp_path):
    path = tmp_path / "out.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    write_sheets(path, {"comparison": pd.DataFrame({"flag": [True, False], "name": ["Alfa", "Beta"]})})
    ws = load_workbook(path)["comparison"]
    assert ws["A2"].value is True
    assert ws["A3"].value is False
    assert ws["B2"].value == "Alfa"
    assert ws["B3"].value == "Beta"


def test_write_sheets_returns_written_path(tmp_path):
    path = tmp_path / "out.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    result = write_sheets(path, {"raw": pd.DataFrame({"inn": ["111"]})})
    assert result == path
    assert path.exists()


def test_write_sheets_falls_back_to_copy_when_locked(tmp_path):
    path = tmp_path / "out.xlsx"
    path.mkdir()  # a directory: PermissionError on Windows, IsADirectoryError on POSIX
    result = write_sheets(path, {"raw": pd.DataFrame({"inn": ["111"]})})
    copy = tmp_path / "out — копия.xlsx"
    assert result == copy
    assert copy.is_file()
    assert "raw" in load_workbook(copy).sheetnames


def test_write_sheets_replace_recreates_table(tmp_path):
    path = tmp_path / "out.xlsx"
    write_sheets(path, {"raw": pd.DataFrame({"inn": ["111"]})})
    write_sheets(path, {"raw": pd.DataFrame({"inn": ["222"], "kpp": ["770301001"]})})
    workbook = load_workbook(path)
    assert set(workbook["raw"].tables) == {"raw"}
    assert workbook["raw"].tables["raw"].ref == "A1:B2"


def test_write_sheets_empty_frame_has_no_table(tmp_path):
    """An empty result sheet must not get a headerless Excel table."""
    path = tmp_path / "out.xlsx"
    write_sheets(path, {"dadata": pd.DataFrame()})
    workbook = load_workbook(path)
    assert "dadata" in workbook.sheetnames
    assert set(workbook["dadata"].tables) == set()


def test_write_sheets_serializes_containers_to_json(tmp_path):
    path = tmp_path / "out.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    write_sheets(path, {"dadata": pd.DataFrame({"phones": [[{"value": "+7 111"}]], "state": [{"status": "ACTIVE"}]})})
    ws = load_workbook(path)["dadata"]
    assert ws["A2"].value == '[{"value": "+7 111"}]'
    assert ws["B2"].value == '{"status": "ACTIVE"}'
