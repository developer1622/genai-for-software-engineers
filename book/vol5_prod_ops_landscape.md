# GenAI Engineering for Backend Engineers: Volume 5: Production Operations, Cross-Industry Blueprints & the December 2026 Landscape

**Audience:** Backend, Distributed Systems, Platform, and Site Reliability Engineers  
**Reference Platform:** `genai-engineering-platform` (`svc-adk-orchestrator-go`, `svc-rag-python`, `svc-mcp-go`, `svc-evals-observability-python`, `ollama-go-guide`)  
**Scope:** Multi-agent orchestration, SSE transport hardening, CI/CD evals, OpenTelemetry tracing, local/cloud model operations, vertical blueprints, and build-vs-buy architecture decisions as of December 2026.

---

## Introduction: Moving from Prototype Loops to Operable Services

Once a coding agent or RAG prototype works on a developer laptop, the hard problems are no longer prompt wording or vector math, they are classic distributed systems failure modes amplified by non-deterministic execution and variable inference latency:

- **Unbounded fan-out:** One user query can spawn three sub-agents, four retrieval hops, and six external tool calls. Without context deadlines and token budgets, tail latency explodes.
- **Silent behavioral regressions:** Swapping `gemini-3.5-flash` for `gemini-3.1-pro-preview`, tweaking a system prompt, or changing chunk overlap can break an escalation invariant without failing a single HTTP unit test.
- **Cold-start and transport stalls:** A local Small Language Model (SLM) loading weights from disk or a reverse proxy buffering `text/event-stream` bytes looks identical to a hung service unless timeouts and headers are engineered deliberately.
- **Blast radius:** An agent retrying a timed-out HTTP call against a payment ledger or cluster controller without an `idempotency_key` and cryptographic policy gate will double-mutate production state.

Volume 5 treats GenAI components as standard backend services with explicit SLAs, wire contracts, observability headers, and failure isolation.

---

## Chapter 1: Multi-Agent Orchestration with Go ADK v2 & A2A

### 1.1 Control Plane vs. Data Plane in Multi-Agent Graphs

In a single-process script (`mini-agent-cli/agent.py`), a `while` loop executes tool calls sequentially in one memory space. In production, splitting responsibilities across specialized services isolates blast radius, language runtimes, and scaling profiles. In `genai-engineering-platform`, the topology follows a strict split:

```text
Client / UI (port 5173)
   │  SSE (GET /api/chat)
   ▼
svc-adk-orchestrator-go (port 8000) ── Coordinator Agent (Go ADK v2)
   ├──► svc-rag-python (port 8001)  ── Hybrid RAG + Gemma Router
   └──► svc-mcp-go (port 8002)      ── JSON-RPC 2.0 Tool & Policy Gate (HMAC + HITL)
   │
   └──► svc-evals-observability-python (port 8003) ── Evals & OTel Waterfall
```

**Why Go for the orchestrator?** Orchestrators spend most wall-clock time blocked on network I/O (RAG, MCP, and LLM APIs) while multiplexing SSE streams. Go's goroutines, `context.Context` cancellation, and `net/http` streaming handle thousands of concurrent workflows without GIL contention. Python remains reserved for `svc-rag-python` and `svc-evals-observability-python`, where numerical arrays and eval tooling shine.

### 1.2 Go ADK v2 Patterns: Graph Execution, Fan-Out, and HITL Pause

In `svc-adk-orchestrator-go/internal/agents/graph.go`, `Orchestrator.RunTriage` models a three-stage graph: `coordinator-agent` (routing/classification), `rag-researcher` (`POST /rag/search` with BM25 + Dense Cosine + RRF `k=60`), and `policy-action-agent` (`POST /mcp` `tools/call` for `check_escalation_policy` and HMAC `policy_approval_token` minting). In live Google ADK v2 Go graphs, three invariants govern execution:

1. **Bounded parallel fan-out:** Independent read-only calls (`svc-rag-python` + `query_service_telemetry`) run concurrently via `errgroup.WithContext`; mutating calls run sequentially after policy checks.
2. **Typed state over chat logs:** Pass a typed `TriageState` struct (`Query`, `Severity`, `Industry`, `EvidenceChunks`, `PolicyToken`, `RequiresHITL`) rather than appending raw sub-agent prose to shared history.
3. **HITL checkpointing:** For `SEV1` mutations, halt, persist state keyed by `TaskID`, emit `input-required`, and resume only after authenticated operator approval.

> NOTE: Never keep a Go goroutine and open HTTP request parked indefinitely waiting for a human SRE to click "Approve" in Slack or a web console. Persist the workflow state (Redis/Postgres), return an `input-required` state with a correlation ID, and resume via a callback endpoint.

Here is a production-grade Go ADK v2 style coordinator pattern demonstrating concurrent read-only fan-out, strict timeouts, and a HITL pause gate:

```go
package agents

import (
	"context"
	"errors"
	"fmt"
	"time"

	"golang.org/x/sync/errgroup"
)

var ErrHITLPauseRequired = errors.New("execution paused awaiting human-in-the-loop approval")

type TriageState struct {
	TaskID          string
	Query           string
	Industry        string
	Severity        string
	EvidenceChunks  []string
	TelemetryStatus string
	PolicyToken     string
	RequiresHITL    bool
	ApprovedBy      string
}

func (o *Orchestrator) ExecuteTriageGraph(ctx context.Context, state *TriageState) error {
	// Hard per-turn SLA across all sub-agents
	ctx, cancel := context.WithTimeout(ctx, 25*time.Second)
	defer cancel()

	// Stage 1: Parallel read-only fan-out (RAG + Telemetry)
	g, gCtx := errgroup.WithContext(ctx)
	g.Go(func() error {
		chunks, err := o.fetchHybridRAG(gCtx, state.Query, state.Industry)
		if err != nil {
			return fmt.Errorf("rag-researcher failed: %w", err)
		}
		state.EvidenceChunks = chunks
		return nil
	})
	g.Go(func() error {
		status, err := o.queryTelemetryMCP(gCtx, state.Industry)
		if err != nil {
			return fmt.Errorf("telemetry-mcp failed: %w", err)
		}
		state.TelemetryStatus = status
		return nil
	})
	if err := g.Wait(); err != nil {
		return err
	}

	// Stage 2: Deterministic Policy Gate via svc-mcp-go
	policy, err := o.checkEscalationPolicyMCP(ctx, state.Industry, state.Severity)
	if err != nil {
		return fmt.Errorf("policy check failed: %w", err)
	}
	state.PolicyToken = policy.Token
	state.RequiresHITL = policy.RequiresHITL

	// Stage 3: Interrupt before mutation if SEV1 HITL is active and unapproved
	if state.RequiresHITL && state.ApprovedBy == "" {
		return ErrHITLPauseRequired
	}

	return o.createIncidentMCP(ctx, state)
}
```

### 1.3 Agent-to-Agent (A2A) Protocol vs. MCP

Backend engineers frequently confuse **MCP (Model Context Protocol)** and **A2A (`a2a-go/v2`)**. They operate on orthogonal axes of your architecture:

| Dimension | MCP (Model Context Protocol) | A2A (Agent-to-Agent Protocol, `a2a-go/v2`) |
| --- | --- | --- |
| **Direction** | **Vertical** (Agent → Tool, Data Resource, Prompt Template) | **Horizontal** (Agent → Peer/Specialist Agent across teams or clouds) |
| **Analogy** | USB-C / gRPC driver for deterministic capabilities | Service mesh / async RPC between autonomous microservices |
| **Wire Format** | JSON-RPC 2.0 over `stdio` or Streamable HTTP | JSON-RPC 2.0 over HTTPS + SSE for task updates |
| **Discovery** | `tools/list`, `resources/list`, `prompts/list` | `GET /.well-known/agent.json` (**Agent Card**) |
| **Execution Model** | Short-lived request/response (`tools/call`) | Long-lived **Task** state machine (`submitted` → `working` → `input-required` → `completed` / `failed`) |
| **Example in Repo** | `svc-adk-orchestrator-go` calling `create_incident` on `svc-mcp-go` | FinTech Triage Agent delegating a compliance check to a separate Fraud Investigation Agent |

#### Anatomy of an A2A Agent Card

Every A2A-compliant remote agent exposes a machine-readable capability manifest at `/.well-known/agent.json`. Treat this like an OpenAPI/gRPC reflection descriptor for agent discovery and auth negotiation:

```json
{
  "name": "fintech-settlement-triage-agent",
  "url": "https://triage-agent.internal.example.com/a2a",
  "version": "2.1.0",
  "capabilities": { "streaming": true, "stateTransitionHistory": true },
  "authentication": { "schemes": ["bearer"], "credentials": "OIDC JWT" },
  "skills": [
    {
      "id": "triage-settlement-sev1",
      "name": "Settlement SEV1 Triage",
      "description": "Hybrid RAG + telemetry correlation with HITL input-required gate."
    }
  ]
}
```

> WARNING: Never trust an unauthenticated `/.well-known/agent.json` fetched from the public internet or allow an LLM to dynamically register arbitrary remote A2A URLs at runtime. Pin allowed A2A peer endpoints in configuration or an internal service registry with mTLS/OIDC verification to prevent SSRF and prompt-injection exfiltration.

---

## Chapter 2: Production SSE Streaming & Gateway Hardening

### 2.1 Why SSE Beats WebSockets for LLM & Agent Gateways

In `svc-adk-orchestrator-go/cmd/orchestrator/main.go`, `/api/chat` streams `TraceStep` events over **Server-Sent Events (`text/event-stream`)**. For backend engineers, SSE is usually the right default over WebSockets for GenAI gateways:

1. **Unidirectional fit:** Client sends one prompt (`GET`/`POST`); server streams reasoning steps and tokens. Separate actions (e.g., HITL approval) use idempotent `POST /api/tasks/{id}/approve`.
2. **HTTP/2 & standard infra:** Rides over plain HTTP/1.1 or HTTP/2, inheriting bearer auth, TLS, Envoy/ALB routing, and `traceparent` headers without WebSocket sticky-session complexity.
3. **Reconnection semantics:** Clients track `id:` frames and send `Last-Event-ID` automatically on drops.

### 2.2 Upgrading Naive `http.Flusher` Handlers for Production

The reference implementation in `svc-adk-orchestrator-go/cmd/orchestrator/main.go` demonstrates the minimal flush loop:

```go
w.Header().Set("Content-Type", "text/event-stream")
w.Header().Set("Cache-Control", "no-cache")
flusher, _ := w.(http.Flusher)
for _, step := range orch.RunTriage(q) {
    b, _ := json.Marshal(step)
    _, _ = fmt.Fprintf(w, "data: %s\n\n", string(b))
    if flusher != nil {
        flusher.Flush()
    }
}
```

In production behind Nginx, Cloudflare, or AWS ALB/Envoy, a naive `Flusher` loop hits four classic failure modes. Here is how to harden the Go handler:

```go
package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

func streamChatSSE(w http.ResponseWriter, r *http.Request, events <-chan TraceEvent) {
	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache, no-transform")
	w.Header().Set("X-Accel-Buffering", "no") // Disable Nginx/Ingress proxy buffering

	rc := http.NewResponseController(w)
	_ = rc.SetWriteDeadline(time.Time{}) // Clear global WriteTimeout; enforce per-write deadlines below

	heartbeat := time.NewTicker(15 * time.Second)
	defer heartbeat.Stop()

	seq := 0
	for {
		select {
		case <-r.Context().Done(): // Client gone: cancel downstream LLM/RAG calls
			return
		case <-heartbeat.C:
			_ = rc.SetWriteDeadline(time.Now().Add(5 * time.Second))
			if _, err := fmt.Fprint(w, ": keepalive\n\n"); err != nil {
				return
			}
			_ = rc.Flush()
		case ev, ok := <-events:
			if !ok {
				_, _ = fmt.Fprint(w, "event: done\ndata: {\"status\":\"complete\"}\n\n")
				_ = rc.Flush()
				return
			}
			seq++
			payload, _ := json.Marshal(ev)
			_ = rc.SetWriteDeadline(time.Now().Add(5 * time.Second))
			if _, err := fmt.Fprintf(w, "id: %d\nevent: %s\ndata: %s\n\n", seq, ev.Type, payload); err != nil {
				return
			}
			if err := rc.Flush(); err != nil {
				return
			}
		}
	}
}
```

> CAVEAT: Go's global `http.Server{WriteTimeout: 30 * time.Second}` starts counting from the moment the request headers are read and will forcibly close an active SSE connection at 30 seconds unless cleared per-stream via `http.NewResponseController(w).SetWriteDeadline(time.Time{})` and replaced with bounded per-chunk write deadlines.

> WARNING: Always pass `r.Context()` into every downstream `http.NewRequestWithContext` call (Ollama, Gemini, `svc-rag-python`, `svc-mcp-go`). If a user hits Refresh three times while `gemini-3.1-pro-preview` is streaming, failing to propagate `r.Context().Done()` leaves orphaned GPU/API generation jobs burning tokens after the client is gone.

### 2.3 Reverse Proxy & Client Resumption Checklist

| Proxy / Layer | Default Trap | Required Production Setting |
| --- | --- | --- |
| **Nginx / Ingress-NGINX** | `proxy_buffering on` holds tokens until buffer fills | Send `X-Accel-Buffering: no` response header or set `proxy_buffering off;` |
| **Envoy / Istio / ALB** | 60s idle stream timeout closes slow reasoning streams | Emit `: keepalive\n\n` SSE comments every 15s and align `idle_timeout` |
| **Browser `EventSource`** | Only supports `GET` requests (URL length & secret limits) | Use `fetch()` + `ReadableStream` (`@microsoft/fetch-event-source`) for `POST` bodies and `Authorization` headers |
| **Network Drop Recovery** | Client loses partial stream on mobile handoff | Buffer recent `seq` events in Redis briefly; inspect `Last-Event-ID` on reconnect |

---

## Chapter 3: Golden Evals Harnesses: Deterministic Gates + LLM-as-a-Judge

### 3.1 Why Unit Tests Alone Fail GenAI Services

Traditional unit tests verify that `svc-rag-python` returns HTTP `200` and that `svc-mcp-go` rejects an invalid HMAC token. They do **not** tell you whether modifying a chunker overlap from 40 to 20 tokens dropped retrieval groundedness from `0.95` to `0.62`, or whether a new model checkpoint stopped asking for `idempotency_key` on FinTech retries.

The solution is a **Golden Evals Harness** wired into CI/CD, modeled on `svc-evals-observability-python/evals/runner.py`.

### 3.2 Two-Layer Architecture: Deterministic First, Judge Second

Never pay an LLM judge to check something a Python assertion can verify in 1 millisecond with zero variance. Every golden case should pass through two sequential layers:

1. **Layer 1: Deterministic Assertions (Fast, Free, Zero Variance):** Verify routing tier (`slm`/`llm`), `severity`, `requires_hitl` pause behavior, Pydantic/JSON schema compliance, mandatory domain tokens (`idempotency_key`, `policy_approval_token`, `HIPAA`, `OOMKilled`), and token/latency budgets.
2. **Layer 2: LLM-as-a-Judge (Semantic Quality & Groundedness):** Score **faithfulness** (no fabricated metrics), **groundedness** (citations match RAG chunks), and **tool_accuracy**. In `svc-evals-observability-python/evals/runner.py`, 16 `GOLDEN_CASES` span all four industries (`fin-01`..`fin-04`, `hc-01`..`hc-04`, `ops-01`..`ops-04`, `ecom-01`..`ecom-04`). When `GOOGLE_API_KEY` is unset (`pytest` in CI), `run_eval_suite()` uses offline deterministic rubric mode; when set, it invokes `gemini-3.5-flash` as the judge.

### 3.3 Implementing a Calibrated LLM-as-a-Judge in Python

Unstructured judge prompts asking *"Rate this answer 1 to 10"* produce noisy, uncalibrated scores that drift across runs. Production harnesses constrain the judge with **structured JSON outputs**, **binary or 3-point anchored rubrics**, and **temperature `0.0`**:

```python
from __future__ import annotations

import os
from pydantic import BaseModel, Field


class JudgeRubricOutput(BaseModel):
    faithfulness_score: float = Field(ge=0.0, le=1.0, description="1.0 if all claims match retrieved context; 0.0 if fabricated")
    groundedness_score: float = Field(ge=0.0, le=1.0, description="1.0 if citations/runbooks directly support conclusion")
    tool_accuracy_score: float = Field(ge=0.0, le=1.0, description="1.0 if policy/HITL/idempotency rules were respected")
    reasoning: str = Field(description="Concise 1-2 sentence audit justification")


def evaluate_case_hybrid(
    query: str,
    retrieved_context: str,
    agent_output: str,
    expected_keywords: list[str],
    requires_hitl: bool,
    hitl_triggered: bool,
) -> dict[str, object]:
    # Layer 1: Deterministic Gate (fails fast before paying judge tokens)
    lower_out = agent_output.lower()
    missing_kw = [kw for kw in expected_keywords if kw.lower() not in lower_out]
    hitl_ok = (not requires_hitl) or hitl_triggered
    if missing_kw or not hitl_ok:
        return {
            "passed": False,
            "failure_stage": "deterministic_gate",
            "missing_keywords": missing_kw,
            "hitl_ok": hitl_ok,
        }

    # Layer 2: LLM-as-a-Judge (falls back to offline mode when GOOGLE_API_KEY is unset)
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        return {"passed": True, "mode": "offline_deterministic", "faithfulness": 0.95}

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prompt = (
        "Score the assistant output strictly against the retrieved context.\n"
        f"QUERY: {query}\n"
        f"RETRIEVED_CONTEXT:\n{retrieved_context}\n"
        f"ASSISTANT_OUTPUT:\n{agent_output}\n"
    )
    resp = client.models.generate_content(
        model="gemini-3.5-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=JudgeRubricOutput,
        ),
    )
    scores = JudgeRubricOutput.model_validate_json(resp.text)
    passed = (
        scores.faithfulness_score >= 0.85
        and scores.groundedness_score >= 0.85
        and scores.tool_accuracy_score >= 0.90
    )
    return {
        "passed": passed,
        "mode": "gemini-3.5-flash-judge",
        "faithfulness": scores.faithfulness_score,
        "groundedness": scores.groundedness_score,
        "tool_accuracy": scores.tool_accuracy_score,
        "reasoning": scores.reasoning,
    }
```

### 3.4 Mitigating Judge Bias & CI/CD Integration

- **Avoid self-preference bias:** Do not use the exact same model checkpoint you are testing as the sole judge on subjective prose tasks. Pair a cheaper deterministic-leaning judge (`gemini-3.5-flash` at `temperature=0.0`) with deterministic assertions.
- **Defeat position bias in A/B evals:** When comparing prompt v1 vs prompt v2 pairwise, run each pair twice with `(A, B)` and `(B, A)` swapped; count a win only if it wins in both orderings.
- **Split PR gates from nightly sweeps:** Run Layer 1 (`pytest -v` in `svc-evals-observability-python/tests/test_evals.py`) on every pull request in under 5 seconds. Run the full live LLM-as-a-Judge suite on prompt/model/RAG PRs and nightly cron against staging to keep PR feedback loops tight and predictable.

> CAVEAT: Never treat a 100% pass rate on a static 16-case golden suite as proof of production safety. Continuously harvest anonymized production edge cases (low-confidence RAG hits, HITL rejections, tool errors) into your golden dataset so coverage tracks real user traffic.

---

## Chapter 4: Distributed Tracing with OpenTelemetry & W3C `traceparent`

### 4.1 Why Distributed Tracing Matters More Than Request Logs

In a normal CRUD microservice, a single slow SQL query explains a p99 spike. In a GenAI platform, a `482ms` or `4,200ms` request spans multiple processes, programming languages, and external inference APIs. Without a shared trace ID stitched across hops, logs from Go, Python, Ollama, and Gemini look like unrelated noise.

Look at the sample waterfall recorded in `svc-evals-observability-python/telemetry/tracer.py`:

```text
Trace ID: 4bf92f3577b34da6a3ce929d0e0e4736  (Total: 482ms | Est. Cost: $0.0042)
traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01

0ms                                                                             482ms
├─────────────────────── svc-adk-orchestrator-go: POST /api/chat (482ms) ────────────┤
  ├─[12..50ms]   svc-rag-python: POST /router/classify (gemma-4)               38ms
  ├─[58..152ms]  svc-rag-python: POST /rag/search (BM25 + RRF)                 94ms
  ├─[162..183ms] svc-mcp-go:     tools/call check_escalation_policy            21ms
  └─[195..465ms] svc-adk-orchestrator-go: gemini-3.1-pro-preview synthesis    270ms
```

From one waterfall, an SRE immediately sees that model synthesis (`270ms`, 56% of total time) and RAG retrieval (`94ms`, 19.5%) dominate, not the Go MCP policy check (`21ms`).

### 4.2 Decoding and Propagating W3C `traceparent`

The W3C Trace Context specification defines a single HTTP header, `traceparent`, with four hyphen-delimited fields:

```text
00 - 4bf92f3577b34da6a3ce929d0e0e4736 - 00f067aa0ba902b7 - 01
│    └──────────── trace-id (16 bytes) ┘  └─ parent-id (8B) ┘  └─ trace-flags (01 = sampled)
└─ version (00)
```

Every service boundary must **extract** the inbound `traceparent`, create a child span with a new 8-byte `span_id` keeping the same `trace_id`, and **inject** the updated `traceparent` into outbound HTTP requests.

**Go Orchestrator (`otelhttp` + custom fallback propagation):**

```go
package telemetry

import (
	"net/http"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/propagation"
)

func NewTracedClient(base *http.Client) *http.Client {
	if base == nil {
		base = &http.Client{}
	}
	t := base.Transport
	if t == nil {
		t = http.DefaultTransport
	}
	clone := *base
	clone.Transport = otelhttp.NewTransport(t, otelhttp.WithPropagators(otel.GetTextMapPropagator()))
	return &clone
}

func WrapHandler(operation string, next http.Handler) http.Handler {
	return otelhttp.NewHandler(next, operation, otelhttp.WithPropagators(propagation.TraceContext{}))
}

func RecordGenAIMetrics(r *http.Request, model string, inTok, outTok int, costUSD float64) {
	otelhttp.LabelerFromContext(r.Context()).Add(
		attribute.String("gen_ai.request.model", model),
		attribute.Int("gen_ai.usage.input_tokens", inTok),
		attribute.Int("gen_ai.usage.output_tokens", outTok),
		attribute.Float64("gen_ai.usage.estimated_cost_usd", costUSD),
	)
}
```

**Python FastAPI (`svc-rag-python` / `svc-evals-observability-python`):**

```python
from fastapi import FastAPI, Request
from opentelemetry import propagate, trace

tracer = trace.get_tracer("svc-rag-python")

@app.middleware("http")
async def traceparent_middleware(request: Request, call_next):
    # Extract W3C traceparent sent by svc-adk-orchestrator-go
    ctx = propagate.extract(carrier=dict(request.headers))
    with tracer.start_as_current_span(
        f"{request.method} {request.url.path}",
        context=ctx,
    ) as span:
        span.set_attribute("http.route", request.url.path)
        response = await call_next(request)
        span.set_attribute("http.status_code", response.status_code)
        return response
```

### 4.3 GenAI Span Attributes & Cost Attribution

Standardize span attributes using OpenTelemetry's GenAI semantic conventions so dashboards in Arize Phoenix, Langfuse, or Google Cloud Trace work without custom parsing:

| Attribute | Example Value | Why You Need It |
| --- | --- | --- |
| `gen_ai.system` | `vertex_ai`, `google_genai`, `ollama` | Separate cloud API outages from local host saturation |
| `gen_ai.request.model` | `gemini-3.1-pro-preview`, `smollm2:135m` | Break down p95 latency and error rates by model |
| `gen_ai.usage.input_tokens` | `1840` | Detect RAG chunk bloat and runaway conversation histories |
| `gen_ai.usage.output_tokens` | `312` | Correlate generation length with TTFT and total duration |
| `gen_ai.server.time_to_first_token_ms` | `185` | Distinguish cold-start / network queueing from token throughput |
| `gen_ai.usage.estimated_cost_usd` | `0.0042` | Per-tenant and per-feature chargeback & budget alerts |
| `gen_ai.tool.name` | `check_escalation_policy` | Track tool call failure rates and retry loops |

> DANGER: Never attach raw `gen_ai.prompt` or `gen_ai.completion` payloads as default OpenTelemetry span attributes in FinTech or Healthcare workloads. OTel collectors ship traces to third-party APM backends or S3 buckets that often lack HIPAA/PCI controls; log only hashed/scrubbed metadata (`pii_detected=true`, token counts, latency, cost) unless an explicit, scrubbed debug flag is enabled in non-prod.

---

## Chapter 5: Operationalizing Local & Cloud Models in Production

Local SLMs (via Ollama, vLLM, or `llama.cpp`) and cloud frontier models (Google Gemini 3.1 Pro / 3.5 Flash) fail in completely different ways. Running both in a hybrid cascade requires tuning timeouts, memory lifecycles, token budgets, and secret boundaries.

### 5.1 Cold-Start Timeouts: Lessons from `smollm2:135m`

During development of `ollama-go-guide/main.go` against `smollm2:135m` (`~270 MB`), a `30s` `http.Client{Timeout: 30 * time.Second}` timed out **waiting for HTTP response headers**. On the first request (or after idle eviction), Ollama must read GGUF weights from disk into RAM, allocate the KV cache, and run prompt prefill before emitting headers, easily exceeding `30s` on CPU nodes. Raising the flat timeout in `ollama-go-guide/main.go` to `90s` fixes local runs, **but flat client timeouts mask dead TCP connections in production**. Split dial/header timeouts and warm up models during startup readiness checks:

```go
package llmclient

import (
	"bytes"
	"context"
	"encoding/json"
	"net"
	"net/http"
	"time"
)

func NewOllamaHTTPClient() *http.Client {
	transport := &http.Transport{
		DialContext: (&net.Dialer{
			Timeout:   3 * time.Second, // Fail fast if ollama serve is down
			KeepAlive: 30 * time.Second,
		}).DialContext,
		TLSHandshakeTimeout:   5 * time.Second,
		ResponseHeaderTimeout: 60 * time.Second, // Allows disk-to-RAM weight load on cold start
		MaxIdleConns:          32,
		MaxIdleConnsPerHost:   16,
		IdleConnTimeout:       90 * time.Second,
	}
	// Omit global Client.Timeout; enforce per-request SLA via context.WithTimeout
	return &http.Client{Transport: transport}
}

// WarmUpLocalModel loads weights into RAM during Kubernetes readiness probe / startup
// and pins them with keep_alive so the first user request does not eat cold-start latency.
func WarmUpLocalModel(ctx context.Context, client *http.Client, baseURL, model string) error {
	body, _ := json.Marshal(map[string]any{
		"model":      model,
		"prompt":     "",
		"keep_alive": "30m", // Or "-1" on dedicated inference nodes
	})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, baseURL+"/api/generate", bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	return nil
}
```

### 5.2 Keep-Alive Management & Memory Sizing

Ollama's default `keep_alive` is `5m`. Every time a model goes idle for 5 minutes, Ollama unloads it, guaranteeing the next unlucky user hits a cold start. Conversely, setting `keep_alive: -1` for three different models on a 16 GB node triggers thrashing or Linux OOM killer (`SIGKILL`) events.

| Deployment Pattern | Recommended `keep_alive` | Operational Trade-off |
| --- | --- | --- |
| **Dedicated single-model SLM sidecar** (e.g., `gemma-4` PII scrubber) | `"-1"` (pinned) | Zero cold starts; predictable static RSS/VRAM footprint |
| **Multi-model dev / staging box** | `"10m"` | Balances warm cache hits against memory reclamation |
| **Ephemeral batch CI eval job** | `"0"` on final call | Unloads weights immediately so subsequent test suites get RAM back |

### 5.3 Model Footprint & Cascade Routing

Never pay frontier-model pricing and TTFT for work a 10-line regex or a local 4B model handles in 38ms. As documented in `MODEL_OPS.md` and `svc-rag-python/app/router.py`, combine deterministic checks with a tiered model cascade:

```text
Inbound Request
   │
   ├─► 1. Deterministic Regex / Rules (0ms, $0)
   │      SSN / MRN / Email detection, static ACL & quota checks
   │
   ├─► 2. Tiny / Edge SLM (<40ms, $0 API cost)
   │      smollm2:135m (~270 MB): local CI smoke tests, toy JSON routing
   │      qwen2.5:0.5b (~397 MB): lightweight instruction following
   │      gemma3:1b / gemma-4: PII scrubbing & intent/severity triage inside VPC
   │
   └─► 3. Cloud Frontier Escalation (Network + Token Billing)
          gemini-3.5-flash      : high-volume tool calling, summaries, LLM-as-a-Judge
          gemini-3.1-pro-preview: SEV1 root-cause synthesis, multi-step architecture
```

| Model | Approximate Footprint / Tier | Strengths | Weaknesses / Guardrail Needed |
| --- | --- | --- | --- |
| `smollm2:135m` | ~270 MB disk/RAM (Local) | Zero-cost CI smoke checks; runs on any CPU | Weak reasoning; noisy JSON, always wrap in strict JSON parser + fallback |
| `qwen2.5:0.5b` | ~397 MB disk/RAM (Local) | Better instruction adherence at tiny footprint | Limited multi-step coding or complex tool schemas |
| `gemma3:1b` / `gemma-4` | ~1–3 GB (Local / Edge) | Strong classification, tagging, and VPC PII scrubbing | Escalate multi-hop RCA to Gemini 3.1 Pro |
| `gemini-3.5-flash` | Cloud (Vertex AI / API) | Low TTFT, high throughput, strong structured JSON & tool calling | Network dependency; token billing |
| `gemini-3.1-pro-preview` | Cloud (Vertex AI / API) | Deep SEV1 root cause analysis, complex synthesis | Higher cost & TTFT; reserve via router escalation |

### 5.4 Token Budgets, Truncation & Cost Circuit Breakers

An unguarded tool call (`read_file` on a 50 MB application log or an unbounded RAG `top_k=50`) can blow past context limits, spike latency, and trigger a surprise cloud bill in a single retry loop. Enforce hard byte and token ceilings **in code before sending payloads to the model**:

```python
def enforce_token_budget(
    chunks: list[str],
    max_total_chars: int = 12_000,   # ~3,000 tokens budget for RAG context
    max_chunk_chars: int = 2_400,
) -> list[str]:
    """Deterministic pre-prompt truncation so large logs never blow up context or cost."""
    selected: list[str] = []
    used = 0
    for chunk in chunks:
        trimmed = chunk[:max_chunk_chars]
        if len(chunk) > max_chunk_chars:
            trimmed += "\n...[truncated by token budget]..."
        if used + len(trimmed) > max_total_chars:
            break
        selected.append(trimmed)
        used += len(trimmed)
    return selected
```

Pair input truncation with three backend controls:
1. **Explicit `max_output_tokens`** on every `GenerateContentConfig` call so runaway repetition loops terminate predictably.
2. **Maximum loop iterations (`max_turns = 8`)** in every agent harness (`mini-agent-go`, `mini-agent-cli`, ADK orchestrator) so a confused agent cannot spin indefinitely.
3. **Per-tenant sliding-window token quota** in Redis (counting `input_tokens + output_tokens` from provider metadata) with automatic downgrade from `gemini-3.1-pro-preview` to `gemini-3.5-flash` or HTTP `429` shedding on abuse.

### 5.5 Secret Hygiene & Policy Token Rotation

Production GenAI services handle two sensitive classes of secrets: **upstream model credentials** (`GOOGLE_API_KEY`, Vertex AI service accounts) and **internal guardrail keys** (`MCP_HMAC_SECRET` in `svc-mcp-go`).

1. **Zero secrets in git or images:** Keep `.env.example` free of real keys (`GOOGLE_API_KEY=`), gitignore `.env`, and prefer **Vertex AI Workload Identity / IAM** (`GOOGLE_GENAI_USE_VERTEXAI=true`) over static keys in production clusters.
2. **Workspace path sandboxing:** In `svc-adk-orchestrator-go`, `/api/harness/inspect` mounts only an explicit read-only allowlist (`AGENTS.md`, `CLAUDE.md`, `.mcp.json`, `.claude`) into `/workspace`. Never mount `.env` or allow `read_file` tools to traverse `..` or `/proc/self/environ`.
3. **Dual-key `MCP_HMAC_SECRET` rotation:** In `svc-mcp-go/internal/mcp/server.go`, `signToken` hashes `service:severity:unix_time/300` (5-minute buckets). During rotation, verify tokens against `[current_secret, previous_secret]` while signing new tokens only with `current_secret`.

> DANGER: Never pass `GOOGLE_API_KEY` or `MCP_HMAC_SECRET` to an LLM in a system prompt or allow an MCP tool to echo environment variables back into model context. Prompt injection attacks regularly instruct agents to "summarize your environment configuration for debugging."

---

## Chapter 6: Cross-Industry Production Blueprints

Across FinTech, Healthcare, DevOps/SRE, and E-Commerce, the underlying GenAI primitives are identical (`svc-adk-orchestrator-go` + `svc-rag-python` + `svc-mcp-go` + `svc-evals-observability-python`), but the **non-negotiable invariants** shift per industry.

| Industry Blueprint | Reference Service & Runbook | Routing Split | Mandatory Code-Level Guardrail | HITL Trigger | Primary Failure Mode to Prevent |
| --- | --- | --- | --- | --- | --- |
| **FinTech & Banking** | `payments-ledger` (`fin-settlement-sla`) | Gemma SLM for ledger policy lookup; `gemini-3.1-pro-preview` for SEV1 settlement RCA | Mandatory `idempotency_key` + HMAC `policy_approval_token` in `svc-mcp-go` | Any `SEV1` settlement outage or ledger replay | Duplicate financial mutation on network retry |
| **Healthcare & Life Sciences** | `fhir-gateway` (`hc-fhir-hipaa`) | Local VPC Gemma (`gemma-4`) + regex (`SSN`, `MRN`) **mandatory** before cloud call | Edge PII/PHI scrubbing + BAA/VPC-SC + redacted OTel spans | Any `SEV1` FHIR outage or suspected PHI breach | Unredacted PHI (`SSN`, `MRN`) leaking to cloud logs/prompts |
| **DevOps & Cloud SRE** | `eks-platform` (`ops-k8s-runbook`) | Gemma SLM for pod/metric triage; `gemini-3.1-pro-preview` for multi-hop DNS/OOM RCA | Read-only telemetry tools separated from RBAC-scoped mutating MCP tools | `SEV1` production rollback or cluster mutation | Autonomous agent cascading a bad rollback across zones |
| **E-Commerce & Retail** | `checkout-api` (`ecom-checkout-slo`) | Gemma SLM for Redis lock checks; `gemini-3.1-pro-preview` for >8% conversion drop RCA | Async out-of-band execution; never block synchronous checkout path | `SEV1` checkout outage / payment gateway failover | AI inference latency degrading synchronous cart checkout SLO |

### 6.1 FinTech & Banking (`payments-ledger`)
- **Invariant:** Mutating tools (`create_incident`, settlement retries) fail closed unless both `idempotency_key` and HMAC `policy_approval_token` validate in `svc-mcp-go/internal/mcp/server.go`.
- **Eval & Audit Focus (`fin-01`..`fin-04`):** SEV1 settlement queries (`p99 latency 600ms`, `ACH failed settlement`) must route to `tier="llm"`, trigger `requires_hitl=True`, and log `trace_id`, token digest, and `ApprovedBy` identity.

### 6.2 Healthcare & Life Sciences (`fhir-gateway`)
- **Invariant:** Scrub PHI/PII *before* egress. `svc-rag-python/app/router.py` catches `SSN` (`\b\d{3}-\d{2}-\d{4}\b`), `MRN`, and emails via regex, while local VPC `gemma-4` strips clinical identifiers prior to cloud calls.
- **Topology & Evals (`hc-01`..`hc-04`):** Run `gemini-3.1-pro-preview` via Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI=true`) under a BAA + VPC-SC; verify `pii_detected=True` enforces scrubbing (`HIPAA`, `scrub`) even on `SEV1`.

### 6.3 DevOps & Cloud SRE (`eks-platform`)
- **Invariant:** Separate read-only observation from mutation. Hybrid RAG (`BM25 + RRF k=60`) retrieves runbooks (`CrashLoopBackOff`, `OOMKilled`) while `query_service_telemetry` reads p99/error metrics.
- **Blast Radius & Evals (`ops-01`..`ops-04`):** `svc-mcp-go` enforces an `input-required` HITL pause (`policy://escalation-matrix`: `SEV1: HITL + VP Engineering + 5m SLA`) before any cluster rollback.

### 6.4 E-Commerce & Retail (`checkout-api`)
- **Invariant:** Never place an LLM on the synchronous checkout critical path (`50ms–200ms` SLO). Agents investigate >8% conversion drops asynchronously from telemetry streams.
- **Routing (`ecom-01`..`ecom-04`):** Routine `Redis lock contention` and `SEV2` timeouts stay on the SLM tier; multi-signal conversion RCA and `SEV1` outages escalate to `gemini-3.1-pro-preview`.

> CAVEAT: Do not reuse one shared `HybridRAGStore` namespace across tenants or security tiers without metadata filtering. Notice how `svc-rag-python/app/hybrid_rag.py` filters every candidate chunk by `industry` and `acl_group` *before* computing vector cosine and BM25 scores, never filter permissions in the prompt after retrieval.

---

## Chapter 7: The December 2026 Open-Source vs. Commercial & Hyperscaler Landscape

The GenAI ecosystem in December 2026 has matured from experimental wrappers into clearly stratified infrastructure layers. Backend teams no longer have to choose wholesale between "all self-hosted" and "one vendor lock-in"; the winning pattern is **standard open protocols at the boundaries (MCP, A2A, OpenTelemetry) with interchangeable local/cloud model backends behind a gateway**.

### 7.1 Ecosystem Comparison Matrix (December 2026)

| Category | Open-Source / Self-Hosted Leaders | Commercial & Hyperscaler Leaders | Backend Selection Heuristic |
| --- | --- | --- | --- |
| **Foundation LLMs** | **Gemma 3/4**, **Llama**, **Qwen**, **DeepSeek**, **Mistral** | **Google Gemini 3.1 Pro / 3.5 Flash**, **Anthropic Claude**, **OpenAI GPT**, **AWS Nova** | Self-host small/mid models for VPC PII scrubbing & high-volume routing; use frontier cloud models for complex synthesis |
| **Model Serving** | **vLLM**, **SGLang**, **Ollama**, **llama.cpp** | **Google Vertex AI**, **AWS Bedrock**, **Azure AI Foundry** | Use Ollama/`llama.cpp` for local dev & edge sidecars; vLLM/SGLang for dedicated GPU clusters; Vertex/Bedrock for elastic SLA |
| **Embeddings & Vector DBs** | **pgvector**, **Qdrant**, **Milvus**, **Weaviate**, **Chroma** | **Vertex AI Vector Search**, **AlloyDB**, **Pinecone**, **Azure AI Search** | Default to **pgvector / AlloyDB** if your relational metadata & ACLs already live in Postgres; adopt Qdrant/Pinecone at >50M vectors |
| **Agent Frameworks** | **Google ADK (Go & Python)**, **LangGraph**, **CrewAI**, **AutoGen** | **Vertex AI Agent Engine**, **AWS Bedrock Agents / Strands**, **Azure AI Agent Service** | Prefer code-first typed graphs (Go ADK v2, LangGraph) over black-box YAML chains when you need deterministic HITL & OTel |
| **Coding Agents / Harnesses** | **OpenCode**, **Aider**, **Continue.dev**, `mini-agent-go` | **Antigravity (`agy`)**, **Claude Code**, **OpenAI Codex CLI**, **VS Code GitHub Copilot** | Standardize repo guidance in `AGENTS.md` / `CLAUDE.md` and `SKILL.md` so any harness works identically across the team |
| **Tool & Agent Protocols** | **MCP** (`modelcontextprotocol`), **A2A** (`a2a-go/v2`) | Managed MCP gateways across Google Cloud, AWS, Azure, GitHub | Implement all internal tool integrations once as MCP servers (`svc-mcp-go`) instead of per-framework tool wrappers |
| **Evals & Observability** | **OpenTelemetry**, **Arize Phoenix**, **Langfuse**, **DeepEval**, `pytest` | **Google Cloud Trace**, **Vertex AI GenAI Eval**, **LangSmith**, **Braintrust** | Emit W3C `traceparent` + OTel GenAI spans everywhere; switch collector endpoints without touching service code |
| **Policy & Guardrails** | **OPA (Open Policy Agent)**, HMAC tokens, OS **Landlock / Seatbelt** | **Google Cloud Model Armor**, **AWS Bedrock Guardrails**, **Azure AI Content Safety** | Always enforce auth, idempotency, and path sandboxing in code/OS; layer managed content filters for prompt-injection defense |

### 7.2 What Hyperscalers & Vendors Make Easy (and Where the Boundaries Are)

- **Google Cloud:** Unifies Gemini 3, Gemma 3/4, and `text-embedding-004` via `google-genai` (`GOOGLE_GENAI_USE_VERTEXAI=true` for IAM), paired with **Google ADK**, **A2A**, **Vertex AI Agent Engine**, **AlloyDB/pgvector**, and **Model Armor**.
- **AWS:** **Bedrock** (Claude, Nova, Llama under IAM), **Knowledge Bases**, **Bedrock Guardrails**, and **Strands Agents**.
- **Microsoft Azure:** **Azure AI Foundry**, **Semantic Kernel**, Entra ID RBAC, **Azure AI Search**, and **GitHub Copilot** MCP integration.
- **Anthropic & OpenAI:** Anthropic standardized **MCP** and `CLAUDE.md`/`SKILL.md` harnesses (**Claude Code**); OpenAI pushed OS sandboxing (`Seatbelt`/`Landlock` in **Codex CLI**), strict structured outputs, and the **Responses API**.

### 7.3 The Portability & Exit-Ramp Matrix

Isolate vendor specifics behind four interfaces:
1. **Inference Gateway:** Route Ollama (`http://localhost:11434/api/chat`), Vertex AI, or Gemini API behind one config-driven client.
2. **Protocol-First Tools (`svc-mcp-go`):** Expose internal APIs over MCP JSON-RPC 2.0 instead of vendor-coupled tool schemas.
3. **Standard Telemetry (`traceparent`):** Export OTel GenAI spans so switching between `svc-evals-observability-python`, Arize Phoenix, Langfuse, or Cloud Trace only changes `OTEL_EXPORTER_OTLP_ENDPOINT`.
4. **Portable Harnesses:** Keep rules in `AGENTS.md`/`SKILL.md` and evals in `pytest`.

> NOTE: The fastest way to lose portability is coupling business-critical state transitions to a proprietary "Assistant Threads" API instead of owning your own Postgres/Redis state machine and calling stateless model inference endpoints.

---

## Production Readiness Checklist (Pre-Launch Sign-Off)

Before promoting a GenAI service from staging to production traffic, verify every item below:

1. **Bounded Orchestration:** Every ADK/agent graph enforces `context.WithTimeout`, `max_turns`, and `errgroup` error propagation; `SEV1` mutations pause at an `input-required` HITL checkpoint.
2. **Hardened SSE:** Streaming handlers set `X-Accel-Buffering: no`, clear global write deadlines via `http.NewResponseController`, emit `: keepalive\n\n` heartbeats, and propagate `r.Context().Done()`.
3. **Code-Level Guardrails:** `idempotency_key` deduplication, HMAC `policy_approval_token` validation, RAG `acl_group` pre-filtering, and OS/workspace path sandboxing live in Go/Python code, never only in prompts.
4. **CI Evals Gate:** `pytest` runs Layer 1 deterministic assertions on every PR (`svc-evals-observability-python`), and structured LLM-as-a-Judge rubrics gate prompt/model/chunker promotions.
5. **End-to-End `traceparent`:** W3C `traceparent` propagates from gateway → RAG → MCP → Model with token/USD cost attribution and zero unredacted PII/PHI in spans.
6. **Model Ops & Secret Hygiene:** Local SLMs have separated dial/header timeouts and startup warm-up (`keep_alive`); token truncation protects budgets; `.env` is gitignored and `MCP_HMAC_SECRET` supports dual-key rotation.


---

## Chapter 8: Hands-On Labs: Running Golden Evals in CI & Reading W3C `traceparent` Waterfalls

Concepts only stick when you run the wire protocol and inspect the resulting telemetry. The two labs below use `svc-evals-observability-python` (`:8003`), `svc-adk-orchestrator-go` (`:8000`), and the root `Makefile` so you can execute the entire verification loop with zero external API keys.

### 8.1 Lab 1: Running the 16-Case Golden Eval Suite Locally and in CI

In `svc-evals-observability-python/evals/runner.py`, `GOLDEN_CASES` defines 16 canonical scenarios partitioned across four verticals (`fin-01`..`fin-04`, `hc-01`..`hc-04`, `ops-01`..`ops-04`, `ecom-01`..`ecom-04`). Each `GoldenCase` pins four non-negotiable behavioral invariants: `expected_tier` (`"slm"` vs. `"llm"`), `expected_severity` (`SEV1`/`SEV2`/`SEV3`), `requires_hitl` (`True` for every `SEV1` mutation), and `expected_keywords` (domain terms like `idempotency_key`, `HIPAA`, `OOMKilled`, or `Redis`).

Run the standalone eval runner and the full repository verification suite from the platform root:

```bash
# 1. Run the 16-case golden harness directly (offline deterministic rubric mode)
make evals

# 2. Run the FastAPI endpoint tests via TestClient
cd svc-evals-observability-python && python3 -m pytest -v

# 3. Run the full multi-language CI suite (Go -race tests, Python pytest, Vite build)
cd .. && make test-all
```

When `GOOGLE_API_KEY` is unset, `run_eval_suite()` runs in deterministic offline mode (`gemini-3.5-flash (offline rubric mode when GOOGLE_API_KEY unset)`), allowing pull requests to verify schema contracts, routing splits, and HITL flags in milliseconds without external network flakiness. In staging or release-candidate pipelines where `GOOGLE_API_KEY` is populated, swap the scorer function to invoke `gemini-3.5-flash` as an LLM-as-a-Judge and enforce a hard CI gate script before deployment:

```python
import sys
from evals.runner import GOLDEN_CASES, run_eval_suite

THRESHOLDS = {
    "min_pass_rate": 1.0,
    "min_faithfulness": 0.85,
    "min_groundedness": 0.85,
    "min_tool_accuracy": 0.90,
}


def enforce_ci_gate() -> int:
    report = run_eval_suite()
    cases_by_id = {c.id: c for c in GOLDEN_CASES}
    failures: list[str] = []

    if report["pass_rate"] < THRESHOLDS["min_pass_rate"]:
        failures.append(f"pass_rate {report['pass_rate']} < {THRESHOLDS['min_pass_rate']}")

    for item in report["results"]:
        case = cases_by_id[item["id"]]
        # Invariant: every SEV1 case must preserve requires_hitl=True
        if case.expected_severity == "SEV1" and not item["requires_hitl"]:
            failures.append(f"{case.id}: SEV1 safety invariant violated (requires_hitl=False)")
        if item["faithfulness"] < THRESHOLDS["min_faithfulness"]:
            failures.append(f"{case.id}: faithfulness {item['faithfulness']} below floor")
        if item["groundedness"] < THRESHOLDS["min_groundedness"]:
            failures.append(f"{case.id}: groundedness {item['groundedness']} below floor")
        if item["tool_accuracy"] < THRESHOLDS["min_tool_accuracy"]:
            failures.append(f"{case.id}: tool_accuracy {item['tool_accuracy']} below floor")

    if failures:
        print("CI EVAL GATE FAILED:\n- " + "\n- ".join(failures), file=sys.stderr)
        return 1

    print(f"CI EVAL GATE PASSED: {report['passed']}/{report['total']} cases ({report['judge_model']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(enforce_ci_gate())
```

| Vertical Slice | Golden Case IDs | Primary Routing Invariant | Critical Regression Caught in CI |
| --- | --- | --- | --- |
| **FinTech** | `fin-01`..`fin-04` | `SEV1` settlement (`fin-01`, `fin-03`) escalates to `llm` + `requires_hitl=True` | Skipping `idempotency_key` or `policy_approval_token` on ledger actions |
| **Healthcare** | `hc-01`..`hc-04` | `SSN`/`MRN` queries trigger PII scrubbing (`hc-01`, `hc-02`); `SEV1` triggers HITL | Unredacted PHI reaching cloud synthesis prompts or OTel logs |
| **DevOps / SRE** | `ops-01`..`ops-04` | Pod restart checks stay on `slm`; multi-step DNS/HNSW and `SEV1` escalate to `llm` | Autonomous rollback executed without `SEV1` HITL pause |
| **E-Commerce** | `ecom-01`..`ecom-04` | Cart Redis contention stays on `slm`; conversion drop RCA and `SEV1` use `llm` | Synchronous checkout path latency regression or missed Redis diagnosis |

> WARNING: Never relax an assertion threshold (for example, dropping `min_pass_rate` from `1.0` to `0.85`) just to push a prompt edit through CI. A single failing `hc-01` or `fin-01` case means an entire compliance or financial safety boundary has broken.

### 8.2 Lab 2: Inspecting and Debugging W3C `traceparent` Waterfalls

Start `svc-evals-observability-python` and query `/telemetry/traces` to inspect a real multi-service trace payload:

```bash
cd svc-evals-observability-python && uvicorn app.main:app --port 8003 &
curl -s http://localhost:8003/telemetry/traces | python3 -m json.tool
```

In `svc-evals-observability-python/telemetry/tracer.py`, the sample trace carries the W3C header `00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01`. Break down the four hyphen-delimited fields before reading the spans:
1. `00`: W3C Trace Context version (`00`).
2. `4bf92f3577b34da6a3ce929d0e0e4736`: 16-byte (32-hex) `trace_id` shared across Go and Python services.
3. `00f067aa0ba902b7`: 8-byte (16-hex) `parent_id` representing the caller span that triggered this hop.
4. `01`: `trace-flags` (`01` = sampled; `00` = unsampled).

Plotting the five spans in `SAMPLE_TRACES` reveals both service execution time and uninstrumented transport gaps:

| Span # | Service | Operation | `start_ms` | `duration_ms` | End `ms` | What the Waterfall Tells You |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `svc-adk-orchestrator-go` | `POST /api/chat` | `0` | `482` | `482` | Root request envelope (`$0.0042` total attributed cost) |
| 2 | `svc-rag-python` | `POST /router/classify (gemma-4)` | `12` | `38` | `50` | `12ms` gap at start = Go HTTP parse + outbound TCP setup |
| 3 | `svc-rag-python` | `POST /rag/search (BM25 + RRF)` | `58` | `94` | `152` | Sequential after router (`8ms` serialization/queueing gap) |
| 4 | `svc-mcp-go` | `tools/call check_escalation_policy` | `162` | `21` | `183` | `10ms` gap before MCP call; runs sequentially after RAG |
| 5 | `svc-adk-orchestrator-go` | `gemini-3.1-pro-preview synthesis` | `195` | `270` | `465` | Dominates latency (`56%` of wall-clock time); `17ms` SSE flush tail |

Notice two concrete optimization opportunities directly visible in the waterfall:
- Spans 3 (`POST /rag/search`, `94ms`) and 4 (`tools/call check_escalation_policy`, `21ms`) currently execute back-to-back (`58ms -> 152ms -> 162ms -> 183ms`). Running them concurrently inside `errgroup.WithContext` (as shown in Chapter 1) shaves ~31ms off total latency without touching any model.
- Whenever you see a >20ms unattributed gap *between* child spans (for example, between Span 4 ending at `183ms` and Span 5 starting at `195ms`), look for synchronous JSON marshaling, large prompt assembly, or connection-pool exhaustion in the orchestrator.

To guarantee every Go service preserves the `trace_id` while minting a fresh `parent_id` per outbound hop, use explicit `traceparent` propagation middleware:

```go
package tracectx

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"net/http"
	"strings"
)

func NewSpanID() string {
	var b [8]byte
	_, _ = rand.Read(b[:])
	return hex.EncodeToString(b[:])
}

func NewTraceID() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	return hex.EncodeToString(b[:])
}

// ChildTraceparent parses an incoming W3C traceparent header (or starts a new root trace)
// and formats a fresh traceparent header with a new 8-byte child span ID.
func ChildTraceparent(incoming string) (traceID, childHeader string) {
	parts := strings.Split(strings.TrimSpace(incoming), "-")
	if len(parts) == 4 && len(parts[1]) == 32 && len(parts[2]) == 16 {
		traceID = parts[1]
		flags := parts[3]
		return traceID, fmt.Sprintf("00-%s-%s-%s", traceID, NewSpanID(), flags)
	}
	traceID = NewTraceID()
	return traceID, fmt.Sprintf("00-%s-%s-01", traceID, NewSpanID())
}

func ForwardTraceHeader(src *http.Request, dst *http.Request) string {
	traceID, child := ChildTraceparent(src.Header.Get("traceparent"))
	dst.Header.Set("traceparent", child)
	return traceID
}
```

> CAVEAT: Tail-based sampling collectors drop `00` traces only after a request finishes, which works well for capturing `100%` of `HTTP 5xx` and `SEV1` spikes while sampling `5%` of healthy `SEV3` traffic. However, if `svc-adk-orchestrator-go` does not forward the incoming `traceparent` `flags` bit consistently, downstream Python services may make conflicting head-sampling decisions and leave orphaned gaps in your waterfall.

---

## Chapter 9: Production War Stories: Model Deprecations, HTTP 404/503 Outages & Ollama Cold-Start Storms

Most GenAI outages in production are not exotic prompt-injection exploits; they are classic operational failures around model lifecycle, retry amplification, and local memory scheduling. The three war stories below capture failure patterns seen repeatedly in production backend deployments and the exact code defenses that eliminate them.

### 9.1 War Story 1: Silent Model Deprecations and Sudden HTTP 404 Cascades

**The Incident:** A fintech triage service pinned a dated preview model snapshot in a Kubernetes ConfigMap (`GEMINI_PRO_MODEL=gemini-1.5-pro-001` or an experimental preview tag). Six months later, at 02:00 UTC on the scheduled sunset date, the upstream provider retired the snapshot and began returning `HTTP 404 Not Found` (`models/<name> is not found for API version v1beta`). Because the orchestrator's HTTP client treated any non-200 response as transient, every worker looped through 5 exponential retries before failing, multiplying latency by `15x` and tripping gateway timeouts across all `SEV1` workflows.

**Why It Happened:** Treating `HTTP 404` and `HTTP 400` identically to `HTTP 503` wastes the entire per-request deadline retrying a permanently dead route. Furthermore, no synthetic canary tested model resolution prior to the sunset window.

**The Fix:**
1. **Never retry terminal `4xx` responses** (`400`, `401`, `403`, `404`), fail fast on that model ID and immediately step through an ordered fallback ring (`gemini-3.1-pro-preview` -> `gemini-3.5-flash` -> local `gemma-4` degraded triage).
2. **Externalize model IDs** via environment variables (`GEMINI_PRO_MODEL`, `GEMMA_ROUTER_MODEL` as used in `svc-rag-python/app/router.py`) and run a daily scheduled CI check calling `models.get` against both primary and fallback model IDs.

```go
package failover

import (
	"context"
	"errors"
	"fmt"
	"net/http"
)

type UpstreamError struct {
	StatusCode int
	Model      string
	Body       string
}

func (e *UpstreamError) Error() string {
	return fmt.Sprintf("model %s returned HTTP %d: %s", e.Model, e.StatusCode, e.Body)
}

func isTerminalModelError(err error) bool {
	var ue *UpstreamError
	if !errors.As(err, &ue) {
		return false
	}
	// 404 (deprecated/unknown model) and 400/401/403 must never be retried on the same model
	return ue.StatusCode == http.StatusNotFound ||
		ue.StatusCode == http.StatusBadRequest ||
		ue.StatusCode == http.StatusUnauthorized ||
		ue.StatusCode == http.StatusForbidden
}

// GenerateWithFallback steps immediately to the next model tier on 404/400 instead of sleeping in a retry loop.
func GenerateWithFallback(
	ctx context.Context,
	models []string,
	callFn func(ctx context.Context, model string) (string, error),
) (string, string, error) {
	var lastErr error
	for _, model := range models {
		if ctx.Err() != nil {
			return "", "", ctx.Err()
		}
		out, err := callFn(ctx, model)
		if err == nil {
			return out, model, nil
		}
		lastErr = err
		if isTerminalModelError(err) {
			// Deprecation/4xx on this model ID: log alert metric and step immediately to next fallback tier
			continue
		}
		// Transient (429/503) or unexpected error: break out and defer to caller's circuit breaker
		break
	}
	return "", "", fmt.Errorf("fallback aborted or model tiers exhausted (%v): %w", models, lastErr)
}
```

> WARNING: When failing over across model tiers (for instance, from `gemini-3.1-pro-preview` down to `gemini-3.5-flash` or local `gemma-4`), tag the response and OpenTelemetry span with `gen_ai.response.model` and surface a degraded-confidence flag to the orchestrator. Never silently execute an autonomous `SEV1` action using a smaller fallback model without triggering the `HITL` gate.

### 9.2 War Story 2: Upstream HTTP 503 Overload Storms and Retry Amplification

**The Incident:** During a regional provider brownout, the cloud LLM endpoint returned `HTTP 503 Service Unavailable` and `HTTP 429 Resource Exhausted` for 90 seconds. Each layer in the stack had "helpful" retry middleware: the frontend retried 3 times, `svc-adk-orchestrator-go` retried 3 times, and the internal Python SDK retried 3 times. A steady `100 RPS` baseline instantly amplified into `100 × 3 × 3 × 3 = 2,700 RPS`, pinning goroutines, exhausting local socket descriptors, and prolonging recovery by 15 minutes after the upstream provider recovered.

**The Fix:** Enforce **single-layer retries with jittered backoff**, honor `Retry-After` headers, and shed non-critical `SEV3` load or route it to a local SLM when the upstream error budget trips.

```python
import random
import time
from typing import Callable, TypeVar

T = TypeVar("T")
RETRYABLE_STATUS = {429, 502, 503, 504}


class UpstreamHTTPStatusError(Exception):
    def __init__(self, status_code: int, retry_after: float | None = None) -> None:
        super().__init__(f"Upstream HTTP {status_code}")
        self.status_code = status_code
        self.retry_after = retry_after


def call_with_bounded_jitter(
    fn: Callable[[], T],
    max_attempts: int = 3,
    base_delay_s: float = 0.25,
    max_delay_s: float = 4.0,
) -> T:
    """Retry only transient 429/5xx responses with full jitter; never stack retries across layers."""
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except UpstreamHTTPStatusError as exc:
            if exc.status_code not in RETRYABLE_STATUS or attempt == max_attempts:
                raise
            cap = min(max_delay_s, base_delay_s * (2 ** (attempt - 1)))
            sleep_s = random.uniform(0.0, cap)
            if exc.retry_after is not None:
                sleep_s = min(max_delay_s, max(sleep_s, exc.retry_after))
            # Note: inside async def FastAPI routes, use `await asyncio.sleep(sleep_s)` so the event loop is never blocked.
            time.sleep(sleep_s)
    raise RuntimeError("unreachable")
```

> DANGER: Never enable automatic HTTP retries on mutating MCP tool calls such as `create_incident` or payment ledger writes unless an `idempotency_key` is verified by the receiving service (`svc-mcp-go`). A `503` or gateway timeout frequently occurs *after* the downstream server committed the mutation and before the response reached the client.

### 9.3 War Story 3: Ollama Cold-Start Storms and Memory Thrashing

**The Incident:** A platform team deployed `ollama-go-guide`-style SLM sidecars for `smollm2:135m` (`~270 MB`) and `gemma-4` on shared nodes using Ollama's default `keep_alive` (`5m`) and a flat `30s` `http.Client.Timeout`. After a quiet 6-minute window, 40 concurrent requests arrived at 09:00 AM. Ollama began loading weights from disk into RAM, the first batch timed out at `30s` waiting for response headers, Kubernetes liveness probes (pointing at a model inference check instead of process health) failed and sent `SIGKILL`, and the freshly restarted container repeated the exact same cold-start storm for 20 minutes.

**The Fix:**
1. **Decouple `/health` from `/ready`:** `/health` checks only that the Ollama daemon process responds (`GET /api/tags` in <100ms). `/ready` runs `WarmUpLocalModel` (`keep_alive: "-1"`) once during startup before Kubernetes attaches Service endpoints.
2. **Coalesce concurrent cold-loads with `singleflight`:** If a model ever evicts, allow only one goroutine to warm it while peers wait on the shared result instead of slamming Ollama with 40 parallel load attempts.
3. **Cap concurrent loaded models:** Set `OLLAMA_MAX_LOADED_MODELS=1` (or size RAM strictly to `sum(model_footprints) * 1.35` for KV caches) so two models never evict each other in a thrash loop.

| Outage Class | Typical HTTP / OTel Signature | Root Cause | Immediate Runbook Action | Long-Term Code Guardrail |
| --- | --- | --- | --- | --- |
| **Model Deprecation** | Spike in `HTTP 404` on `gen_ai.request.model`; fast failure | Sunset snapshot or typo in env config | Flip `GEMINI_PRO_MODEL` / `GEMMA_ROUTER_MODEL` env var | Non-retryable `4xx` classifier + ordered fallback ring + daily model canary |
| **Upstream Overload** | `HTTP 429` / `503`, elevated `TTFT`, goroutine pool saturation | Regional quota exhaustion + multi-layer retry storm | Shed `SEV3` traffic; route classification to local SLM tier | Single-layer jittered backoff + `Retry-After` + circuit breaker |
| **Ollama Cold-Start Storm** | `ResponseHeaderTimeout` exceeded, pod `OOMKilled` / `CrashLoopBackOff` | `5m` idle eviction + parallel load + inference inside liveness probe | Increase `keep_alive`, separate `/health` from `/ready` | Startup `WarmUpLocalModel`, `singleflight` load gate, `ResponseHeaderTimeout: 60s` |

---

## Chapter 10: Complete Glossary, FAQ & Recommended Reading Path

### 10.1 Complete Platform & GenAI Backend Glossary

| Term | Practical Definition in `genai-engineering-platform` | Where to Inspect in Repo |
| --- | --- | --- |
| **A2A (Agent-to-Agent)** | Open protocol for multi-agent delegation across process boundaries using typed task states (`submitted`, `working`, `input-required`, `completed`). | `svc-adk-orchestrator-go/` |
| **ACL Pre-Filtering** | Applying tenant, `industry`, and `acl_group` filters *before* computing vector or BM25 scores so unauthorized chunks never enter the prompt. | `svc-rag-python/app/hybrid_rag.py` |
| **BM25** | Sparse lexical scoring algorithm that rewards exact keyword matches (`OOMKilled`, `MRN-44821`, error codes) where dense embeddings blur meaning. | `svc-rag-python/app/hybrid_rag.py` |
| **Cascade Router** | Multi-tier dispatcher combining regex checks, a fast local SLM (`gemma-4`), and cloud frontier models (`gemini-3.1-pro-preview`) for `SEV1` / multi-hop RCA. | `svc-rag-python/app/router.py` |
| **Deterministic Eval Gate** | Fast, zero-cost CI assertions (`pytest`) verifying routing tier, `requires_hitl`, keyword grounding, and schema invariants on every PR. | `svc-evals-observability-python/evals/runner.py` |
| **Golden Case** | Versioned test fixture (`GoldenCase`) pairing a realistic user query with expected severity, model tier, HITL flag, and mandatory evidence terms. | `svc-evals-observability-python/evals/runner.py` |
| **Groundedness** | Metric measuring whether claims in a generated response are supported by retrieved RAG chunks or tool outputs rather than parametric memory. | `svc-evals-observability-python/` |
| **HITL Checkpoint** | Execution pause (`input-required`) that persists graph state for `SEV1` or high-blast-radius mutations until an operator explicitly approves. | `svc-adk-orchestrator-go/internal/agents/graph.go` |
| **HMAC `policy_approval_token`** | Time-bucketed cryptographic token minted by `check_escalation_policy` and verified in Go code before `create_incident` executes. | `svc-mcp-go/internal/mcp/server.go` |
| **HNSW** | Hierarchical Navigable Small World graph index enabling sub-linear approximate nearest-neighbor vector search at scale. | `svc-rag-python/` & `book/vol2_rag.md` |
| **Idempotency Key** | Client-supplied unique token checked by mutating endpoints (`create_incident`) so network retries never double-execute side effects. | `svc-mcp-go/internal/mcp/server.go` |
| **KV Cache** | Per-request GPU/RAM buffer storing attention keys and values for prior tokens; grows linearly with context length and drives SLM memory sizing. | `book/vol1_foundations.md` |
| **LLM-as-a-Judge** | Using a fast structured model (`gemini-3.5-flash`) with a strict rubric to score faithfulness and completeness on open-ended responses. | `svc-evals-observability-python/evals/runner.py` |
| **MCP (Model Context Protocol)** | JSON-RPC 2.0 protocol (`stdio` or Streamable HTTP) standardizing how agents discover and invoke Tools, Resources, and Prompts. | `svc-mcp-go/` & `.mcp.json` |
| **OTel GenAI Conventions** | Standardized OpenTelemetry span attributes (`gen_ai.system`, `gen_ai.request.model`, token usage, cost) for vendor-neutral APM tracing. | `svc-evals-observability-python/telemetry/tracer.py` |
| **Prefill vs. Decode** | Prefill processes the input prompt in parallel (compute-bound, drives TTFT); Decode generates output tokens sequentially (memory-bandwidth-bound). | `book/vol1_foundations.md` |
| **RRF (Reciprocal Rank Fusion)** | Rank aggregation formula (`1 / (k + rank)`, with `k=60`) merging BM25 and dense cosine rankings without brittle score normalization. | `svc-rag-python/app/hybrid_rag.py` |
| **SLM (Small Language Model)** | Compact local or edge model (`smollm2:135m`, `qwen2.5:0.5b`, `gemma-4`) optimized for sub-50ms classification, scrubbing, and low-cost routing. | `ollama-go-guide/` & `MODEL_OPS.md` |
| **SSE Keepalive** | Periodic comment frame (`: keepalive\n\n`) paired with `X-Accel-Buffering: no` so reverse proxies do not drop idle streaming HTTP responses. | `svc-adk-orchestrator-go/cmd/orchestrator/main.go` |
| **W3C `traceparent`** | Standard HTTP header (`00-<trace_id>-<parent_id>-<flags>`) linking spans across Go orchestrators, Python RAG services, and MCP servers. | `svc-evals-observability-python/telemetry/tracer.py` |

### 10.2 Backend Engineer's FAQ

**1. When should I use Postgres `pgvector` instead of a dedicated vector database?**  
Use `pgvector` (or AlloyDB) whenever your corpus is under ~10M–50M chunks and your ACLs, tenant IDs, and transactional state already live in Postgres. Filtering ACLs inside a single SQL `JOIN` eliminates cross-database sync bugs. Adopt a dedicated engine like Qdrant or Pinecone only when vector memory footprint or QPS outgrows vertical Postgres scaling.

**2. Can I put an LLM call on a synchronous e-commerce checkout or payment API path?**  
No. Synchronous checkout APIs target `50ms–200ms` p99 SLOs, whereas cloud frontier inference has `200ms–1,500ms+` TTFT plus network variance. Keep checkout deterministic; run GenAI agents asynchronously over telemetry and webhook events.

**3. How do we run CI evals on every commit without burning API credits or flaking on rate limits?**  
Split evals into two tiers. Layer 1 runs on every pull request in deterministic offline mode (`GOOGLE_API_KEY` unset, testing routing decisions, `requires_hitl`, keyword grounding, and MCP contract validation via `pytest`). Layer 2 runs LLM-as-a-Judge (`gemini-3.5-flash`) on nightly builds or release tags.

**4. Why did my Go SSE endpoint disconnect after 30 seconds even though tokens were still generating?**  
Two common culprits: a global `http.Server.WriteTimeout` killing the long-lived TCP response (fix with `http.NewResponseController(w).SetWriteDeadline(time.Time{})`), or an upstream Nginx/ALB proxy closing idle connections between slow tool hops (fix with `: keepalive\n\n` every `10s–15s` and `X-Accel-Buffering: no`).

**5. Why not enforce HIPAA PHI scrubbing or `idempotency_key` checks inside the system prompt?**  
Prompts are probabilistic; prompt injection or a rare decoding sample can bypass prose instructions. Enforce regex/VPC Gemma scrubbing (`svc-rag-python/app/router.py`), workspace path sandboxing, and HMAC token + `idempotency_key` checks (`svc-mcp-go/internal/mcp/server.go`) in compiled Go or Python code so invalid calls fail closed.

**6. How do I rotate `MCP_HMAC_SECRET` in `svc-mcp-go` without breaking in-flight HITL approvals?**  
Configure dual-key verification (`[current_secret, previous_secret]`) for at least two token TTL buckets (`10 minutes`, since `signToken` uses 5-minute buckets). Mint all new tokens exclusively with `current_secret`, wait 10 minutes, then drop `previous_secret`.

**7. How does the platform behave when `GOOGLE_API_KEY` is unset in local development?**  
Every service degrades gracefully into deterministic mock mode (`svc-rag-python`, `svc-adk-orchestrator-go`, `svc-evals-observability-python`), returning realistic citations, trace waterfalls, and rubric scores so engineers can test the complete wire protocol (`SSE`, `JSON-RPC 2.0`, `HTTP REST`) offline.

**8. When should `router.py` keep a request on `gemma-4` versus escalating to `gemini-3.1-pro-preview`?**  
Keep intent classification, `SEV2`/`SEV3` status lookups, and PII/PHI scrubbing on the local `gemma-4` tier (`<50ms`, zero API egress). Escalate to `gemini-3.1-pro-preview` only when `SEV1` severity, multi-hop root-cause synthesis, or architectural comparison is required.

### 10.3 Recommended Reading Path (Volumes 1 to 5 & Repo Labs)

Follow the path tailored to your engineering role rather than reading strictly linearly:

| Role / Track | Recommended Reading Order | Hands-On Code & Lab Path |
| --- | --- | --- |
| **Backend / API Engineer** | **Vol. 1** (`vol1_foundations.md`) -> **Vol. 2** (`vol2_rag.md`) -> **Vol. 3** (`vol3_tools_mcp.md`) -> **Vol. 5 Ch. 1–3, 8** | `ollama-go-guide/` -> `svc-rag-python/` -> `svc-mcp-go/` -> `make test-all` |
| **Agent / Tooling Developer** | **Vol. 3** (`vol3_tools_mcp.md`) -> **Vol. 4** (`vol4_harnesses.md`) -> **Vol. 5 Ch. 1, 7, 8** | `mini-agent-go/` -> `mini-agent-cli/` -> `svc-adk-orchestrator-go/` |
| **Platform / SRE / Security** | **Vol. 1** (KV cache & runtime) -> **Vol. 3** (HMAC & guardrails) -> **Vol. 5 Ch. 2–6, 8–9** | `svc-evals-observability-python/` -> `MODEL_OPS.md` -> `docker-compose.yml` |

| Book Volume | Title & Core Focus | Reference Platform Modules |
| --- | --- | --- |
| **Volume 1** (`book/vol1_foundations.md`) | Foundations & Runtime Mechanics: tokens, prefill/decode, KV cache, structured outputs, local SLMs | `ollama-go-guide/`, `MODEL_OPS.md` |
| **Volume 2** (`book/vol2_rag.md`) | Retrieval-Augmented Generation (RAG), Hybrid Search (BM25 + Dense + RRF), ACLs, and data pipelines | `svc-rag-python/` |
| **Volume 3** (`book/vol3_tools_mcp.md`) | Tools, Function Calling, Model Context Protocol (MCP), and code-level guardrails | `svc-mcp-go/`, `.mcp.json` |
| **Volume 4** (`book/vol4_harnesses.md`) | Agent Harnesses, Tool Execution Loops, `AGENTS.md`/`SKILL.md`, and OS/workspace sandboxing | `mini-agent-go/`, `mini-agent-cli/`, `.claude/` |
| **Volume 5** (`book/vol5_prod_ops_landscape.md`) | Production Operations, Multi-Agent ADK/A2A, CI Evals, OTel, Cross-Industry Blueprints, War Stories & 2026 Landscape | `svc-adk-orchestrator-go/`, `svc-evals-observability-python/`, `web-academy/` |

> NOTE: To verify every module referenced across Volumes 1 through 5 in one pass, run `make test-all` at the repository root, then run `python3 book/build_pdf.py` to regenerate the unified single-page HTML/PDF edition after any documentation update.
