# svc-mcp-go — High-Concurrency MCP Server (Go)

## 1. What We Are Building & Why Go
A spec-compliant **Model Context Protocol (MCP)** server supporting both `stdio` and Streamable HTTP (`POST /mcp`) JSON-RPC 2.0 transports, implementing Tools (`check_escalation_policy`, `create_incident`, `query_service_telemetry`), Resources (`policy://escalation-matrix`, `catalog://services-topology`), and Prompts (`incident-triage-runbook`). **Go** excels here for low-latency RPC concurrency, single-binary distribution, and strict code-level guardrails.

## 2. Wire Flow
```text
ADK Orchestrator --JSON-RPC 2.0--> POST /mcp
  -> tools/call check_escalation_policy  (mints HMAC policy_approval_token)
  -> tools/call create_incident          (validates token + idempotency_key in Go code)
  -> resources/read policy://escalation-matrix
  -> prompts/get incident-triage-runbook
```

## 3. Prerequisites & Configuration
- Go 1.24+, Port `8002`, Env var `MCP_HMAC_SECRET`.

## 4. Run Locally & Test
```bash
go test -race -v ./...
go run ./cmd/mcp-server --transport=http --port=8002
```

## 5. Engineering Gotchas & Production Trade-offs
- **Never trust prompt-only safety**: Enforce HMAC token checks and idempotency keys inside Go handlers.
- **Mutex Scope**: Keep lock critical sections minimal around the idempotency map; back it with PostgreSQL/Redis in production.
