"""Start the eurofin MCP server, at the version pinned in uv.lock."""

from eurofin.mcp_server import run

if __name__ == "__main__":
    run()
