"""OpenTelemetry -> Azure Monitor (Application Insights), enabled only when configured.

* Enabled when ``APPLICATIONINSIGHTS_CONNECTION_STRING`` is set (Container Apps injects it from
  a secret reference) and the ``observability`` extra is installed.
* Ingestion is authenticated with the workload's managed identity (Entra) when
  ``SOLARPULSE_APPINSIGHTS_USE_MANAGED_IDENTITY=true``, so local authentication can be disabled
  on the Application Insights resource.
* Logs from the ``solarpulse`` logger tree (JSON audit lines, never argument values or tokens)
  and the MCP SDK's OpenTelemetry spans (one span per MCP request) are exported.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def configure_observability() -> bool:
    conn = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if not conn:
        return False
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
    except ImportError:
        logger.warning(
            "APPLICATIONINSIGHTS_CONNECTION_STRING set but 'observability' extra missing"
        )
        return False
    kwargs: dict[str, object] = {"connection_string": conn, "logger_name": "solarpulse"}
    if os.environ.get("SOLARPULSE_APPINSIGHTS_USE_MANAGED_IDENTITY", "").lower() == "true":
        from azure.identity import DefaultAzureCredential

        kwargs["credential"] = DefaultAzureCredential()
    configure_azure_monitor(**kwargs)
    logger.info("azure monitor telemetry enabled")
    return True
