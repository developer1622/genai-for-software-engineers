from fastapi.testclient import TestClient

from app.hybrid_rag import reciprocal_rank_fusion
from app.main import app

client = TestClient(app)


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["chunks_indexed"] >= 4


def test_rrf_fuses_ranks():
    scores = reciprocal_rank_fusion({"a": 1, "b": 2}, {"b": 1, "c": 3}, k=60)
    assert scores["b"] > scores["a"] > scores["c"]


def test_hybrid_search_returns_scored_chunks():
    resp = client.post("/rag/search", json={"query": "settlement p99 latency idempotency", "industry": "fintech"})
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert len(results) >= 1
    assert "rrf_score" in results[0]
    assert "bm25_score" in results[0]
    assert "vector_score" in results[0]


def test_router_escalates_sev1_and_detects_pii():
    resp = client.post("/router/classify", json={"query": "SEV1 FHIR outage for patient SSN 123-45-6789"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["tier"] == "llm"
    assert data["severity"] == "SEV1"
    assert data["industry"] == "healthcare"
    assert data["pii_detected"] is True
