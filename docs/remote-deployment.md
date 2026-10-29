# Remote deployment: the MCP server on Azure Container Apps

> Status: **designed, built and tested locally; not deployed.** The Bicep template compiles
> (Bicep 0.48.1, no warnings), the HTTP server and Entra token checks are covered by 31 tests
> against a real uvicorn server, but no image has been built or pushed and nothing has been
> provisioned. Every command below is for **you** to run, after reviewing the cost section.

## 1. STDIO vs Streamable HTTP

| | STDIO (Milestones 3–5) | Streamable HTTP (this milestone) |
|---|---|---|
| Who starts the server | the client, as a child process | the platform (Container Apps) |
| Who can call it | only the local user who started it | anyone who can reach the URL **and** holds a valid token |
| Authentication | none needed — OS process boundary | Microsoft Entra ID bearer tokens (JWT, RS256) |
| Authorization | everything the server exposes | app roles: `SolarPulse.Read`, `SolarPulse.Operate` |
| Data | local `data/` | ADLS Gen2 (read-only role for the app's managed identity) |
| Command | `solarpulse-mcp` | `solarpulse-mcp-http` |

Both transports serve **the same** `create_server()` — same tools, schemas, limits and audit log.
HTTP only adds middleware (role checks, rate limit) and transport security.

## 2. Request path

```
client ──HTTPS──▶ Container Apps ingress (TLS) ──▶ uvicorn :8000
   │                                                  │
   │  Authorization: Bearer <Entra access token>      ├─ Host header allow-list (DNS-rebinding guard → 421)
   │                                                  ├─ Bearer auth: EntraTokenVerifier (sig, iss, aud, exp) → 401
   │                                                  ├─ RoleAuthorization (app roles per tool/resource/prompt)
   │                                                  ├─ RateLimit (per caller, tools/call)
   │                                                  ├─ AuditLog + StrictToolArguments
   │                                                  └─ tools → services → GoldRepository (DuckDB) → ADLS cache
```

- `/healthz` — unauthenticated liveness/readiness; returns only `{"status": "ok", "version": ...}`, no data access.
- `/.well-known/oauth-protected-resource/mcp` — RFC 9728 metadata pointing clients at the
  Entra issuer. A 401 response carries `WWW-Authenticate: Bearer resource_metadata=...`.
- Stateless HTTP + JSON responses: any replica can answer any request, which is what makes
  scale-to-zero and 0–2 replicas safe.

## 3. Prerequisites
- Stage B done (ADLS account + data pushed with `solarpulse storage push`), see
  [azure-deployment.md](azure-deployment.md).
- Azure CLI logged in (`az login`), Bicep (`az bicep version`), Docker for the image build.
- Permission to create an app registration in your tenant (or ask an admin).

## 4. Register the API in Entra ID (one time, free)

Review, then run:
```bash
API_URI="api://solarpulse-mcp" bash infrastructure/entra/register-api.sh
```
It creates an app registration with v2 access tokens, the two app roles from
`infrastructure/entra/app-roles.json`, a `user_impersonation` scope pre-authorized for the Azure
CLI (so you can get tokens with `az`), a service principal, and assigns **you** the Read role.
No client secret is created: the server only validates tokens.

Give someone operator access later (portal: *Enterprise applications → solarpulse-mcp-api →
Users and groups*), or for a workload identity use an app-role assignment on its service principal.

## 5. Build and push the image

```bash
SHA=$(git rev-parse --short HEAD)
docker build -t ghcr.io/<owner>/solarpulse-mcp:$SHA .
docker run --rm -p 127.0.0.1:8000:8000 -e SOLARPULSE_HTTP_AUTH_MODE=disabled \
  -e SOLARPULSE_HTTP_ALLOW_UNAUTHENTICATED_BIND_ALL=true -v "$PWD/data:/data:ro" \
  -e SOLARPULSE_DATA_ROOT=/data ghcr.io/<owner>/solarpulse-mcp:$SHA     # local smoke test
curl -s http://127.0.0.1:8000/healthz
echo "$GHCR_TOKEN" | docker login ghcr.io -u <owner> --password-stdin  # token from your shell, never a file in the repo
docker push ghcr.io/<owner>/solarpulse-mcp:$SHA
```
Or `docker compose up` (local only, auth disabled, bound to 127.0.0.1, data mounted read-only).

A **public** GHCR package avoids a paid Azure Container Registry and registry credentials in
Container Apps. The image contains code only — no data, no secrets (see `.dockerignore`).
If you need a private image, use ACR Basic (≈ a few $/month) with the managed identity and the
`AcrPull` role instead — that is a template change, not done here.

## 6. Deploy with Bicep (creates billable resources — needs your approval)

```bash
cp infrastructure/bicep/main.parameters.example.json infrastructure/bicep/main.parameters.json
# edit: image tag, audience (api://solarpulse-mcp), Stage B storage account name
RG=rg-solarpulse-dev
az deployment group what-if -g $RG -f infrastructure/bicep/main.bicep \
  -p @infrastructure/bicep/main.parameters.json        # preview, creates nothing
az deployment group create  -g $RG -f infrastructure/bicep/main.bicep \
  -p @infrastructure/bicep/main.parameters.json --query properties.outputs
```
`main.parameters.json` is git-ignored: it holds no secrets, but it is environment-specific.

What the template creates:

| Resource | Purpose | Cost guard-rail |
|---|---|---|
| Log Analytics workspace | logs | 0.5 GB/day ingestion cap, 30-day retention |
| Application Insights | traces/requests | local (key) auth disabled; Entra auth via managed identity |
| User-assigned managed identity | app's Azure identity | no secrets |
| Role: Storage Blob Data Reader | **read-only**, scoped to the one container | least privilege |
| Role: Monitoring Metrics Publisher | send telemetry with Entra auth | scoped to App Insights |
| Container Apps environment + app | runs the server | consumption plan, scale 0–2 |

## 7. Verify
```bash
HEALTH=$(az deployment group show -g $RG -n main --query properties.outputs.healthUrl.value -o tsv)
MCP=$(az deployment group show -g $RG -n main --query properties.outputs.mcpUrl.value -o tsv)
curl -s "$HEALTH"                                   # {"status":"ok"} (first call may cold-start)
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$MCP"   # 401 — no token
export SOLARPULSE_MCP_ACCESS_TOKEN=$(az account get-access-token \
  --scope "api://solarpulse-mcp/.default" --query accessToken -o tsv)
uv run solarpulse agent demo --url "$MCP" --audience api://solarpulse-mcp
```
The last command runs the same deterministic demo as Milestone 5, but over HTTPS against Azure.
Without `SOLARPULSE_MCP_ACCESS_TOKEN` the agent asks `DefaultAzureCredential` for a token.
`agent ask --url ...` does the same with Claude (needs `ANTHROPIC_API_KEY`).

## 8. Connect an MCP client
Claude Code (header-based; tokens last about an hour, so re-run when it expires):
```bash
claude mcp add --transport http solarpulse-azure "$MCP" \
  --header "Authorization: Bearer $(az account get-access-token --scope api://solarpulse-mcp/.default --query accessToken -o tsv)"
```
The token ends up in Claude Code's local MCP config on your machine — treat that file as
sensitive and remove the entry (`claude mcp remove solarpulse-azure`) when done. Fully
interactive OAuth sign-in from MCP clients would need dynamic client registration, which Entra
ID does not offer; that is listed as a limitation.

## 9. Monitoring
Logs go to Log Analytics through Application Insights (`APPLICATIONINSIGHTS_CONNECTION_STRING`
is injected as a Container Apps secret reference; ingestion is authenticated with the managed
identity). Useful queries:
```kusto
// Audit trail: every MCP request (method, tool, caller ids, duration, outcome)
AppTraces
| where Message == "mcp request"
| project TimeGenerated, Properties
| order by TimeGenerated desc

// Authentication / authorization / rate-limit events
AppTraces
| where Message in ("token rejected", "forbidden", "rate limited", "rejected unknown tool arguments")
| summarize count() by bin(TimeGenerated, 1h), Message

// Container restarts and probe failures
ContainerAppSystemLogs_CL
| where Reason_s in ("ContainerCreated", "ContainerTerminated", "ProbeFailed")
```
Field names depend on the logging schema at deployment time; verify them in the portal's
Logs blade before relying on them in alerts.

## 10. Cost
See [azure-costs.md](azure-costs.md). For this stage alone, at demo traffic:
- Container Apps consumption, scale to zero: **$0** inside the monthly free grant.
- Log Analytics: ≈ $2.30/GB; the 0.5 GB/day cap bounds the worst case at ≈ $35/month, and
  demo traffic is far below 1 GB/month (**≈ $0–2/month**).
- GHCR public image: **$0**. ACR Basic, if you choose it: a few $/month.
- Entra app registration and managed identity: **$0**.

## 11. Cleanup
```bash
az containerapp delete -g $RG -n solarpulse-mcp --yes       # just the app, or:
az group delete -n $RG --yes                                 # everything in the group (incl. Stage B data!)
az ad app delete --id <api-app-id>                           # the registration
```
Deleting resources is destructive — run these yourself, after checking the names.

## 12. Limitations
- Not deployed; real Entra tokens, the managed identity's ADLS access and App Insights ingestion
  are unverified until you deploy.
- The rate limit is in-memory per replica (≤ 2 replicas → at most 2× the configured rate).
  A shared limiter (Redis, API Management) would be needed for strict limits.
- No interactive OAuth for MCP clients (Entra has no dynamic client registration); clients
  pass a bearer token.
- Docker image not built in this environment (no Docker available); the Dockerfile is reviewed
  but untested.
