"""Read-only Loyverse API access with bounded retries and pagination."""
import time
import logging

from brewforecast.logging_config import event

import httpx


# Never copy arbitrary server-supplied error text or unknown error codes into logs.
SAFE_CODES = frozenset({"INVALID_VALUE", "INVALID_PARAMETER", "UNAUTHORIZED",
                        "FORBIDDEN", "NOT_FOUND", "RATE_LIMIT_EXCEEDED",
                        "SUBSCRIPTION_REQUIRED", "INTERNAL_SERVER_ERROR"})


class LoyverseError(RuntimeError):
    def __init__(self, message, *, status=None, code=None, reason="invalid_data"):
        super().__init__(message)
        self.status = status
        self.code = code if isinstance(code, str) and code in SAFE_CODES else None
        self.reason = reason

    def diagnostic_fields(self):
        fields = {"error_reason": self.reason}
        if self.status is not None:
            fields["status"] = self.status
        if self.code is not None:
            fields["error_code"] = self.code
        return fields


def response_error(response, *, exhausted=False):
    code = None
    try:
        body = response.json()
        errors = body.get("errors") if isinstance(body, dict) else None
        if isinstance(errors, list):
            code = next((e["code"] for e in errors if isinstance(e, dict)
                         and isinstance(e.get("code"), str) and e["code"] in SAFE_CODES), None)
    except ValueError:
        pass
    reason = {400: "invalid_request", 401: "authentication_failed",
              402: "subscription_required", 403: "permission_denied",
              429: "rate_limited"}.get(response.status_code, "http_error")
    return LoyverseError("Loyverse retries exhausted" if exhausted else f"Loyverse HTTP {response.status_code}",
                         status=response.status_code, code=code, reason=reason)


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
        attempt = 0
        while True:
            delay = 2 ** attempt
            try:
                response = self.http.get(resource, params=params)
            except httpx.TransportError:
                retry_fields = {"error_reason": "transport_failure"}
                if attempt == 3:
                    raise LoyverseError("Loyverse connection failed", reason="transport_failure") from None
            else:
                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError:
                        raise LoyverseError("Invalid Loyverse JSON", status=200, reason="invalid_json") from None
                    if not isinstance(data, dict):
                        raise LoyverseError("Invalid Loyverse response", status=200, reason="invalid_response")
                    return data
                if response.status_code != 429 and not 500 <= response.status_code <= 599:
                    raise response_error(response)
                if attempt == 3:
                    raise response_error(response, exhausted=True)
                retry_fields = response_error(response).diagnostic_fields()
                retry = response.headers.get("Retry-After", "")
                if retry.isdecimal():
                    delay = max(delay, min(int(retry), 60))
            event("sync_retry", logging.WARNING, resource=resource, attempt=attempt+1,
                  retry_seconds=delay, **retry_fields)
            self.sleep(delay)
            attempt += 1

    def pages(self, resource, **filters):
        if resource not in {"receipts", "items", "stores", "categories"}:
            raise ValueError("Unsupported Loyverse resource")
        params = dict(filters)
        if resource in {"receipts", "items", "categories"}:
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
            if resource == "stores":
                raise LoyverseError("Unexpected cursor for nonpaginated resource")
            params["cursor"] = cursor
