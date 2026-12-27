# Operationalizing Models in Production: Lessons Learned (Local & Cloud)

A practical guide for backend and SRE engineers covering how to run, monitor, and protect **both local models (Ollama: `smollm2:135m`, `qwen2.5:0.5b`, `gemma3`) and cloud models (Google Gemini 2.5 Pro/Flash)**.

---

## 1. Real Lesson from This Session: Cold-Start Timeouts
When we ran `ollama-go-guide/main.go` against `smollm2:135m` (`270 MB`), our initial `30s` HTTP client timeout fired **while waiting for headers** because Ollama had to load the model weights from disk into RAM on the first request.

**What to do in production:**
- **Warm up models at startup** (or send a lightweight keep-alive ping during readiness checks).
- **Separate connect timeout from read/generation timeout** (e.g., `5s` connect, `90s+` generation for local CPU inference).
- **Never block user-facing HTTP workers** indefinitely—use `context.WithTimeout` and return structured fallback errors.

---

## 2. Local Model Footprint & Selection
| Model | Approximate Disk / RAM | Best Use Case | Trade-off |
| --- | --- | --- | --- |
| `smollm2:135m` | ~270 MB | Local smoke tests, toy routing, zero-cost CI | Weak reasoning & noisy JSON formatting |
| `qwen2.5:0.5b` | ~397 MB | Better instruction following at tiny RAM cost | Still limited for multi-step coding |
| `gemma3:1b` / `270m` | Small local footprint | Google ecosystem PII scrubbing & fast tagging | Needs escalation for complex tasks |
| `gemini-2.5-flash` | Cloud (Vertex AI / API) | Fast tool calling, summaries, high-volume tasks | Network latency + token billing |
| `gemini-2.5-pro` | Cloud (Vertex AI / API) | Deep reasoning, SEV1 root cause, architecture | Higher cost & TTFT |

---

## 3. Cascade Routing (Save Cost & Latency)
```text
Request -> Fast Check (Regex / Rules)
        -> Tiny Local SLM (smollm2 / Gemma) for classification & PII scrubbing
        -> Only escalate complex / SEV1 requests to Gemini 2.5 Pro
```
Never pay frontier-model prices for work a 10-line regex or a tiny local model can do.

---

## 4. Production Checklist (Before Shipping to Users)
1. **Timeouts & Retries** — Use bounded retries with exponential backoff; never retry non-idempotent tool calls without an `idempotency_key`.
2. **Code-Level Guardrails** — Validate HMAC policy tokens, JSON schemas, and workspace path boundaries in Go/Python code, never in prompts alone.
3. **Token Budgets & Truncation** — Cap file reads, RAG chunks, and tool outputs so one huge log file cannot blow up context or cost.
4. **Structured Observability** — Emit OpenTelemetry spans (`traceparent`) across Go ADK → Python RAG → Go MCP → Model so you can see exactly whether latency came from retrieval, cold-start, or token generation.
5. **Evals in CI** — Keep a small golden test suite (`svc-evals-observability-python/`) with deterministic assertions + rubric checks so prompt or model swaps never silently regress quality.
6. **Secret Hygiene** — Keep `GOOGLE_API_KEY` only in environment variables or a gitignored `.env` file. Never commit API keys to source control.
