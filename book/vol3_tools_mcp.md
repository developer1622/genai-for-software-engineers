# GenAI Engineering for Backend Engineers: Volume 3: Tools, Function Calling, and the Model Context Protocol (MCP)

**Target Audience:** Backend, Platform, SRE, and Security Engineers  
**Format:** A4 Technical Reference & Architecture Guide  
**Reference Services:** `svc-mcp-go` (`:8002`), `svc-adk-orchestrator-go` (`:8000`), `.mcp.json`  

---

## Chapter Overview

Volumes 1 and 2 treated the LLM as a read-only text processor: assemble context, send an HTTPS payload, and stream tokens back. That pattern answers questions and summarizes logs, but it cannot query live telemetry, read an escalation matrix, or open an incident.

Volume 3 crosses the boundary from **passive generation** to **state-mutating execution**.

For a backend engineer, one invariant governs everything in this volume:

> **The Model Never Executes Code.**  
> An LLM is a stateless token predictor behind an HTTPS API. It cannot open a TCP socket, query Postgres, or invoke a Go function. It emits **structured JSON** asking *your host process* to run a named operation with specific arguments. Your host and backend servers retain 100% of execution authority, network access, and security enforcement.

> NOTE: **Platform grounding:** Every wire trace and Go snippet in this volume comes directly from this repository, `svc-mcp-go/internal/mcp/server.go`, `svc-mcp-go/cmd/mcp-server/main.go`, `svc-mcp-go/internal/mcp/server_test.go`, `svc-adk-orchestrator-go/internal/agents/graph.go`, and `.mcp.json`.

### Chapter Roadmap

1. **Function vs. Tool vs. MCP:** Separating local business logic, schema-wrapped prompt declarations, and the wire protocol decoupling tool producers from AI hosts.
2. **How Models Know Tools Exist:** Runtime in-context schema injection and training-time post-training plus constrained decoding.
3. **End-to-End Wire Traces:** Byte-for-byte HTTP + JSON-RPC 2.0 traces across `svc-adk-orchestrator-go`, Gemini, and `svc-mcp-go`.
4. **MCP Transports:** Process isolation, framing, scaling, and security trade-offs between `stdio` and Streamable HTTP.
5. **MCP's Three Primitives:** Separating **Tools** (model-controlled), **Resources** (app-controlled), and **Prompts** (user-controlled).
6. **Code-Level Guardrails:** Enforcing **HMAC capability tokens**, **`idempotency_key` deduplication**, and **Human-in-the-Loop (HITL)** gates in Go.

---

## 1. Function vs. Tool vs. MCP: The Three-Layer Mental Model

Most GenAI tooling confusion stems from collapsing three separate architectural layers into the word "tool." Backend engineers never confuse a service method, its OpenAPI spec, and the HTTP/gRPC transport exposing it. Keep those boundaries identical here.

### Layer 1: The Function (Deterministic Business Logic)

A **Function** is plain Go, Python, or TypeScript code inside your process. It accepts typed inputs, enforces invariants, mutates state or calls downstream services, and returns a value or error. It has zero awareness of prompts or LLMs. You test it deterministically with `go test -race ./...` with no API keys.

### Layer 2: The Tool (Function + JSON Schema Contract)

A **Tool** is a **Function paired with a machine-readable contract**, `name`, `description`, and JSON Schema `parameters`, injected into the LLM's inference payload. The backend analogy is an **HTTP handler paired with an OpenAPI 3.1 schema**. When the model wants that operation executed, it emits a structured `functionCall` JSON object (`{"name": "query_service_telemetry", "arguments": {"service": "payments-ledger"}}`), which your host process dispatches to Layer 1.

### Layer 3: MCP (The Wire Standard)

With $M$ AI hosts (`agy`, Claude Code, VS Code Copilot, `svc-adk-orchestrator-go`) and $N$ backend systems (PagerDuty, Postgres, Jira, Kubernetes), embedding vendor-specific Layer 2 wrappers inside every host creates an **$M \times N$ integration matrix**.

**MCP (Model Context Protocol)** collapses that matrix to $M + N$, just like **POSIX syscalls**, **LSP**, or **USB-C**, by defining a standard **JSON-RPC 2.0 wire protocol** between an **MCP Client** (in the host) and an **MCP Server** (over `stdio` or Streamable HTTP).

```text
BEFORE MCP (M x N Integration Tangle)          WITH MCP (M + N Standard Contract)
======================================          ==================================

+------------+      custom       +----------+   +------------+
|  agy CLI   |------------------>| Postgres |   |  agy CLI   |---+
+------------+ \   /             +----------+   +------------+   |
                \ /                                              |  JSON-RPC 2.0
+------------+   X               +----------+   +------------+   |  (stdio / HTTP)   +------------+
| Go ADK App |------------------>| PagerDuty|   | Go ADK App |---+------------------>| svc-mcp-go |
+------------+ / \               +----------+   +------------+   |                   |   (:8002)  |
              /   \                                              |                   +------------+
+------------+     custom        +----------+   +------------+   |                     |        |
|  IDE Chat  |------------------>|   Jira   |   |  IDE Chat  |---+                     v        v
+------------+                   +----------+   +------------+                    [Tools]  [Resources]
```

### Three-Layer Comparison

| Dimension | Function | Tool | MCP (Model Context Protocol) |
| :--- | :--- | :--- | :--- |
| **Definition** | Plain Go/Python business logic | Function + JSON Schema (`name`, `description`, `parameters`) | JSON-RPC 2.0 protocol (`stdio` or Streamable HTTP) |
| **Backend Analogy** | Service method / DB repository | HTTP route + OpenAPI spec | gRPC / LSP / POSIX syscall boundary |
| **Coupling** | Compiled in-process | Coupled to one vendor SDK payload | Decoupled across process or network boundaries |
| **Discovery** | Compile-time symbol resolution | Static array in `GenerateContentConfig` | Dynamic runtime RPC (`tools/list`, `resources/read`) |
| **Security Boundary** | In-process memory | Host process permissions | OS user sandbox (`stdio`) or IAM/mTLS/HMAC (`POST /mcp`) |
| **Failure Mode** | Panic or Go `error` | Malformed args or host dispatch failure | JSON-RPC error codes (`-32601`, `-32602`, `-32011`) |

> CAVEAT: **MCP is a wire contract, not a security architecture.** Exposing an unsafe endpoint over MCP does not add auth, rate limits, or idempotency. If your MCP server exposes `drop_table` without code-level guards, a prompt-injected client can invoke it cleanly over JSON-RPC 2.0.

---

## 2. How Models Actually Know Tools Exist

Registering a tool does not upload your schema to Google or Anthropic or modify model weights. LLM inference endpoints are **stateless**. A model discovers and invokes your tools through two mechanisms: **runtime in-context learning** and **training-time post-training**.

### Mechanism 1: Runtime In-Context Learning (Schema Injection)

On **every HTTPS inference call**, your host application serializes all active tool schemas into the request payload alongside the system prompt and conversation history. The provider's serving stack renders those schemas into tokens inside the context window, and the transformer attends to `name`, `description`, and `parameters` just like any other text.

Three operational rules follow directly from this:

1. **Tool schemas consume input tokens on every turn.** Forty tools at ~200 tokens each add **8,000 input tokens per round-trip**. Over a 6-step loop, that is 48,000 tokens of fixed overhead, increasing both billing and Time-To-First-Token (TTFT).
2. **Descriptions act as executable routing rules.** Vague descriptions (`"Handles incidents"`) degrade tool selection. Precise descriptions (`"Evaluates severity policy and mints HMAC policy_approval_token"`) steer attention reliably.
3. **Too many tools dilute accuracy.** Once a prompt carries dozens of overlapping schemas, selection errors climb. Production harnesses use **progressive disclosure** (`.claude/skills/incident-triage/SKILL.md`) or semantic pre-filtering to inject only domain-relevant tools.

### Mechanism 2: Post-Training and Constrained Decoding

If schemas are just text in context, why does the model emit machine-parseable JSON instead of English prose?

1. **Post-Training (SFT + RL):** During post-training, models are fine-tuned with Supervised Fine-Tuning (SFT) and Reinforcement Learning (RL) on millions of multi-turn trajectories using special tool-call control tokens. The model learns a behavioral policy: when an intent requires external data or action, emit a structured `functionCall` and stop generating until the host supplies a `functionResponse`.
2. **Constrained Decoding (FSM/CFG Token Masking):** Modern inference engines compile your JSON Schema into a Finite State Machine (FSM) or Context-Free Grammar (CFG). At each decoding step, invalid JSON tokens or out-of-enum values have their logits masked to $-\infty$, guaranteeing syntactic schema conformance.

```text
+-----------------------------------------------------------------------------+
|                    SINGLE MODEL INFERENCE TURN (STATELESS)                  |
+-----------------------------------------------------------------------------+
|                                                                             |
|  1. Host HTTPS POST                                                         |
|     [System Prompt] + [Tool JSON Schemas] + [Conversation History + Query]  |
|            |                                                                |
|            v                                                                |
|  2. Forward Pass (In-Context Learning)                                      |
|     Self-attention maps user intent ("SEV1 payments latency")               |
|     to tool description ("Evaluates severity policy and mints HMAC...")     |
|            |                                                                |
|            v                                                                |
|  3. Post-Trained Policy + Constrained Decoding (FSM Mask)                   |
|     Emits tool-call tokens + schema-valid JSON arguments                    |
|            |                                                                |
|            v                                                                |
|  4. HTTP Response to Host (finishReason: "STOP" with functionCall)          |
|     {"name": "check_escalation_policy", "args": {"service": "...", ...}}    |
|                                                                             |
+-----------------------------------------------------------------------------+
|  Model execution STOPS here. Host executes MCP RPC, appends                 |
|  functionResponse to history, and issues a NEW HTTPS inference request.     |
+-----------------------------------------------------------------------------+
```

> WARNING: **Syntactic validity is not semantic safety.** Constrained decoding guarantees `severity` matches `"SEV1"|"SEV2"|"SEV3"`. It does **not** stop the model from guessing a fake `policy_approval_token`, skipping a prerequisite check, or obeying prompt injection inside a log line. Enforce invariants in Go/Python, never in schemas or prompts alone.

---

## 3. Complete End-to-End HTTP + JSON-RPC 2.0 Wire Traces

Let us trace a real triage request end-to-end across `svc-adk-orchestrator-go` (`:8000`), Gemini (`gemini-2.5-pro`), and `svc-mcp-go` (`:8002`):

> *"Payments settlement p99 latency hit 620ms on payments-ledger. Check telemetry, verify policy, and open a SEV1 incident."*

### Full Multi-Hop Sequence

```text
SRE / UI          Orchestrator (:8000)         Gemini API               svc-mcp-go (:8002)
   |                       |                       |                             |
   |-- GET /api/chat?q=...>|                       |                             |
   |                       |-- POST /mcp (tools/list) -------------------------->|
   |                       |<-- 200 OK {3 tools} --------------------------------|
   |                       |-- POST /mcp (resources/read policy://...) --------->|
   |                       |<-- 200 OK {SEV1: HITL + VP Eng + 5m SLA} -----------|
   |                       |                       |                             |
   |                       |-- HTTPS generateContent (Schemas + Prompt) -------->|
   |                       |<-- functionCall: check_escalation_policy -----------|
   |                       |-- POST /mcp (tools/call check_escalation_policy) -->|
   |                       |<-- 200 OK {requires_hitl: true, token: "pol_..."} --|
   |                       |                       |                             |
   |<== SSE: HITL Pause ===|  (Code-level gate blocks SEV1 create_incident)      |
   |-- POST /approve ----->|                                                     |
   |                       |-- POST /mcp (tools/call create_incident + token) -->|
   |                       |<-- 200 OK {deduplicated: false, INC-1001} ----------|
   |                       |                       |                             |
   |                       |-- HTTPS generateContent (+ INC-1001 obs) ---------->|
   |                       |<-- Final grounded summary --------------------------|
   |<== SSE: Final Answer =|                       |                             |
```

### Hop 1: Capability Discovery (`tools/list`)

The orchestrator discovers available tools from `svc-mcp-go` over Streamable HTTP (`POST /mcp`):

```http
POST /mcp HTTP/1.1
Host: localhost:8002
Content-Type: application/json
Accept: application/json, text/event-stream
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01

{"jsonrpc":"2.0","id":1,"method":"tools/list"}
```

**Response (`svc-mcp-go/internal/mcp/server.go`):**
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "tools": [
      {"name": "check_escalation_policy", "description": "Evaluates severity policy and mints HMAC policy_approval_token"},
      {"name": "create_incident", "description": "Enforces idempotency_key deduplication and validates HMAC policy_approval_token"},
      {"name": "query_service_telemetry", "description": "Returns simulated latency and error metrics"}
    ]
  }
}
```

### Hop 2: Context Assembly (`resources/read` & `prompts/get`)

Before calling Gemini, the host fetches the read-only escalation matrix (`resources/read`) and expands the operator runbook (`prompts/get`):

```json
// Request 2 (resources/read)
{"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "policy://escalation-matrix"}}

// Response 2
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "uri": "policy://escalation-matrix",
    "contents": {
      "SEV1": "HITL + VP Engineering + 5m SLA",
      "SEV2": "On-Call Lead + 15m SLA",
      "SEV3": "Slack ticket + next business day"
    }
  }
}

// Request 3 (prompts/get)
{"jsonrpc": "2.0", "id": 3, "method": "prompts/get", "params": {"name": "incident-triage-runbook", "arguments": {"service": "payments-ledger", "severity": "SEV1"}}}

// Response 3
{
  "jsonrpc": "2.0",
  "id": 3,
  "result": {
    "name": "incident-triage-runbook",
    "prompt": "Triage SEV1 incident on payments-ledger: 1) Check telemetry 2) Search hybrid RAG 3) Mint policy token 4) Enforce HITL if SEV1."
  }
}
```

### Hop 3: Model Inference #1 (`Orchestrator -> Gemini`)

The host serializes the prompt, retrieved policy, and tool declarations into Gemini's `generateContent` endpoint:

```http
POST /v1beta/models/gemini-2.5-pro:generateContent HTTP/1.1
Host: generativelanguage.googleapis.com
Content-Type: application/json
x-goog-api-key: <REDACTED>

{
  "systemInstruction": {
    "parts": [{"text": "Triage SEV1 incident on payments-ledger: 1) Check telemetry 2) Search hybrid RAG 3) Mint policy token 4) Enforce HITL if SEV1."}]
  },
  "tools": [{
    "functionDeclarations": [
      {
        "name": "check_escalation_policy",
        "description": "Evaluates severity policy and mints HMAC policy_approval_token",
        "parameters": {
          "type": "OBJECT",
          "properties": {
            "service": {"type": "STRING"},
            "severity": {"type": "STRING", "enum": ["SEV1", "SEV2", "SEV3"]}
          },
          "required": ["service", "severity"]
        }
      },
      {
        "name": "create_incident",
        "description": "Enforces idempotency_key deduplication and validates HMAC policy_approval_token",
        "parameters": {
          "type": "OBJECT",
          "properties": {
            "service": {"type": "STRING"},
            "severity": {"type": "STRING"},
            "idempotency_key": {"type": "STRING"},
            "policy_approval_token": {"type": "STRING"}
          },
          "required": ["service", "severity", "idempotency_key", "policy_approval_token"]
        }
      }
    ]
  }],
  "contents": [{
    "role": "user",
    "parts": [{"text": "Payments settlement p99 latency hit 620ms on payments-ledger. Verify policy and open a SEV1 incident."}]
  }]
}
```

**Gemini Response:**
```json
{
  "candidates": [{
    "content": {
      "role": "model",
      "parts": [{
        "functionCall": {
          "name": "check_escalation_policy",
          "args": {"service": "payments-ledger", "severity": "SEV1"}
        }
      }]
    },
    "finishReason": "STOP"
  }]
}
```

### Hop 4: Policy Tool Execution (`tools/call check_escalation_policy`)

The orchestrator translates `functionCall` into JSON-RPC 2.0 `tools/call`:

```json
// Request 4
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "tools/call",
  "params": {
    "name": "check_escalation_policy",
    "arguments": {"service": "payments-ledger", "severity": "SEV1"}
  }
}

// Response 4
{
  "jsonrpc": "2.0",
  "id": 4,
  "result": {
    "service": "payments-ledger",
    "severity": "SEV1",
    "requires_hitl": true,
    "policy_approval_token": "pol_8f3a91c04e7b2d19a5c60e12"
  }
}
```

### Hop 5: Mutating Call, Deduplication Replay, and Policy Rejection

Once the human operator clears the HITL gate, the orchestrator dispatches `create_incident`. Here are all three outcomes on the wire:

```json
// Request 5 (Fresh Creation)
{
  "jsonrpc": "2.0",
  "id": 5,
  "method": "tools/call",
  "params": {
    "name": "create_incident",
    "arguments": {
      "service": "payments-ledger",
      "severity": "SEV1",
      "idempotency_key": "req-001",
      "policy_approval_token": "pol_8f3a91c04e7b2d19a5c60e12"
    }
  }
}

// Response 5 (First execution: deduplicated = false)
{
  "jsonrpc": "2.0",
  "id": 5,
  "result": {
    "deduplicated": false,
    "incident": {
      "incident_id": "INC-1001",
      "service": "payments-ledger",
      "severity": "SEV1",
      "idempotency_key": "req-001",
      "status": "open"
    }
  }
}

// Response 6 (Retry/Replay with id: 6, same idempotency_key: deduplicated = true)
{
  "jsonrpc": "2.0",
  "id": 6,
  "result": {
    "deduplicated": true,
    "incident": {
      "incident_id": "INC-1001",
      "service": "payments-ledger",
      "severity": "SEV1",
      "idempotency_key": "req-001",
      "status": "open"
    }
  }
}

// Response 7 (Skipped check_escalation_policy or forged token -> rejected in Go)
{
  "jsonrpc": "2.0",
  "id": 7,
  "error": {
    "code": -32011,
    "message": "invalid or missing HMAC policy_approval_token"
  }
}
```

> NOTE: **The host mediates every hop.** Gemini never connects to `svc-mcp-go`. Because `svc-adk-orchestrator-go` sits in the middle, it is the natural place to propagate `traceparent`, enforce HTTP timeouts, scrub PII, and pause for HITL approval.

---

## 4. MCP Transports: `stdio` vs. Streamable HTTP

JSON-RPC 2.0 defines the message envelope, not the byte transport. MCP standardizes two transports, both implemented in `svc-mcp-go/cmd/mcp-server/main.go` and configured in `.mcp.json`:

```json
{
  "mcpServers": {
    "genai-incident-mcp": {
      "command": "go",
      "args": ["run", "./cmd/mcp-server", "--transport=stdio"],
      "cwd": "./svc-mcp-go",
      "env": { "MCP_HMAC_SECRET": "dev-local-hmac-secret-change-in-prod" }
    },
    "genai-incident-mcp-http": {
      "url": "http://localhost:8002/mcp",
      "transport": "streamable-http"
    }
  }
}
```

### Transport 1: `stdio` (Local Child Process over OS Pipes)

In `stdio` mode, the host spawns the MCP server via `fork`/`execve`, writing newline-delimited JSON-RPC messages to `stdin` (FD 0) and reading responses from `stdout` (FD 1). Logs go strictly to `stderr` (FD 2).

From `svc-mcp-go/cmd/mcp-server/main.go`:

```go
if *transport == "stdio" {
	scanner := bufio.NewScanner(os.Stdin)
	for scanner.Scan() {
		var req mcp.JSONRPCRequest
		if err := json.Unmarshal(scanner.Bytes(), &req); err != nil {
			continue
		}
		resp := srv.HandleRequest(req)
		b, _ := json.Marshal(resp)
		fmt.Println(string(b))
	}
	return
}
```

**Operational trade-offs:** `stdio` eliminates TCP ports, TLS certs, and network auth for local CLI coding agents, and couples child teardown directly to host exit. However, it cannot be shared across containers or scaled horizontally.

> DANGER: **Never write logs to `stdout` in a `stdio` MCP server.** Any stray `fmt.Println("debug")` corrupts JSON-RPC framing on FD 1; always direct loggers to `os.Stderr`. Also note `bufio.NewScanner` defaults to a **64 KB** token limit (`bufio.MaxScanTokenSize`). For large payloads over `stdio`, increase the buffer via `scanner.Buffer(...)` or use `json.NewDecoder(os.Stdin)`.

### Transport 2: Streamable HTTP (Remote Network Services)

The legacy 2024-11-05 HTTP+SSE transport split traffic across two endpoints (`GET /sse` for server events + `POST /message?sessionId=...` for client calls), breaking stateless load balancers and serverless runtimes like Cloud Run when `POST` hit a different replica than `GET`.

**Streamable HTTP** (MCP 2025-03-26+) unifies traffic onto a single endpoint (`/mcp`):
- **Standard RPC:** Client sends `POST /mcp` with `Accept: application/json, text/event-stream`. Fast calls return `HTTP 200 OK` with `Content-Type: application/json`.
- **Optional Streaming Upgrade:** Long-running tool calls can upgrade the same `POST /mcp` response to `Content-Type: text/event-stream` to emit progress notifications before sending the final JSON-RPC result.
- **Optional Sessions:** Stateful servers may return an `Mcp-Session-Id` header, which clients echo on subsequent `POST /mcp`, `GET /mcp` (unsolicited notifications), and `DELETE /mcp` calls.

From `svc-mcp-go/cmd/mcp-server/main.go`:

```go
http.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]string{"status": "ok", "service": "svc-mcp-go"})
})
http.HandleFunc("/mcp", func(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	var req mcp.JSONRPCRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		w.WriteHeader(http.StatusBadRequest)
		_ = json.NewEncoder(w).Encode(map[string]string{"error": "invalid json-rpc request"})
		return
	}
	_ = json.NewEncoder(w).Encode(srv.HandleRequest(req))
})
```

```text
stdio TRANSPORT (Local Process)                 STREAMABLE HTTP TRANSPORT (Network Service)
================================                 ===========================================
+-------------------+                            +-------------------+
| Host (agy / IDE)  |                            | ADK Orchestrator  |
+-------------------+                            +-------------------+
   |            ^                                          | POST /mcp (JSON-RPC 2.0)
   | stdin      | stdout (JSON-RPC lines)                  | Authorization + traceparent
   v            |                                          v
+-------------------+                            +-------------------+
| svc-mcp-go        |                            | LB / Cloud Run    |
| --transport=stdio |                            |   IAM / mTLS      |
+-------------------+                            +-------------------+
   |                                                       |
   +--> stderr (FD 2) -> Host logs                         v
                                                 +-------------------+
                                                 | svc-mcp-go (:8002)|
                                                 +-------------------+
```

### Transport Comparison

| Dimension | `stdio` | Legacy HTTP + SSE | Streamable HTTP (Current) |
| :--- | :--- | :--- | :--- |
| **Process Model** | 1:1 child subprocess per host | Long-lived stateful server | Stateless-friendly microservice / Cloud Run |
| **Wire Framing** | Newline-delimited JSON on pipes | Split `GET /sse` + `POST /message` | Unified `POST /mcp` (`JSON` or `SSE` upgrade) |
| **Load Balancing** | N/A (local OS pipes) | Requires sticky sessions | Standard L7 HTTP; optional `Mcp-Session-Id` |
| **Auth Boundary** | OS UID/GID + inherited `env` | Bearer/cookies across 2 endpoints | OAuth 2.1 Bearer, Cloud Run IAM, mTLS |
| **Tracing** | Host captures `stderr` | Split spans across sockets | W3C `traceparent` per HTTP request |

> DANGER: **Validate `Origin` and bind `127.0.0.1` on local HTTP MCP servers.** A malicious browser tab can issue cross-origin `POST http://localhost:8002/mcp` requests or exploit DNS rebinding against an unauthenticated localhost MCP server. Reject untrusted `Origin` headers with `403 Forbidden`, bind `127.0.0.1` locally, and enforce IAM/Bearer auth in shared deployments.

---

## 5. MCP's Three Primitives: Tools, Resources, and Prompts

MCP is not just remote function calling. It separates three primitives by **who controls invocation**:

```text
+-----------------------------------------------------------------------------+
|                        MCP CONTROL PLANE SEPARATION                         |
+-----------------------------------------------------------------------------+
|  1. TOOLS (Model-Controlled)       -> LLM emits functionCall -> tools/call  |
|  2. RESOURCES (App-Controlled)     -> Host reads URI deterministically       |
|  3. PROMPTS (User-Controlled)      -> Operator triggers /slash workflow      |
+-----------------------------------------------------------------------------+
```

### 1. Tools (`tools/list`, `tools/call`): Model-Controlled

**Tools** represent executable actions or dynamic queries (`POST` analogy). The model chooses when to invoke them. From `svc-mcp-go/internal/mcp/server.go`:

```go
case "tools/list":
	return JSONRPCResponse{
		JSONRPC: "2.0",
		ID:      req.ID,
		Result: map[string]any{
			"tools": []map[string]any{
				{"name": "check_escalation_policy", "description": "Evaluates severity policy and mints HMAC policy_approval_token"},
				{"name": "create_incident", "description": "Enforces idempotency_key deduplication and validates HMAC policy_approval_token"},
				{"name": "query_service_telemetry", "description": "Returns simulated latency and error metrics"},
			},
		},
	}
```

Keep tool responses bounded (truncate huge logs or paginate) and return crisp JSON-RPC errors (`-32010`, `-32011`) so the model can self-correct on the next turn.

### 2. Resources (`resources/list`, `resources/read`): Application-Controlled

**Resources** are read-only, URI-addressed data (`GET` analogy). Your **host application**, not the LLM, decides when to read them, how to cache them, and which caller ACLs apply. From `svc-mcp-go/internal/mcp/server.go`:

```go
case "resources/read":
	var params struct {
		URI string `json:"uri"`
	}
	_ = json.Unmarshal(req.Params, &params)
	switch params.URI {
	case "policy://escalation-matrix":
		return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Result: map[string]any{"uri": params.URI, "contents": map[string]any{"SEV1": "HITL + VP Engineering + 5m SLA", "SEV2": "On-Call Lead + 15m SLA", "SEV3": "Slack ticket + next business day"}}}
	case "catalog://services-topology":
		return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Result: map[string]any{"uri": params.URI, "contents": []string{"payments-ledger", "fhir-gateway", "eks-platform", "checkout-api"}}}
	default:
		return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Error: &JSONRPCError{Code: -32002, Message: "resource not found"}}
	}
```

Fetching `policy://escalation-matrix` as a Resource at Turn 0 saves an entire LLM round-trip compared to making the model call a `get_policy` tool.

### 3. Prompts (`prompts/list`, `prompts/get`): User-Controlled

**Prompts** are parameterized workflow templates surfaced to **human operators** (e.g., `/slash` commands). Keeping them on the MCP server lets the owning SRE team update triage steps once across every connected client. From `svc-mcp-go/internal/mcp/server.go`:

```go
case "prompts/get":
	var params struct {
		Name      string         `json:"name"`
		Arguments map[string]any `json:"arguments"`
	}
	_ = json.Unmarshal(req.Params, &params)
	svc, _ := params.Arguments["service"].(string)
	sev, _ := params.Arguments["severity"].(string)
	return JSONRPCResponse{
		JSONRPC: "2.0",
		ID:      req.ID,
		Result: map[string]any{
			"name":   "incident-triage-runbook",
			"prompt": fmt.Sprintf("Triage %s incident on %s: 1) Check telemetry 2) Search hybrid RAG 3) Mint policy token 4) Enforce HITL if SEV1.", sev, svc),
		},
	}
```

### Primitive Summary

| Primitive | Control Plane | Wire Methods | REST Analogy | Example in `svc-mcp-go` |
| :--- | :--- | :--- | :--- | :--- |
| **Tools** | Model-controlled | `tools/list`, `tools/call` | `POST` RPC | `check_escalation_policy`, `create_incident`, `query_service_telemetry` |
| **Resources** | App-controlled | `resources/list`, `resources/read` | `GET` URI | `policy://escalation-matrix`, `catalog://services-topology` |
| **Prompts** | User-controlled | `prompts/list`, `prompts/get` | Template | `incident-triage-runbook` |

> CAVEAT: **Avoid the "Everything Is a Tool" anti-pattern.** Turning static service catalogs or schemas into Tools wastes LLM inference turns and tokens. Put read-only context in **Resources**, operator playbooks in **Prompts**, and mutations or live parameterized queries in **Tools**.

---

## 6. Code-Level Guardrails: Never Trust Prompt-Only Safety

> DANGER: **Prompt-only guardrails are advisory, not enforceable.** Telling an LLM in `SYSTEM_PROMPT` *"Never call create_incident without checking policy and getting SEV1 human approval"* will fail under context compaction, model swaps, or indirect prompt injection hidden inside logs or tickets. Enforce every invariant in deterministic Go/Python code.

In `svc-mcp-go` and `svc-adk-orchestrator-go`, three code-level guardrails form an unbypassable execution gate:

```text
  LLM emits: create_incident(...)
        |
        v
+-----------------------------------------------------------------------+
| 1. IDEMPOTENCY KEY CHECK (Go: create_incident)                        |
|    Missing idempotency_key? --YES--> JSON-RPC Error -32010            |
+-----------------------------------------------------------------------+
        | NO
        v
+-----------------------------------------------------------------------+
| 2. HMAC CAPABILITY TOKEN CHECK (Go: create_incident)                  |
|    Valid policy_approval_token? --NO--> JSON-RPC Error -32011         |
+-----------------------------------------------------------------------+
        | YES
        v
+-----------------------------------------------------------------------+
| 3. HITL EXECUTION GATE (Orchestrator state machine)                   |
|    requires_hitl == true (SEV1)? --YES--> Pause -> Out-of-band approve|
+-----------------------------------------------------------------------+
        | APPROVED (or SEV2/SEV3)
        v
+-----------------------------------------------------------------------+
| 4. ATOMIC DEDUPLICATION & COMMIT (Mutex / Postgres UNIQUE index)      |
|    Key exists? --YES--> Return cached incident (deduplicated: true)   |
|                --NO---> Insert INC-1001 (deduplicated: false)         |
+-----------------------------------------------------------------------+
```

### Guardrail 1: Cryptographic Capability Tokens (`HMAC policy_approval_token`)

To guarantee in code that `create_incident` cannot run unless `check_escalation_policy` ran first, `svc-mcp-go/internal/mcp/server.go` mints a server-signed HMAC-SHA256 capability token bound to a 5-minute epoch bucket (`time.Now().Unix()/300`):

```go
func (s *Server) signToken(service, severity string) string {
	payload := fmt.Sprintf("%s:%s:%d", service, severity, time.Now().Unix()/300)
	mac := hmac.New(sha256.New, s.hmacSecret)
	mac.Write([]byte(payload))
	sig := hex.EncodeToString(mac.Sum(nil))
	return fmt.Sprintf("pol_%s", sig[:24])
}
```

Inside `HandleToolCall`, `check_escalation_policy` mints and records the token while computing `requires_hitl`:

```go
	case "check_escalation_policy":
		service, _ := args["service"].(string)
		severity, _ := args["severity"].(string)
		if service == "" {
			service = "payments-ledger"
		}
		if severity == "" {
			severity = "SEV2"
		}
		token := s.signToken(service, severity)
		s.mu.Lock()
		s.tokenIssued[token] = true
		s.mu.Unlock()
		return JSONRPCResponse{
			JSONRPC: "2.0",
			ID:      id,
			Result: map[string]any{
				"service":               service,
				"severity":              severity,
				"requires_hitl":         severity == "SEV1",
				"policy_approval_token": token,
			},
		}
```

Inside `create_incident`, Go rejects missing keys (`-32010`) and unissued tokens (`-32011`) before any state change:

```go
	case "create_incident":
		idemKey, _ := args["idempotency_key"].(string)
		token, _ := args["policy_approval_token"].(string)
		service, _ := args["service"].(string)
		severity, _ := args["severity"].(string)
		if idemKey == "" {
			return JSONRPCResponse{JSONRPC: "2.0", ID: id, Error: &JSONRPCError{Code: -32010, Message: "missing idempotency_key"}}
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		if !s.tokenIssued[token] {
			return JSONRPCResponse{JSONRPC: "2.0", ID: id, Error: &JSONRPCError{Code: -32011, Message: "invalid or missing HMAC policy_approval_token"}}
		}
```

**Production Hardening:** The reference implementation checks `s.tokenIssued[token]` in memory. Across multiple Cloud Run or Kubernetes replicas, verify the HMAC signature statelessly instead: recompute `signToken` against `(args["service"], args["severity"])` for the current and previous 300-second time buckets and compare using `hmac.Equal`. That simultaneously eliminates cross-pod state and prevents **parameter substitution** (e.g., passing a `SEV3` token to a `SEV1` `create_incident` call). Never expose `MCP_HMAC_SECRET` to the model.

### Guardrail 2: Deterministic Idempotency (`idempotency_key` Deduplication)

LLM agents trigger duplicate writes far more frequently than standard clients due to inference timeouts, agent-loop retries, and parallel `functionCall` emissions. `svc-mcp-go/internal/mcp/server.go` guards against double-paging under `s.mu`:

```go
		if existing, ok := s.incidents[idemKey]; ok {
			return JSONRPCResponse{JSONRPC: "2.0", ID: id, Result: map[string]any{"deduplicated": true, "incident": existing}}
		}
		incident := map[string]any{
			"incident_id":     fmt.Sprintf("INC-%d", len(s.incidents)+1001),
			"service":         service,
			"severity":        severity,
			"idempotency_key": idemKey,
			"status":          "open",
		}
		s.incidents[idemKey] = incident
		return JSONRPCResponse{JSONRPC: "2.0", ID: id, Result: map[string]any{"deduplicated": false, "incident": incident}}
```

`svc-mcp-go/internal/mcp/server_test.go` verifies both the HMAC token requirement and replay deduplication deterministically under `go test -race`:

```go
	first := srv.HandleRequest(JSONRPCRequest{JSONRPC: "2.0", ID: 2, Method: "tools/call", Params: incParams})
	if first.Error != nil || first.Result.(map[string]any)["deduplicated"].(bool) {
		t.Fatalf("expected fresh incident creation, got %+v", first)
	}
	second := srv.HandleRequest(JSONRPCRequest{JSONRPC: "2.0", ID: 3, Method: "tools/call", Params: incParams})
	if second.Error != nil || !second.Result.(map[string]any)["deduplicated"].(bool) {
		t.Fatalf("expected deduplicated response on replay, got %+v", second)
	}
```

**Production Idempotency Rules:**
1. **Generate keys deterministically in the host** (e.g., `hash(run_id, step_id, service)`), not via LLM guesswork, otherwise retries generate fresh keys and bypass deduplication.
2. **Hash the request body** alongside the key so replaying an `idempotency_key` with different arguments returns a conflict error (`-32012`) instead of stale data.
3. **Keep locks off the network:** Never hold an in-process mutex while calling Postgres or downstream webhooks.

> WARNING: **In-memory maps are single-pod only.** `s.incidents` and `s.tokenIssued` live in Go heap memory so `svc-mcp-go` runs with zero external dependencies. In multi-replica production, back `incidents` with a PostgreSQL `UNIQUE(idempotency_key)` constraint (or Redis `SET NX`) and verify HMAC signatures statelessly.

### Guardrail 3: Human-in-the-Loop (HITL) Execution Gates

For high-blast-radius actions (`SEV1` pages, production rollbacks, large refunds), `check_escalation_policy` returns `"requires_hitl": true` deterministically from `severity == "SEV1"`.

In `svc-adk-orchestrator-go/internal/agents/graph.go`, the policy-action agent coordinates with `svc-mcp-go` so the orchestrator enforces an **out-of-band state-machine pause**:
1. Intercept `requires_hitl: true` (or any outbound `create_incident` with `severity == "SEV1"`).
2. Checkpoint pending tool arguments and `policy_approval_token` in persistent workflow state.
3. Emit an SSE `hitl_approval_required` event to the operator console and stop the agent loop.
4. Resume `tools/call create_incident` only after an authenticated operator hits an out-of-band approval endpoint (`POST /api/runs/{id}/approve` via OIDC/SSO).

> CAVEAT: **Never implement HITL by asking the LLM to "ask the user in chat and wait."** If approval happens inside the model's conversation buffer, prompt injection or hallucination can skip waiting and invoke the mutating tool anyway. Enforce the pause in orchestrator code outside the model's control.

---

## 7. Production Checklist & Local Verification

| Check | Requirement | Reference |
| :--- | :--- | :--- |
| **1. Race-Free Code** | Zero data races on shared maps/state | `cd svc-mcp-go && go test -race -v ./...` |
| **2. Stateless HMAC** | Recompute HMAC over `(service, severity, bucket)` with `hmac.Equal` | `signToken` in `server.go` |
| **3. Persistent Idempotency** | PostgreSQL `UNIQUE(idempotency_key)` + payload hash check | `s.incidents` in `server.go` |
| **4. Bounded Outputs** | Truncate large tool payloads before returning to LLM context | `[:4000]` cap in `mini-agent-cli/agent.py` |
| **5. Transport Hygiene** | `stderr` logs only in `stdio`; `Origin` check + IAM/mTLS in HTTP | `svc-mcp-go/cmd/mcp-server/main.go` |
| **6. Out-of-Band HITL** | Checkpoint & pause orchestrator before `SEV1` mutations | `.claude/skills/incident-triage/SKILL.md` |
| **7. Wire Observability** | Propagate W3C `traceparent` and audit capabilities | `GET http://localhost:8000/api/mcp/inspect` |

### Local Wire Verification

```bash
# 1. Run Go race tests
cd svc-mcp-go && go test -race -v ./...

# 2. Start svc-mcp-go on Streamable HTTP (:8002)
MCP_HMAC_SECRET="dev-local-hmac-secret-change-in-prod" \
  go run ./cmd/mcp-server --transport=http --port=8002

# 3. Verify capability discovery
curl -s -X POST http://localhost:8002/mcp -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | jq .

# 4. Verify missing-token rejection (-32011)
curl -s -X POST http://localhost:8002/mcp -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"create_incident","arguments":{"service":"payments-ledger","severity":"SEV1","idempotency_key":"req-test-1"}}}' | jq .

# 5. Mint HMAC token, then create idempotent incident
TOKEN=$(curl -s -X POST http://localhost:8002/mcp -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"check_escalation_policy","arguments":{"service":"payments-ledger","severity":"SEV1"}}}' | jq -r '.result.policy_approval_token')

curl -s -X POST http://localhost:8002/mcp -H "Content-Type: application/json" \
  -d "{\"jsonrpc\":\"2.0\",\"id\":4,\"method\":\"tools/call\",\"params\":{\"name\":\"create_incident\",\"arguments\":{\"service\":\"payments-ledger\",\"severity\":\"SEV1\",\"idempotency_key\":\"req-test-1\",\"policy_approval_token\":\"$TOKEN\"}}}" | jq .
```

### Key Takeaways

- **Functions** are deterministic local logic; **Tools** add JSON Schemas injected into prompts; **MCP** standardizes discovery and execution over JSON-RPC 2.0 (`stdio` or Streamable HTTP).
- Models discover tools via **in-context schema injection** on every stateless HTTPS turn and emit structured calls via **post-training** and **constrained decoding**.
- **Resources** (`resources/read`) and **Prompts** (`prompts/get`) separate app-controlled reference data and user-controlled templates from model-controlled **Tools**.
- **Code beats prompts:** enforce **HMAC capability tokens**, **`idempotency_key` deduplication**, and **out-of-band HITL gates** inside Go/Python server code.
