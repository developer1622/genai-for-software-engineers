# svc-rag-python — Hybrid RAG, Embeddings & SLM Cascade Router

## 1. What We Are Building & Why Python
This service implements structure-aware Markdown chunking, embeddings (`text-embedding-004`), Hybrid Search (Dense Cosine + BM25 + Reciprocal Rank Fusion + Reranking), and a Gemma-to-Gemini cascade router. **Python** is chosen because NumPy, scientific vector math, evaluation utilities, and the official `google-genai` SDK are first-class in the Python ecosystem.

## 2. Architecture & Wire Flow
```text
Client / Go ADK
   |
   +--> POST /router/classify  (Gemma SLM intent + PII check -> Gemini 2.5 Pro escalation)
   +--> POST /rag/ingest       (Markdown chunker -> embeddings -> BM25 index)
   +--> POST /rag/search       (Dense Cosine + BM25 -> RRF -> Rerank + ACL filter)
   +--> POST /rag/answer       (Grounded synthesis with inline [n] citations)
```

## 3. Prerequisites & Configuration
- Python 3.12+ and `uv`
- Env vars: `GOOGLE_API_KEY` (optional; falls back to deterministic offline embeddings), `EMBEDDING_MODEL=text-embedding-004`, `GEMMA_ROUTER_MODEL=gemma-3-4b-it`, `GEMINI_PRO_MODEL=gemini-2.5-pro`.
- Port: `8001`
- `.gitignore`: `.venv/`, `__pycache__/`, `.env`, `*.pyc`.

## 4. Run Locally & Test
```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest -v
uvicorn app.main:app --reload --port 8001
curl -s http://localhost:8001/rag/search -H "Content-Type: application/json" \
  -d '{"query":"settlement latency","industry":"fintech"}'
```

## 5. Engineering Gotchas & Production Trade-offs
- **ACL Filtering Before Reranking**: Filter `acl_group` before spending compute on cross-encoder or Gemini reranking.
- **RRF Constant (`k=60`)**: Prevents a single high-rank outlier from dominating both lexical and semantic signals.
- **Offline Determinism**: Keep a deterministic embedding fallback for CI and local demos.
