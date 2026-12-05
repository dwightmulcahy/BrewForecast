"""Read-only Loyverse API access with bounded retries and pagination."""
import time

import httpx


class LoyverseError(RuntimeError):
    pass


class LoyverseClient:
    def __init__(self, token, *, transport=None, sleep=time.sleep):
        if not token or not token.strip():
            raise ValueError("Loyverse token is required")
        self.sleep = sleep
        self.http = httpx.Client(
            base_url="https://api.loyverse.com/v1.0/",
            headers={"Authorization": f"Bearer {token}"},
            timeout=30, follow_redirects=False, transport=transport,
        )

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    def _get(self, resource, params):
        for attempt in range(4):
            delay = 2 ** attempt
            try:
                response = self.http.get(resource, params=params)
            except httpx.TransportError:
                if attempt == 3:
                    raise LoyverseError("Loyverse connection failed") from None
            else:
                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError:
                        raise LoyverseError("Invalid Loyverse JSON") from None
                    if not isinstance(data, dict):
                        raise LoyverseError("Invalid Loyverse response")
                    return data
                if response.status_code != 429 and not 500 <= response.status_code <= 599:
                    raise LoyverseError(f"Loyverse HTTP {response.status_code}")
                if attempt == 3:
                    raise LoyverseError("Loyverse retries exhausted")
                retry = response.headers.get("Retry-After", "")
                if retry.isdecimal():
                    delay = max(delay, min(int(retry), 60))
            self.sleep(delay)

    def pages(self, resource, **filters):
        if resource not in {"receipts", "items", "stores", "categories"}:
            raise ValueError("Unsupported Loyverse resource")
        params = dict(filters)
        if resource in {"receipts", "items"}:
            params["limit"] = 250
        seen = set()
        while True:
            data = self._get(resource, params)
            rows = data.get(resource)
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise LoyverseError("Invalid Loyverse page")
            yield rows
            cursor = data.get("cursor")
            if not cursor:
                return
            if not isinstance(cursor, str) or cursor in seen:
                raise LoyverseError("Invalid or repeated Loyverse cursor")
            seen.add(cursor)
            if resource in {"stores", "categories"}:
                raise LoyverseError("Unexpected cursor for nonpaginated resource")
            params["cursor"] = cursor
