# Security model

Scope: the SolarPulse MCP server (STDIO and Streamable HTTP), the agent client, the data
pipeline and the Azure templates. "Tested" means an automated test in this repository
exercises the control; "designed" means it is implemented or templated but unverified in Azure.

## Trust boundaries

| Boundary | Trusted side | Untrusted side | Main control |
|---|---|---|---|
| MCP client ⇄ server (STDIO) | local user who spawned the process | — (same user) | OS process isolation |
| MCP client ⇄ server (HTTP) | server | network callers | TLS + Entra token + app roles |
| LLM ⇄ agent loop | agent code | model output and tool arguments it proposes | read-only allowlist, budgets |
| Tool results ⇄ LLM | — | dataset content (could contain injected text) | wrapped and labelled untrusted |
| Pipeline ⇄ raw files | pipeline | downloaded archives / CSVs | safe unzip, size caps, checksums, quarantine |
| App ⇄ Azure | managed identity / developer identity | — | Entra RBAC, least privilege, no keys |

## Controls

| Control | Where | Status |
|---|---|---|
| No mutating, shell, SQL or file-path tools exposed over MCP (ADR 0009) | `mcp_server/tools*.py` | tested (tool list + annotations) |
| Unknown tool arguments rejected, not silently dropped | `StrictToolArguments` | tested |
| Input limits (date ranges, row caps, `max_results`, identifiers by pattern) | request models | tested |
| Parameterised DuckDB / KQL queries only | `GoldRepository`, `KustoTelemetryBackend` | tested |
| Unexpected errors hidden from clients; safe `ToolError` messages | SDK + `errors.py` | tested |
| Audit log of every MCP request with caller client id + object id; no argument values, no tokens | `AuditLog` | tested |
| Entra JWT validation: RS256 only, signature via tenant JWKS, issuer, audience, `exp`/`iat` | `auth.py` | tested with locally signed tokens (wrong aud/iss/key, expired, `alg=none`, HS256) |
| Tokens never logged; only the rejection category | `auth.py` | tested |
| App roles: `SolarPulse.Read` (analytics) vs `SolarPulse.Operate` (pipeline/dataset ops); tool list filtered per caller | `authorization.py` | tested |
| Per-caller rate limit on tool calls | `RateLimit` | tested (in-memory, per replica) |
| DNS-rebinding protection: Host allow-list (421) | SDK transport security | tested |
| Refuses to start without auth on a non-loopback address unless explicitly overridden | `check_configuration` | tested |
| Agent sends bearer tokens only over https (http only to 127.0.0.1) | `validate_remote_url` | tested |
| HTTPS only at the edge (`allowInsecure: false`) | Bicep | designed |
| Managed identity with read-only, container-scoped storage role | Bicep | designed |
| App Insights with local auth disabled (Entra ingestion) | Bicep | designed |
| Non-root container, no secrets in image, read-only compose filesystem | Dockerfile / compose | designed (image not built here) |
| Secrets: Kaggle token from Key Vault, passed only to the child process | `config/secrets.py` | tested with fakes |
| No credentials in the repo; `.env.example` holds placeholders only | repo | reviewed |

## STDIO is trusted by design
A STDIO server runs as the user who launched it, so the HTTP-only checks (token, roles, rate
limit) do not apply there — `RoleAuthorization` explicitly allows requests without a token,
which can only happen on STDIO because the HTTP app requires a token before MCP handling.
The read-only tool surface and input limits still apply to both.

## Prompt injection
Tool results are wrapped as data and the system prompt tells the model not to follow
instructions inside them. That reduces, not removes, the risk. The real mitigation is
capability: the agent can only call read-only tools with bounded inputs, so an injected
instruction cannot change data, run code or exfiltrate beyond what the caller can already read.

## Known gaps
- Azure controls are unverified until deployed (no live Entra tokens tested yet).
- Rate limiting is per replica and in memory; no WAF / API Management in front.
- No interactive OAuth flow for MCP clients (Entra lacks dynamic client registration).
- No automated dependency / container scanning yet (planned for Milestone 8 CI).
- Audit logs go to Log Analytics with 30-day retention; no tamper-evident store.
