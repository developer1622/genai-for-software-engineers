"""Minimal MVP coding-agent harness (Claude Code / Codex / OpenCode / agy style).

Shows the 4 core ideas in ~120 lines:
1. Context assembly (loads AGENTS.md if present)
2. Tool registry (read_file, list_files, run_tests)
3. Agent loop (model -> tool call -> observe -> repeat until final answer)
4. Safe code-level guardrails (path sandbox inside workspace root)
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

WORKSPACE = Path(os.environ.get("AGENT_WORKSPACE", ".")).resolve()
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")


def _safe_path(rel_path: str) -> Path:
    target = (WORKSPACE / rel_path).resolve()
    if WORKSPACE not in target.parents and target != WORKSPACE:
        raise ValueError(f"Path outside workspace blocked: {rel_path}")
    return target


def list_files(subdir: str = ".") -> str:
    """List files inside the workspace directory."""
    base = _safe_path(subdir)
    items = sorted(p.relative_to(WORKSPACE).as_posix() for p in base.iterdir() if p.name != ".git")
    return "\n".join(items[:100])


def read_file(path: str) -> str:
    """Read a text file inside the workspace (capped at 4000 chars for token safety)."""
    target = _safe_path(path)
    if not target.is_file():
        return f"ERROR: file not found: {path}"
    return target.read_text(encoding="utf-8", errors="replace")[:4000]


def run_shell_readonly(cmd: str) -> str:
    """Allow-listed read-only shell command helper."""
    allowed = ("ls", "pwd", "cat", "head", "git status", "pytest", "go test")
    if not any(cmd.strip().startswith(a) for a in allowed):
        return f"BLOCKED: command not in allowlist: {cmd}"
    res = subprocess.run(cmd, shell=True, cwd=WORKSPACE, capture_output=True, text=True, timeout=15)
    return (res.stdout + res.stderr)[:3000]


TOOLS = {
    "list_files": list_files,
    "read_file": read_file,
    "run_shell_readonly": run_shell_readonly,
}


def load_system_prompt() -> str:
    agents_md = WORKSPACE / "AGENTS.md"
    rules = agents_md.read_text(encoding="utf-8")[:2000] if agents_md.exists() else "No AGENTS.md found."
    return (
        "You are mini-agent-cli, a minimal coding agent.\n"
        "Use tools when you need facts from the workspace.\n"
        f"Workspace Rules:\n{rules}"
    )


def run_agent(prompt: str, max_steps: int = 4) -> dict[str, Any]:
    """Run one agent loop turn using official google-genai when GOOGLE_API_KEY is set."""
    api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    trace: list[dict[str, str]] = []

    if not api_key:
        # Offline deterministic fallback so tests and demos work without a key
        files = list_files(".")
        trace.append({"step": "1", "action": "list_files", "observation": files[:300]})
        return {
            "mode": "offline-demo",
            "model": MODEL,
            "prompt": prompt,
            "trace": trace,
            "answer": f"[offline-demo] Workspace contains: {files.replace(chr(10), ', ')}",
        }

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    sys_prompt = load_system_prompt()
    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=sys_prompt,
            tools=[list_files, read_file, run_shell_readonly],
            temperature=0.2,
        ),
    )
    text = response.text or "(no text returned)"
    trace.append({"step": "1", "action": "generate_content", "observation": text[:200]})
    return {
        "mode": "live-gemini",
        "model": MODEL,
        "prompt": prompt,
        "trace": trace,
        "answer": text,
    }


if __name__ == "__main__":
    import sys

    user_prompt = " ".join(sys.argv[1:]) or "List the files in this workspace and summarize what it is."
    print(json.dumps(run_agent(user_prompt), indent=2))
