"""The Tavily key is part of the MCP URL; no log line may contain it (found: httpx logged it at INFO)."""

import logging

from src.api.app import RedactSecrets

FAKE_KEY = "tvly-dev-FAKEKEY1234567890"


def test_log_records_and_tracebacks_are_redacted(monkeypatch, caplog):
    monkeypatch.setenv("TAVILY_API_KEY", FAKE_KEY)
    logger = logging.getLogger("test.redaction")
    caplog.handler.addFilter(RedactSecrets())
    logger.warning("HTTP Request: POST https://mcp.tavily.com/mcp/?tavilyApiKey=%s", FAKE_KEY)
    try:
        raise RuntimeError(f"connect failed for https://mcp.tavily.com/mcp/?tavilyApiKey={FAKE_KEY}")
    except RuntimeError:
        logger.exception("startup failed")
    assert FAKE_KEY not in caplog.text
    assert "tavilyApiKey=***" in caplog.text


def test_uvicorn_access_records_keep_their_arguments(monkeypatch):
    # uvicorn's access formatter unpacks exactly five args; the filter must not change their number.
    from uvicorn.logging import AccessFormatter

    monkeypatch.setenv("TAVILY_API_KEY", FAKE_KEY)
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:1", "GET", f"/x?tavilyApiKey={FAKE_KEY}", "1.1", 200), None)
    RedactSecrets().filter(record)
    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s').format(record)
    assert FAKE_KEY not in line and "200" in line
