"""Tests for the DaData HTTP client: TLS verification, request shape, errors."""

import asyncio
from typing import Any

import httpx2

import dadata_client
from accounts import is_account_error
from config import DADATA_BASE_URL, DADATA_VERIFY
from dadata_client import DaDataHttpClient


class FakeResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"Client error '{status_code}'")
        self.response = FakeResponse(status_code)


class RecordingClient:
    """Stand-in for httpx2.AsyncClient capturing constructor args and calls."""

    last: RecordingClient | None = None

    def __init__(self, **kwargs: Any) -> None:  # noqa: ANN401 - mirrors httpx2 kwargs
        self.kwargs = kwargs
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False
        RecordingClient.last = self

    async def post(self, url: str, json: dict[str, Any]) -> httpx2.Response:
        self.calls.append((url, json))
        return httpx2.Response(
            200,
            request=httpx2.Request("POST", DADATA_BASE_URL + url),
            json={"suggestions": [{"data": {"inn": "111"}}]},
        )

    async def aclose(self) -> None:
        self.closed = True


def test_verify_is_disabled_by_default():
    """Production fix: CERTIFICATE_VERIFY_FAILED behind a corporate MITM proxy."""
    assert DADATA_VERIFY is False


def test_client_passes_verify_false(monkeypatch):
    monkeypatch.setattr(dadata_client.httpx2, "AsyncClient", RecordingClient)
    client = DaDataHttpClient(token="tok", secret="sec")
    assert RecordingClient.last is not None
    assert RecordingClient.last.kwargs["verify"] is False
    assert RecordingClient.last.kwargs["base_url"] == DADATA_BASE_URL
    assert RecordingClient.last.kwargs["headers"]["Authorization"] == "Token tok"
    assert RecordingClient.last.kwargs["headers"]["X-Secret"] == "sec"
    asyncio.run(client.close())
    assert RecordingClient.last.closed


def test_client_without_secret_has_no_x_secret_header(monkeypatch):
    monkeypatch.setattr(dadata_client.httpx2, "AsyncClient", RecordingClient)
    DaDataHttpClient(token="tok")
    assert RecordingClient.last is not None
    assert "X-Secret" not in RecordingClient.last.kwargs["headers"]


def test_find_by_id_posts_correct_request(monkeypatch):
    monkeypatch.setattr(dadata_client.httpx2, "AsyncClient", RecordingClient)
    client = DaDataHttpClient(token="tok")
    result = asyncio.run(client.find_by_id("party", "7707083893", count=300))
    assert RecordingClient.last is not None
    url, body = RecordingClient.last.calls[0]
    assert url == "findById/party"
    assert body == {"query": "7707083893", "count": 300}
    assert result == [{"data": {"inn": "111"}}]


def test_http_error_carries_status_code_for_account_switch():
    """401/402/403 must be visible to accounts.is_account_error."""
    assert is_account_error(HttpError(403))
    assert not is_account_error(HttpError(500))
