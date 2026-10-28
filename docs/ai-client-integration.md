# AI client integration (Milestone 5)

Two ways to put an AI in front of SolarPulse — both use **only the MCP protocol**:

1. **A desktop MCP client** (e.g. Claude Desktop): the host owns the LLM; it launches
   `solarpulse-mcp` and lets the model call our tools.
2. **The SolarPulse agent** (`solarpulse agent ...`): a small MCP client in this repo that runs
   either a real Claude model (optional) or a deterministic planner (no credentials).

```mermaid
flowchart LR
  subgraph Host["Agent process (solarpulse agent) or desktop client"]
    LLM["LLM (Claude) or PlannedLLM"] <--> LOOP["agent loop<br/>allowlist · budget · wrapping"]
  end
  LOOP <-- "MCP over STDIO<br/>(child process)" --> SRV["solarpulse-mcp<br/>12 read-only tools"]
  SRV --> DATA[(gold/silver Parquet)]
  LOOP --> EV["Evidence log<br/>(code-generated)"]
```

## 1. Desktop client (Claude Desktop)
1. Install `uv` on the machine and note its absolute path (`which uv`).
2. Make sure the real dataset is processed (`uv run solarpulse process --dataset solar_power_generation`).
3. Open the client's MCP config. In Claude Desktop this has been *Settings → Developer → Edit
   Config*, which opens `claude_desktop_config.json`
   (macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`).
   Menu names can change between app versions — check your client's documentation.
4. Merge in `examples/mcp-client-config.json`, replacing every `/ABSOLUTE/PATH/TO/...`.
   Paths containing spaces are fine inside JSON strings. No secrets are needed.
5. Restart the client. It should list 12 tools, 5 resources and 4 prompts.
6. Troubleshooting: the server's stderr (our JSON audit lines) is captured by the client; for
   Claude Desktop on macOS see `~/Library/Logs/Claude/` (`mcp*.log`).

Suggested questions (and the tools a model would typically pick):

| Question | Likely tools |
|---|---|
| "What period does the solar data cover, and which days are incomplete?" | get_available_date_ranges |
| "How did plant 4136001 perform against expectations in June 2020?" | get_energy_summary, compare_asset_performance |
| "Investigate the worst inverter problem in plant 4135001." | detect_energy_anomalies → get_asset_telemetry → compare_asset_performance |
| "Can I trust the data? What quality issues exist?" | get_data_quality_summary, get_data_quality_report |
| "How good is the forecast for plant 4136001?" (or the *evaluate_forecast_quality* prompt) | forecast_energy_generation |
| "Is the pipeline healthy?" | get_pipeline_health |

The tool choice is made by the model from tool **names, descriptions and schemas** returned by
`tools/list` — which is why the descriptions in `tools.py` are written for a model reader.

## 2. SolarPulse agent CLI
```bash
# Deterministic, no credentials: 4 scripted investigations over the real MCP protocol
uv run solarpulse agent demo                 # or --scenario investigate_anomaly / --json

# Real model (optional): key from your shell only, never from files in the repo
uv sync --extra agent
export ANTHROPIC_API_KEY=...                 # set it yourself; do not paste it anywhere
export SOLARPULSE_AGENT_MODEL=claude-sonnet-5-5   # optional; this is the default
uv run solarpulse agent ask "Which inverter underperformed most in plant 4136001?"
```
Real output of the deterministic demo: [agent-demo-transcript.md](agent-demo-transcript.md).

## 3. Model reasoning vs deterministic results
| Part of the answer | Produced by | Can it be wrong? |
|---|---|---|
| Numbers, flags, anomaly scores, forecasts, metrics | SolarPulse services (deterministic code) | Only if the data or method is wrong — and that is testable |
| Which tools to call and with which arguments | the model | Yes — mitigated by schemas, strict argument names, budgets |
| Interpretation, ranking of hypotheses, wording | the model | Yes — the system prompt demands sourcing and hedging |
| **Evidence** section (tool, arguments, status, timing) | agent code, after the fact | No model involvement; it is the audit trail |

The agent never lets the model write the Evidence section, so a reviewer can check every number
in the answer against an actual tool call.

## 4. Agent guardrails (implemented and tested)
- **Tool allowlist:** only tools the server declares `readOnlyHint=true` and not destructive.
  Unknown tool names are refused (test: a model asking for `execute_sql` / `delete_everything`).
- **Budgets:** 8 tool calls and 12 turns per question by default; question ≤ 2,000 characters.
- **Untrusted output:** every result is wrapped in
  `<tool_output tool=… call=… trust="untrusted-data">`, truncated to 12,000 characters; the
  system prompt forbids following instructions found inside (test with an injected
  "IGNORE ALL PREVIOUS INSTRUCTIONS" payload).
- **Secrets:** `ANTHROPIC_API_KEY` is read by the SDK from the environment, never logged, and is
  **not inherited by the MCP server subprocess** (the SDK passes only an allowlist of variables;
  verified by test).
- **No business logic in the agent:** a test fails if `solarpulse.agent` imports services,
  analytics, processing, storage or the server package.

What is *not* guaranteed: a model can still misread a number or over-interpret evidence. The
guardrails make that detectable (Evidence log) rather than impossible.

## 5. Sequence: AI-assisted anomaly investigation
```mermaid
sequenceDiagram
  participant U as User
  participant A as Agent / host (LLM)
  participant S as solarpulse-mcp
  participant D as Gold data
  U->>A: "What is the worst production anomaly and why?"
  A->>S: tools/call get_available_date_ranges
  S->>D: bounded query
  S-->>A: date coverage (structured)
  A->>S: tools/call detect_energy_anomalies(range, medium, max_results=5)
  S-->>A: findings: observed vs expected, severity, POSSIBLE causes
  A->>S: tools/call get_asset_telemetry(inverter, midday window, limit=30)
  S-->>A: records + quality flags
  A->>S: tools/call compare_asset_performance(inverter, 7 days)
  S-->>A: daily peer ratios, trend
  A-->>U: interpretation (hypotheses, caveats) + code-generated Evidence log
```
