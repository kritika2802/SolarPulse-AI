# SolarPulse MCP server (Streamable HTTP). Multi-stage, non-root, no data or secrets in the image.
# Build:  docker build -t solarpulse-mcp:local .
# Built and smoke-tested (healthz, MCP initialize, non-root) by the CI "infrastructure" job.

FROM ghcr.io/astral-sh/uv:0.13.4 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# Dependencies first (cached layer), then the project itself.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --extra http --extra azure --extra observability
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable --extra http --extra azure --extra observability

FROM python:3.12-slim-bookworm AS runtime
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SOLARPULSE_HTTP_HOST=0.0.0.0 \
    SOLARPULSE_HTTP_PORT=8000 \
    SOLARPULSE_CACHE_DIR=/tmp/solarpulse-cache \
    SOLARPULSE_LOG_FORMAT=json
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"
CMD ["solarpulse-mcp-http"]
