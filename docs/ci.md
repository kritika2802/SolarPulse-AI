# Continuous integration

Workflow: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml). Runs on pushes to `main`,
on every pull request and on demand. It is **offline**: no cloud login, no secrets, nothing
deployed or published.

| Job | What it proves |
|---|---|
| **lint** | `uv.lock` matches `pyproject.toml`; ruff lint + format; mypy strict |
| **test** | full pytest suite on synthetic fixtures incl. PySpark parity (Java 17), remote HTTP + Entra tests with locally signed tokens; then an end-to-end run: generate synthetic data → ingest → process (quality gate) → agent demo over the real MCP STDIO protocol, asserting no tool errors |
| **security** | pip-audit on every locked dependency; bandit on `src/` (fails on any unannotated finding) |
| **infrastructure** | Bicep 0.48.1 compiles; shell syntax; Docker image builds (not pushed), runs as non-root, answers `/healthz` and an MCP `initialize` |

Live-service tests (`network`, `azure`, `kaggle`, `llm` markers) are excluded; they also skip
themselves when credentials are absent.

## Supply-chain hygiene
- Third-party actions are pinned to full commit SHAs (tag in a comment); Dependabot proposes
  updates weekly ([`.github/dependabot.yml`](../.github/dependabot.yml)) for uv, actions and the
  Docker base images.
- `permissions: contents: read`; `persist-credentials: false` on checkout.
- Tool versions pinned: uv 0.13.4, Python 3.12, pip-audit 2.10.1, bandit 1.9.4, Bicep 0.48.1.

## Running the same checks locally
```bash
uv lock --check && uv sync --frozen --all-extras
uv run ruff check src tests scripts && uv run ruff format --check src tests scripts && uv run mypy src
uv run pytest -m "not network and not azure and not kaggle and not llm"
uv export --frozen --all-extras --no-hashes --no-emit-project -q > /tmp/req.txt
uvx --from pip-audit==2.10.1 pip-audit -r /tmp/req.txt --disable-pip --no-deps
uvx bandit==1.9.4 -r src -q
```

## Recommended repository settings (your action on GitHub)
- Branch protection on `main`: require the four `ci` jobs, require a PR.
- Enable secret scanning and push protection; enable Dependabot alerts.
- The README badge points at `kritika2802/SolarPulse-AI`; it shows "no status" until the first run on `main`.

## Status
The workflow has been validated with actionlint 1.7.12 and its end-to-end checker script was
run locally against real demo output. It has **not run on GitHub yet** — it will on your first
push of this branch.
