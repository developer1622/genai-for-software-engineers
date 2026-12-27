# Complete GenAI Engineering Guide for Developers (December 2026 Edition)

Written for engineers of every experience level—from students writing their first API to staff engineers designing distributed systems. Every AI concept maps directly to familiar software engineering primitives.

---

## Part 1: The Core Mental Model (Zero Fluff)

### 1. Function vs. Tool vs. MCP
| Layer | What It Actually Is | Backend Analogy |
| --- | --- | --- |
| **Function** | Plain Go/Python code (`func CreateIncident(...)`) | Business logic / handler |
| **Tool** | Function + JSON Schema (`name`, `description`, `parameters`) pasted into the prompt | API endpoint + OpenAPI spec |
| **MCP (Model Context Protocol)** | Standard JSON-RPC 2.0 network/process protocol (`stdio` or Streamable HTTP) | USB-C port / gRPC contract so any AI client can plug in |

### 2. How Does the Model Know a Tool Exists?
On every single HTTPS request, your host app literally pastes the tool schemas into the prompt's system context.
- **Runtime (in-context learning)**: the model reads the descriptions just like any other text.
- **Training time (post-training)**: the model learned to emit structured tool-call JSON instead of prose when a request matches a tool description.

### 3. Why Code-Level Guardrails Beat Prompt-Only Safety
Never trust a prompt alone to protect production systems:
1. `check_escalation_policy` evaluates rules in Go and mints a signed **HMAC `policy_approval_token`**.
2. `create_incident` checks that token AND deduplicates by **`idempotency_key`** inside Go code (`svc-mcp-go/internal/mcp/server.go`).
3. If the model skips policy or retries on timeout, Go returns a structured JSON error so the model self-corrects without double-paging on-call.

### 4. How Coding Agents (`agy`, Claude Code, Codex, OpenCode, VS Code Copilot) Work
They are normal user-space processes running a `while` loop under your OS user permissions:
- **Built-in Host Tools**: `read_file`, `edit_file`, `grep`/`glob`, `bash` (`open`/`read`/`write`/`fork`/`execve`).
- **IDE Bridge Tools**: LSP diagnostics, go-to-definition, `@workspace` semantic search.
- **MCP Tools**: out-of-process local child (`stdio`) or remote HTTP/SSE JSON-RPC 2.0 servers.
- **Cloud Vendor Tools**: web search / fetch executed on the provider's backend.

### 5. Where `.md` Files, RAG, Tools, and MCP Fit in One Request
| Need | Mechanism | Analogy |
| --- | --- | --- |
| Always follow repo conventions | `AGENTS.md` / `CLAUDE.md` | Handbook taped to your monitor |
| On-demand multi-step checklist | `SKILL.md` (lazy-loaded) | Runbook pulled off the shelf |
| Search across thousands of docs | RAG (keywords + embeddings) | Search index before answering |
| Edit files / run tests locally | Built-in host tools | Your hands on the keyboard |
| Query Jira / Postgres / PagerDuty | MCP Server (`stdio` / HTTP) | USB-C port for external systems |

### 6. MCP's Three Primitives
| Primitive | Who Controls It? | REST Analogy | Wire Method |
| --- | --- | --- | --- |
| **Tools** | Model-controlled | `POST` / mutation | `tools/call` |
| **Resources** | App / Client-controlled | `GET` read-only URI | `resources/read` |
| **Prompts** | User-controlled (`/slash`) | Parameterized template | `prompts/get` |

---

## Part 2: Real-World Use Cases Across Industries

1. **FinTech & Banking** — Automated settlement triage, fraud explanation, policy-gated incident creation with mandatory idempotency keys and HMAC audit trails.
2. **Healthcare & Life Sciences** — Edge PII/PHI scrubbing with small open models (Gemma) before routing complex clinical or FHIR gateway incidents to frontier reasoning models (Gemini 2.5 Pro).
3. **DevOps & Cloud SRE** — Autonomous `CrashLoopBackOff` triage, log/trace correlation, runbook lookup via Hybrid RAG, and Human-in-the-Loop (HITL) approval gates before SEV1 rollbacks.
4. **E-Commerce & Retail** — Real-time checkout conversion drop investigation, Redis lock contention checks, and grounded customer support assistants citing live order/policy docs.
5. **Developer Productivity** — Repository-aware coding agents (`agy`, Claude Code, Codex, OpenCode, VS Code Copilot) running tests, drafting PRs, and enforcing `AGENTS.md` standards.
6. **Security & Compliance** — Automated PR security review, policy-as-code verification (OPA/Rego), and audit-ready distributed tracing via OpenTelemetry.

---

## Part 3: Open-Source vs. Commercial & Hyperscaler Landscape (December 2026)

| Category | Open-Source / Self-Hosted | Commercial & Hyperscaler Leaders |
| --- | --- | --- |
| **Foundation LLMs** | Gemma 3/4, Llama, Qwen, DeepSeek, Mistral | Google **Gemini 2.5 Pro/Flash**, Anthropic **Claude**, OpenAI **GPT**, AWS **Nova** |
| **Local / Self-Hosted Serving** | **vLLM**, **Ollama**, **llama.cpp**, **SGLang** | **Google Vertex AI**, **AWS Bedrock**, **Azure AI Foundry** |
| **Embeddings & Vector DBs** | **pgvector**, **Qdrant**, **Milvus**, **Weaviate**, **Chroma** | **Vertex AI Vector Search**, **AlloyDB**, **Pinecone**, **Azure AI Search** |
| **Agent Frameworks** | **Google ADK (Go & Python)**, LangGraph, CrewAI, AutoGen | **Vertex AI Agent Engine**, **AWS Bedrock Agents / Strands**, **Azure AI Agent Service** |
| **Coding Agents / Harnesses** | **OpenCode**, **Aider**, **Continue.dev**, `mini-agent-go` (this repo) | **Antigravity (`agy`)**, **Claude Code**, **OpenAI Codex CLI**, **VS Code GitHub Copilot** |
| **Tool & Context Protocol** | **MCP** (`modelcontextprotocol`), **A2A** (`a2a-go/v2`) | Managed MCP gateways across Google Cloud, AWS, Azure, GitHub |
| **Evals & Observability** | **OpenTelemetry**, **Phoenix (Arize)**, **Langfuse**, **DeepEval**, `pytest` | **Google Cloud Trace**, **Vertex AI GenAI Eval**, **LangSmith**, **Braintrust** |
| **Policy & Guardrails** | **OPA (Open Policy Agent)**, HMAC tokens, OS Landlock/Seatbelt | **Google Cloud Model Armor**, **AWS Bedrock Guardrails**, **Azure AI Content Safety** |

---

## Part 4: What Hyperscalers & Famous Vendors Are Making Easy for You

- **Google Cloud**: Unified `google-genai` SDK across Gemini 2.5, Gemma 3/4, and `text-embedding-004`; **Google ADK (Go & Python)** + **A2A** for multi-agent graphs; **Vertex AI Agent Engine** & **AlloyDB/pgvector** for managed scaling.
- **AWS**: **Amazon Bedrock** for multi-model access, Knowledge Bases for managed RAG, **Bedrock Guardrails**, and **Strands Agents** SDK.
- **Microsoft Azure**: **Azure AI Foundry**, **Semantic Kernel**, enterprise Entra ID RBAC, and deep **GitHub Copilot** + VS Code MCP integration.
- **Anthropic**: **MCP** (open standard for Tools, Resources, Prompts), **Claude Code** CLI harness patterns (`CLAUDE.md`, progressive `SKILL.md`).
- **OpenAI**: **Codex CLI** OS-level sandboxing (`Seatbelt`/`Landlock`), structured outputs, and the Responses API.

---

## Part 5: Hands-On Map in This Repository

| Folder | What You Learn | Quick Command |
| --- | --- | --- |
| `web-academy/` | Interactive guide, OS-to-GenAI map, SVG diagrams, PDF export | `http://localhost:5173` |
| `mini-agent-go/` | Zero-dependency Go coding agent harness (`agy`/Claude Code MVP) | `cd mini-agent-go && go test -race -v ./...` |
| `mini-agent-cli/` | ~115-line Python coding agent harness (`google-genai`) | `cd mini-agent-cli && python3 agent.py` |
| `svc-rag-python/` | Simple Hybrid RAG (BM25 + embeddings + RRF) + Gemma router | `cd svc-rag-python && uvicorn app.main:app --port 8001` |
| `svc-mcp-go/` | Go MCP Server (Tools, Resources, Prompts, HMAC guardrails) | `cd svc-mcp-go && go test -race -v ./...` |
| `svc-adk-orchestrator-go/` | Go multi-agent gateway, SSE streaming, `/api/harness/inspect` | `cd svc-adk-orchestrator-go && go test -race -v ./...` |
| `svc-evals-observability-python/` | 16 golden eval cases + W3C `traceparent` waterfall traces | `cd svc-evals-observability-python && uvicorn app.main:app --port 8003` |
