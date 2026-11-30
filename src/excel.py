"""
Reading spreadsheets (.xlsx/.xlsb/.csv) as text and writing result sheets.

Everything read from a source file is converted to text: INN/OGRN/KPP can carry
leading zeros, so no numeric conversion (and no number-format based padding) is
performed. Results are always written to an .xlsx workbook; a non-xlsx input
gets a sibling file with the same stem and an .xlsx extension.
"""

from __future__ import annotations

import contextlib
import json
import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

import numpy as np
import pandas as pd
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from python_calamine import CalamineWorkbook, SheetTypeEnum, SheetVisibleEnum

from config import (
    DATA_DIR,
    INN_MAX_LEN,
    KPP_LEN,
    OGRN_MAX_LEN,
    OUTPUT_EXTENSION,
    SOURCE_EXTENSIONS,
    STALE_SHEETS,
    TABLE_STYLE,
)

if TYPE_CHECKING:
    from settings import Settings


def normalize_key(value: object) -> str | None:
    """Normalize a key (INN/OGRN/KPP) to a trimmed text value; empty -> None."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


def validate_key(kind: str, value: str | None) -> bool:
    """
    Return whether a normalized key value is valid.

    Rules (docs/ALGORITHM.md, section 1): inn — not empty, digits only,
    len <= INN_MAX_LEN; ogrn — digits only, len <= OGRN_MAX_LEN (empty is
    valid); kpp — len == KPP_LEN.
    """
    if kind == "inn":
        return bool(value) and value.isdigit() and len(value) <= INN_MAX_LEN
    if kind == "ogrn":
        return value is None or value == "" or (value.isdigit() and len(value) <= OGRN_MAX_LEN)
    if kind == "kpp":
        return value is not None and len(value) == KPP_LEN
    return False


def add_validity_flags(raw: pd.DataFrame) -> pd.DataFrame:
    """Add is_<key>_valid columns right after the key columns (overwriting old ones)."""
    raw = raw.copy()
    for kind, col in (("inn", "inn"), ("ogrn", "ogrn"), ("kpp", "kpp")):
        if col not in raw.columns:
            continue
        flag = f"is_{kind}_valid"
        if flag in raw.columns:
            raw = raw.drop(columns=flag)
        values: list[bool | None] = []
        for value in raw[col]:
            normalized = normalize_key(value)
            if kind in ("ogrn", "kpp") and normalized is None:
                values.append(None)  # empty ogrn/kpp is allowed: leave the flag blank
            else:
                values.append(validate_key(kind, normalized))
        position = cast("int", raw.columns.get_loc(col)) + 1
        raw.insert(position, flag, values)
    return raw


# --- Reading ---------------------------------------------------------------


def _as_text(value: object) -> str | None:
    """Convert any cell value to text (empty -> None); floats lose a trailing .0."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, (bool, int, float, np.integer, np.floating)):
        number = float(value)
        if isinstance(value, bool):
            return "True" if value else "False"
        return str(int(number)) if number.is_integer() else str(number)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    text = str(value).strip()
    return text or None


def _rows_to_frame(rows: list[list[object]]) -> pd.DataFrame:
    """Turn header + body rows into a text DataFrame, dropping empty rows/cols."""
    text_rows = [[_as_text(cell) for cell in row] for row in rows]
    data = pd.DataFrame(text_rows, dtype=object).where(lambda f: f.notna(), None)
    data = data.dropna(how="all", axis=0).dropna(how="all", axis=1)
    if data.empty:
        return pd.DataFrame()
    names = [value if value is not None else f"Unnamed: {i}" for i, value in enumerate(data.iloc[0])]
    body = data.iloc[1:].reset_index(drop=True)
    body.columns = names
    return body


def _read_csv(path: Path) -> pd.DataFrame:
    """Read a CSV as text; delimiter is auto-detected (`,` or `;`)."""
    frame = pd.read_csv(
        path,
        dtype=str,
        keep_default_na=False,
        na_values=[],
        sep=None,
        engine="python",
        encoding="utf-8-sig",
    )
    frame = pd.DataFrame(frame.map(_as_text).to_numpy(), dtype=object, columns=frame.columns)
    frame = frame.where(frame.notna(), None)
    # CSV columns come from the header row: keep all of them, even all-empty ones.
    frame = frame.dropna(how="all", axis=0)
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame.reset_index(drop=True)


def _read_sheets(path: Path, raw_name: str) -> tuple[pd.DataFrame, str]:
    """Read the source sheet of an .xlsx/.xlsb file via python-calamine (as text)."""
    workbook = CalamineWorkbook.from_path(str(path))
    try:
        names = list(workbook.sheet_names)
        visible = [
            meta.name
            for meta in workbook.sheets_metadata
            if meta.visible == SheetVisibleEnum.Visible and meta.typ == SheetTypeEnum.WorkSheet
        ]
        if raw_name and raw_name in names:
            source = raw_name
        elif visible:
            source = visible[0]
        elif names:
            source = names[0]
        else:
            return pd.DataFrame(), ""
        rows = workbook.get_sheet_by_name(source).to_python()
    finally:
        workbook.close()
    return _rows_to_frame([list(row) for row in rows]), source


def read_source(path: Path, raw_name: str) -> tuple[pd.DataFrame, str]:
    """Return (text frame, source sheet name) for a .xlsx/.xlsb/.csv file."""
    if path.suffix.lower() == ".csv":
        return _read_csv(path), ""
    return _read_sheets(path, raw_name)


def read_raw(path: Path, settings: Settings, destination: Path | None = None) -> pd.DataFrame:
    """
    Read the source data as text from the `raw` sheet (or the first visible sheet).

    A file without a `raw` sheet gets one written into `destination` with
    validity flags — only if the config wants a `raw` sheet at all.
    """
    raw_name = settings.sheets.get("raw", "")
    raw, source = read_source(path, raw_name)
    flagged = add_validity_flags(raw)
    if raw_name and source != raw_name:
        target = destination or output_path(path)
        write_sheets(target, {raw_name: flagged}, overwrite=path.suffix.lower() != ".xlsx")
    return flagged


def list_data_files() -> list[Path]:
    """Return all .xlsx/.xlsb/.csv files in data/, sorted by name (.xlsx first)."""
    files = [p for ext in SOURCE_EXTENSIONS for p in DATA_DIR.glob(f"*{ext}")]
    return sorted(files, key=lambda p: (p.suffix.lower() != ".xlsx", p.name.lower()))


def output_path(path: Path) -> Path:
    """Where to write results: always an .xlsx (same stem, new extension)."""
    return path.with_suffix(OUTPUT_EXTENSION)


# --- Writing ---------------------------------------------------------------


def _textify(value: object) -> object:
    """Convert a value to text for Excel (bools stay bool, empty stays empty)."""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def _write_as_table(writer: pd.ExcelWriter, sheet: str, frame: pd.DataFrame) -> None:
    """Write a frame as text and register the sheet as an Excel table."""
    text = frame.map(_textify)
    text.to_excel(writer, sheet_name=sheet, index=False)
    if text.columns.empty:
        # An empty result (e.g. no DaData suggestions) has no header row:
        # an Excel table without headers would produce a broken workbook.
        return
    ws = writer.book[sheet]
    last_col = get_column_letter(len(text.columns))
    table = Table(displayName=sheet, ref=f"A1:{last_col}{len(text) + 1}")
    table.tableStyleInfo = TableStyleInfo(name=TABLE_STYLE, showRowStripes=True)
    ws.add_table(table)


def output_candidates(path: Path) -> list[Path]:
    """Path itself, then copies: "<stem> — копия.xlsx", "<stem> — копия (2).xlsx", ..."""
    candidates = [path]
    for n in range(1, 100):
        name = f"{path.stem} — копия" if n == 1 else f"{path.stem} — копия ({n})"
        candidates.append(path.with_name(name + path.suffix))
    return candidates


def _rewrite(writer: pd.ExcelWriter, sheets: dict[str, pd.DataFrame]) -> None:
    """Drop stale sheets and rewrite the given ones."""
    for sheet in STALE_SHEETS:
        if sheet in writer.book.sheetnames:
            del writer.book[sheet]
    for name, frame in sheets.items():
        if name in writer.book.sheetnames:
            del writer.book[name]
        _write_as_table(writer, name, frame)


def _write_to(path: Path, sheets: dict[str, pd.DataFrame], *, overwrite: bool = False) -> None:
    """Write sheets; overwrite=True recreates the file (used for non-xlsx inputs)."""
    if overwrite or not path.exists():
        with pd.ExcelWriter(path, engine="openpyxl", mode="w") as writer:
            _rewrite(writer, sheets)
    else:
        with pd.ExcelWriter(path, engine="openpyxl", mode="a", if_sheet_exists="replace") as writer:
            _rewrite(writer, sheets)


def write_sheets(path: Path, sheets: dict[str, pd.DataFrame], *, overwrite: bool = False) -> Path:
    """
    Rewrite sheets in the file; when the target cannot be opened, write to a copy.

    `overwrite=True` recreates the file (a non-xlsx source has no sheets to
    preserve, and an existing <stem>.xlsx must be replaced, not merged).
    Copy name: "<stem> — копия.xlsx" (then " — копия (2)", ...).
    Returns the path the sheets were actually written to.
    """
    for candidate in output_candidates(path):
        try:
            if candidate != path and not candidate.exists():
                # keep the whole file (including non-pipeline sheets) in the copy
                with contextlib.suppress(OSError):
                    shutil.copy2(path, candidate)
            _write_to(candidate, sheets, overwrite=overwrite or candidate != path)
        except PermissionError, IsADirectoryError:
            # Windows reports a locked/directory target as PermissionError,
            # POSIX as IsADirectoryError — both mean "try the next copy".
            continue
        return candidate
    raise PermissionError("Cannot write " + str(path) + " or any of its copies")
