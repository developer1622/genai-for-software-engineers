# mini-agent-go — Coding Agent Harness in Go (MVP)

A minimal, zero-dependency Go replica of **agy / Claude Code / Codex / VS Code Copilot Chat** showing the exact loop every modern coding agent runs under the hood.

## 5 Core Concepts Explained for Backend Engineers
1. **Context Assembly (`LoadSystemPrompt`)** — Reads `AGENTS.md` / `CLAUDE.md` and prepends it to the model's `system_instruction`. Think of it like loading `/etc/profile` or service config on startup.
2. **Typed Tool Registry (`ListFiles`, `ReadFile`, `RunShellReadonly`)** — Models cannot touch your disk directly. They emit structured requests that your Go code validates and executes.
3. **Path & Command Sandboxing (`SafePath`)** — Enforced in Go code (`filepath.Clean` + prefix check + shell allowlist), never left to prompt instructions alone.
4. **Token Budgets & Truncation** — `ReadFile` caps output at 4,000 bytes so a huge log file cannot blow up the context window or latency.
5. **Traceability (`TraceEvent`)** — Records every step, action, and observation as structured JSON so you can debug agent behavior like distributed traces.

## Run & Test
```bash
cd mini-agent-go
go test -race -v ./...

# Offline demo (no key needed)
go run ./cmd/agent "Summarize this repo"

# Live Gemini call
export GOOGLE_API_KEY="<your-key>"
go run ./cmd/agent "Explain how SafePath protects the workspace"
```
