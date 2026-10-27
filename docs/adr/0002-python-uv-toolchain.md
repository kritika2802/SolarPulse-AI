# ADR 0002: Python 3.12 managed by uv

- Status: accepted (2026-10-27)

## Context
Kaggle CLI 2.x needs Python 3.11+; system Python on the dev VM is 3.10. We want reproducible,
cross-platform locks without touching global Python.

## Decision
`requires-python = ">=3.12,<3.13"`, `.python-version = 3.12`, dependencies locked in `uv.lock`.
The Kaggle CLI is an optional extra (`uv sync --extra kaggle`) because only the explicit
download command needs it.

## Consequences
`uv sync --all-extras` reproduces the environment on macOS, Linux and CI. When the repository
folder is shared between macOS and a Linux VM, the VM uses `UV_PROJECT_ENVIRONMENT` outside the
repo so Linux binaries never land in the macOS `.venv`.
