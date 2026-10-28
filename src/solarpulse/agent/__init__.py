"""AI client integration: an MCP *client* that lets an LLM (or a deterministic planner) use the
SolarPulse MCP server.

Separation rule: this package talks to analytics ONLY through the MCP protocol. It must never
import ``solarpulse.services`` or ``solarpulse.analytics`` (enforced by a test).
"""
