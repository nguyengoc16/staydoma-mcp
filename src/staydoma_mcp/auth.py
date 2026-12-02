"""Separate client-facing MCP bearer verification and request identity."""

import hashlib
import hmac
from uuid import UUID

from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.server.dependencies import get_access_token

from staydoma_mcp.config import MCPSettings
from staydoma_mcp.errors import AdapterError
from staydoma_mcp.schemas import Principal


class OperatorTokenVerifier(TokenVerifier):
    def __init__(self, settings: MCPSettings):
        super().__init__(required_scopes=["domastay:read"])
        self._digest = settings.token_sha256
        self._user_id = str(settings.operator_user_id)
        self._api_token = settings.access_token

    async def verify_token(self, token: str) -> AccessToken | None:
        if not 43 <= len(token) <= 256:
            return None
        if hmac.compare_digest(token.encode(), self._api_token.get_secret_value().encode()):
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(digest, self._digest):
            return None
        return AccessToken(
            token=token,
            client_id="domastay-operator",
            scopes=["domastay:read"],
            claims={"sub": self._user_id},
        )


def current_principal(settings: MCPSettings) -> Principal:
    token = get_access_token()
    if token is None or "domastay:read" not in token.scopes:
        raise AdapterError("permission_denied")
    try:
        user_id = UUID(token.claims.get("sub", ""))
    except (ValueError, TypeError, AttributeError):
        raise AdapterError("permission_denied") from None
    if user_id != settings.operator_user_id:
        raise AdapterError("permission_denied")
    return Principal(user_id=user_id)
