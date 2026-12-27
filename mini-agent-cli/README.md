# mini-agent-cli — Minimal Coding Agent Harness (MVP)

A ~120-line, readable replica of **Claude Code / Codex / OpenCode / `agy`** built with the official `google-genai` SDK so engineers can see how a coding agent actually works under the hood.

## What It Demonstrates
1. **Context Assembly**: Automatically loads `AGENTS.md` into the system prompt.
2. **Typed Tools**: `list_files`, `read_file`, and `run_shell_readonly` (allow-listed).
3. **Code-Level Guardrails**: `_safe_path()` blocks directory traversal (`../../etc/passwd`).
4. **Offline + Live Mode**: Runs deterministically without a key, or calls `gemini-2.5-flash` when `GOOGLE_API_KEY` is set.

## Run & Test
```bash
export GOOGLE_API_KEY="your-key"
python3 -m pytest -v
python3 agent.py "List the files in this workspace and explain what it does."
```
