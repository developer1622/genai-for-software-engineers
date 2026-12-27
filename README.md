# Intro to GenAI-Driven Engineering for Software Engineers

A polyglot Go, Python, and React multi-repo platform teaching production GenAI engineering from first principles to modern agentic harnesses.

## Repository Map & Ports

| Module | Language | Port | Purpose |
| --- | --- | --- | --- |
| [`web-academy/`](./web-academy/README.md) | React + TypeScript + Tailwind | `5173` | Interactive infographics, theme switcher, offline demo engine, single-page PDF export |
| [`svc-rag-python/`](./svc-rag-python/README.md) | Python 3.12+ (`uv`, FastAPI, `google-genai`) | `8001` | Hybrid RAG (BM25 + dense cosine + RRF), chunking, Gemma/Gemini cascade router |
| [`svc-mcp-go/`](./svc-mcp-go/README.md) | Go 1.24+ | `8002` | Spec-compliant MCP Server (`stdio` + Streamable HTTP JSON-RPC 2.0) |
| [`svc-adk-orchestrator-go/`](./svc-adk-orchestrator-go/README.md) | Go 1.24+ | `8000` | Multi-agent orchestrator, SSE streaming, `/api/harness/inspect`, `/api/mcp/inspect` |
| [`svc-evals-observability-python/`](./svc-evals-observability-python/README.md) | Python 3.12+ (`uv`, FastAPI) | `8003` | 16 golden eval cases, rubric/LLM-as-a-Judge scorer, OTel waterfall traces |

## Quickstart

```bash
# Run all Go race tests, Python pytest suites, and React production build
make test-all

# Start the interactive web academy locally
cd web-academy && npm install && npm run dev

# Or run the full stack via Docker Compose
make docker-up
```
