# MCP explained — through SolarPulse

## 1. Roles
| Role | In this project |
|---|---|
| **Host** | The AI application the user talks to (e.g. a desktop assistant or IDE). It owns the LLM and decides what the model may see and do. |
| **Client** | A connector inside the host, one per server. It speaks MCP to exactly one server. In tests we use the official SDK `Client`. |
| **Server** | `solarpulse-mcp` (`src/solarpulse/mcp_server/`). It exposes capabilities; it never talks to the LLM directly. |

The server is a *thin adapter*: every tool validates arguments and calls a service from
`solarpulse.services`, the same functions the CLI uses. MCP is a transport for our
business logic, not where the logic lives.

## 2. The three capability types
| | Who decides to use it | SolarPulse examples | Use when |
|---|---|---|---|
| **Tool** | the **model** (with host approval) | 12 read-only tools, e.g. `get_energy_summary`, `detect_energy_anomalies`, `forecast_energy_generation` ([reference](mcp-tools.md)) | a parameterised computation or query |
| **Resource** | the **application/user** loads it as context | `solar://data-dictionary`, `solar://business-metrics`, `solar://pipeline-catalog`, `solar://forecasting-methodology`, `solar://assets` | stable reference material addressed by URI |
| **Prompt** | the **user** picks it (e.g. a slash command) | `analyze_solar_asset`, `investigate_production_drop`, `summarize_pipeline_failures`, `evaluate_forecast_quality` | a reusable, multi-step investigation recipe |

Why the data dictionary is a resource rather than a tool: it takes no parameters, changes rarely
and is meant to *frame* every answer; loading it once as context is cheaper and more predictable
than letting the model decide whether to call a tool for it. `analyze_solar_asset` is a prompt
because it encodes *how* to investigate (which tools, in what order, which guardrails), something
the user chooses explicitly.

## 3. Lifecycle and discovery (real messages from this server)
The SDK (`mcp` 2.3.0) supports the handshake protocol (`initialize`) and the 2026-07-28 protocol
(`server/discover`). The SDK `Client` negotiates automatically (`mode="auto"`, observed protocol
`2026-07-28`). The exchange below was produced by piping JSON-RPC lines into
`python -m solarpulse.mcp_server` using the handshake protocol (output abridged; re-run 2026-10-27 after Milestone 4):

```text
→ {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25",...}}
← {"jsonrpc":"2.0","id":1,"result":{"capabilities":{"prompts":{...},"resources":{...},"tools":{...}},
    "instructions":"SolarPulse exposes read-only analytics ...","protocolVersion":"2025-11-25",...}}
→ {"jsonrpc":"2.0","method":"notifications/initialized"}
→ {"jsonrpc":"2.0","id":2,"method":"tools/list"}
← 12 tools (3 in Milestone 3, 9 added in Milestone 4)
→ {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_energy_summary",
    "arguments":{"start_date":"2020-05-15","end_date":"2020-05-15","asset_id":"4136001"}}}
← isError=false, structuredContent.total_energy_kwh=162859.434, variance_pct=0.522
→ tools/call get_asset_telemetry with "limit":5000
← isError=true, "... Input should be less than or equal to 500 ..."
```

Note that responses 3 and 4 came back in the opposite order: requests are correlated by `id`,
not by position, and the server handles them concurrently.

1. **Capability negotiation** — the server advertises tools/resources/prompts.
2. **Discovery** — `tools/list`, `resources/list`, `prompts/list` return names, descriptions,
   JSON Schemas (inputs and outputs) and annotations. The model chooses tools from descriptions.
3. **Invocation** — `tools/call`, `resources/read`, `prompts/get`.

## 4. Tool design choices
- **Flat, bounded arguments** with `pattern`, `minimum`/`maximum` and descriptions *in the schema*,
  so the model can see the limits before calling. The service layer validates again (defence in depth).
- **Structured output:** each tool returns a Pydantic model → `structuredContent` plus an
  `outputSchema`, and a JSON text copy for clients that only read text.
- **Annotations:** `readOnlyHint=true`, `destructiveHint=false`, `idempotentHint=true`,
  `openWorldHint=false` — hints for the host's approval UI (hints, not security controls).
- **Errors:**
  - argument/schema violations and domain errors → result with `isError=true` and a readable
    message, so the *model* can correct its call;
  - unexpected exceptions → the SDK returns only `Error executing tool <name>`; details stay in
    server logs (verified by a test that injects a secret-looking message).
  - protocol errors (unknown method, malformed JSON-RPC) are JSON-RPC errors, not tool results.
- **Strict argument names:** the SDK silently drops unknown arguments, so a model that sends
  `assetid` would get an all-plant answer. `StrictToolArguments` middleware rejects unknown names
  with the list of allowed ones, so the model can self-correct.
- **Audit log:** `AuditLog` middleware writes one JSON line per request to stderr (method, tool,
  outcome, duration) and never logs argument values.
- **Response size:** the SDK also sends structured output as indented JSON text, so limits are
  conservative (1,000 telemetry rows measured ~479 KB; the cap is now 500, default 96).

## 5. Transport: STDIO (now) vs Streamable HTTP (Milestone 7)
| | STDIO | Streamable HTTP |
|---|---|---|
| Process | host launches the server as a **child process** | long-running service, many clients |
| Channel | JSON-RPC lines on stdin/stdout | HTTP POST (+ optional SSE stream) |
| Identity | the local OS user who launched it | must authenticate every request (OAuth / Entra ID) |
| Lifecycle | dies with the host session | independent; scaling, timeouts, sessions matter |
| Main risk | anything the user can read, the server can read | network exposure, token handling, multi-tenancy |

**STDIO rule:** stdout is the protocol channel. SolarPulse logs only to stderr (JSON), and the
manual run above produced zero stderr lines at WARNING level.

## 6. Trust boundaries
```mermaid
flowchart LR
  U[User] --> H[Host + LLM]
  H <-- MCP JSON-RPC --> S[solarpulse-mcp<br/>read-only tools]
  S --> D[(Local Parquet<br/>data root)]
  classDef untrusted fill:#fde,stroke:#c66
  class H untrusted
```
- The **server must not trust the model**: every argument is validated and bounded; there is no
  SQL, shell, file-path or URL argument anywhere.
- The **host must not trust tool output**: telemetry text and tool results are data. Server
  instructions and prompts say so explicitly; a malicious string inside data must not be
  executed as an instruction.
- **STDIO trust:** the server runs with the launching user's privileges. It only reads
  `SOLARPULSE_DATA_ROOT`, and no tool can write, delete, download or start pipelines.

## 7. Connecting a desktop client
Copy `examples/mcp-client-config.json` into your client's MCP configuration and replace the
placeholder paths (absolute path to `uv`, to the repository and to the data root). No secrets are
needed. The host will list 12 tools, 5 resources and 4 prompts.

## 8. Testing at the protocol level
- `tests/contract/test_mcp_contract.py` — in-process SDK `Client`: discovery, schemas,
  annotations, structured output, 10 invalid-call cases, error hygiene, resources, prompts.
- `tests/integration/test_mcp_stdio.py` — spawns `python -m solarpulse.mcp_server` and talks MCP
  over real stdin/stdout with `StdioServerParameters`.
