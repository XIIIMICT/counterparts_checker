"""End-to-end orchestration tests: CSV -> queries -> stubbed DaData -> workbook."""

import asyncio
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from accounts import Account, AccountPool
from cache import QueryCache
from pipeline import process_file
from settings import Settings

SETTINGS = Settings(
    accounts=[],
    sheets={"raw": "raw", "queries": "queries", "dadata": "dadata", "comparison": "comparison"},
    fields={"data.inn": "inn", "data.hid": "dadata_id"},
)


class FakeClient:
    """Fixed suggestions; no network and no rate limiting relies on wall time."""

    def __init__(self, suggestions: list[dict[str, Any]]) -> None:
        self.suggestions = suggestions

    async def find_by_id(self, name: str, query: str, count: int = 300) -> list[dict[str, Any]]:
        return self.suggestions

    async def close(self) -> None:
        return None


def _pool() -> AccountPool:
    suggestions = [{"data": {"inn": "7707083893", "hid": "hid-1"}}]
    return AccountPool(
        [Account(name="test", token="token")],
        factory=lambda account: FakeClient(suggestions),
    )


def _rows(ws: Worksheet) -> list[dict[str, Any]]:
    values = list(ws.values)
    return [dict(zip(values[0], row, strict=True)) for row in values[1:]]


def test_process_file_writes_every_configured_sheet(tmp_path: Path) -> None:
    source = tmp_path / "in.csv"
    source.write_text("inn,kpp\n7707083893,770301001\n", encoding="utf-8-sig")
    destination = tmp_path / "out.xlsx"

    with QueryCache(tmp_path / "cache.sqlite") as cache:
        summary = asyncio.run(process_file(source, destination, _pool(), cache, SETTINGS))

    assert summary["raw"] == summary["queries"] == summary["dadata"] == summary["comparison"] == 1
    assert summary["sheets"] == "raw,queries,dadata,comparison"
    workbook = load_workbook(destination)
    assert set(workbook.sheetnames) == {"raw", "queries", "dadata", "comparison"}
    assert _rows(workbook["queries"])[0]["query_type"] == "inn"
    assert _rows(workbook["queries"])[0]["found_count"] == "1"
    assert _rows(workbook["dadata"])[0]["data.inn"] == "7707083893"
    comparison = _rows(workbook["comparison"])[0]
    assert comparison["raw_inn"] == "7707083893"
    assert comparison["inn"] == "7707083893"
    assert comparison["dadata_id"] == "hid-1"
    assert comparison["kpp_match"] is False


def test_process_file_skips_sheets_with_empty_names(tmp_path: Path) -> None:
    source = tmp_path / "in.csv"
    source.write_text("inn\n7707083893\n", encoding="utf-8-sig")
    destination = tmp_path / "out.xlsx"
    settings = Settings(
        accounts=[],
        sheets={"raw": "", "queries": "", "dadata": "", "comparison": "Итог"},
        fields={"data.inn": "inn"},
    )

    with QueryCache(tmp_path / "cache.sqlite") as cache:
        summary = asyncio.run(process_file(source, destination, _pool(), cache, settings))

    assert summary["sheets"] == "Итог"
    assert load_workbook(destination).sheetnames == ["Итог"]
