import sys

from pydantic import ValidationError

from staydoma_mcp.config import MCPSettings
from staydoma_mcp.server import create_server, http_options


def main() -> None:
    try:
        settings = MCPSettings()
    except ValidationError as exc:
        # ValidationError.errors() includes input values; print safe field names only.
        fields = ", ".join(".".join(map(str, error["loc"])) or "settings" for error in exc.errors())
        print(f"Invalid MCP configuration: {fields}. See .env.mcp.example.", file=sys.stderr)
        raise SystemExit(2) from None
    create_server(settings).run(
        transport="http",
        host=settings.host,
        port=settings.port,
        show_banner=False,
        **http_options(settings),
    )


if __name__ == "__main__":
    main()
