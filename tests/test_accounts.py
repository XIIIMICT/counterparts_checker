"""Tests for DaData accounts: Account objects and switching on 401/402/403."""

import asyncio

import pytest

from accounts import Account, AccountPool, accounts_from_settings, is_account_error


class FakeResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Client error '{status_code}'")
        self.response = FakeResponse(status_code)


class FakeClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[str] = []
        self.closed = False

    async def find_by_id(self, name: str, query: str, count: int = 300) -> list[dict]:
        self.calls.append(query)
        if self.error is not None:
            raise self.error
        return [{"result": "ok"}]

    async def close(self) -> None:
        self.closed = True


def make_pool(*clients: FakeClient) -> AccountPool:
    accounts = [Account(name=f"a{i}", token=f"t{i}") for i in range(len(clients))]
    by_name = {account.name: client for account, client in zip(accounts, clients, strict=True)}
    return AccountPool(accounts, factory=lambda account: by_name[account.name])


def test_accounts_from_settings():
    entries = [
        {"name": "main", "token": "t1", "secret": "s1"},
        {"name": "backup", "token": "t2", "secret": None},
    ]
    assert accounts_from_settings(entries) == [
        Account(name="main", token="t1", secret="s1"),
        Account(name="backup", token="t2", secret=None),
    ]


def test_is_account_error_detects_quota_and_token_problems():
    assert is_account_error(HttpError(401))
    assert is_account_error(HttpError(402))
    assert is_account_error(HttpError(403))
    assert not is_account_error(HttpError(500))
    assert not is_account_error(RuntimeError("boom"))


def test_pool_names_and_client_reuse():
    pool = make_pool(FakeClient(), FakeClient())
    assert pool.names == ["a0", "a1"]
    assert pool.client() is pool.client()
    assert pool.index == 0
    assert pool.account.name == "a0"


def test_pool_rotate_switches_and_stops_when_exhausted():
    pool = make_pool(FakeClient(), FakeClient(), FakeClient())
    assert pool.rotate(0) is True
    assert pool.account.name == "a1"
    assert pool.remaining == 2
    assert pool.rotate(1) is True
    assert pool.account.name == "a2"
    assert pool.rotate(2) is False
    assert pool.remaining == 0
    assert pool.switches == ["a0 -> a1", "a1 -> a2"]


def test_pool_rotate_ignores_stale_index():
    pool = make_pool(FakeClient(), FakeClient())
    pool.rotate(0)
    assert pool.rotate(0) is True
    assert pool.index == 1


def test_pool_aclose_closes_created_clients():
    clients = [FakeClient(), FakeClient()]
    pool = make_pool(*clients)
    pool.client()
    asyncio.run(pool.aclose())
    assert clients[0].closed
    assert not clients[1].closed


def test_pool_requires_accounts():
    with pytest.raises(ValueError, match="No DaData accounts"):
        AccountPool([], factory=lambda account: FakeClient())
