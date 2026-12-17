# boc-forex-mcp
Bank Of Canada Foreign Exchange MCP Server

## Running locally

The server requires a bearer token for MCP clients to authenticate. Generate one and export it before starting:

```powershell
$env:MCP_BEARER_TOKEN = [guid]::NewGuid().ToString()
uv run main.py
```

Clients must send `Authorization: Bearer <token>` when calling the `/mcp` endpoint. The `/health` endpoint remains unauthenticated for container health probes.

## Deploying with azd

`azd up` / `azd provision` will prompt for the secure `mcpBearerToken` parameter; it is stored as a Container App secret, never in plain text.
