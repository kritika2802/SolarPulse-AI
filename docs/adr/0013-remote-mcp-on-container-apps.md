# ADR 0013: Remote MCP server on Container Apps with Entra ID tokens

- Status: accepted (2026-10-28)

## Context
The MCP server must be reachable by remote AI clients without weakening the read-only,
least-privilege design, and without always-on cost.

## Decision
- **Transport:** MCP Streamable HTTP in **stateless, JSON-response** mode from the official SDK,
  so any replica can serve any request and the app can scale to zero.
- **Hosting:** Azure Container Apps (consumption). AKS is not justified for one stateless
  container; App Service has no scale-to-zero on cheap tiers.
- **AuthN:** the server is an OAuth 2.0 *resource server*. It validates Microsoft Entra v2
  access tokens itself (PyJWT + tenant JWKS; RS256, issuer, audience, expiry) and publishes
  RFC 9728 protected-resource metadata. It never issues tokens and holds no client secret.
- **AuthZ:** Entra **app roles** (`SolarPulse.Read`, `SolarPulse.Operate`) checked in MCP
  middleware per tool, resource and prompt; `tools/list` is filtered per caller.
- **Azure access:** a user-assigned managed identity with Storage Blob Data Reader on the one
  container and Monitoring Metrics Publisher on App Insights. No keys anywhere.
- **IaC:** Bicep, deployed manually after `what-if`. Image in GHCR (public) to avoid a registry bill.

## Alternatives considered
- Container Apps built-in authentication (Easy Auth): simpler, but couples authorization to
  the platform and cannot express per-tool roles; local tests would not cover it.
- API keys: easy, but shared secrets with no identity, rotation burden, and no roles.
- API Management in front: better rate limiting and WAF, but adds a paid always-on component.

## Consequences
Auth and authorization are fully testable locally with self-signed tokens. Clients must
obtain an Entra token (az CLI, managed identity); interactive OAuth from MCP clients is not
available. Rate limiting is per replica.
