"""Companies House Public Data API and Document API client.

* HTTP Basic auth: the API key is the username, the password is empty
* In-memory TTL cache, so repeat reports don't spend the rate limit (600 requests per 5 minutes)
* Retries 429 and 5xx responses with backoff, honouring Retry-After
"""

from __future__ import annotations

import time
from typing import Any

import httpx

API = "https://api.company-information.service.gov.uk"


class CompaniesHouseError(RuntimeError):
    pass


class NotFound(CompaniesHouseError):
    pass


class CHClient:
    def __init__(self, api_key: str, cache_ttl_s: int = 3600, transport: httpx.BaseTransport | None = None,
                 max_retries: int = 3, sleep=time.sleep):
        self.http = httpx.Client(auth=(api_key, ""), timeout=20, follow_redirects=True, transport=transport)
        self.ttl = cache_ttl_s
        self.max_retries = max_retries
        self.sleep = sleep
        self._cache: dict[str, tuple[float, Any]] = {}
        self.requests_made = 0

    def _get(self, url: str, accept: str = "application/json", params: dict | None = None) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            self.requests_made += 1
            r = self.http.get(url, params=params, headers={"Accept": accept})
            if r.status_code == 404:
                raise NotFound(url)
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    raise CompaniesHouseError(f"{r.status_code} from Companies House after {attempt + 1} tries")
                wait = float(r.headers.get("Retry-After", 2 ** attempt))
                self.sleep(min(wait, 30))
                continue
            if r.status_code >= 400:
                raise CompaniesHouseError(f"{r.status_code} from Companies House: {r.text[:200]}")
            return r
        raise CompaniesHouseError("unreachable")

    def get_json(self, path: str, **params) -> dict:
        key = path + str(sorted(params.items()))
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        data = self._get(API + path, params=params or None).json()
        self._cache[key] = (time.monotonic(), data)
        return data

    # ---- Public Data API ----
    def search(self, query: str, limit: int = 10) -> list[dict]:
        return self.get_json("/search/companies", q=query, items_per_page=limit).get("items", [])

    def profile(self, number: str) -> dict:
        return self.get_json(f"/company/{number}")

    def officers(self, number: str) -> dict:
        return self.get_json(f"/company/{number}/officers", items_per_page=100)

    def filing_history(self, number: str) -> dict:
        return self.get_json(f"/company/{number}/filing-history", items_per_page=100)

    def charges(self, number: str) -> dict:
        try:
            return self.get_json(f"/company/{number}/charges")
        except NotFound:
            return {"items": []}  # companies with no charges return 404

    # ---- Document API (filed accounts) ----
    def accounts_document(self, metadata_url: str) -> str | None:
        """Return the iXBRL (XHTML) version of a filed document, or None if only a PDF exists."""
        meta = self._get(metadata_url).json()
        if "application/xhtml+xml" not in (meta.get("resources") or {}):
            return None
        return self._get(metadata_url.rstrip("/") + "/content", accept="application/xhtml+xml").text
