# Security review — Milestone 8 (2026-10-28)

Reviewer: project author with Claude as assistant. Scope: everything in this repository at
branch `feature/m8-portfolio`. Method: automated scanners (results below are actual runs) plus
a manual review against the threat model in [security.md](security.md).

## Automated scans

| Tool | Scope | Result |
|---|---|---|
| pip-audit 2.10.1 | all locked dependencies, all extras (`uv export`, 436 lines) | **No known vulnerabilities** |
| bandit 1.9.4 | `src/` (≈ 8,200 lines) | 14 initial findings → 6 fixed, 8 reviewed false positives annotated with `# nosec <id>`; now **0** |
| gitleaks 8.30.1 | full git history (15 commits) and working tree incl. ignored `data/` | **No leaks found** |
| git history | every path in every commit | no raw data files, `.env`, `kaggle.json` or tokens ever committed |
| actionlint 1.7.12 | `.github/workflows/ci.yml` | clean |
| ruff (incl. flake8-bandit `S` rules), mypy strict | `src/`, `tests/`, `scripts/` | clean |

All of these now run in CI on every push and pull request (except gitleaks and actionlint,
which were run locally — enable GitHub secret scanning / push protection on the repository).

## Findings

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | `assert` used for runtime checks (6 places, e.g. empty gold coverage, middleware binding). Python `-O` strips asserts, turning a clear error into a confusing one. | Low | **Fixed**: explicit exceptions (`DataNotAvailableError`, `InferenceError`, `RuntimeError`); new `GoldRepository.date_range()` |
| 1b | Ruff's assert rule (S101) was ignored project-wide, which is how finding 1 slipped in | Low | **Fixed**: S101 now ignored only under `tests/` |
| 2 | Bandit B608 "SQL injection" on DuckDB query builder | – | **False positive**: only module-level constant fragments are concatenated; every value is a bound `?` parameter (tested) |
| 3 | Bandit B105 "hardcoded password" on `"pass"` status labels and an empty placeholder | – | False positive, annotated |
| 4 | Bandit B404/B311 (`subprocess`, `random`) | – | Accepted: Kaggle CLI runs with a fixed argv list, no shell, timeout; `random` only generates labelled synthetic test data |
| 5 | uvicorn trusts `X-Forwarded-*` from any address (`forwarded_allow_ips="*"`) | Low | Accepted: required behind Container Apps ingress; the client IP is not used for any security decision (auth and rate limiting key on the token principal) |
| 6 | Rate limit is in memory, per replica | Low | Accepted and documented; ≤ 2 replicas. Use API Management or a shared store for strict limits |
| 7 | `/healthz` reveals the package version | Info | Accepted (version is public in the repository) |
| 8 | SDK schema-validation errors echo the rejected argument value back to the caller | Info | Accepted: the value came from that caller; no cross-tenant data |
| 9 | Bearer token stored in Claude Code's MCP config when using the header method | Low | Documented in remote-deployment.md: short-lived token, remove the entry after use |
| 10 | Container image not scanned; no SBOM | Low | Open: add an image scanner (e.g. Trivy) and `sbom: true` when publishing images |
| 11 | No branch protection configured (repository setting, not code) | Medium | Open, **your action**: require the `ci` checks on `main` and enable secret scanning + push protection |
| 12 | Azure controls (managed identity, Entra tokens, RBAC scope) untested live | Medium | Open until Stage D is deployed; verification steps in remote-deployment.md §7 |

## Manual review checklist
- [x] No secrets, keys or connection strings in code, docs, Bicep or examples (placeholders only)
- [x] MCP exposes no mutating, SQL, shell or filesystem tools; tool list asserted in tests
- [x] All tool inputs bounded (dates, row caps, identifiers by pattern); unknown arguments rejected
- [x] Errors to clients are sanitized; stack traces never returned
- [x] Logs exclude tokens and tool argument values (tested)
- [x] JWT: algorithm pinned to RS256, issuer + audience + expiry required, keys from tenant JWKS
- [x] Unauthenticated HTTP refused on non-loopback addresses unless explicitly overridden
- [x] Azure access is keyless (managed identity / DefaultAzureCredential); least-privilege roles
- [x] Container runs as non-root; image excludes data, `.env`, git metadata
- [x] CI: actions pinned to commit SHAs, `contents: read`, no secrets, credentials not persisted
- [x] Raw Kaggle data never committed; licence recorded in the catalog
