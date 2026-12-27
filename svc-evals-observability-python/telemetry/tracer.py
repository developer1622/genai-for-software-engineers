from __future__ import annotations

import time
from typing import Any


SAMPLE_TRACES: list[dict[str, Any]] = [
    {
        "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
        "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        "root_query": "SEV1 payments settlement p99 latency 600ms",
        "total_duration_ms": 482,
        "estimated_cost_usd": 0.0042,
        "spans": [
            {"service": "svc-adk-orchestrator-go", "operation": "POST /api/chat", "start_ms": 0, "duration_ms": 482, "status": "ok"},
            {"service": "svc-rag-python", "operation": "POST /router/classify (gemma-3-4b-it)", "start_ms": 12, "duration_ms": 38, "status": "ok"},
            {"service": "svc-rag-python", "operation": "POST /rag/search (BM25 + RRF)", "start_ms": 58, "duration_ms": 94, "status": "ok"},
            {"service": "svc-mcp-go", "operation": "tools/call check_escalation_policy", "start_ms": 162, "duration_ms": 21, "status": "ok"},
            {"service": "svc-adk-orchestrator-go", "operation": "gemini-2.5-pro synthesis", "start_ms": 195, "duration_ms": 270, "status": "ok"},
        ],
        "timestamp": time.time(),
    }
]


def get_traces() -> list[dict[str, Any]]:
    return SAMPLE_TRACES
