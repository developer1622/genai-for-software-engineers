from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np

from app.chunker import DocumentChunk, chunk_markdown


@dataclass
class ScoredChunk:
    chunk: DocumentChunk
    vector_score: float
    bm25_score: float
    rrf_score: float
    rerank_score: float
    vector_rank: int
    bm25_rank: int


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def _deterministic_embed(text: str, dim: int = 64) -> np.ndarray:
    """Deterministic unit-norm vector for offline/demo mode when GOOGLE_API_KEY is unset."""
    vec = np.zeros(dim, dtype=np.float32)
    tokens = _tokenize(text)
    if not tokens:
        return vec
    for tok in tokens:
        h = hash(tok) % dim
        vec[h] += 1.0
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 0 else vec


def embed_texts(texts: list[str]) -> list[np.ndarray]:
    """Uses official google-genai client.models.embed_content (text-embedding-004) when configured."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            model = os.getenv("EMBEDDING_MODEL", "text-embedding-004")
            resp = client.models.embed_content(model=model, contents=texts)
            return [np.array(e.values, dtype=np.float32) for e in resp.embeddings]
        except Exception:
            pass
    return [_deterministic_embed(t) for t in texts]


def reciprocal_rank_fusion(
    vector_ranks: dict[str, int],
    bm25_ranks: dict[str, int],
    k: int = 60,
) -> dict[str, float]:
    """Fuse dense vector and lexical BM25 rankings using Reciprocal Rank Fusion (RRF)."""
    all_ids = set(vector_ranks) | set(bm25_ranks)
    scores: dict[str, float] = {}
    for cid in all_ids:
        score = 0.0
        if cid in vector_ranks:
            score += 1.0 / (k + vector_ranks[cid])
        if cid in bm25_ranks:
            score += 1.0 / (k + bm25_ranks[cid])
        scores[cid] = round(score, 6)
    return scores


class HybridRAGStore:
    def __init__(self) -> None:
        self.chunks: list[DocumentChunk] = []
        self.embeddings: list[np.ndarray] = []
        self.doc_tokens: list[list[str]] = []
        self.df: Counter[str] = Counter()

    def ingest_markdown(
        self,
        doc_id: str,
        title: str,
        markdown: str,
        industry: str,
        service: str,
        acl_group: str = "engineering",
    ) -> list[DocumentChunk]:
        new_chunks = chunk_markdown(doc_id, title, markdown, industry, service, acl_group)
        if not new_chunks:
            return []
        vecs = embed_texts([c.content for c in new_chunks])
        for c, v in zip(new_chunks, vecs):
            tokens = _tokenize(c.content)
            self.chunks.append(c)
            self.embeddings.append(v)
            self.doc_tokens.append(tokens)
            for term in set(tokens):
                self.df[term] += 1
        return new_chunks

    def _bm25_score(self, query_tokens: list[str], idx: int, avgdl: float, k1: float = 1.5, b: float = 0.75) -> float:
        doc = self.doc_tokens[idx]
        if not doc or not query_tokens:
            return 0.0
        tf = Counter(doc)
        n = len(self.chunks)
        dl = len(doc)
        score = 0.0
        for q in query_tokens:
            if q not in tf:
                continue
            df = self.df.get(q, 0)
            idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            freq = tf[q]
            denom = freq + k1 * (1.0 - b + b * (dl / max(avgdl, 1.0)))
            score += idf * ((freq * (k1 + 1.0)) / denom)
        return round(score, 4)

    def search(
        self,
        query: str,
        top_k: int = 4,
        industry: str | None = None,
        acl_group: str | None = None,
    ) -> list[ScoredChunk]:
        if not self.chunks:
            return []
        q_vec = embed_texts([query])[0]
        q_tokens = _tokenize(query)
        avgdl = sum(len(d) for d in self.doc_tokens) / max(len(self.doc_tokens), 1)

        candidates: list[int] = []
        for idx, ch in enumerate(self.chunks):
            if industry and ch.industry != industry:
                continue
            if acl_group and ch.acl_group not in (acl_group, "public", "engineering"):
                continue
            candidates.append(idx)

        if not candidates:
            return []

        vec_scores: dict[str, float] = {}
        bm25_scores: dict[str, float] = {}
        by_id: dict[str, DocumentChunk] = {}

        for idx in candidates:
            ch = self.chunks[idx]
            by_id[ch.chunk_id] = ch
            v = self.embeddings[idx]
            denom = float(np.linalg.norm(q_vec) * np.linalg.norm(v))
            cos = float(np.dot(q_vec, v) / denom) if denom > 0 else 0.0
            vec_scores[ch.chunk_id] = round(cos, 4)
            bm25_scores[ch.chunk_id] = self._bm25_score(q_tokens, idx, avgdl)

        vec_ordered = sorted(vec_scores.items(), key=lambda x: x[1], reverse=True)
        bm25_ordered = sorted(bm25_scores.items(), key=lambda x: x[1], reverse=True)
        vec_ranks = {cid: rank for rank, (cid, _) in enumerate(vec_ordered, start=1)}
        bm25_ranks = {cid: rank for rank, (cid, _) in enumerate(bm25_ordered, start=1)}

        rrf_scores = reciprocal_rank_fusion(vec_ranks, bm25_ranks, k=60)
        fused = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

        results: list[ScoredChunk] = []
        for cid, rrf in fused:
            ch = by_id[cid]
            overlap = len(set(q_tokens) & set(_tokenize(ch.content))) / max(len(set(q_tokens)), 1)
            rerank = round(min(1.0, (rrf * 18.0) + (0.45 * overlap) + (0.25 * vec_scores[cid])), 4)
            results.append(
                ScoredChunk(
                    chunk=ch,
                    vector_score=vec_scores[cid],
                    bm25_score=bm25_scores[cid],
                    rrf_score=rrf,
                    rerank_score=rerank,
                    vector_rank=vec_ranks[cid],
                    bm25_rank=bm25_ranks[cid],
                )
            )
        results.sort(key=lambda r: r.rerank_score, reverse=True)
        return results


def seed_default_knowledge(store: HybridRAGStore) -> None:
    docs = [
        (
            "fin-settlement-sla",
            "FinTech Ledger Settlement SLA",
            "# Settlement Latency\nPayments settlement p99 latency above 450ms for 5 minutes triggers SEV1 escalation.\n\n# Idempotency Policy\nAll ledger retry calls must pass an idempotency_key and verified HMAC policy_approval_token.",
            "fintech",
            "payments-ledger",
            "engineering",
        ),
        (
            "hc-fhir-hipaa",
            "Healthcare FHIR API & HIPAA Guardrails",
            "# PII & PHI Scrubbing\nUse local or edge Gemma models to scrub SSN, MRN, and DOB before sending payloads to frontier Gemini reasoning models.\n\n# Escalation\nFHIR gateway 5xx rate exceeding 1.5% pages the HIPAA On-Call Lead within 5 minutes.",
            "healthcare",
            "fhir-gateway",
            "engineering",
        ),
        (
            "ops-k8s-runbook",
            "DevOps Kubernetes CrashLoop Runbook",
            "# CrashLoopBackOff Triage\nInspect pod OOMKilled events, recent image rollouts, and checkout-api connection pool saturation.\n\n# Rollback Gate\nSEV1 production rollbacks require Human-in-the-Loop approval before calling create_incident.",
            "devops",
            "eks-platform",
            "engineering",
        ),
        (
            "ecom-checkout-slo",
            "E-Commerce Checkout Recovery SLO",
            "# Checkout Drop Alert\nIf cart-to-order conversion drops more than 8% over 10 minutes, check Redis lock contention and payment gateway timeouts.\n\n# Mitigation\nEnable graceful degradation banner and route complex root-cause synthesis to gemini-2.5-pro.",
            "ecommerce",
            "checkout-api",
            "engineering",
        ),
    ]
    for doc in docs:
        store.ingest_markdown(*doc)
