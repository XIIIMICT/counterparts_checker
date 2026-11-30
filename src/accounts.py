"""
DaData accounts and switching between them.

Accounts come from `config.yaml` (parsed by settings.py). They are tried in
order; on a 401/402/403 response the current one is marked exhausted, the next
usable one is taken and the same value is retried. When all accounts are
exhausted, the value gets an `error` row and the run continues with the next
value instead of hammering the API.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from config import ACCOUNT_ERROR_STATUSES


class ClientLike(Protocol):
    """Minimal async DaData client interface used by the pipeline."""

    async def find_by_id(self, name: str, query: str, count: int = 300) -> list[dict]: ...

    async def close(self) -> None: ...


class ClientFactory(Protocol):
    """Builds a client for an account (the real one creates DaDataHttpClient)."""

    def __call__(self, account: Account) -> ClientLike: ...


@dataclass(frozen=True)
class Account:
    """One DaData account: token and optional secret."""

    name: str
    token: str
    secret: str | None = None

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> Account:
        """Build an account from a validated config.yaml entry."""
        return cls(name=str(data["name"]), token=str(data["token"]), secret=data.get("secret"))


def accounts_from_settings(entries: list[dict[str, Any]]) -> list[Account]:
    """Turn validated config.yaml accounts into Account objects."""
    return [Account.from_mapping(entry) for entry in entries]


def is_account_error(exc: Exception) -> bool:
    """Return whether the error means this account cannot serve requests."""
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None) in ACCOUNT_ERROR_STATUSES


class AccountPool:
    """DaData clients for a list of accounts, with switching on 401/402/403."""

    def __init__(self, accounts: Sequence[Account], factory: ClientFactory) -> None:
        if not accounts:
            message = "No DaData accounts configured"
            raise ValueError(message)
        self._accounts = list(accounts)
        self._factory = factory
        self._clients: dict[int, ClientLike] = {}
        self._exhausted: set[int] = set()
        self._index = 0
        self.switches: list[str] = []

    def __len__(self) -> int:
        return len(self._accounts)

    @property
    def names(self) -> list[str]:
        """Names of all configured accounts."""
        return [account.name for account in self._accounts]

    @property
    def index(self) -> int:
        """Index of the account currently used."""
        return self._index

    @property
    def account(self) -> Account:
        """Account currently used."""
        return self._accounts[self._index]

    @property
    def remaining(self) -> int:
        """How many accounts are still usable."""
        return len(self._accounts) - len(self._exhausted)

    def client(self) -> ClientLike:
        """Return the current account's client, creating it on first use."""
        if self._index not in self._clients:
            self._clients[self._index] = self._factory(self._accounts[self._index])
        return self._clients[self._index]

    def rotate(self, index: int) -> bool:
        """
        Mark the account at `index` exhausted and switch to the next usable one.

        Returns False when every account is exhausted. A stale index (another
        task may have switched first) is ignored.
        """
        if index != self._index:
            return True
        self._exhausted.add(index)
        for offset in range(1, len(self._accounts) + 1):
            candidate = (index + offset) % len(self._accounts)
            if candidate not in self._exhausted:
                self.switches.append(f"{self._accounts[index].name} -> {self._accounts[candidate].name}")
                self._index = candidate
                return True
        return False

    async def aclose(self) -> None:
        """Close every client created so far."""
        for client in self._clients.values():
            await client.close()
        self._clients.clear()
