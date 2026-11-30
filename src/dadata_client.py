"""
Minimal async DaData client with explicit TLS verification control.

The official `dadata` package hard-codes its own HTTP client and offers no way
to pass `verify`, which breaks behind corporate MITM proxies / private CAs
(`CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`). This
client reproduces the only endpoint the pipeline needs — POST findById/party —
while letting us decide how certificates are checked.
"""

from typing import Any

import httpx2

from config import DADATA_BASE_URL, DADATA_TIMEOUT, DADATA_VERIFY


class DaDataHttpClient:
    """Async client for DaData `findById/{name}` over httpx2."""

    def __init__(self, token: str, secret: str | None = None) -> None:
        headers = {
            "Content-type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Token {token}",
        }
        if secret:
            headers["X-Secret"] = secret
        self._client = httpx2.AsyncClient(
            base_url=DADATA_BASE_URL,
            headers=headers,
            timeout=DADATA_TIMEOUT,
            verify=DADATA_VERIFY,
        )

    async def find_by_id(self, name: str, query: str, count: int = 300) -> list[dict[str, Any]]:
        """Return suggestions for one findById request."""
        response = await self._client.post(f"findById/{name}", json={"query": query, "count": count})
        response.raise_for_status()
        return response.json()["suggestions"]

    async def close(self) -> None:
        """Close network connections."""
        await self._client.aclose()
