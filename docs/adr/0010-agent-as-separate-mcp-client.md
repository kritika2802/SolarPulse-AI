# ADR 0010: The AI agent is a separate MCP client process

- Status: accepted (2026-10-28)

## Decision
- `solarpulse.agent` launches `solarpulse-mcp` as a STDIO subprocess and uses only MCP; it
  never imports business logic (test-enforced).
- The LLM is behind a small `LLM` protocol: `AnthropicLLM` (optional extra, official SDK) and
  `PlannedLLM` (deterministic, used for the credential-free demo and tests).
- The agent loop owns the guardrails: read-only tool allowlist, call/turn budgets, result
  truncation, untrusted-data wrapping, and a code-generated Evidence log.

## Consequences
The same server serves desktop clients and our agent. The demo and CI need no API key. Swapping
model providers only means another `LLM` adapter.
