import io
import json
from unittest.mock import patch

import httpx
import pytest

from brewforecast.loyverse import LoyverseClient, LoyverseError
from brewforecast.logging_config import configure_logging
from brewforecast.sync_cli import main


@pytest.mark.parametrize("status,reason", [
    (400,"invalid_request"), (401,"authentication_failed"),
    (402,"subscription_required"), (403,"permission_denied"),
    (429,"rate_limited"), (503,"http_error"),
])
def test_http_diagnostics(status, reason):
    reply = httpx.Response(status,json={"errors":[{"code":"INVALID_VALUE","details":"private token"}]})
    with LoyverseClient("private", transport=httpx.MockTransport(lambda _:reply),sleep=lambda _:None) as client:
        with pytest.raises(LoyverseError) as exc:
            list(client.pages("stores"))
    assert exc.value.diagnostic_fields() == {"status":status,"error_code":"INVALID_VALUE","error_reason":reason}
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("reply", [
    httpx.Response(400,text="private"),
    httpx.Response(400,json={"errors":[{"code":"private"},{"code":[]},None]}),
    httpx.Response(400,json=[]),
    httpx.Response(400,json={"errors":None}),
])
def test_untrusted_error_codes_not_exposed(reply):
    with LoyverseClient("private",transport=httpx.MockTransport(lambda _:reply)) as client:
        with pytest.raises(LoyverseError) as exc:
            list(client.pages("stores"))
    assert exc.value.diagnostic_fields()=={"status":400,"error_reason":"invalid_request"}


def test_sync_logs_sanitized_failure(tmp_path,monkeypatch):
    monkeypatch.setenv("BREWFORECAST_DB",str(tmp_path/"db"))
    monkeypatch.setenv("LOYVERSE_API_TOKEN","private token")
    stream=io.StringIO()
    configure_logging({"BREWFORECAST_LOG_LEVEL":"DEBUG"},stream)
    error=LoyverseError("private message",status=400,code="INVALID_VALUE",reason="invalid_request")
    try:
        with patch("brewforecast.sync_cli.synchronize",side_effect=error):
            with pytest.raises(LoyverseError):
                main()
        entry=json.loads(stream.getvalue().strip().splitlines()[-1])
        assert entry["event"]=="sync_resource"
        assert entry["resource"]=="stores"
        assert entry["status"]==400
        assert entry["error_code"]=="INVALID_VALUE"
        assert entry["error_reason"]=="invalid_request"
        assert "private" not in stream.getvalue()
        with patch("brewforecast.sync_cli.synchronize",side_effect=RuntimeError("private")):
            with pytest.raises(RuntimeError):
                main()
        entry=json.loads(stream.getvalue().strip().splitlines()[-1])
        assert entry["error_type"]=="RuntimeError"
        assert "status" not in entry
        assert "private" not in stream.getvalue()
    finally:
        configure_logging()
