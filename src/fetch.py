"""
Stage 3: DaData requests with caching of found values.

Specification: docs/ALGORITHM.md, section 3.

Queries run sequentially. Before each query the value is checked against the
cache of found results (the sets of `data.inn`/`data.ogrn` of already found
parties): if cached, the query is skipped (`found_count` stays 0), otherwise it
is executed and the cache is updated. On 401/402/403 the account is rotated and
the same value is retried on the next one.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, cast

import pandas as pd
from tqdm import tqdm

from accounts import AccountPool, ClientLike, is_account_error
from cache import QueryCache, QueryType
from config import FIND_COUNT, RPS

#: Raw columns copied to the dadata sheet for context (id/shortname go to comparison only).
RAW_CONTEXT_EXCLUDE = (
    "id",
    "shortname",
    "inn",
    "ogrn",
    "kpp",
    "is_inn_valid",
    "is_ogrn_valid",
    "is_kpp_valid",
)


class RateLimiter:
    """Token bucket allowing at most `rps` requests per second."""

    def __init__(self, rps: int) -> None:
        self._rps = rps
        self._tokens = float(rps)
        self._last = time.monotonic()

    async def acquire(self) -> None:
        """Block until a token is available."""
        while True:
            now = time.monotonic()
            self._tokens = min(self._rps, self._tokens + (now - self._last) * self._rps)
            self._last = now
            if self._tokens >= 1:
                self._tokens -= 1
                return
            await asyncio.sleep((1 - self._tokens) / self._rps)


@dataclass
class FoundCache:
    """Cache of found values: data.inn/data.ogrn sets of found parties."""

    inns: set[str] = field(default_factory=set)
    ogrns: set[str] = field(default_factory=set)

    def add_row(self, row: dict[str, Any]) -> None:
        """Add the INN/OGRN of a found party (keys data.inn / data.ogrn)."""
        for key, bucket in (("data.inn", self.inns), ("data.ogrn", self.ogrns)):
            value = row.get(key)
            if value:
                bucket.add(str(value))

    def contains(self, query_type: str, value: str) -> bool:
        """Return whether the value is among already found parties."""
        return value in (self.inns if query_type == "inn" else self.ogrns)


def flatten_dict(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested dicts into dotted keys (data.state.status); lists stay as-is."""
    flat: dict[str, Any] = {}
    for key, value in data.items():
        full = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten_dict(value, f"{full}."))
        else:
            flat[full] = value
    return flat


def _suggestions_to_rows(
    query: dict[str, Any],
    suggestions: list[dict[str, Any]],
    raw_columns: list[str],
    raw_row: pd.Series,
) -> list[dict[str, Any]]:
    """Expand query results into dadata sheet rows."""
    rows: list[dict[str, Any]] = []
    for suggestion in suggestions:
        row: dict[str, Any] = {
            "raw_row_number": query["raw_row_number"],
            "query_type": query["query_type"],
            "query_value": query["query_value"],
        }
        for col in raw_columns:
            if col not in RAW_CONTEXT_EXCLUDE:
                row[col] = raw_row.get(col)
        for key, value in suggestion.items():
            if key == "data" and isinstance(value, dict):
                for sub_key, sub_value in flatten_dict(value).items():
                    row[f"data.{sub_key}"] = sub_value
            else:
                row[key] = value
        rows.append(row)
    return rows


class AccountsExhaustedError(Exception):
    """Every account refused the value; stop requesting further ones."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


async def _fetch_suggestions(
    pool: AccountPool,
    db_cache: QueryCache,
    limiter: RateLimiter,
    query_type: QueryType,
    value: str,
) -> list[dict[str, Any]]:
    """Return suggestions for one value, rotating accounts on 401/402/403."""
    while True:
        cached = db_cache.get(query_type, value)
        if cached is not None:
            return cached
        index = pool.index
        client = cast("ClientLike", pool.client())
        await limiter.acquire()
        try:
            suggestions = await client.find_by_id("party", value, count=FIND_COUNT)
        except Exception as exc:
            if is_account_error(exc) and pool.rotate(index):
                continue  # retry the same value on the next account
            raise AccountsExhaustedError(str(exc)) from exc
        db_cache.set(query_type, value, suggestions or [])
        return suggestions or []


async def build_dadata_sheet(
    queries: pd.DataFrame,
    raw: pd.DataFrame,
    pool: AccountPool,
    db_cache: QueryCache,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Run the queries, return (queries with found_count, dadata sheet).

    Each value is first checked against the in-memory FoundCache (values already
    found in this run), then against the persistent QueryCache: if a previous
    run stored results for (query_type, value), the query is not sent to DaData.
    """
    queries = queries.copy()
    cache = FoundCache()
    raw_columns = list(raw.columns)
    raw_by_rn = {cast("int", rn) + 2: row for rn, row in raw.iterrows()}
    rows: list[dict[str, Any]] = []
    limiter = RateLimiter(RPS)

    for _, query in tqdm(queries.iterrows(), total=len(queries), desc="DaData"):
        value = str(query["query_value"])
        query_type = QueryType(query["query_type"])
        if cache.contains(query_type.value, value):
            continue
        try:
            suggestions = await _fetch_suggestions(pool, db_cache, limiter, query_type, value)
        except AccountsExhaustedError as exc:
            rows.append(
                {
                    "raw_row_number": query["raw_row_number"],
                    "query_type": query_type.value,
                    "query_value": value,
                    "error": exc.message,
                }
            )
            continue
        raw_row = raw_by_rn[int(query["raw_row_number"])]
        for row in _suggestions_to_rows(query, suggestions, raw_columns, raw_row):
            rows.append(row)
            cache.add_row(row)
        queries.loc[query.name, "found_count"] = len(suggestions)

    return queries, pd.DataFrame(rows)
