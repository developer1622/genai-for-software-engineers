from __future__ import annotations

from fastapi import FastAPI
from evals.runner import run_eval_suite
from telemetry.tracer import get_traces

app = FastAPI(title="svc-evals-observability-python", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "svc-evals-observability-python"}


@app.post("/evals/run")
def evals_run() -> dict[str, object]:
    return run_eval_suite()


@app.get("/telemetry/traces")
def telemetry_traces() -> dict[str, object]:
    return {"traces": get_traces()}
