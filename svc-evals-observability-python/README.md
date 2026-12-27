# svc-evals-observability-python — Evals Harness & OpenTelemetry Collector

## 1. What We Are Building & Why Python
Runs 16 golden evaluation cases across FinTech, Healthcare, DevOps, and E-Commerce with deterministic assertions and a Gemini LLM-as-a-Judge rubric (`faithfulness`, `groundedness`, `tool_accuracy`), plus an OpenTelemetry distributed waterfall trace API (`traceparent`). **Python** excels here for rapid rubric iteration, data analysis, and native `google-genai` support.

## 2. Architecture & Wire Flow
```text
POST /evals/run       --> 16 Golden Cases --> Deterministic + Gemini Rubric Scorer
GET  /telemetry/traces --> W3C traceparent --> Go ADK -> Python RAG -> Go MCP waterfall
```

## 3. Prerequisites & Configuration
- Python 3.12+ and `uv`, Port `8003`
- Optional `GOOGLE_API_KEY` for live Gemini LLM-as-a-Judge scoring.

## 4. Run Locally & Test
```bash
pytest -v
uvicorn app.main:app --reload --port 8003
curl -s -X POST http://localhost:8003/evals/run
curl -s http://localhost:8003/telemetry/traces
```

## 5. Engineering Gotchas & Production Trade-offs
- **LLM-as-a-Judge Variance**: Pair judge scores with deterministic schema/policy assertions to avoid silent regressions.
- **Cost Attribution**: Track token counts and estimated USD per trace span before scaling multi-agent loops.
