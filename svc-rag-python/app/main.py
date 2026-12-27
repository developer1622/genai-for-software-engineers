from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from app.hybrid_rag import HybridRAGStore, seed_default_knowledge
from app.router import RouteDecision, classify_with_gemma

app = FastAPI(title="svc-rag-python", version="0.1.0")
store = HybridRAGStore()
seed_default_knowledge(store)


class IngestRequest(BaseModel):
    doc_id: str
    title: str
    markdown: str
    industry: str = "devops"
    service: str = "platform"
    acl_group: str = "engineering"


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=4, ge=1, le=20)
    industry: str | None = None
    acl_group: str | None = "engineering"


class RouterRequest(BaseModel):
    query: str


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "svc-rag-python",
        "chunks_indexed": len(store.chunks),
    }


@app.post("/rag/ingest")
def rag_ingest(req: IngestRequest) -> dict[str, object]:
    created = store.ingest_markdown(
        doc_id=req.doc_id,
        title=req.title,
        markdown=req.markdown,
        industry=req.industry,
        service=req.service,
        acl_group=req.acl_group,
    )
    return {"doc_id": req.doc_id, "chunks_created": len(created)}


@app.post("/rag/search")
def rag_search(req: SearchRequest) -> dict[str, object]:
    hits = store.search(
        query=req.query,
        top_k=req.top_k,
        industry=req.industry,
        acl_group=req.acl_group,
    )
    return {
        "query": req.query,
        "results": [
            {
                "chunk_id": h.chunk.chunk_id,
                "doc_id": h.chunk.doc_id,
                "title": h.chunk.title,
                "industry": h.chunk.industry,
                "service": h.chunk.service,
                "heading": h.chunk.heading,
                "content": h.chunk.content,
                "vector_score": h.vector_score,
                "bm25_score": h.bm25_score,
                "rrf_score": h.rrf_score,
                "rerank_score": h.rerank_score,
                "vector_rank": h.vector_rank,
                "bm25_rank": h.bm25_rank,
            }
            for h in hits
        ],
    }


@app.post("/rag/answer")
def rag_answer(req: SearchRequest) -> dict[str, object]:
    hits = store.search(query=req.query, top_k=req.top_k, industry=req.industry, acl_group=req.acl_group)
    citations = [f"[{i+1}] {h.chunk.doc_id} ({h.chunk.heading})" for i, h in enumerate(hits)]
    summary = " ".join(h.chunk.content for h in hits[:2]) if hits else "No grounded chunks found."
    return {
        "query": req.query,
        "answer": f"Grounded synthesis: {summary}",
        "citations": citations,
        "chunks_used": len(hits),
    }


@app.post("/router/classify", response_model=RouteDecision)
def router_classify(req: RouterRequest) -> RouteDecision:
    return classify_with_gemma(req.query)
