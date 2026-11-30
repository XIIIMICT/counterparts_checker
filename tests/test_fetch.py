"""Tests for stage 3: DaData requests with caching and account switching."""

import asyncio

import pandas as pd
import pytest

from accounts import Account, AccountPool
from cache import QueryCache
from fetch import build_dadata_sheet
from queries import build_queries


class FakeResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Client error '{status_code}'")
        self.response = FakeResponse(status_code)


class FakeClient:
    """Returns fixed suggestions per query value; can fail once with 403."""

    def __init__(self, responses: dict[str, list[dict]] | None = None, error: Exception | None = None) -> None:
        self.responses = responses or {}
        self.error = error
        self.calls: list[str] = []
        self.closed = False

    async def find_by_id(self, name: str, query: str, count: int = 300) -> list[dict]:
        self.calls.append(query)
        if self.error is not None:
            raise self.error
        return self.responses.get(query, [])

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def cache(tmp_path):
    """Yield a real SQLite cache, always closed to avoid ResourceWarning leaks."""
    with QueryCache(tmp_path / "cache.sqlite") as db:
        yield db


def _pool(*clients: FakeClient) -> AccountPool:
    accounts = [Account(name=f"a{i}", token=f"t{i}") for i in range(len(clients))]
    by_name = dict(zip([a.name for a in accounts], clients, strict=True))
    return AccountPool(accounts, factory=lambda account: by_name[account.name])


def _run(
    queries: pd.DataFrame, raw: pd.DataFrame, pool: AccountPool, cache: QueryCache
) -> tuple[pd.DataFrame, pd.DataFrame]:
    return asyncio.run(build_dadata_sheet(queries, raw, pool, cache))


def test_rows_have_raw_context_and_row_number(cache):
    raw = pd.DataFrame([{"id": 1, "inn": "111", "name": "Alfa"}])
    client = FakeClient({"111": [{"data": {"inn": "111", "ogrn": "222"}, "value": "Alfa OOO"}]})
    queries, dadata = _run(build_queries(raw), raw, _pool(client), cache)
    assert queries.iloc[0]["found_count"] == 1
    assert len(dadata) == 1
    row = dadata.iloc[0]
    assert row["raw_row_number"] == 2
    assert row["name"] == "Alfa"  # raw context copied
    assert row["data.inn"] == "111"
    assert row["data.ogrn"] == "222"


def test_raw_context_id_shortname_excluded(cache):
    """Raw context id/shortname are not copied to the dadata sheet."""
    raw = pd.DataFrame([{"id": "1", "shortname": "X", "inn": "111", "name": "Alfa"}])
    client = FakeClient({"111": [{"data": {"inn": "111"}, "value": "Alfa OOO"}]})
    _queries, dadata = _run(build_queries(raw), raw, _pool(client), cache)
    assert "id" not in dadata.columns
    assert "shortname" not in dadata.columns
    assert dadata.iloc[0]["name"] == "Alfa"


def test_cached_value_not_requeried(cache):
    raw = pd.DataFrame([{"inn": "111"}, {"inn": "999"}])
    client = FakeClient({"111": [{"data": {"inn": "111", "ogrn": "1"}}, {"data": {"inn": "999", "ogrn": "2"}}]})
    queries, dadata = _run(build_queries(raw), raw, _pool(client), cache)
    assert client.calls == ["111"]  # 999 was cached, not queried
    assert queries["found_count"].tolist() == [2, 0]
    assert len(dadata) == 2


def test_persisted_cache_skips_requery(tmp_path, cache):
    raw = pd.DataFrame([{"inn": "111"}])
    queries = build_queries(raw)
    client = FakeClient({"111": [{"data": {"inn": "111", "ogrn": "222"}}]})
    _ = _run(queries, raw, _pool(client), cache)
    assert client.calls == ["111"]

    with QueryCache(tmp_path / "cache.sqlite") as cache2:
        queries2, dadata2 = _run(queries, raw, _pool(client), cache2)
    assert client.calls == ["111"]  # no new DaData calls
    assert queries2.iloc[0]["found_count"] == 1
    assert len(dadata2) == 1
    assert dadata2.iloc[0]["data.inn"] == "111"


def test_invalid_queries_do_not_reach_fetch(cache):
    raw = pd.DataFrame([{"inn": "abc"}])
    queries = build_queries(raw)
    assert queries.empty
    client = FakeClient()
    queries, dadata = _run(queries, raw, _pool(client), cache)
    assert client.calls == []
    assert dadata.empty


def test_account_error_switches_and_retries(cache):
    """403 on account-1 -> the same value is retried on account-2."""
    raw = pd.DataFrame([{"inn": "111"}])
    failing = FakeClient(error=HttpError(403))
    good = FakeClient({"111": [{"data": {"inn": "111"}}]})
    pool = _pool(failing, good)
    queries, dadata = _run(build_queries(raw), raw, pool, cache)
    assert failing.calls == ["111"]
    assert good.calls == ["111"]
    assert pool.switches == ["a0 -> a1"]
    assert queries.iloc[0]["found_count"] == 1
    assert dadata.iloc[0]["data.inn"] == "111"


def test_all_accounts_exhausted_writes_error_row(cache):
    raw = pd.DataFrame([{"inn": "111"}, {"inn": "222"}])
    clients = [FakeClient(error=HttpError(403)), FakeClient(error=HttpError(403))]
    queries, dadata = _run(build_queries(raw), raw, _pool(*clients), cache)
    assert len(dadata) == 2
    assert dadata["error"].notna().all()
    assert queries["found_count"].tolist() == [0, 0]


def test_nested_data_dicts_are_flattened(cache):
    raw = pd.DataFrame([{"inn": "111"}])
    client = FakeClient(
        {
            "111": [
                {
                    "data": {
                        "inn": "111",
                        "name": {"full": "ООО Ромашка", "short": "Ромашка"},
                        "state": {"status": "ACTIVE", "registration_date": 123},
                        "management": None,
                        "phones": [{"value": "+7 111", "type": "Мобильный"}],
                        "metro": [{"name": "Белорусская", "distance": 1.4}],
                        "types": ["LEGAL", "INDIVIDUAL"],
                    }
                }
            ]
        }
    )
    _queries, dadata = _run(build_queries(raw), raw, _pool(client), cache)
    row = dadata.iloc[0]
    assert row["data.inn"] == "111"
    assert row["data.name.full"] == "ООО Ромашка"
    assert row["data.name.short"] == "Ромашка"
    assert row["data.state.status"] == "ACTIVE"
    assert row["data.state.registration_date"] == 123
    assert row["data.management"] is None
    assert row["data.phones"] == [{"value": "+7 111", "type": "Мобильный"}]
    assert row["data.metro"] == [{"name": "Белорусская", "distance": 1.4}]
    assert row["data.types"] == ["LEGAL", "INDIVIDUAL"]
