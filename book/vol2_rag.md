# GenAI Engineering for Backend Engineers: Volume 2
## Retrieval-Augmented Generation (RAG), Hybrid Search, and Grounded Systems

> **Scope:** A practical engineering handbook mapping RAG primitives directly to databases, indexes, ACLs, and RPC pipelines, with production code from [`svc-rag-python/`](../svc-rag-python/README.md) and PostgreSQL/`pgvector`.

---

## Executive Mental Model

An LLM is a **stateless CPU** with frozen weights and a bounded **L1 cache** (its context window). It has no access to your internal incident runbooks or recent schema changes unless you send them in the request payload, and when facts are missing, it predicts plausible tokens anyway.

**RAG** applies a standard backend pattern: **query an authorized search index first, then pass the matching records to the response formatter.**

| Backend Primitive | RAG Equivalent | Implementation in `svc-rag-python/` |
| --- | --- | --- |
| ETL & Schema Normalization | Structure-aware Markdown chunking | `chunk_markdown()` (`app/chunker.py`) |
| Semantic Feature Array | Dense `float32[]` embedding | `embed_texts()` (`app/hybrid_rag.py`) |
| Row-Level Security / `WHERE` | ACL & tenant pre-filtering | `acl_group` filter (`HybridRAGStore.search()`) |
| Inverted Full-Text Index (`GIN`) | BM25 lexical scoring | `_bm25_score()` (`app/hybrid_rag.py`) |
| Multi-Index Rank Merge | Reciprocal Rank Fusion (`RRF`) | `reciprocal_rank_fusion()` (`app/hybrid_rag.py`) |
| Secondary Precision Sort | Cross-encoder / heuristic reranker | `rerank_score` sort (`HybridRAGStore.search()`) |
| Foreign-Key Audit Reference | Inline `[n]` citation grounding | `rag_answer()` (`app/main.py`) |

---

## Chapter 1: RAG in 4 Plain Steps (Search First, Then Answer)

Every production RAG system executes four concrete steps across an offline write path and an online read path:

```text
WRITE PATH (Ingest)
  Raw Markdown / Runbooks
     |--> [Step 1: Structure-Aware Chunk & Index]
             Split on headings + paragraphs -> Attach metadata & acl_group
             +--> Dense Vector (text-embedding-004) -> Vector Index (HNSW/ScaNN)
             +--> Tokenized Terms (BM25 / tsvector) -> Inverted Index (GIN)

READ PATH (/rag/search & /rag/answer)
  Query + Caller Identity (acl_group, industry)
     |--> [Step 2: ACL & Scope Pre-Filter] (WHERE acl_group = ANY($1))
     |       +--> Branch A: Dense Cosine Search (semantic intent)
     |       +--> Branch B: BM25 Lexical Search  (exact tokens/IDs)
     |--> [Step 3: Fuse & Rerank]
     |       RRF (k=60) -> Rerank top 30-50 -> Keep top 4-6 chunks
     +--> [Step 4: Ground & Cite]
             Inject [1]..[n] chunks -> Closed-world prompt -> Verify citations
```

1. **Step 1: Chunk & Index:** Split large docs along logical headings into self-contained `DocumentChunk` records, attach `doc_id`, `service`, `industry`, and `acl_group`, compute dense embeddings, and update the lexical index.
2. **Step 2: Pre-Filter by ACL:** Restrict the search space to rows the caller is authorized to read *before* running similarity math.
3. **Step 3: Retrieve, Fuse & Rerank:** Run dense vector search (synonyms/intent) and BM25 lexical search (exact error codes/keys) in parallel, merge ranks with **Reciprocal Rank Fusion (RRF)**, and rerank the top candidates down to 4–6 chunks.
4. **Step 4: Ground & Cite:** Pass only those top chunks into the LLM prompt with `[1]..[n]` labels, require inline citations or explicit abstention, and verify citation bounds in application code.

In [`svc-adk-orchestrator-go/internal/agents/graph.go`](../svc-adk-orchestrator-go/internal/agents/graph.go), the Go orchestrator treats retrieval as an explicit RPC hop: `POST /router/classify` (Gemma intent/PII check) $\rightarrow$ `POST /rag/search` (`svc-rag-python`, port `8001`) $\rightarrow$ `POST /mcp` (`svc-mcp-go`, port `8002`).

> NOTE: **RAG is a search-engineering problem first, and an LLM problem second.** If retrieval drops a critical threshold or fetches an outdated runbook, no prompt tweak can save the final answer.

---

## Chapter 2: Structure-Aware Chunking

Naive fixed-width slicing (`text[i:i+500]`) destroys technical docs: it cuts mid-sentence, detaches `# Headings` from rules, and slices Markdown tables or SQL blocks in half.

```text
Naive Fixed-Width Split (Broken)
  Chunk 1: "# Settlement Latency\nPayments settlement p99 latency above 450ms"
  Chunk 2: " for 5 minutes triggers SEV1.\n\n# Idempotency Policy\nAll ledger"
  --> Heading separated from body; orphaned sentence fragments.

Structure-Aware Split (svc-rag-python/app/chunker.py)
  Chunk 1: "[Settlement Latency] Payments settlement p99 latency above 450ms for 5 minutes triggers SEV1 escalation."
  Chunk 2: "[Idempotency Policy] All ledger retry calls must pass an idempotency_key and verified HMAC policy_approval_token."
  --> Topic isolation, heading context preserved, deterministic IDs.
```

### Reference Implementation: `svc-rag-python/app/chunker.py`

```python
@dataclass
class DocumentChunk:
    chunk_id: str
    doc_id: str
    title: str
    industry: str
    service: str
    acl_group: str
    content: str
    heading: str = ""
    metadata: dict[str, str] = field(default_factory=dict)


def chunk_markdown(
    doc_id: str,
    title: str,
    markdown: str,
    industry: str,
    service: str,
    acl_group: str = "engineering",
    max_chars: int = 520,
) -> list[DocumentChunk]:
    """Structure-aware Markdown chunker splitting on headings first, then paragraph boundaries."""
    sections = re.split(r"\n(?=#{1,3}\s+)", markdown.strip())
    chunks: list[DocumentChunk] = []

    for section in sections:
        lines = section.strip().splitlines()
        if not lines:
            continue
        heading = lines[0].lstrip("#").strip() if lines[0].startswith("#") else title
        body = "\n".join(lines[1:] if lines[0].startswith("#") else lines).strip()
        if not body:
            continue

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        buffer = ""
        part = 0
        for para in paragraphs:
            if buffer and len(buffer) + len(para) + 2 > max_chars:
                part += 1
                digest = hashlib.sha256(f"{doc_id}:{heading}:{part}:{buffer}".encode()).hexdigest()[:10]
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{doc_id}-{digest}",
                        doc_id=doc_id,
                        title=title,
                        industry=industry,
                        service=service,
                        acl_group=acl_group,
                        heading=heading,
                        content=f"[{heading}] {buffer}",
                        metadata={"part": str(part), "source": doc_id},
                    )
                )
                buffer = para
            else:
                buffer = f"{buffer}\n\n{para}".strip()

        if buffer:
            part += 1
            digest = hashlib.sha256(f"{doc_id}:{heading}:{part}:{buffer}".encode()).hexdigest()[:10]
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{doc_id}-{digest}",
                    doc_id=doc_id,
                    title=title,
                    industry=industry,
                    service=service,
                    acl_group=acl_group,
                    heading=heading,
                    content=f"[{heading}] {buffer}",
                    metadata={"part": str(part), "source": doc_id},
                )
            )
    return chunks
```

### Key Design Choices

- **Heading Fences (`#{1,3}\s+`)**: Prevents two unrelated sections from sharing a chunk.
- **Paragraph Packing (`max_chars=520`)**: ~100–130 tokens per chunk, tight enough for sharp embeddings, small enough to fit 4–6 hits inside a lean prompt.
- **Heading Context Prefix (`f"[{heading}] {buffer}"`)**: When a long section splits into parts 1 and 2, every chunk still carries its section title for both vector and BM25 matching.
- **Content-Addressed IDs (`sha256(... )[:10]`)**: Deterministic `chunk_id`s enable idempotent upserts and diff-based re-indexing.

| Strategy | Target Size | Best Fit | Trade-off |
| --- | --- | --- | --- |
| **Fixed-Width + Overlap** | 256–512 tokens, 10–15% overlap | Unstructured logs, transcripts | Breaks sentences, tables, and code |
| **Structure-Aware** | 400–800 chars (~100–200 tokens) | Markdown runbooks, wikis, RFCs | Needs clean headings/HTML structure |
| **AST Code Chunking** | 1 function / class | Go, Python, TS repositories | Requires language-specific parsers |
| **Parent-Child** | Child: 150 tok; Parent: 800 tok | Long specs needing broad context | Index sharp children, fetch parent at synthesis |

> CAVEAT: **Fenced code blocks and Markdown tables need atomic handling.** If a SQL block (` ```sql ... ``` `) contains blank lines, `re.split(r"\n\s*\n", body)` will split inside the query. In production pipelines, parse fenced blocks and tables as indivisible units before paragraph packing.

---

## Chapter 3: Embeddings: Text as Queryable `float32[]` Arrays

An **embedding** is a fixed-length float array (`float32[D]`, typically `768` or `1536` dimensions) where semantic similarity maps to geometric proximity. Retrieval replaces `WHERE body = '...'` with **cosine similarity**:

$$\text{cosine}(\vec{q}, \vec{v}) = \frac{\vec{q} \cdot \vec{v}}{\|\vec{q}\| \, \|\vec{v}\|}$$

When vectors are L2-normalized ($\|\vec{v}\| = 1$) at write time, cosine similarity becomes a fast SIMD dot product $\vec{q} \cdot \vec{v}$.

### Production Embeddings + Deterministic CI Fallback (`svc-rag-python/app/hybrid_rag.py`)

```python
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
```

Two engineering takeaways:
1. **Batch Ingestion (`contents=texts`)**: Embed all chunks of a document in one RPC call, never $N$ serial calls.
2. **Offline CI Determinism**: Unit tests (`pytest`) run fast with zero API keys or network dependencies. (If persisting test vectors across processes, replace Python's salted `hash()` with `hashlib.blake2b`.)

### RAM & Storage Sizing

One 768-dim `float32` vector requires $768 \times 4 = 3{,}072$ bytes (~3 KB). An HNSW graph adds roughly 1.5x–2x overhead:

| Corpus Size | Raw `float32` (768-dim) | Raw `float32` (1536-dim) | Estimated RAM w/ HNSW |
| --- | --- | --- | --- |
| 100K chunks | ~307 MB | ~614 MB | ~550 MB – 1.1 GB |
| 1M chunks | ~3.07 GB | ~6.14 GB | ~5.5 GB – 11 GB |
| 10M chunks | ~30.7 GB | ~61.4 GB | ~55 GB – 110 GB |

To cut RAM at 10M+ scale, use `halfvec` (`float16`, 2x reduction), Matryoshka dimension truncation, or scalar/binary quantization with `float32` rescoring on top candidates. For asymmetric search, tag chunks with `RETRIEVAL_DOCUMENT` and queries with `RETRIEVAL_QUERY` when supported by your embedding API.

> WARNING: **Never mix vectors from different embedding models or dimensions in one index.** Comparing `text-embedding-004` vectors against another model produces silent ranking garbage. Persist an `embedding_model` column on every row and perform shadow re-indexing before migrating models.

---

## Chapter 4: Vector Databases: Open Source vs. Hyperscaler Managed

In-memory linear scans ($O(N \cdot d)$) work up to a few thousand chunks; beyond ~50K chunks, you need an **Approximate Nearest Neighbor (ANN)** index (**HNSW**, **IVFFlat**, or **ScaNN**) trading 1–2% recall for sub-20ms query latency.

| Dimension | `pgvector` (PostgreSQL) | `Qdrant` | `Milvus` | `AlloyDB` (GCP) | `Vertex AI Vector Search` |
| --- | --- | --- | --- | --- | --- |
| **Type** | Open-source Postgres ext | Open-source Rust engine | Distributed OSS engine | Managed Postgres DB | Fully managed hyperscaler |
| **Index** | HNSW, IVFFlat | Payload-aware HNSW | HNSW, IVF_PQ, DiskANN | **ScaNN** + HNSW | **ScaNN** (streaming/batch) |
| **ACL Filtering** | Native SQL `WHERE`/`JOIN` | Single-stage payload index | Partition keys + bitsets | Native SQL `WHERE`/`JOIN` | Namespace / `restricts` |
| **Hybrid Search** | `pgvector` + `tsvector` | Dense + sparse + RRF | Dense + sparse BM25 | ScaNN + `tsvector` | Hybrid dense + sparse |
| **Transactions** | Full ACID | Point-level WAL | Segment-level eventual | Full ACID | Eventual consistency |
| **Sweet Spot** | 10K – 5M vectors | 100K – 50M+ vectors | 10M – 1B+ vectors | 1M – 100M vectors | 50M – 10B+ vectors |
| **Ops Overhead** | Zero new infra w/ Postgres | Medium (stateful cluster) | High (etcd, S3, Pulsar) | Low (managed) | Very low (serverless) |

### Practical Selection Guide

- **Default to `pgvector`** if you already operate PostgreSQL: one backup schedule, ACID deletes/updates on `doc_id`, and direct SQL `JOIN`s against user/ACL tables.
- **Upgrade to `AlloyDB` (ScaNN)** when you want Postgres compatibility past `pgvector`'s HNSW RAM and build-time ceilings.
- **Adopt `Qdrant` or `Milvus`** when search QPS, multi-tenant sharding, or disk-backed quantization needs isolation from your OLTP database.
- **Choose `Vertex AI Vector Search`** for 100M–1B+ vectors requiring managed streaming updates and sub-10ms SLA.

### Production PostgreSQL + `pgvector` Schema & Atomic Upsert

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE rag_chunks (
    chunk_id        TEXT PRIMARY KEY,
    doc_id          TEXT NOT NULL,
    title           TEXT NOT NULL,
    industry        TEXT NOT NULL,
    service         TEXT NOT NULL,
    acl_group       TEXT NOT NULL,
    heading         TEXT NOT NULL DEFAULT '',
    content         TEXT NOT NULL,
    embedding_model TEXT NOT NULL DEFAULT 'text-embedding-004',
    embedding       vector(768) NOT NULL,
    -- 'simple' preserves backend tokens like idempotency_key and OOMKilled
    content_tsv     tsvector GENERATED ALWAYS AS (
                        to_tsvector('simple', coalesce(heading, '') || ' ' || content)
                    ) STORED,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Tune m (edges per node) and ef_construction (build-time beam width) for recall vs build RAM
CREATE INDEX idx_rag_chunks_embedding_hnsw
    ON rag_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE INDEX idx_rag_chunks_tsv_gin
    ON rag_chunks USING gin (content_tsv);

CREATE INDEX idx_rag_chunks_acl_industry
    ON rag_chunks (acl_group, industry);

CREATE INDEX idx_rag_chunks_doc_id
    ON rag_chunks (doc_id);
```

When updating an existing runbook in PostgreSQL, always replace its chunks atomically in one transaction so old and new thresholds never coexist:

```sql
BEGIN;
DELETE FROM rag_chunks WHERE doc_id = $1;
INSERT INTO rag_chunks (
    chunk_id, doc_id, title, industry, service, acl_group, heading, content, embedding_model, embedding
)
SELECT * FROM unnest(
    $2::text[], $3::text[], $4::text[], $5::text[], $6::text[],
    $7::text[], $8::text[], $9::text[], $10::text[], $11::vector[]
);
COMMIT;
```

> NOTE: **Watch `hnsw.ef_search` on selective filters.** Under `pgvector`'s default `hnsw.ef_search = 40`, a restrictive `WHERE acl_group = 'hipaa-oncall'` filter can exhaust the 40-node graph walk and return fewer than `LIMIT k` rows. On `pgvector >= 0.8.0`, set `SET LOCAL hnsw.iterative_scan = strict_order;` in your query transaction so Postgres keeps scanning until `LIMIT k` authorized rows are found.

---

## Chapter 5: BM25 Lexical Search: Why Vectors Fail Exact Identifiers

Dense embeddings excel at paraphrases (*"slow clearing"* $\rightarrow$ *"settlement latency"*), yet routinely miss exact identifiers engineers actually search for: `OOMKilled`, `SEV1`, `-32011`, `MRN-4821`, `idempotency_key`, or `450ms`. An encoder maps `MRN-4821` and `MRN-9902` to almost the same vector neighborhood.

**BM25** fixes this with two refinements over raw TF-IDF:
1. **Term Saturation ($k_1 = 1.5$):** Repeating `idempotency_key` 50 times in a noisy log dump yields diminishing returns rather than 50x the score.
2. **Length Normalization ($b = 0.75$):** A concise 40-word runbook rule beats a 4,000-word design doc containing the same keyword once.

### Reference Implementation: `svc-rag-python/app/hybrid_rag.py`

```python
def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())
```

```python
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
```

In PostgreSQL, `tsvector` + `ts_rank_cd` (or ParadeDB `pg_search` for true BM25) executes lexical ranking natively:

```sql
SELECT chunk_id, heading, ts_rank_cd(content_tsv, websearch_to_tsquery('simple', $1)) AS lexical_score
FROM rag_chunks
WHERE acl_group = ANY($2)
  AND content_tsv @@ websearch_to_tsquery('simple', $1)
ORDER BY lexical_score DESC
LIMIT 20;
```

> CAVEAT: **Tokenizer rules dictate exact-match recall.** `_tokenize()` uses `[a-z0-9_]+`, keeping `idempotency_key` intact while splitting `fin-settlement-sla` on hyphens. Always test tokenization against real error codes, pod names, and UUIDs from your incident logs.

---

## Chapter 6: Hybrid Search with Reciprocal Rank Fusion (RRF)

Cosine similarity lives in `[-1.0, 1.0]` (typically `0.65–0.88` for hits); BM25 lives in `[0.0, +inf)`. Adding raw scores directly lets BM25 dominate, and per-query min-max scaling breaks on outliers.

**Reciprocal Rank Fusion (RRF)** bypasses raw scores entirely and merges **integer ranks**:

$$\text{RRF}(d) = \frac{1}{k + \text{rank}_{\text{vector}}(d)} + \frac{1}{k + \text{rank}_{\text{bm25}}(d)}, \quad k = 60$$

```text
Query: "settlement p99 latency idempotency"

  Vector Ranks (Semantic)           BM25 Ranks (Exact Tokens)
  #1: chunk_A (cos=0.89)            #1: chunk_B (bm25=11.4)
  #2: chunk_B (cos=0.86)            #2: chunk_D (bm25=7.2)
  #3: chunk_C (cos=0.78)            #3: chunk_A (bm25=4.1)
                   \               /
                    v             v
          Reciprocal Rank Fusion (k = 60)
  chunk_B: 1/(60+2) + 1/(60+1) = 0.032522  <-- #1 (Strong in BOTH)
  chunk_A: 1/(60+1) + 1/(60+3) = 0.032266  <-- #2
  chunk_D: 0        + 1/(60+2) = 0.016129  <-- #3
  chunk_C: 1/(60+3) + 0        = 0.015873  <-- #4
```

### Reference Code & Unit Test (`svc-rag-python`)

```python
# svc-rag-python/app/hybrid_rag.py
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
```

```python
# svc-rag-python/tests/test_rag.py
def test_rrf_fuses_ranks():
    scores = reciprocal_rank_fusion({"a": 1, "b": 2}, {"b": 1, "c": 3}, k=60)
    assert scores["b"] > scores["a"] > scores["c"]
```

### Production PostgreSQL Hybrid + RRF in One Query

```sql
WITH vector_candidates AS (
    SELECT chunk_id, ROW_NUMBER() OVER (ORDER BY embedding <=> $1::vector) AS vec_rank
    FROM rag_chunks
    WHERE acl_group = ANY($3) AND ($4::text IS NULL OR industry = $4)
    ORDER BY embedding <=> $1::vector
    LIMIT 40
),
lexical_candidates AS (
    SELECT chunk_id,
           ROW_NUMBER() OVER (ORDER BY ts_rank_cd(content_tsv, websearch_to_tsquery('simple', $2)) DESC) AS bm25_rank
    FROM rag_chunks
    WHERE acl_group = ANY($3) AND ($4::text IS NULL OR industry = $4)
      AND content_tsv @@ websearch_to_tsquery('simple', $2)
    ORDER BY ts_rank_cd(content_tsv, websearch_to_tsquery('simple', $2)) DESC
    LIMIT 40
),
fused AS (
    SELECT COALESCE(v.chunk_id, l.chunk_id) AS chunk_id,
           COALESCE(1.0 / (60 + v.vec_rank), 0.0) + COALESCE(1.0 / (60 + l.bm25_rank), 0.0) AS rrf_score,
           v.vec_rank, l.bm25_rank
    FROM vector_candidates v
    FULL OUTER JOIN lexical_candidates l ON v.chunk_id = l.chunk_id
)
SELECT c.chunk_id, c.doc_id, c.heading, c.content, f.rrf_score, f.vec_rank, f.bm25_rank
FROM fused f
JOIN rag_chunks c ON c.chunk_id = f.chunk_id
ORDER BY f.rrf_score DESC
LIMIT 20;
```

> NOTE: **Why `k = 60`?** A tiny `k` (like `k = 1`) creates a steep drop (`1/2 = 0.50` vs `1/6 = 0.17`) where one noisy rank-1 outlier overwhelms everything. `k = 60` flattens the curve (`1/61` vs `1/65`), rewarding consensus across both retrievers. Also notice what happens when a query has **zero** exact lexical matches (a pure paraphrase query): `bm25_ranks` omits or scores those chunks `0.0`, while `vector_ranks` still preserves full recall through `all_ids = set(vector_ranks) | set(bm25_ranks)`.

Wait, look closely at one subtlety in `HybridRAGStore.search()` (`svc-rag-python/app/hybrid_rag.py`): because `bm25_ordered` ranks *all* authorized candidates (even those with `bm25_score == 0.0`), a chunk with `0.0` lexical overlap still receives a tail rank in `bm25_ranks`. In a large PostgreSQL corpus where `lexical_candidates` uses `WHERE content_tsv @@ websearch_to_tsquery(...)` and `LIMIT 40`, zero-match rows are excluded from `lexical_candidates` completely, which is why the SQL CTE uses `FULL OUTER JOIN` and `COALESCE(..., 0.0)` so non-matching lexical rows contribute `0.0` rather than a spurious rank!

---

## Chapter 7: ACL Pre-Filtering: The Security Boundary

Authorization in RAG has one rule: **filter by `acl_group` before top-$k$ retrieval and before reranking.** Post-filtering (`SELECT top 5 -> drop unauthorized rows in app`) fails in two ways:

```text
ANTI-PATTERN: Post-Filtering
  Global Top-5: [1..5 all belong to finance-exec] -> App drops all 5
  --> Caller (acl_group="engineering") gets 0 results (Recall Collapse),
      even though valid engineering docs sat at rank #6!

CORRECT: Pre-Filtering
  Restrict corpus to acl_group IN ("engineering", "public") FIRST
  --> Run Vector + BM25 + RRF inside the authorized slice -> 5 valid hits.
```

In `svc-rag-python/app/hybrid_rag.py`, `HybridRAGStore.search()` enforces ACL and industry filtering before any cosine or BM25 score is computed:

```python
        candidates: list[int] = []
        for idx, ch in enumerate(self.chunks):
            if industry and ch.industry != industry:
                continue
            if acl_group and ch.acl_group not in (acl_group, "public", "engineering"):
                continue
            candidates.append(idx)

        if not candidates:
            return []
```

At ingress, `svc-rag-python/app/router.py` (`classify_with_gemma()`) also runs regex PII checks (`SSN`, `MRN`, email) before escalating to frontier models, and [`.claude/skills/incident-triage/SKILL.md`](../.claude/skills/incident-triage/SKILL.md) mandates passing the caller's `acl_group` to `POST /rag/search`. For multi-tenant databases with high selectivity, partition tables by `tenant_id` or enable Qdrant tenant payload indexes (`is_tenant=true`) and `pgvector` iterative scans.

> DANGER: **Never enforce ACLs inside a system prompt** (e.g., *"Only answer using chunks matching the user's role"*). Prompt text is not an access control boundary; prompt injection or model drift will leak restricted records. Always derive `acl_group` from verified auth middleware (JWT/IAM) and filter at the storage query layer.

---

## Chapter 8: Reranking: Two-Stage Precision

Bi-encoders score the query and each chunk independently, missing subtle cross-token interactions (*"does NOT trigger SEV1"* vs *"triggers SEV1"*). A **two-stage funnel** preserves sub-50ms latency while boosting top-4 precision:

```text
  1,000,000 Chunks
         |  Stage 1: ACL Pre-Filter + Vector ANN + BM25 + RRF  (~5-25 ms)
         v
     50 Candidates
         |  Stage 2: Reranker (Heuristic / Cross-Encoder / API) (~20-100 ms)
         v
     4-6 Top Chunks --> LLM Context Window
```

In `svc-rag-python/app/hybrid_rag.py`, Stage 2 blends the RRF score, exact query-token overlap, and cosine similarity:

```python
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
```

| Reranker Tier | Mechanism | Typical Latency (Top 30–50) | Best Fit |
| --- | --- | --- | --- |
| **Heuristic Blend** (`svc-rag-python`) | RRF + token overlap + cosine | `< 1 ms` | Zero-cost CI, strict p99 services |
| **Open Cross-Encoder** (`bge-reranker-v2-m3`) | Joint `(query, chunk)` transformer | `25–80 ms` | Self-hosted VPC GPU inference |
| **Vertex AI Ranking API / Cohere** | Managed cross-encoder RPC | `40–120 ms` | Managed precision for dense prose |

**Production upgrade note:** In `HybridRAGStore.search()`, `fused` currently slices `[:top_k]` before reranking. At scale, widen Stage 1 to `candidate_k = max(top_k * 5, 30)`, rerank all `candidate_k`, and slice `[:top_k]` after sorting by `rerank_score`.

> WARNING: **Cap `candidate_k` (30–50) and enforce a hard reranker timeout (e.g., 150 ms).** Cross-encoder latency grows linearly with candidate count; on timeout, fall back cleanly to Stage 1 RRF order rather than failing the request.

---

## Chapter 9: Citation Grounding & End-to-End Flow

`svc-rag-python/app/main.py` exposes `POST /rag/search` (raw scored chunks for agent pipelines) and `POST /rag/answer` (synthesized text with `[n]` citations). At startup, `seed_default_knowledge(store)` indexes four domain runbooks (`fin-settlement-sla`, `hc-fhir-hipaa`, `ops-k8s-runbook`, `ecom-checkout-slo`) so the service is immediately queryable:

```python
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
```

### Wire Contract Between Orchestrator and RAG Service

When `svc-adk-orchestrator-go` executes `RunTriage()` for *"SEV1 settlement p99 latency > 450ms"*, `POST /rag/search` returns an auditable score breakdown per chunk so operators and OpenTelemetry traces can inspect *why* each chunk won:

```json
{
  "query": "settlement p99 latency idempotency",
  "results": [
    {
      "chunk_id": "fin-settlement-sla-3a91c04f12",
      "doc_id": "fin-settlement-sla",
      "industry": "fintech",
      "service": "payments-ledger",
      "heading": "Settlement Latency",
      "content": "[Settlement Latency] Payments settlement p99 latency above 450ms for 5 minutes triggers SEV1 escalation.",
      "vector_score": 0.5774,
      "bm25_score": 1.8421,
      "rrf_score": 0.032787,
      "rerank_score": 0.9595,
      "vector_rank": 1,
      "bm25_rank": 1
    }
  ]
}
```

When wiring `hits` to `gemini-3.1-pro-preview` or `gemini-3.5-flash`, enforce three grounding controls in code:
1. **Closed-World System Prompt:** Instruct the model to answer *only* from `<evidence>` blocks `[1]..[n]`, cite every threshold/command inline, and never pull SLA numbers from memory.
2. **Abstention Score Floor:** If `hits` is empty or `max(rerank_score) < threshold`, skip the LLM call entirely and return `"No grounded chunks found."`
3. **Regex Citation Verification:** Validate `re.findall(r"\[(\d+)\]", answer)` so every index satisfies `1 <= n <= len(hits)`. Reject or flag out-of-range fabricated citations.

> NOTE: **Abstention is a feature, not a bug.** During SEV1 triage, fabricating a `450ms` vs `250ms` threshold or inventing an on-call handle is far worse than returning *"Insufficient grounded evidence."* Track abstention accuracy in [`svc-evals-observability-python/`](../svc-evals-observability-python/README.md).

---

## Chapter 10: Failure Modes & Troubleshooting Playbook

Most RAG bugs return `200 OK` with plausible wrong answers. Use this playbook during design reviews and incidents:

| Failure Mode | Symptom | Root Cause | Fix |
| --- | --- | --- | --- |
| **Header-Body Split** | Topic matches, rule/threshold missing | Fixed-char slicing severed `# Heading` | Split on `#{1,3}`, pack paragraphs, prepend `[heading]` |
| **Lexical Blind Spot** | `OOMKilled`, `-32011`, `MRN-4821` missed | Vector-only search blurs rare tokens | Pair dense vectors with BM25 + RRF (`k=60`) |
| **ACL Recall Collapse** | Authorized caller gets 0 results | Post-filtering after global `LIMIT k` | Filter `WHERE acl_group = ANY($1)` before ANN/BM25 |
| **Embedding Drift** | Relevance collapses after deploy | Mixed model versions/dims in one index | Store `embedding_model`; shadow re-index before cutover |
| **Zombie Chunks** | Deleted/old SLA numbers keep citing | Append-only ingest left prior `doc_id` rows | Wrap `DELETE WHERE doc_id = $1` + `INSERT` in one txn |
| **Context Stuffing** | LLM ignores facts in middle chunks | Passing `top_k=30` un-reranked chunks | Wide Stage 1 (`30–50`), rerank down to `4–6` |
| **Citation Hallucination** | Model invents `[5]` or outside facts | Open-world prompt, no score floor | Closed-world prompt, score gate, regex `[n]` check |
| **Index Scan Timeout** | `/rag/search` p99 spikes to seconds | Missing HNSW/GIN index or API stall | Verify `EXPLAIN ANALYZE` indexes; bound HTTP timeouts |

> DANGER: **Zombie chunks on document updates create silent policy conflicts.** If `fin-settlement-sla` tightens from `450ms` to `250ms` and `POST /rag/ingest` appends without deleting previous chunks for `doc_id`, both thresholds coexist in the index. Always key ingestion by `doc_id` and atomically replace old chunks inside a single transaction.

### Local Verification Checklist

```bash
cd svc-rag-python
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest -v
uvicorn app.main:app --reload --port 8001

curl -s http://localhost:8001/rag/search \
  -H "Content-Type: application/json" \
  -d '{"query":"settlement p99 latency idempotency","industry":"fintech","acl_group":"engineering"}'
```

---

## Summary: Production RAG Readiness Checklist

1. **Chunk along structure (`#{1,3}` + paragraphs)**, prepend `[heading]` context, and hash deterministic `chunk_id`s.
2. **Batch and version embeddings (`text-embedding-004`)**, keeping an offline deterministic fallback for CI tests.
3. **Start with `pgvector` + `tsvector` in PostgreSQL** for ACID joins and atomic `doc_id` replacement; scale to `AlloyDB` (ScaNN), `Qdrant`, `Milvus`, or `Vertex AI Vector Search` as RAM and QPS dictate.
4. **Combine dense cosine and BM25 lexical search** via `reciprocal_rank_fusion(k=60)` so exact error codes and semantic paraphrases both rank.
5. **Enforce `acl_group` pre-filtering in SQL/code** before similarity ranking or reranking, never in system prompts.
6. **Use two-stage retrieval (`30–50` $\rightarrow$ `4–6` reranked chunks)**, require inline `[n]` citations, and return explicit abstentions when grounded evidence is absent.

---

## Chapter 11: Hands-On Labs: Chunking Drift, ACL Leaks, and RRF Tuning

These three labs run locally against [`svc-rag-python/`](../svc-rag-python/README.md) with `GOOGLE_API_KEY` unset (deterministic offline mode) and map directly to PostgreSQL/`pgvector` production workloads.

### Lab 11.1: Reproducing and Fixing Chunking Drift and Zombie Chunks

**Objective:** Observe how paragraph splitting fractures fenced SQL blocks and how append-only ingestion leaves conflicting SLA thresholds when a runbook changes.

`chunk_markdown()` in `svc-rag-python/app/chunker.py` splits on headings (`#{1,3}\s+`), then splits bodies on blank lines (`\n\s*\n`). Feed it a multi-paragraph SQL query and a revised threshold:

```python
from app.hybrid_rag import HybridRAGStore

runbook_v1 = """
# Settlement Latency
Payments settlement p99 latency above 450ms for 5 minutes triggers SEV1 escalation.

~~~sql
SELECT service, percentile_cont(0.99) WITHIN GROUP (ORDER BY duration_ms)

FROM ledger_events
WHERE created_at > now() - interval '5 minutes'
GROUP BY service;
~~~
"""

runbook_v2 = """
# Settlement Latency
Payments settlement p99 latency above 250ms for 5 minutes triggers SEV1 escalation.
"""

store = HybridRAGStore()
store.ingest_markdown("fin-sla-lab", "SLA Lab", runbook_v1, "fintech", "payments-ledger")
store.ingest_markdown("fin-sla-lab", "SLA Lab", runbook_v2, "fintech", "payments-ledger")

for h in store.search("settlement p99 latency triggers SEV1", top_k=4, industry="fintech"):
    print(h.chunk.chunk_id, h.rerank_score, h.chunk.content)
```

Two bugs surface immediately:
1. **Fenced-Block Split:** With a tight `max_chars` budget, the blank line inside the SQL block splits `SELECT ...` from `FROM ledger_events ...`.
2. **Zombie Chunks:** `HybridRAGStore.ingest_markdown()` appends without deleting prior `doc_id="fin-sla-lab"` rows. Because `chunk_id` hashes content, changing `450ms` to `250ms` creates a new `chunk_id` and leaves both thresholds live.

**Fix (Atomic Block Masking + Transactional `doc_id` Purge):** Stash fenced blocks (` ```...``` ` or `~~~...~~~`) before splitting paragraphs, and delete old `doc_id` rows inside the same transaction:

```python
import re

FENCED_RE = re.compile(r"(?:```[\s\S]*?```|~~~[\s\S]*?~~~)", re.MULTILINE)

def split_preserving_blocks(body: str) -> list[str]:
    stashed: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        stashed.append(match.group(0).strip())
        return f"@@BLOCK_{len(stashed) - 1}@@"

    masked = FENCED_RE.sub(_stash, body)
    parts = [p.strip() for p in re.split(r"\n\s*\n", masked) if p.strip()]
    for i, block in enumerate(stashed):
        parts = [p.replace(f"@@BLOCK_{i}@@", block) for p in parts]
    return parts
```

```sql
-- Audit query: detect zombie chunks across mixed ingest timestamps
SELECT doc_id, COUNT(*) AS chunks,
       COUNT(DISTINCT date_trunc('second', updated_at)) AS ingest_waves
FROM rag_chunks
GROUP BY doc_id
HAVING COUNT(DISTINCT date_trunc('second', updated_at)) > 1;
```

> CAVEAT: **Cap oversized atomic blocks.** Keeping a 400-line JSON payload in one chunk creates a 3,000-token blob that dilutes embeddings. Split oversized code blocks by function or top-level key when they exceed `max_chars * 3`.

---

### Lab 11.2: Reproducing and Closing ACL Leaks and Recall Collapse

**Objective:** Verify that `acl_group` pre-filtering never fails open or leaks restricted records.

In `HybridRAGStore.search()` (`svc-rag-python/app/hybrid_rag.py`), the filter checks:

```python
if acl_group and ch.acl_group not in (acl_group, "public", "engineering"):
    continue
```

Run an adversarial `TestClient` probe against `svc-rag-python/app/main.py`:

```python
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_acl_boundary_lab():
    client.post("/rag/ingest", json={
        "doc_id": "hc-breach-keys",
        "title": "HIPAA Key Rotation Secret Runbook",
        "markdown": "# Breakglass KMS\nRotate alias/hipaa-prod-01 using breakglass role.",
        "industry": "healthcare",
        "service": "kms-vault",
        "acl_group": "hipaa-oncall",
    })

    # Contractor caller is blocked from hipaa-oncall
    r1 = client.post("/rag/search", json={"query": "breakglass KMS", "industry": "healthcare", "acl_group": "contractor"})
    assert "hc-breach-keys" not in {h["doc_id"] for h in r1.json()["results"]}

    # Fail-open bug: passing acl_group=None skips the check entirely!
    r2 = client.post("/rag/search", json={"query": "breakglass KMS", "industry": "healthcare", "acl_group": None})
    assert "hc-breach-keys" in {h["doc_id"] for h in r2.json()["results"]}
```

Two fixes are mandatory in production:
1. **Fail Closed on Missing Identity:** Never guard an ACL predicate with `if acl_group:`. Default missing claims to `["public"]` or reject with HTTP `401`/`403`.
2. **Explicit Group Sets:** Hardcoding `"engineering"` in the allow-list leaks internal engineering runbooks to contractors. Resolve `allowed_groups: list[str]` from verified IAM/JWT claims, enforce pre-filtering before `LIMIT` (avoiding post-filter recall collapse), and backstop it with PostgreSQL Row-Level Security (RLS):

```sql
-- ANTI-PATTERN (Post-filtering): global LIMIT 4 runs before acl_group filter.
-- If top 4 global neighbors belong to 'hipaa-oncall', a 'contractor' gets 0 rows!
SELECT chunk_id, doc_id FROM (
    SELECT chunk_id, doc_id, acl_group FROM rag_chunks ORDER BY embedding <=> $1::vector LIMIT 4
) global_top
WHERE acl_group = ANY(ARRAY['public', 'contractor']);

-- CORRECT (Pre-filtering + RLS): restrict authorized slice before ranking.
ALTER TABLE rag_chunks ENABLE ROW LEVEL SECURITY;

CREATE POLICY rag_chunks_acl_isolation ON rag_chunks
    USING (acl_group = ANY(string_to_array(current_setting('app.allowed_acl_groups', true), ',')));

BEGIN;
SET LOCAL app.allowed_acl_groups = 'public,contractor';
SELECT chunk_id, doc_id, heading FROM rag_chunks ORDER BY embedding <=> $1::vector LIMIT 4;
COMMIT;
```

> DANGER: **Never trust client-supplied `acl_group` JSON fields.** Strip client ACL fields at the orchestrator/gateway (`svc-adk-orchestrator-go`) and inject verified group lists strictly from signed JWT or mTLS identity middleware.

---

### Lab 11.3: Tuning RRF `k`, Stage-1 Candidate Windows, and Rerank Weights

**Objective:** Measure `Recall@4` and `MRR@4` across exact-token and paraphrase queries as you vary RRF `k`, `candidate_k`, and lexical weights.

In `HybridRAGStore.search()`, `fused` slices `[:top_k]` *before* Stage-2 `rerank_score` sorting, starving the reranker of borderline rank-#5 hits, and `bm25_ranks` ranks chunks even when `bm25_score == 0.0`. Benchmark weighted RRF against a golden set:

```python
GOLDEN_QUERIES = [
    ("OOMKilled crashloop rollback", "ops-k8s-runbook"),
    ("idempotency_key HMAC token", "fin-settlement-sla"),
    ("slow clearing p99 latency", "fin-settlement-sla"),
    ("scrub SSN MRN before frontier model", "hc-fhir-hipaa"),
    ("cart conversion drop Redis lock", "ecom-checkout-slo"),
]

def weighted_rrf(vec_ranks: dict[str, int], bm25_ranks: dict[str, int], k: int = 60, w_vec: float = 1.0, w_bm25: float = 1.0) -> dict[str, float]:
    scores: dict[str, float] = {}
    for cid in set(vec_ranks) | set(bm25_ranks):
        s = (w_vec / (k + vec_ranks[cid]) if cid in vec_ranks else 0.0) + (w_bm25 / (k + bm25_ranks[cid]) if cid in bm25_ranks else 0.0)
        scores[cid] = round(s, 6)
    return scores

def eval_recall_mrr(store, top_k: int = 4) -> tuple[float, float]:
    hits, rr_sum = 0, 0.0
    for query, expected_doc in GOLDEN_QUERIES:
        doc_ids = [r.chunk.doc_id for r in store.search(query, top_k=top_k)]
        if expected_doc in doc_ids:
            hits += 1
            rr_sum += 1.0 / (doc_ids.index(expected_doc) + 1)
    n = len(GOLDEN_QUERIES)
    return round(hits / n, 3), round(rr_sum / n, 3)
```

| Parameter | Default | Too Low Effect | Too High Effect | Recommended Range |
| --- | --- | --- | --- | --- |
| RRF `k` | `60` | Single-index rank #1 outlier dominates | Flat curve; reranker decides ties | `40` to `80` |
| Stage-1 `candidate_k` | `30–50` | Reranker misses borderline hits | Cross-encoder latency spikes | `max(top_k * 5, 30)` up to `50` |
| `w_bm25 / w_vec` | `1.0 / 1.0` | Exact error codes buried by prose | Paraphrases lose to noisy keywords | `1.0/1.0`, or `1.2/1.0` for logs |
| `rerank_score` floor | `0.25–0.35` | Off-topic filler enters prompt | Valid paraphrases trigger false abstention | Calibrate on 50 negative queries |

> NOTE: **Omit zero-score BM25 chunks from `bm25_ranks`.** Assigning dense tail ranks (`#3`, `#4`, ...) to `bm25_score == 0.0` rows injects phantom RRF votes (`1 / (60 + rank)`) that reward arbitrary tie-breaking.

---

## Chapter 12: Production War Stories: Why Vector-Only Failed on Error Codes & How Hybrid Fixed It

Real RAG failures return `200 OK` with confident prose that cites stale thresholds, misses error codes, or returns empty context during an outage.

### War Story 12.1: The `-32011` JSON-RPC Error Code That Vanished in Semantic Space

**Incident:** During a payment-gateway rollout, callers hit JSON-RPC `-32011` (`Idempotency key conflict on settled ledger entry`). Asking *"how to handle JSON-RPC -32011 on ledger retry"* against a vector-only index (`text-embedding-004`, top-4) returned generic HTTP `502` and TLS retry sections (`cosine=0.81`) while the terse `-32011` table row sat at rank #19 (`cosine=0.74`).

**Why Vector-Only Failed:** Bi-encoders cluster numeric error codes (`-32011`, `-32012`, `-32603`) into virtually identical embeddings. Worse, enabling naive BM25 still missed because `re.findall(r"[a-z0-9_]+", ...)` stripped the leading `-` from `-32011`!

**The Fix:** Preserve signed codes, hyphenated service names, and `snake_case` tokens in Python and index a dedicated `code_tokens TEXT[]` GIN column alongside `tsvector('simple', ...)`:

```python
CODE_TOKEN_RE = re.compile(r"(?:-[0-9]+|[a-z0-9]+(?:[-_][a-z0-9]+)*)")

def tokenize_for_bm25(text: str) -> list[str]:
    lowered = text.lower()
    exact = CODE_TOKEN_RE.findall(lowered)
    sub = re.findall(r"[a-z0-9]+", lowered)
    return exact + [t for t in sub if t not in exact]
```

```sql
ALTER TABLE rag_chunks ADD COLUMN code_tokens TEXT[] NOT NULL DEFAULT '{}';
CREATE INDEX idx_rag_chunks_code_tokens_gin ON rag_chunks USING gin (code_tokens);

SELECT chunk_id,
       ts_rank_cd(content_tsv, websearch_to_tsquery('simple', $1))
       + CASE WHEN code_tokens && $2::text[] THEN 2.5 ELSE 0.0 END AS lexical_score
FROM rag_chunks
WHERE acl_group = ANY($3)
  AND (content_tsv @@ websearch_to_tsquery('simple', $1) OR code_tokens && $2::text[])
ORDER BY lexical_score DESC
LIMIT 40;
```

Recall@4 on exact error-code queries jumped from `0.38` (vector-only) to `0.97` at `< 18 ms` median latency.

> WARNING: **Avoid PostgreSQL's `'english'` dictionary for ops and code corpora.** English stemming mangles identifiers like `OOMKilled` and splits hyphenated names inconsistently. Use `'simple'` for runbooks and pair it with exact `code_tokens` arrays.

---

### War Story 12.2: The `pgvector` HNSW `ef_search` Wipeout Under Selective Tenant Filters

**Incident:** On a 2.2M-row multi-tenant `pgvector` table, queries for `acl_group = 'acme-fin'` (0.3% of rows) returned **0 chunks** on 40% of SEV1 searches, forcing false abstentions.

**Root Cause:** `pgvector`'s default `hnsw.ef_search = 40` visits 40 global HNSW neighbors before checking `WHERE acl_group = 'acme-fin'`. At 0.3% selectivity, all 40 visited neighbors often belong to other tenants, terminating the search empty-handed.

**The Fix:** Enable iterative graph scanning in `pgvector >= 0.8.0` (or partition large tenants):

```sql
BEGIN;
SET LOCAL hnsw.ef_search = 100;
SET LOCAL hnsw.iterative_scan = strict_order;
SELECT chunk_id, doc_id, heading
FROM rag_chunks
WHERE acl_group = 'acme-fin'
ORDER BY embedding <=> $1::vector
LIMIT 40;
COMMIT;
```

| Mitigation (2.2M rows, 0.3% selectivity) | `pgvector` Version | Query Latency | Recall@5 |
| --- | --- | --- | --- |
| Default `ef_search = 40` (broken) | `< 0.8.0` | `4 ms` | `0.58` (frequent 0-row hits) |
| Bump `ef_search = 400` | Any | `35–60 ms` | `0.89` |
| `hnsw.iterative_scan = strict_order` | `>= 0.8.0` | `14–28 ms` | `0.99` |
| Tenant list-partitioned HNSW / Qdrant `is_tenant` | Any | `6–11 ms` | `0.99+` |

> CAVEAT: **Bound `hnsw.max_scan_tuples` with `iterative_scan`.** Searching an empty tenant (`0` rows) without a cap walks the entire HNSW index and spikes p99 latency.

---

### War Story 12.3: The Silent Zombie Threshold After a Policy Hotfix

**Incident:** FinTech SREs tightened `fin-settlement-sla` from `450ms` to `250ms`. Two weeks later, p99 latency hit `380ms` for 7 minutes, but the triage bot cited `[1] 450ms` and suppressed the SEV1 page.

**Root Cause:** Ingestion computed content-addressed `chunk_id`s and ran `ON CONFLICT (chunk_id) DO UPDATE`. Updating `450ms` to `250ms` produced a new hash, leaving the old `450ms` row active.

**The Fix:** Track document hashes in `rag_documents` and atomically `DELETE` + `INSERT` by `doc_id` inside one transaction:

```python
def upsert_document_transactional(conn, doc_id: str, raw_md: str, chunks: list, vectors: list) -> str:
    doc_hash = hashlib.sha256(raw_md.encode("utf-8")).hexdigest()
    with conn.cursor() as cur:
        cur.execute("SELECT content_sha256 FROM rag_documents WHERE doc_id = %s FOR UPDATE", (doc_id,))
        row = cur.fetchone()
        if row and row[0] == doc_hash:
            return "unchanged"
        cur.execute("DELETE FROM rag_chunks WHERE doc_id = %s", (doc_id,))
        for ch, vec in zip(chunks, vectors):
            cur.execute(
                "INSERT INTO rag_chunks (chunk_id, doc_id, title, industry, service, acl_group, heading, content, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (ch.chunk_id, ch.doc_id, ch.title, ch.industry, ch.service, ch.acl_group, ch.heading, ch.content, vec.tolist()),
            )
        cur.execute(
            "INSERT INTO rag_documents (doc_id, content_sha256, doc_version) VALUES (%s, %s, 1) "
            "ON CONFLICT (doc_id) DO UPDATE SET content_sha256 = EXCLUDED.content_sha256, doc_version = rag_documents.doc_version + 1, updated_at = now()",
            (doc_id, doc_hash),
        )
    conn.commit()
    return "replaced"
```

---

## Chapter 13: FAQ & Architecture Review Checklist for RAG Pipelines

### Part A: Engineering FAQ

**1. When should we skip RAG entirely?**
Skip RAG when your static policy fits cleanly inside a prefix-cached prompt (< 20K tokens, uniform ACLs) or when the query needs live operational state (`SELECT COUNT(*)`, active pod health). Use deterministic **MCP tools** (`query_service_telemetry`) for live state.

**2. Why not stuff 100 chunks into Gemini's 1M-token context window instead of reranking?**
Prefilling 50K extra tokens increases TTFT and cost by 10x–20x, pulls contradictory staging/legacy thresholds into attention, and makes human citation audits impossible during SEV1 incidents. Keep Stage 2 tight (`4–6` reranked chunks).

**3. What chunk size and overlap should we start with?**
Start with **400–650 characters (~100–160 tokens)** split by heading and paragraph, prepending `[Heading]` context instead of blind character overlap. Reserve 10–15% overlap for unstructured logs or transcripts without headings.

**4. How do we handle deletes and ACL changes in real time?**
Execute `DELETE FROM rag_chunks WHERE doc_id = $1` synchronously on document deletion or via a CDC outbox. In PostgreSQL, store mutable permissions in a normalized `doc_acl_bindings(doc_id, acl_group)` table joined at query time so revocations take effect immediately without re-embedding.

**5. How do we combine Gemma, `gemini-3.5-flash`, and `gemini-3.1-pro-preview`?**
Use `svc-rag-python/app/router.py` (`gemma-4` + regex PII checks) to classify intent and scrub SSN/MRN/email locally before cloud calls. Route single-runbook Q&A to `gemini-3.5-flash` and escalate multi-chunk correlation or `SEV1` triage to `gemini-3.1-pro-preview`.

**6. How do we test RAG in CI without API bills or flaky LLM assertions?**
Split retrieval CI from synthesis evals: run deterministic offline tests (`_deterministic_embed()` + BM25 + RRF) on every PR to gate `Recall@4`, `MRR@4`, ACL isolation, and `doc_id` replacement; run `svc-evals-observability-python` with `text-embedding-004` on release branches to verify `[n]` citation bounds and abstentions.

**7. Should we build GraphRAG (knowledge graphs) on day one?**
No. Start with structure-aware chunking, `pgvector`, BM25, RRF, and cross-encoder reranking. That stack solves over 90% of backend retrieval workloads with predictable p99 latency. Add graph traversal only after evals prove queries require multi-hop entity joins across documents with zero shared keywords or semantic overlap.

### Part B: RAG Architecture Review Checklist

| Domain | Architecture Requirement | Verification Artifact | Sign-Off |
| --- | --- | --- | --- |
| **Chunking** | Splits on `#{1,3}` + paragraphs; keeps fenced code/tables intact; prepends `[Heading]` | `tests/test_rag.py` multi-line SQL/table test | `[ ]` |
| **Idempotency** | Deterministic `chunk_id` + atomic `DELETE`/`INSERT` by `doc_id` | SQL zombie-chunk audit returns `0` rows | `[ ]` |
| **Embeddings** | Batched `text-embedding-004`, `embedding_model` column persisted, offline CI fallback | Non-null `embedding_model` + offline `pytest` | `[ ]` |
| **Hybrid Search** | Dense cosine + BM25/`tsvector('simple')` via `RRF (k=60)`; zero-score BM25 rows excluded | Golden eval on exact error codes vs paraphrases | `[ ]` |
| **ACL Boundary** | Derived from verified JWT/IAM middleware; SQL pre-filter + RLS before ANN/reranking | Adversarial test: `acl_group=None` fails closed | `[ ]` |
| **Index Health** | HNSW/ScaNN + GIN active; `iterative_scan` or partitioning for selective tenants | `EXPLAIN (ANALYZE, BUFFERS)` `< 30 ms` | `[ ]` |
| **Reranking** | Stage 1 pulls `30–50` candidates; Stage 2 outputs `4–6` with timeout fallback to RRF | Chaos test simulating reranker timeout | `[ ]` |
| **Grounding** | Closed-world prompt, `rerank_score` floor, regex `[n]` bounds verification | Integration test rejects out-of-range `[99]` | `[ ]` |
| **Observability** | OTel spans record `vector_score`, `bm25_score`, `rrf_score`, `rerank_score`, `chunks_used` | Trace verified in `svc-evals-observability-python` | `[ ]` |

### Pre-Production SQL & Python Health Audit

Run both checks before routing traffic to a new `pgvector` index or embedding model release:

```sql
-- 1. Ensure zero mixed embedding models or NULL vectors exist in the active table
SELECT embedding_model, vector_dims(embedding) AS dims, COUNT(*) FROM rag_chunks GROUP BY 1, 2;

-- 2. Verify HNSW and GIN indexes are actively used (idx_scan > 0 under load)
SELECT indexrelid::regclass AS index_name, pg_size_pretty(pg_relation_size(indexrelid)) AS size, idx_scan
FROM pg_stat_user_indexes WHERE relname = 'rag_chunks';
```

```python
import re

def verify_grounded_citations(answer: str, hits: list) -> None:
    """Enforce closed-world citation bounds before returning an LLM synthesis."""
    cited = [int(m) for m in re.findall(r"\[(\d+)\]", answer)]
    if not hits:
        raise ValueError("Cannot emit grounded answer without retrieved hits; return abstention.")
    if not cited or any(idx < 1 or idx > len(hits) for idx in cited):
        raise ValueError(f"Out-of-bounds or missing citations {cited} for {len(hits)} hits.")
```

> NOTE: **Treat `idx_scan = 0`, mixed `embedding_model` rows, or out-of-bounds `[n]` citations as release blockers.** Any of those three defects means queries are scanning tables sequentially, comparing incompatible vector spaces, or fabricating references.
