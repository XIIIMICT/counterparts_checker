"""
Stage 2: building the queries sheet from raw.

Specification: docs/ALGORITHM.md, section 2.
"""

import pandas as pd

from config import QUERY_COLUMNS
from excel import normalize_key, validate_key


def raw_row_numbers(raw: pd.DataFrame) -> pd.Series:
    """Return raw row numbers (row 1 is the header, hence +2)."""
    return pd.Series(raw.index.to_numpy() + 2, index=raw.index, dtype="int64")


def build_queries(raw: pd.DataFrame) -> pd.DataFrame:
    """
    Build the queries sheet: unique valid (query_type, query_value) from raw inn/ogrn.

    Values are normalized (`normalize_key`); invalid values are skipped
    (empty ogrn is skipped too: it is valid but never queried).
    found_count is filled at stage 3 and defaults to 0.
    """
    rows: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()
    row_numbers = raw_row_numbers(raw)

    for idx, row in raw.iterrows():
        rn = int(row_numbers.loc[idx])
        for kind, col in QUERY_COLUMNS.items():
            if col not in raw.columns:
                continue
            value = normalize_key(row.get(col))
            if value is None or not validate_key(kind, value):
                continue
            key = (kind, value)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "raw_row_number": rn,
                    "query_type": kind,
                    "query_value": value,
                    "found_count": 0,
                }
            )

    return pd.DataFrame(
        rows,
        columns=["raw_row_number", "query_type", "query_value", "found_count"],
    )
