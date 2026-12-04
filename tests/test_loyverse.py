import httpx
import pytest

from brewforecast.loyverse import LoyverseClient, LoyverseError


def test_paginated_read_only():
    requests = []
    def handler(request):
        requests.append(request)
        if request.url.params.get("cursor"):
            return httpx.Response(200, json={"receipts": [{"receipt_number": "2"}]})
        return httpx.Response(200, json={"receipts": [{"receipt_number": "1"}], "cursor": "next"})
    with LoyverseClient("token", transport=httpx.MockTransport(handler)) as client:
        assert len(list(client.pages("receipts", updated_at_min="2026-01-01T00:00:00Z"))) == 2
    assert all(r.method == "GET" and r.headers["Authorization"] == "Bearer token" for r in requests)
    assert requests[1].url.params["updated_at_min"] == "2026-01-01T00:00:00Z"


def test_retry_and_rate_limit():
    replies = iter([httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(503), httpx.Response(200, json={"items": []})])
    delays = []
    with LoyverseClient("token", transport=httpx.MockTransport(lambda _: next(replies)), sleep=delays.append) as client:
        assert list(client.pages("items")) == [[]]
    assert delays == [3, 2]


@pytest.mark.parametrize("reply", [httpx.Response(401), httpx.Response(200, text="bad"), httpx.Response(200, json=[]), httpx.Response(200, json={"items": [1]}), httpx.Response(500)])
def test_invalid_response(reply):
    with LoyverseClient("token", transport=httpx.MockTransport(lambda _: reply), sleep=lambda _: None) as client:
        with pytest.raises(LoyverseError):
            list(client.pages("items"))


def test_repeated_cursor():
    with LoyverseClient("token", transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"items": [], "cursor": "same"}))) as client:
        with pytest.raises(LoyverseError, match="cursor"):
            list(client.pages("items"))


def test_transport_failure():
    def handler(request):
        raise httpx.ConnectError("private", request=request)
    with LoyverseClient("token", transport=httpx.MockTransport(handler), sleep=lambda _: None) as client:
        with pytest.raises(LoyverseError, match="connection failed"):
            list(client.pages("items"))


def test_invalid_config():
    with pytest.raises(ValueError):
        LoyverseClient("")
    with LoyverseClient("token") as client:
        with pytest.raises(ValueError):
            list(client.pages("other"))
