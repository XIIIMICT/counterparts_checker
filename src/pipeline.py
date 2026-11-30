"""Pipeline orchestration for a single file."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from comparison import build_comparison
from excel import read_raw, write_sheets
from fetch import build_dadata_sheet
from queries import build_queries

if TYPE_CHECKING:
    from accounts import AccountPool
    from cache import QueryCache
    from settings import Settings


def _sheets_to_write(
    settings: Settings,
    frames: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """Map internal sheet keys to their final names; skip empty names."""
    result: dict[str, pd.DataFrame] = {}
    for key, frame in frames.items():
        name = settings.sheets.get(key, "")
        if name:
            result[name] = frame
    return result


async def process_file(
    path: Path,
    destination: Path,
    pool: AccountPool,
    db_cache: QueryCache,
    settings: Settings,
) -> dict[str, int | str]:
    """Run one file through the pipeline, write sheets into `destination`."""
    raw = read_raw(path, settings, destination)
    queries = build_queries(raw)
    queries, dadata = await build_dadata_sheet(queries, raw, pool, db_cache)
    comparison = build_comparison(raw, queries, dadata, settings)
    frames = _sheets_to_write(
        settings,
        {"raw": raw, "queries": queries, "dadata": dadata, "comparison": comparison},
    )
    # An external destination always replaces the file wholesale; the input's
    # own .xlsx keeps its unrelated sheets (append mode).
    overwrite = path.suffix.lower() != ".xlsx" or destination != path
    written_to = write_sheets(destination, frames, overwrite=overwrite)
    summary: dict[str, int | str] = {
        "raw": len(raw),
        "queries": len(queries),
        "dadata": len(dadata),
        "comparison": len(comparison),
        "sheets": ",".join(frames),
    }
    if destination != path:
        summary["input"] = path.name
        summary["output"] = destination.name
    if written_to != destination:
        summary["written_to"] = written_to.name
    return summary
