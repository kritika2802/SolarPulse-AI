# ADR 0008: MCP server as a thin, read-only adapter over services (STDIO first)

- Status: accepted (2026-10-27)

## Decision
- Use the official SDK v2 `MCPServer` with decorators for tools, resources and prompts.
- Tools have flat, documented, bounded arguments and return Pydantic models (structured output).
- All business logic stays in `solarpulse.services`; the server only validates, calls and maps
  errors (`ToolError` for expected failures; the SDK hides unexpected ones).
- STDIO transport first; Streamable HTTP with authentication in Milestone 7.
- Service calls are serialised with a lock because the SDK runs sync tools in worker threads and
  the DuckDB connection is not shared concurrently.
- No destructive, download, SQL, file-path or URL-taking tools.

## Consequences
The same logic is testable without MCP, and the MCP layer is small enough to review for security.
