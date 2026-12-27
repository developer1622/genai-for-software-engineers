from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_evals_run_16_cases():
    resp = client.post("/evals/run")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 16
    assert data["passed"] == 16
    assert data["pass_rate"] == 1.0


def test_telemetry_traces():
    resp = client.get("/telemetry/traces")
    assert resp.status_code == 200
    assert len(resp.json()["traces"]) >= 1
