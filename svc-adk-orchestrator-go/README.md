# svc-adk-orchestrator-go — Go Multi-Agent Orchestrator & Gateway

## 1. What We Are Building & Why Go
The central API gateway and multi-agent orchestrator coordinating `svc-rag-python` (Hybrid RAG) and `svc-mcp-go` (JSON-RPC 2.0 MCP Server) with SSE streaming and harness inspection (`/api/harness/inspect`, `/api/mcp/inspect`). **Go** excels here for concurrent agent fan-out, SSE streaming, and clean gateway reliability.

## 2. Wire Flow
```text
React Academy --SSE--> /api/chat
   -> Coordinator Agent (gemini-2.5-pro)
   -> RAG Researcher (svc-rag-python :8001)
   -> Policy & Action Agent (svc-mcp-go :8002, HITL gate for SEV1)
```

## 3. Run Locally & Test
```bash
go test -race -v ./...
go run ./cmd/orchestrator
```
