# AGENTS.md — GenAI-Driven Engineering Platform

This repository is the umbrella workspace for **Intro to GenAI-Driven Engineering for Software Engineers**.

## Sub-Modules (Independent Git-Ready Repos)

| Module | Language | Port | Responsibility |
| --- | --- | --- | --- |
| `web-academy/` | React + TypeScript + Vite + Tailwind | `5173` | Interactive infographic academy, offline demo engine, theme switcher, single-page PDF export |
| `svc-rag-python/` | Python 3.12+ (`uv`, FastAPI, `google-genai`) | `8001` | Structure-aware chunking, embeddings (`text-embedding-004`), hybrid BM25 + vector + RRF + reranking, Gemma/Gemini cascade router |
| `svc-mcp-go/` | Go 1.24+ (stdio + Streamable HTTP JSON-RPC 2.0) | `8002` | Spec-compliant MCP server exposing Tools (`check_escalation_policy`, `create_incident`, `query_service_telemetry`), Resources, and Prompts |
| `svc-adk-orchestrator-go/` | Go 1.24+ (`google.golang.org/adk/v2` architecture) | `8000` | Multi-agent orchestrator, SSE streaming gateway, HITL approval pause/resume, `/api/harness/inspect`, `/api/mcp/inspect` |
| `svc-evals-observability-python/` | Python 3.12+ (`uv`, FastAPI, `google-genai`) | `8003` | 16 golden eval cases, deterministic assertions + Gemini LLM-as-a-Judge, OpenTelemetry waterfall trace collector |

## Engineering Rules

1. **Google SDKs & Models Only**: Use `google-genai` / `google-adk` (Python) and `google.golang.org/genai` / `google.golang.org/adk/v2` (Go). Models: `gemini-2.5-pro`, `gemini-2.5-flash`, `gemma-3-4b-it`, `text-embedding-004`.
2. **Code-Level Guardrails Over Prompt-Only Rules**: `create_incident` must always validate the HMAC `policy_approval_token` and `idempotency_key` inside Go code.
3. **Offline-First Graceful Degradation**: When `GOOGLE_API_KEY` is unset, services run in deterministic mock mode with realistic outputs so developers can test the full wire protocol with zero external keys.
4. **Verification Before Done**: Always run `go test -race ./...`, `pytest`, and `npm run build` across affected modules.
