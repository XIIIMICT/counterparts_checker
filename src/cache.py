"""
Persistent SQLite cache of DaData requests.

Schema: query_cache(type_id, value, found_json), primary key (type_id, value).
`value` is the normalized query value (INN/OGRN), `found_json` is the JSON dump
of the suggestions list for findById (empty list if there was no result).

The cache file is resolved at startup: the preferred path is used if it does
not exist yet, or if it is a valid cache (query_cache table with the expected
columns) and writable. Otherwise the next name is tried with one more
underscore before the suffix: cache_.sqlite, cache__.sqlite, ...
"""

import json
import sqlite3
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

EXPECTED_COLUMNS = ("type_id", "value", "found_json")

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS query_cache (
    type_id TEXT NOT NULL,
    value TEXT NOT NULL,
    found_json TEXT NOT NULL,
    PRIMARY KEY (type_id, value)
)
"""


class QueryType(StrEnum):
    """Kind of a DaData query: by INN or by OGRN."""

    INN = "inn"
    OGRN = "ogrn"


class QueryCache:
    """SQLite-backed cache: (query_type, value) -> list of suggestions."""

    def __init__(self, path: Path) -> None:
        self.path, self._conn = self._open(path)

    @staticmethod
    def _open(preferred: Path) -> tuple[Path, sqlite3.Connection]:
        """Return the first usable cache file and its connection."""
        for i in range(100):
            path = preferred if i == 0 else preferred.with_name(f"{preferred.stem}{'_' * i}{preferred.suffix}")
            conn = QueryCache._connect(path)
            if conn is not None:
                return path, conn
        raise RuntimeError("No usable cache file near " + str(preferred))

    @staticmethod
    def _connect(path: Path) -> sqlite3.Connection | None:
        """Open `path` as a valid writable cache; None if impossible."""
        existed = path.exists()
        try:
            conn = sqlite3.connect(path)
        except sqlite3.Error:
            return None
        try:
            columns = {row[1] for row in conn.execute('PRAGMA table_info("query_cache")')}
            if columns == set(EXPECTED_COLUMNS):
                # existing valid cache: probe write (a read-only file fails here)
                conn.execute(
                    "INSERT INTO query_cache (type_id, value, found_json) VALUES (?, ?, ?)",
                    ("__probe__", "__probe__", "[]"),
                )
                conn.rollback()
            elif not existed:
                conn.execute(CREATE_TABLE_SQL)
                conn.commit()
            else:
                # existing file with a wrong schema: try the next name
                conn.close()
                return None
        except sqlite3.Error:
            conn.close()
            return None
        return conn

    def get(self, query_type: QueryType, value: str) -> list[dict[str, Any]] | None:
        """Return cached suggestions for (query_type, value), or None."""
        row = self._conn.execute(
            "SELECT found_json FROM query_cache WHERE type_id = ? AND value = ?",
            (query_type.value, value),
        ).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row[0])
        except json.JSONDecodeError:
            return None

    def set(self, query_type: QueryType, value: str, found: list[dict[str, Any]]) -> None:
        """Store suggestions for (query_type, value), overwriting a previous value."""
        self._conn.execute(
            "INSERT INTO query_cache (type_id, value, found_json) VALUES (?, ?, ?) "
            "ON CONFLICT (type_id, value) DO UPDATE SET found_json = excluded.found_json",
            (query_type.value, value, json.dumps(found, ensure_ascii=False)),
        )
        self._conn.commit()

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
