import hashlib

import pytest
from fastmcp.server.auth import AccessToken

from staydoma_mcp.auth import OperatorTokenVerifier, current_principal
from staydoma_mcp.errors import AdapterError
from tests.support import API_TOKEN, MCP_TOKEN, USER


@pytest.mark.asyncio
async def test_verifier(settings):
    verifier = OperatorTokenVerifier(settings)
    for token in ("", "short", "x" * 43, "x" * 257, API_TOKEN):
        assert await verifier.verify_token(token) is None
    access = await verifier.verify_token(MCP_TOKEN)
    assert access.claims == {"sub": str(USER)}
    assert access.scopes == ["domastay:read"]
    # Even accidentally configuring the digest of the API token cannot permit passthrough.
    same = settings.model_copy(
        update={"token_sha256": hashlib.sha256(API_TOKEN.encode()).hexdigest()}
    )
    assert await OperatorTokenVerifier(same).verify_token(API_TOKEN) is None


@pytest.mark.parametrize(
    "token",
    [
        None,
        AccessToken(token="test", client_id="test", scopes=[], claims={"sub": str(USER)}),
        AccessToken(token="test", client_id="test", scopes=["domastay:read"], claims={}),
        AccessToken(
            token="test", client_id="test", scopes=["domastay:read"], claims={"sub": "bad"}
        ),
        AccessToken(
            token="test",
            client_id="test",
            scopes=["domastay:read"],
            claims={"sub": "00000000-0000-0000-0000-000000000002"},
        ),
    ],
)
def test_principal_fails_closed(settings, monkeypatch, token):
    monkeypatch.setattr("staydoma_mcp.auth.get_access_token", lambda: token)
    with pytest.raises(AdapterError) as error:
        current_principal(settings)
    assert error.value.data.code == "permission_denied"
