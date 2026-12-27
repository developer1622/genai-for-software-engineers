import os
from pathlib import Path
import pytest

from agent import list_files, read_file, run_agent, run_shell_readonly, _safe_path


def test_path_sandbox_blocks_traversal():
    with pytest.raises(ValueError):
        _safe_path("../../etc/passwd")


def test_list_and_read_file():
    files = list_files(".")
    assert "agent.py" in files
    content = read_file("agent.py")
    assert "mini-agent-cli" in content


def test_shell_allowlist_blocks_destructive_command():
    out = run_shell_readonly("rm -rf /")
    assert out.startswith("BLOCKED:")


def test_run_agent_offline_or_live():
    result = run_agent("List the files in this workspace.")
    assert result["mode"] in ("offline-demo", "live-gemini")
    assert result["answer"]
