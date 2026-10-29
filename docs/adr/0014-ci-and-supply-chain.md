# ADR 0014: Offline CI with pinned actions and dependency auditing

- Status: accepted (2026-10-28)

## Context
The project must show that every claim in the README is reproducible, without giving CI any
cloud credentials (the brief forbids silent or automatic billable operations).

## Decision
- GitHub Actions, four jobs (lint, test, security, infrastructure), all offline.
- Tests run on labelled synthetic data; an end-to-end job exercises pipeline → MCP → agent.
- The container image is built and smoke-tested in CI but not pushed; publishing remains a
  manual, reviewed step (remote-deployment.md).
- Actions pinned to commit SHAs; minimal token permissions; Dependabot for updates.
- pip-audit and bandit gate merges; gitleaks/secret scanning via GitHub settings.

## Alternatives considered
- Deploying from CI with OIDC federation to Azure: natural next step, but it would create
  billable resources on push — deferred until the owner opts in.
- CodeQL: useful, but bandit + ruff `S` rules cover this Python codebase at lower noise; can be
  added for free on public repositories.

## Consequences
CI cannot catch problems that only appear against live Azure services; those remain listed
as unverified in the README.
