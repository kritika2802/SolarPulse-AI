# ADR 0001: Use MCP Python SDK v2

- Status: accepted (2026-10-27)

## Context
`mcp` 2.x became the stable line (2.3.0, 2026-10-02); 1.x is maintenance-only. v2 renames
`FastMCP` to `MCPServer` (`mcp.server.mcpserver`) and targets protocol `2026-07-28`.
Most tutorials still show v1.

## Decision
Pin `mcp>=2.3,<3`. Verify desktop-client compatibility in Milestone 3 with a real protocol
integration test before relying on it.

## Consequences
Current APIs and protocol; fewer copy-paste tutorials. Upper bound protects against v3.
