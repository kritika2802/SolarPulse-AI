# Infrastructure

| Stage | Status | Where |
|---|---|---|
| B — ADLS Gen2 | documented `az` commands (not executed) | `docs/azure-deployment.md` |
| C — Event Hubs / Databricks / ADX | KQL in `adx/`, code + docs; not provisioned | `docs/azure-streaming-analytics.md` |
| D — MCP server hosting | Bicep (`bicep/`, compiles), Entra script (`entra/`, not executed) | `docs/remote-deployment.md` |

No resource is created by any script in this repository without an explicit, manual command.
