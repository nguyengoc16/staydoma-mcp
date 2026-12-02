import hashlib
import sys

import pytest
from pydantic import ValidationError

from staydoma_mcp.config import MCPSettings
from tests.support import API_TOKEN, MCP_TOKEN, USER


def build(**changes):
    return MCPSettings(
        _env_file=None,
        **{
            "api_base_url": "http://api:8000",
            "access_token": API_TOKEN,
            "operator_user_id": USER,
            "token_sha256": hashlib.sha256(MCP_TOKEN.encode()).hexdigest(),
            **changes,
        },
    )


def test_missing_credentials(monkeypatch, tmp_path):
    for key in list(__import__("os").environ):
        if key.startswith("DOMASTAY_MCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValidationError):
        MCPSettings()


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.com",
        "https://user:secret@example.com",
        "https://example.com/api/v1",
        "https://example.com?secret=token",
        "https://example.com#frag",
        "file:///tmp/data",
        "http://0.0.0.0",
        "https://example.com:99999",
        "https://*.example.com",
        "https://example.com?",
    ],
)
def test_bad_api_origins(origin):
    with pytest.raises(ValidationError):
        build(api_base_url=origin)


@pytest.mark.parametrize(
    "origin", ["http://api:8000", "http://127.0.0.1:8001", "https://example.com", "http://10.0.0.2"]
)
def test_valid_api_origins(origin):
    assert build(api_base_url=origin).api_base_url == origin


@pytest.mark.parametrize(
    "changes",
    [
        {"token_sha256": "A" * 64},
        {"token_sha256": "a" * 63},
        {"access_token": ""},
        {"access_token": "contains\nnewline"},
        {"allowed_origins": ["*"]},
        {"allowed_origins": ["https://example.com/path"]},
        {"allowed_hosts": ["*"]},
        {"allowed_hosts": []},
        {"allowed_hosts": ["localhost:8002"]},
        {"enable_writes": True},
        {"request_timeout_seconds": 0},
        {"request_timeout_seconds": float("inf")},
        {"tool_deadline_seconds": float("nan")},
        {"max_output_bytes": 0},
        {"max_response_bytes": -1},
        {"max_calendar_days": 366},
        {"max_pages": 101},
        {"max_availability_options": 0},
        {"port": 65536},
    ],
)
def test_bad_config(changes):
    with pytest.raises(ValidationError):
        build(**changes)


def test_allowlist_distinguishes_absence_and_empty(monkeypatch):
    assert build().allowed_property_ids is None
    assert build(allowed_property_ids=[]).allowed_property_ids == frozenset()
    monkeypatch.setenv("DOMASTAY_MCP_ALLOWED_PROPERTY_IDS", "[]")
    monkeypatch.setenv("DOMASTAY_MCP_ALLOWED_ORIGINS", '["http://localhost:3000"]')
    assert build().allowed_property_ids == frozenset()
    assert build().allowed_origins == ["http://localhost:3000"]


def test_secrets_hidden_and_settings_isolated():
    settings = build()
    assert API_TOKEN not in repr(settings)
    assert settings.token_sha256 not in repr(settings)
    with pytest.raises(ValidationError) as error:
        build(access_token="bad\nsecret")
    assert "bad\nsecret" not in str(error.value)
    assert "app.core.config" not in sys.modules
    assert "sqlalchemy" not in sys.modules
