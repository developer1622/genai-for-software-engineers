# GenAI Engineering for Backend Engineers

## Volume 1: Foundations & Runtime Mechanics

**Target Audience:** Backend, Platform, and SRE Engineers  
**Scope:** OS Mental Models, Tokenization, Attention, KV & Prefix Caching, Serving Physics (TTFT vs. Throughput), Live Cloud & Edge Model Profiles, Cascade Routing, and Context Budgeting.

---

## Table of Contents

1. [The Backend Engineer's Mental Model: OS Primitives Mapped to GenAI](#chapter-1-the-backend-engineers-mental-model-os-primitives-mapped-to-genai)
2. [Tokenization: The Wire Encoding of Thought](#chapter-2-tokenization-the-wire-encoding-of-thought)
3. [Attention Mechanics: Soft Hash Tables & Bandwidth Physics](#chapter-3-attention-mechanics-soft-hash-tables--bandwidth-physics)
4. [The KV Cache & Prefix Caching: Memory Layout of Inference](#chapter-4-the-kv-cache--prefix-caching-memory-layout-of-inference)
5. [TTFT vs. Throughput: Two-Phase Execution & Cold Starts](#chapter-5-ttft-vs-throughput-two-phase-execution--cold-starts)
6. [Model Taxonomy & Runtime Profiles: Cloud Frontier to Tiny Edge](#chapter-6-model-taxonomy--runtime-profiles-cloud-frontier-to-tiny-edge)
7. [Cascade Routing: Cost, Latency, and Reliability Engineering](#chapter-7-cascade-routing-cost-latency-and-reliability-engineering)
8. [Context Window Budgeting: Managing Working Memory](#chapter-8-context-window-budgeting-managing-working-memory)
9. [Volume 1 Production Readiness Checklist](#chapter-9-volume-1-production-readiness-checklist)
10. [Hands-On Exercises & Debugging Labs](#chapter-10-hands-on-exercises--debugging-labs)
11. [Production War Stories](#chapter-11-production-war-stories)
12. [FAQ & Interview Questions for Backend Engineers](#chapter-12-faq--interview-questions-for-backend-engineers)

---

## Chapter 1: The Backend Engineer's Mental Model: OS Primitives Mapped to GenAI

Most backend engineers hit the same wall during their first production GenAI build: they treat a Large Language Model (LLM) like a stateful microservice or a deterministic database. They send a prompt, get plausible text back, and assume the model "remembers" the session, "understands" permissions, or "reads" files directly.

None of that is true. An LLM inference endpoint is a **stateless, pure-compute function**:

$$\text{next\_token\_distribution} = f_\theta(\text{token\_ids}[0 \dots n-1])$$

Between HTTP requests, the model retains zero application state. Every byte of conversational continuity, every repository convention, every tool schema, and every security boundary exists solely because **your host process** assembles an array of tokens, transmits it over HTTPS or localhost TCP, parses the emitted bytes, executes local side effects, and loops.

If you already understand Linux operating systems, CPU caches, virtual memory, and POSIX system calls, you already understand GenAI systems architecture. The terminology changed; the systems physics did not.

### 1.1 The OS-to-GenAI Mapping Table

| OS / Systems Primitive | GenAI Runtime Equivalent | Concrete Systems Reality |
| --- | --- | --- |
| **Stateless CPU ALU / Pipeline** | **LLM Forward Pass** (`gemini-3.5-flash`, `gemini-3.1-pro-preview`) | Executes matrix math over input tokens and predicts a probability distribution for the next token. Zero implicit memory across calls. |
| **L1 / L2 Hardware Cache** | **KV Cache & Prefix Cache** | Stores intermediate Key/Value projection tensors in GPU HBM so unchanged prompt prefixes do not get recomputed on every turn. |
| **Physical RAM (Working Set)** | **Active Context Window** | Fast, strictly bounded working memory holding system instructions, tool schemas, conversation history, and retrieved evidence. |
| **Virtual Memory & Page Tables** | **PagedAttention Block Tables** | Maps logical token positions to non-contiguous physical HBM blocks (e.g., 16 tokens/block) to prevent fragmentation. |
| **NVMe Disk / Swap Store** | **Hybrid RAG (BM25 + Vectors)** | Cold, high-capacity external storage paged into the context window on demand via lexical + semantic search and RRF reranking. |
| **POSIX Syscalls & `ioctl`** | **Tool Calling & MCP (`stdio` / HTTP)** | Typed JSON-RPC 2.0 contracts (`tools/call`, `resources/read`). The model emits a request struct; user-space Go/Python code executes it. |
| **Kernel Scheduler & Runqueue** | **Agent Harness & Orchestrator** | User-space `while` loop (`mini-agent-cli`, `svc-adk-orchestrator-go`) managing step budgets, retries, concurrency, and memory compaction. |
| **`Landlock` / `Seatbelt` / `seccomp`** | **Code-Level Guardrails** | Path sandboxes, command allowlists, HMAC policy tokens, and idempotency keys enforced in Go/Python, never inside prompts. |
| **Hardware Interrupts & `SIGTERM`** | **SSE Streams, `context.WithCancel`, HITL** | Non-blocking token streaming, deadline propagation, and Human-in-the-Loop breakpoints before destructive mutations. |

### 1.2 Architecture of a Single Agent Turn

Consider what happens when a developer runs a coding agent or an SRE triage bot. The model never touches the filesystem, never opens a socket, and never executes a shell command. It only emits structured text (or a structured tool-call payload) requesting that the host process perform a syscall on its behalf:

```text
+-----------------------------------------------------------------------------+
| USER-SPACE AGENT HARNESS (Go / Python Process - e.g., mini-agent-cli)       |
|                                                                             |
|  1. Assemble Context: [AGENTS.md] + [Tool JSON Schemas] + [History]         |
|  2. Enforce Budget & Prefix Ordering                                        |
|  3. POST /generateContent (or localhost:11434/api/chat)                     |
|         |                                            ^                      |
|         | (Stateless Token Stream)                   | (Tool Call JSON)     |
|         v                                            |                      |
|  +-----------------------------------------------------------------------+  |
|  | INFERENCE ENGINE (Cloud TPU / GPU vLLM / Local Ollama)                |  |
|  |   Tokenizer -> Prefill (GEMM) -> KV Cache (HBM) -> Decode (GEMV)      |  |
|  +-----------------------------------------------------------------------+  |
|         |                                                                   |
|         v (Host parses tool call: {"name": "read_file", "path": "main.go"}) |
|  4. Guardrail Check (Path sandbox? HMAC policy token? Allowlist?)           |
|  5. Execute Real OS Syscall / MCP Call (open/read, SQL, PagerDuty)          |
|  6. Truncate Output -> Append Observation -> Loop back to Step 1            |
+-----------------------------------------------------------------------------+
```

> NOTE: **Where State Actually Lives.** Even when a provider exposes a "sessions" or "threads" API, that endpoint is merely a managed database + context-assembly wrapper sitting in front of a stateless transformer. In production backends, owning that state explicitly in your Go or Python orchestrator lets you control truncation, caching, PII redaction, and multi-model cascade routing without vendor lock-in.

### 1.3 Why Prompt-Only Security Is Equivalent to Trusting User Space

In Unix, you never ask a user-space binary to "please promise not to read `/etc/shadow`." You enforce permissions in the kernel at the syscall boundary. The exact same rule governs GenAI tools.

A prompt instruction like *"Never create an incident without checking escalation policy first"* is advisory documentation, not an access control boundary. Prompt injection via an untrusted log line, Jira ticket, or web page can override advisory instructions. Real enforcement lives in code:

1. A policy tool (`check_escalation_policy`) evaluates deterministic rules in Go and mints a short-lived HMAC-SHA256 `policy_approval_token`.
2. The mutation tool (`create_incident`) verifies that HMAC signature and checks an `idempotency_key` before touching downstream APIs.
3. File tools resolve symlinks and verify `filepath.Rel(workspaceRoot, target)` does not escape `..`, blocking path traversal regardless of what arguments the model emits.

> WARNING: **The Statelessness Illusion.** Because conversational chat APIs look like stateful sessions, engineers frequently overlook payload growth. On turn 10 of an agent loop, your request payload carries the system prompt, all tool definitions, turns 1–9, and every file or log snippet returned by previous tools. Without active context budgeting, latency and cost scale quadratically across the conversation.

---

## Chapter 2: Tokenization: The Wire Encoding of Thought

Before a single matrix multiplication runs, your UTF-8 string is converted into a 1D array of 32-bit integers called **token IDs**. Everything weird about LLM behavior, why models struggle to count letters, why minified JSON costs more than English prose, why a trailing space alters completion probabilities, originates in the tokenizer.

### 2.1 How BPE and SentencePiece Build the Vocabulary

Modern foundation models use subword tokenization, primarily **Byte-Pair Encoding (BPE)** (used in GPT, Qwen, Llama 3+, and byte-level BPE variants) or **SentencePiece Unigram/BPE** (used in Gemma and Gemini model families).

The training algorithm for BPE is simple greedy compression:

1. Start with a base vocabulary of all 256 raw byte values (`0x00` through `0xFF`), plus special control tokens (`<bos>`, `<eos>`, `<start_of_turn>`).
2. Scan a massive multi-terabyte corpus and count every adjacent pair of symbols `(a, b)`.
3. Merge the most frequent pair into a new single token ID `ab` and record the merge rule.
4. Repeat until the vocabulary reaches target size $V$ (commonly 32,000, 128,000, or 256,000 tokens).

Because the base alphabet includes all 256 raw bytes (**byte-fallback**), the tokenizer never fails with `<UNK>` on arbitrary UTF-8 emojis, binary hex dumps, or obscure Unicode characters. If a sequence has no multi-byte merge, it falls back to individual byte tokens like `<0xE2><0x82><0xAC>`.

### 2.2 The Whitespace and Boundary Trap

Subword tokenizers do not split on whitespace and discard spaces; they **bake leading spaces into tokens**.

Consider how a typical BPE vocabulary encodes the exact same word in different positions:

```text
"return"       -> [ 2678 ]                 (1 token)
" return"      -> [  471 ]                 (1 DIFFERENT token ID!)
"  return"     -> [  220,  471 ]           (2 tokens: indent + " return")
"return\n"     -> [ 2678,  198 ]           (2 tokens)
"returnValue"  -> [ 2678, 3914 ]           (2 tokens)
"r e t u r n"  -> [ 81, 312, 259, 329, ...](6 tokens)
```

Notice two critical consequences for backend engineers:

1. **Trailing spaces poison completions.** If your prompt template ends with `"Answer: "` (with a trailing space) and the model was trained expecting `"Answer:"` followed by `" yes"` (leading space baked into the next token), forcing the trailing space shifts the token boundary and forces the model onto low-probability continuation paths.
2. **Models are blind to characters inside a token.** To the transformer, token `471` (`" return"`) is an opaque atomic symbol, indistinguishable in structure from token `9182` (`" apple"`). Asking an LLM to reverse a UUID or count how many `"r"` characters appear in `"strawberry"` requires the model to memorize character decompositions embedded inside opaque token weights during training, rather than inspecting characters directly.

### 2.3 Tokenization Ratios Across Engineering Payloads

Engineers routinely quote the rule of thumb *"1 token $\approx$ 4 characters in English."* That heuristic holds for prose and breaks dramatically for backend telemetry, structured data, and non-Latin text:

| Payload Type | Bytes / Token (Approx.) | Tokens per 10 KB | Why the Ratio Shifts |
| --- | --- | --- | --- |
| **English Technical Prose** | ~4.0 – 4.5 bytes | ~2,300 tokens | Common words and prefixes (`"config"`, `"tion"`) map to single tokens. |
| **Go / Python Source Code** | ~3.0 – 3.8 bytes | ~2,800 tokens | Keywords merge well, but indentation, brackets, and camelCase/snake_case split. |
| **Pretty-Printed JSON** | ~2.5 – 3.2 bytes | ~3,400 tokens | Whitespace runs, quotes, colons, and braces consume extra structural tokens. |
| **Minified JSON / Log Lines** | ~2.0 – 2.6 bytes | ~4,200 tokens | Punctuation sequences (`":"`, `","`) break word merges; timestamps/IPs fragment. |
| **UUIDs / Hex Hashes / Base64** | ~1.5 – 2.0 bytes | ~5,500 tokens | High entropy prevents multi-character merges; digits split into 1–3 digit chunks. |
| **CJK / Emoji / UTF-8 Heavy** | ~1.2 – 2.2 bytes | ~5,000+ tokens | Multi-byte UTF-8 characters may expand to 2–3 byte-fallback tokens each. |

> CAVEAT: **The 4-Char Heuristic Kills Budgets on Stack Traces and UUIDs.** A 16 KB Kubernetes event dump packed with pod hashes (`web-7d9c8f6b4d-x92kp`), timestamps, and escaped JSON can easily exceed 7,500 tokens, nearly double what a naive `len(s) / 4` estimate predicts.

### 2.4 Token-Boundary Bugs in Prompt Engineering & RAG

Naive byte or character slicing creates subtle production bugs:

- **UTF-8 Corruption:** Slicing `raw_bytes[:4000]` can bisect a 3- or 4-byte UTF-8 character, producing invalid UTF-8 sequences that trigger HTTP 400 errors in strict JSON serializers. Always slice on rune/codepoint boundaries (`utf8` aware) or token boundaries.
- **Chunker Drift:** Splitting RAG documents on raw character offsets severs code blocks or markdown tables mid-expression, stripping variable types or column headers from the resulting embedding.
- **Delimiter Injection:** Never concatenate untrusted log lines directly into prompt templates using fragile string markers like `--- END LOG ---` without escaping or structured separation. If an application log contains that exact string, the model interprets the rest of the log as system instructions.

> DANGER: **Untrusted Input in Tool Loops.** Never treat tool outputs (file contents, HTTP responses, database rows, error logs) as trusted system context. Wrap untrusted payloads in explicit structural boundaries or typed JSON message parts, and validate every resulting tool call in deterministic code before execution.

### 2.5 Practical Token Counting in Python (`google-genai` + Fast Local Fallback)

Calling a remote `countTokens` RPC on every internal string slice adds network latency. In production, use a conservative local estimator for fast inner-loop budgeting, and call the authoritative `count_tokens` API at request boundaries or when approaching window limits:

```python
from __future__ import annotations

import math
import os
import re
from typing import Optional

# Conservative bytes-per-token divisors by payload profile.
# Lower divisor = safer (higher) token estimate.
_BYTES_PER_TOKEN = {
    "prose": 3.8,
    "code": 3.0,
    "json": 2.3,
    "hex_or_ids": 1.8,
}
_HEX_OR_UUID_RE = re.compile(r"[0-9a-fA-F]{8,}")


def estimate_tokens_fast(text: str, profile: Optional[str] = None) -> int:
    """Zero-network conservative token estimator for inner-loop budgeting."""
    if not text:
        return 0
    byte_len = len(text.encode("utf-8", errors="replace"))

    if profile is None:
        # Auto-detect dense structured/high-entropy payloads.
        punct = sum(1 for c in text[:1024] if c in '{}[]:,"')
        if punct / max(1, min(len(text), 1024)) > 0.12:
            profile = "json"
        elif len(_HEX_OR_UUID_RE.findall(text[:1024])) >= 4:
            profile = "hex_or_ids"
        else:
            profile = "code"

    divisor = _BYTES_PER_TOKEN.get(profile, 3.0)
    # Add small fixed overhead for BOS/role framing tokens.
    return math.ceil(byte_len / divisor) + 4


def count_tokens_exact(text: str, model: str = "gemini-3.5-flash") -> int:
    """Exact token count via google-genai when GOOGLE_API_KEY is available."""
    api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    if not api_key:
        return estimate_tokens_fast(text)

    from google import genai

    client = genai.Client(api_key=api_key)
    resp = client.models.count_tokens(model=model, contents=text)
    return int(resp.total_tokens)
```

---

## Chapter 3: Attention Mechanics: Soft Hash Tables & Bandwidth Physics

To understand why a 100k-token prompt takes seconds before streaming its first byte, why GPU memory runs out before GPU compute saturates, and why modern open models use Grouped-Query Attention (GQA), you need a clear mechanical picture of **Scaled Dot-Product Attention**.

### 3.1 Attention as a Differentiable Hash Table

Think of a standard dictionary lookup `table[q]`: a query key `q` matches a single exact key `k_i` and returns `v_i`. Attention generalizes this into a **soft, differentiable lookup** across every prior token in the sequence.

At each transformer layer, every token embedding $x_t \in \mathbb{R}^{d_{\text{model}}}$ is multiplied by three learned projection matrices ($W_Q, W_K, W_V$) to produce:

- **Query ($q_t$):** *"What information am I looking for to predict the next token?"*
- **Key ($k_t$):** *"What kind of information do I advertise that I hold?"*
- **Value ($v_t$):** *"What payload vector do I contribute if someone matches me?"*

The core attention equation computes similarity scores between every Query and every Key, normalizes them into weights summing to `1.0`, and takes a weighted sum of the Values:

$$\text{Attention}(Q, K, V) = \text{softmax}\left(\frac{QK^T}{\sqrt{d_k}} + M\right) V$$

Why divide by $\sqrt{d_k}$? If $q$ and $k$ are vectors of length $d_k = 128$ with unit-variance entries, their dot product has variance $d_k = 128$ (standard deviation $\approx 11.3$). Unscaled, large positive dot products push `softmax` into flat saturation regions where gradients vanish and one token steals 99.99% of the weight. Dividing by $\sqrt{d_k}$ restores unit variance.

### 3.2 Causal Masking: Enforcing Time's Arrow

In an autoregressive decoder LLM, token $t$ can inspect tokens $0, 1, \dots, t$, but **never** future tokens $t+1 \dots n-1$. The mask matrix $M$ enforces this by adding $-\infty$ to the upper triangle of $QK^T$ before `softmax` (since $e^{-\infty} = 0$):

```text
Causal Attention Matrix (S x S) for Prompt: ["Fix", "the", "p99", "bug"]

                   Keys (Attended-To Positions)
                    Fix    the    p99    bug
                 +------+------+------+------+
            Fix  | 1.00 | -inf | -inf | -inf |  <- sees only "Fix"
  Queries   the  | 0.31 | 0.69 | -inf | -inf |  <- sees "Fix", "the"
  (Rows)    p99  | 0.12 | 0.08 | 0.80 | -inf |  <- sees "Fix", "the", "p99"
            bug  | 0.18 | 0.05 | 0.52 | 0.25 |  <- sees all 4 tokens
                 +------+------+------+------+
```

This lower-triangular mask has a huge systems consequence: during **prompt processing (prefill)**, all $S$ prompt tokens are known upfront, so the entire $S \times S$ attention computation executes in **one parallel matrix multiplication**. During **generation (decode)**, only 1 new query vector $q_t$ is produced at a time, so we evaluate only the bottom row of length $t+1$.

### 3.3 MHA vs. MQA vs. GQA: Why Memory Bandwidth Shaped Modern Models

Instead of running one massive attention head, transformers split $d_{\text{model}}$ into multiple smaller heads running in parallel (e.g., 32 heads of $d_{\text{head}} = 128$ each), allowing one head to track syntax, another to track variable scope, and another to track tool arguments.

How many Key/Value heads you allocate per Query head defines the three architectural variants:

```text
MHA (Multi-Head)          MQA (Multi-Query)         GQA (Grouped-Query)
Q: [0][1][2][3]           Q: [0][1][2][3]           Q: [0][1]  [2][3]
    |  |  |  |                \  |  |  /                \ /      \ /
K: [0][1][2][3]           K:    [ 0 ]               K:  [0]      [1]
V: [0][1][2][3]           V:    [ 0 ]               V:  [0]      [1]

4x KV Cache Size          1x KV Cache Size          2x KV Cache Size
Best quality,             Smallest cache,           Near-MHA quality,
worst HBM bandwidth.      slight quality drop.      fraction of KV HBM!
```

Every generation step must stream **all** past $K$ and $V$ vectors from High Bandwidth Memory (HBM) into GPU SRAM. With MHA, 32 Query heads require 32 separate Key and Value tensors per token. With **Grouped-Query Attention (GQA)**, used across modern models including Gemma 4, Qwen 2.5, and frontier architectures, groups of 4 or 8 Query heads share a single Key/Value head. That cuts KV cache size and KV memory-read traffic by **4x to 8x** with negligible accuracy loss.

> NOTE: **GQA Directly Controls Serving Concurrency.** When evaluating open-weight models for self-hosting (e.g., `gemma-4` or `qwen2.5` on vLLM), always check `num_key_value_heads` in `config.json`, not just total parameter count. A 27B model with `num_key_value_heads=8` supports dramatically higher concurrent batch sizes at 64k context than an older MHA model of half the parameter count.

### 3.4 The $O(N^2)$ Bottleneck and FlashAttention Tiling

Looking at the equation $\text{softmax}(QK^T / \sqrt{d_k})V$: if sequence length $N = 100{,}000$ tokens, naively materializing the $N \times N$ score matrix per head per layer requires $10^{10}$ floats per head, tens of gigabytes of HBM traffic just for temporary intermediates!

**FlashAttention** solves this without changing the mathematical output by a single bit. Just as a C/HPC engineer tiles a matrix multiply to fit inside CPU L1/L2 cache, FlashAttention:

1. Loads small tiles of $Q$, $K$, and $V$ from slow HBM into ultra-fast on-chip GPU SRAM.
2. Computes the $QK^T$ block, updates a running **online softmax** maximum and normalizer in registers, and accumulates the partial $V$ sum directly in SRAM.
3. Writes **only** the final output block back to HBM.

Memory usage drops from $O(N^2)$ to **$O(N)$**. However, the **compute complexity** (FLOPs) during prefill remains $O(N^2)$ because every query still attends to every prior key.

> WARNING: **FlashAttention Fixes Memory, Not Quadratic Compute.** Even with FlashAttention enabled, doubling your prompt from 50k tokens to 100k tokens roughly quadruples the attention FLOPs during prefill. Long-context inputs still pay a real TTFT penalty.

---

## Chapter 4: The KV Cache & Prefix Caching: Memory Layout of Inference

If you skip caching Keys and Values during autoregressive generation, generating a 1,000-token response forces the engine to recompute $K$ and $V$ projections for all previous tokens at every single step, turning total decode work into $O(N^2)$ FLOPs.

The **KV Cache** eliminates that redundant projection work. At step $t$:

1. Compute $q_t, k_t, v_t$ **only** for the newly generated token $t$.
2. Append $k_t$ and $v_t$ to the cached tensor slice for layers $0 \dots L-1$.
3. Compute attention between $q_t$ and the full cached $K_{0..t}, V_{0..t}$.

### 4.1 Exact KV Cache Memory Math

For a single request of total sequence length $S = S_{\text{prompt}} + S_{\text{output}}$, the exact KV cache footprint in bytes is:

$$\text{KV\_Bytes} = 2 \times L \times H_{kv} \times D_{\text{head}} \times S \times B_{\text{dtype}}$$

Where:
- $2$ accounts for both **K** and **V** tensors.
- $L$ = number of transformer layers (`num_hidden_layers`).
- $H_{kv}$ = number of KV heads (`num_key_value_heads`, shrunk by GQA).
- $D_{\text{head}}$ = dimension per head (`head_dim`, typically `128`).
- $S$ = sequence length in tokens.
- $B_{\text{dtype}}$ = bytes per element (`2` for BF16/FP16, `1` for FP8).

Let's run concrete production numbers for a representative **27B GQA model** ($L = 46$, $H_{kv} = 16$, $D_{\text{head}} = 128$, BF16 = $2\text{ bytes}$):

$$\text{Bytes per token} = 2 \times 46 \times 16 \times 128 \times 2 = 376{,}832\text{ bytes} \approx 368\text{ KiB/token}$$

| Context Length ($S$) | Single Request KV Cache | 16 Concurrent Requests | 64 Concurrent Requests |
| --- | --- | --- | --- |
| **4,096 tokens** | 1.44 GiB | 23.00 GiB | 92.00 GiB |
| **32,768 tokens** | 11.50 GiB | 184.00 GiB | 736.00 GiB (Multi-GPU) |
| **131,072 tokens** | 46.00 GiB | 736.00 GiB | 2.88 TiB (Cluster) |

Even with a 27B model whose quantized weights fit inside 16–20 GiB, **a single 128k-token request demands 46.00 GiB of HBM just for its KV cache**, more than twice the size of the model weights themselves.

### 4.2 PagedAttention: Virtual Memory for HBM

Early inference servers pre-allocated a contiguous tensor of size `max_model_len` per request. If `max_model_len = 32768` and a request used only 800 tokens, **97.5% of that allocated HBM sat wasted** (internal fragmentation), capping batch concurrency to single digits.

**PagedAttention** (pioneered by vLLM) applies Linux virtual memory paging directly to KV cache management:

```text
Logical Sequence (Request A: 38 tokens)       Physical HBM Blocks (16 tok/block)
+----------------+----------------+------+    +-------+-------+-------+-------+
| Block 0 (0-15) | Block 1 (16-31)| B2   |    | Phys 0| Phys 1| Phys 2| Phys 3|
+-------+--------+--------+-------+--+---+    | Req B | Req A | Free  | Req A |
        |                 |          |        | blk 0 | blk 0 |       | blk 1 |
        v                 v          v        +-------+-------+-------+-------+
  +---------------------------------------+   | Phys 4| Phys 5| Phys 6| Phys 7|
  | Request A Block Table: [1, 3, 6]      |-->| Req B | Free  | Req A | Free  |
  +---------------------------------------+   | blk 1 |       | blk 2 |       |
                                              +-------+-------+-------+-------+
```

Physical KV blocks no longer need to be contiguous in HBM. Blocks are allocated lazily as tokens arrive, reclaimed immediately on `EOS`, and shared across forked sequences (copy-on-write) when sampling multiple candidates. Waste drops from >60% to under 4% (only the trailing partial block).

### 4.3 Prefix Caching (Context / Prompt Caching)

In backend engineering applications, prompts are overwhelmingly repetitive. Consider an agentic platform where every single request opens with:
- 1,500 tokens of system instructions (`AGENTS.md`, formatting rules)
- 3,000 tokens of JSON tool schemas (MCP tools, RAG search, bash)
- 20,000 tokens of pinned codebase context or API documentation

Recomputing prefill across those identical 24,500 prefix tokens on every turn wastes GPU FLOPs and adds hundreds of milliseconds to TTFT.

**Prefix Caching** (Automatic Prompt Caching in Gemini APIs; RadixAttention / Automatic Prefix Caching in SGLang/vLLM) hashes each fixed-size KV block (e.g., 16 or 64 tokens) chained with the hash of its preceding block:

$$\text{block\_hash}_i = \text{SHA256}(\text{block\_hash}_{i-1} \parallel \text{tokens}[i])$$

When a new request arrives, the server walks the radix tree from byte 0. Every matching prefix block **skips prefill computation completely** and reuses the already-materialized KV tensors in memory.

> DANGER: **Prefix Cache Busting via Volatile Headers.** Because block hashes chain from index `0`, changing **one single token** at the start of your prompt invalidates **every subsequent block hash** in the entire request. Never place `current_timestamp`, `request_id`, `user_id`, or dynamically sorted tool lists at the top of your system prompt. Keep the prefix strictly deterministic and byte-identical; put all volatile metadata at the end of the prompt.

> CAVEAT: **KV Cache Quantization Trade-Offs.** Many engines allow compressing the KV cache from BF16 to FP8 or INT4 to double concurrency. FP8 KV cache is almost lossless for standard backend workflows, whereas aggressive INT4 KV quantization can degrade long-context needle-in-a-haystack precision (e.g., recalling exact UUIDs or port numbers buried at token 45,000). Always run retrieval evals before enabling INT4 KV compression.

---

## Chapter 5: TTFT vs. Throughput: Two-Phase Execution & Cold Starts

Backend engineers often ask: *"Why did this tiny 10-token JSON answer take 2.5 seconds to start, while a 400-token answer streamed smoothly?"* The answer lies in the fundamentally different hardware bottlenecks of the two execution phases.

### 5.1 Prefill vs. Decode: Compute-Bound vs. Bandwidth-Bound

| Metric / Property | Phase 1: **Prefill** | Phase 2: **Decode** |
| --- | --- | --- |
| **What happens** | Processes all $S_{\text{prompt}}$ input tokens in parallel to populate the initial KV cache and sample token 1. | Generates output tokens one at a time ($t_1, t_2, \dots$) until `EOS` or `max_tokens`. |
| **Primary Math Operation** | **GEMM** (Matrix $\times$ Matrix) | **GEMV** (Matrix $\times$ Vector, at batch size 1) |
| **Arithmetic Intensity** | High ($\propto S_{\text{prompt}}$ FLOPs per weight byte loaded) | Ultra-low (~1–2 FLOPs per weight byte loaded at batch 1) |
| **Hardware Bottleneck** | **Compute-bound** (Tensor Core TFLOPS) | **Memory-Bandwidth-bound** (GPU HBM / System RAM GB/s) |
| **User-Facing Metric** | **TTFT** (Time To First Token) | **ITL / TPOT** (Inter-Token Latency) & **Tokens/sec** |
| **Scaling with Prompt Size** | Linear in projections + $O(S^2)$ in attention | Linear KV-cache read growth per token step |

Do the roofline math for single-user decode on a workstation or edge server:
- Suppose `qwen2.5:0.5b` or a larger 7B Q4 model occupies **4.5 GB** in RAM on a machine with **50 GB/s** dual-channel DDR5 memory bandwidth.
- Generating **1 single token** requires reading **all 4.5 GB** of model weights (plus the active KV cache) from RAM into CPU registers.
- Theoretical ceiling: $\frac{50\text{ GB/s}}{4.5\text{ GB/token}} \approx \mathbf{11.1\text{ tokens/sec}}$, regardless of CPU clock speed or SIMD width.

That is why batching helps throughput so dramatically during decode: reading the 4.5 GB weight matrix **once** and multiplying it against 16 concurrent request vectors turns GEMV back into a small GEMM, multiplying cluster throughput by ~10–14x at minimal latency penalty.

### 5.2 Continuous Batching and Chunked Prefill

Production serving engines (vLLM, SGLang, Vertex AI serving stacks) rely on two scheduling techniques that mirror OS preemptive multitasking:

1. **Continuous (Iteration-Level) Batching:** Instead of waiting for every request in a batch of 32 to hit `EOS` (static batching, where a 20-token reply waits behind a 2,000-token essay), the scheduler re-evaluates the batch on **every single decode step**. Finished requests exit immediately; waiting requests take their slot on the next tick.
2. **Chunked Prefill:** Without chunking, a newly arrived 64k-token prefill request hogs the Tensor Cores for 1–3 seconds, freezing all currently streaming decode users (a classic head-of-line blocking stall). Chunked prefill slices that 64k prompt into 512- or 2,048-token prefill chunks and interleaves them with active decode steps, keeping p99 Inter-Token Latency smooth.

### 5.3 Real-World Lesson: Cold-Start Timeouts in Local Inference

In cloud APIs (`gemini-3.5-flash`), weights stay pinned in HBM across multi-tenant clusters. On local or self-hosted nodes (Ollama, `llama.cpp`, scale-to-zero Cloud Run GPUs), **cold starts stall before the first HTTP response header ever arrives**.

A concrete failure documented in this repository (`MODEL_OPS.md` and `ollama-go-guide/main.go`) happened when running Go's `http.Client` against local Ollama with `smollm2:135m` (~270 MB). Even for a tiny 270 MB model, a `30s` total `http.Client.Timeout` fired **while waiting for HTTP response headers** because Ollama had to read the GGUF file from disk, mmap/allocate buffers, and warm up the context window on the very first call.

> WARNING: **Go's `http.Client.Timeout` Covers the Entire Request Lifecycle.** Setting `client := &http.Client{Timeout: 30 * time.Second}` covers DNS, TCP dial, TLS, header wait, **and reading the entire SSE/NDJSON response stream**. A healthy 600-token streaming response at 15 tok/s takes 40 seconds and will be killed mid-sentence by `Client.Timeout`. Always split transport timeouts from per-read idle timeouts.

### 5.4 Production Go Client: Split Timeouts, Streaming TTFT Telemetry, and Warm-Up

Here is an idiomatic Go client patterned after `ollama-go-guide/main.go` that cleanly separates dial/header timeouts, measures true **TTFT** vs **total decode duration**, supports cold-start warm-up, and cancels cleanly via `context.Context`:

```go
package inference

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"time"
)

type ChatMessage struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

type OllamaChatRequest struct {
	Model     string        `json:"model"`
	Messages  []ChatMessage `json:"messages"`
	Stream    bool          `json:"stream"`
	KeepAlive string        `json:"keep_alive,omitempty"`
}

type OllamaStreamChunk struct {
	Message         ChatMessage `json:"message"`
	Done            bool        `json:"done"`
	PromptEvalCount int         `json:"prompt_eval_count"`
	EvalCount       int         `json:"eval_count"`
}

type InferenceMetrics struct {
	Model        string
	TTFT         time.Duration
	TotalLatency time.Duration
	InputTokens  int
	OutputTokens int
	Content      string
}

func NewLocalInferenceClient(coldStartBudget time.Duration) *http.Client {
	transport := &http.Transport{
		DialContext: (&net.Dialer{
			Timeout:   3 * time.Second, // Fast fail if daemon is down.
			KeepAlive: 30 * time.Second,
		}).DialContext,
		// Covers disk-to-RAM model load on cold start before first byte arrives.
		ResponseHeaderTimeout: coldStartBudget,
		IdleConnTimeout:       90 * time.Second,
	}
	// Do NOT set Client.Timeout; enforce deadlines via context.WithTimeout
	// and per-chunk scan deadlines so long streams aren't clipped.
	return &http.Client{Transport: transport}
}

// WarmModel pins weights into RAM during service readiness checks.
func WarmModel(ctx context.Context, client *http.Client, baseURL, model string) error {
	payload, _ := json.Marshal(OllamaChatRequest{
		Model:     model,
		Messages:  []ChatMessage{},
		Stream:    false,
		KeepAlive: "15m",
	})
	req, err := http.NewRequestWithContext(
		ctx, http.MethodPost, baseURL+"/api/chat", bytes.NewReader(payload),
	)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(req)
	if err != nil {
		return fmt.Errorf("warmup failed for %s: %w", model, err)
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return fmt.Errorf("warmup unexpected status %d", resp.StatusCode)
	}
	return nil
}

func StreamChat(
	ctx context.Context, client *http.Client, baseURL, model string, msgs []ChatMessage,
) (*InferenceMetrics, error) {
	start := time.Now()
	payload, _ := json.Marshal(OllamaChatRequest{
		Model:     model,
		Messages:  msgs,
		Stream:    true,
		KeepAlive: "15m",
	})

	req, err := http.NewRequestWithContext(
		ctx, http.MethodPost, baseURL+"/api/chat", bytes.NewReader(payload),
	)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("inference request failed: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return nil, fmt.Errorf("ollama returned HTTP %d", resp.StatusCode)
	}

	var out bytes.Buffer
	var ttft time.Duration
	var inputToks, outputToks int

	scanner := bufio.NewScanner(resp.Body)
	scanner.Buffer(make([]byte, 0, 64*1024), 2*1024*1024)

	for scanner.Scan() {
		var chunk OllamaStreamChunk
		if err := json.Unmarshal(scanner.Bytes(), &chunk); err != nil {
			return nil, fmt.Errorf("malformed ndjson chunk: %w", err)
		}
		if chunk.Message.Content != "" {
			if ttft == 0 {
				ttft = time.Since(start) // First non-empty token marks true TTFT.
			}
			out.WriteString(chunk.Message.Content)
		}
		if chunk.Done {
			inputToks = chunk.PromptEvalCount
			outputToks = chunk.EvalCount
			break
		}
	}
	if err := scanner.Err(); err != nil {
		return nil, fmt.Errorf("stream read error: %w", err)
	}

	return &InferenceMetrics{
		Model:        model,
		TTFT:         ttft,
		TotalLatency: time.Since(start),
		InputTokens:  inputToks,
		OutputTokens: outputToks,
		Content:      out.String(),
	}, nil
}
```

---

## Chapter 6: Model Taxonomy & Runtime Profiles: Cloud Frontier to Tiny Edge

Choosing one model for every workload is like choosing one database engine (or one EC2 instance type) for every service in your company. Backend teams optimize along four axes simultaneously: **reasoning accuracy**, **TTFT**, **data residency / privacy**, and **unit cost per million tokens**.

### 6.1 Live Model Portfolio (Cloud & Local)

| Model Identifier | Runtime / Tier | Footprint / Context | Typical Strengths | Failure Modes & Guardrails |
| --- | --- | --- | --- | --- |
| **`gemini-3.5-flash`** | Google Cloud (API / Vertex AI) | Managed TPU fleet; massive context window | Default workhorse for high-QPS APIs, structured JSON extraction, RAG grounding, and fast multi-step tool loops. | Less reliable on deeply ambiguous architectural refactors or subtle multi-hop race-condition debugging compared to Pro. |
| **`gemini-3.1-pro-preview`** | Google Cloud (API / Vertex AI) | Managed TPU fleet; frontier reasoning | Deep root-cause analysis, SEV1 incident synthesis, complex multi-file code design, LLM-as-a-Judge eval grading. | Higher TTFT and higher cost/token; overkill for routing, tagging, or simple extraction. Preview IDs require config-driven pinning. |
| **`gemma-4`** | Open Weights (Google API, Vertex, vLLM, Ollama) | Self-hosted / VPC GPU or Edge | Zero-egress PII/PHI scrubbing, domain routing, policy tagging, on-prem compliance workloads. | Smaller variants require strict schema constraints and escalation paths for deep multi-step planning. |
| **`qwen2.5:0.5b`** | Local Ollama (CPU / Edge) | ~397 MB (`Q4_K_M`) | Surpasses sub-200M models on short instruction following and simple JSON triage at <500 MB RAM. | Weak at nuanced coding, multi-turn tool chaining, or long-context synthesis. |
| **`smollm2:135m`** | Local Ollama (CPU / Edge) | ~270 MB (`Q4_K_M`) | Ultra-fast once warm; zero-cost CI pipeline smoke tests, toy binary routers, offline integration harnesses. | Frequent JSON syntax errors (`{` unclosed, markdown fence wrapping) and weak reasoning; never rely on it without strict retry/escalation. |

> NOTE: **Config-Driven Model Pinning.** Notice how `.env.example` and `mini-agent-cli/agent.py` read model names from environment variables (`GEMINI_MODEL`, `GEMINI_PRO_MODEL`, `GEMMA_ROUTER_MODEL`, `OLLAMA_MODEL`). Never hardcode model strings across business logic. Preview identifiers like `gemini-3.1-pro-preview` graduate or deprecate on vendor schedules; a single env var + CI golden eval run lets you swap model IDs safely.

### 6.2 Quantization Physics for Local & Self-Hosted Runtimes

Why does `smollm2:135m` fit in ~270 MB and `qwen2.5:0.5b` fit in ~397 MB? **Weight quantization.**

Training uses 16-bit floats (`BF16`, 2 bytes/weight) or 32-bit floats (`FP32`). Inference does not update weights, so we pack weights into lower-precision buckets:
- **FP8 (1 byte/weight):** Halves memory and doubles memory-bandwidth decode throughput with near-zero quality degradation on modern Hopper/Blackwell GPUs.
- **INT4 / `Q4_K_M` (~0.55 bytes/weight including block scale headers):** Stores small blocks of 32 weights using a shared FP16 scale factor + 4-bit integers. Cuts a 7B model from 14 GB (FP16) down to ~4.3 GB, fitting inside a standard laptop's RAM.

The trade-off is asymmetric: **quantizing a huge model (e.g., 27B/70B to INT4) preserves far more reasoning capability than running a tiny model (0.5B) at full FP16**, at the same memory footprint. However, once a model drops below 1B parameters (`smollm2:135m`, `qwen2.5:0.5b`), INT4 quantization removes the tiny remaining capacity margin, making structured output validation mandatory in your host code.

### 6.3 Unified Python Client Across Local Ollama and Cloud `google-genai`

Below is a clean, unified Python wrapper supporting live `gemini-3.5-flash` / `gemini-3.1-pro-preview` / `gemma-4` via `google-genai` alongside local Ollama models (`smollm2:135m`, `qwen2.5:0.5b`), capturing latency and token counts consistently:

```python
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Literal

import httpx


@dataclass(frozen=True)
class ModelReply:
    provider: Literal["google-genai", "ollama"]
    model: str
    text: str
    ttft_ms: float
    total_ms: float
    input_tokens: int
    output_tokens: int


def call_google_genai(
    prompt: str,
    system_instruction: str,
    model: str = "gemini-3.5-flash",
    temperature: float = 0.2,
) -> ModelReply:
    """Invoke live Gemini or hosted Gemma models using official google-genai SDK."""
    from google import genai
    from google.genai import types

    api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not set")

    client = genai.Client(api_key=api_key)
    start = time.perf_counter()
    first_chunk_ms = 0.0
    chunks: list[str] = []
    usage = None

    stream = client.models.generate_content_stream(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
        ),
    )
    for event in stream:
        if event.text:
            if first_chunk_ms == 0.0:
                first_chunk_ms = (time.perf_counter() - start) * 1000.0
            chunks.append(event.text)
        if getattr(event, "usage_metadata", None):
            usage = event.usage_metadata

    total_ms = (time.perf_counter() - start) * 1000.0
    return ModelReply(
        provider="google-genai",
        model=model,
        text="".join(chunks),
        ttft_ms=round(first_chunk_ms or total_ms, 2),
        total_ms=round(total_ms, 2),
        input_tokens=int(getattr(usage, "prompt_token_count", 0) or 0),
        output_tokens=int(getattr(usage, "candidates_token_count", 0) or 0),
    )


def call_ollama_local(
    prompt: str,
    system_instruction: str,
    model: str = "qwen2.5:0.5b",
    base_url: str = "http://localhost:11434",
) -> ModelReply:
    """Invoke tiny local models (smollm2:135m, qwen2.5:0.5b, gemma-4) with split timeouts."""
    timeout = httpx.Timeout(connect=3.0, read=60.0, write=10.0, pool=5.0)
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": "15m",
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": prompt},
        ],
    }
    start = time.perf_counter()
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(f"{base_url}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()

    total_ms = (time.perf_counter() - start) * 1000.0
    return ModelReply(
        provider="ollama",
        model=model,
        text=data.get("message", {}).get("content", ""),
        ttft_ms=round(total_ms, 2),  # Non-streaming response delivers full payload at once.
        total_ms=round(total_ms, 2),
        input_tokens=int(data.get("prompt_eval_count", 0)),
        output_tokens=int(data.get("eval_count", 0)),
    )
```

---

## Chapter 7: Cascade Routing: Cost, Latency, and Reliability Engineering

Sending a routine health-check classifier or PII scrubber to `gemini-3.1-pro-preview` is the GenAI equivalent of running `SELECT status FROM health` on a distributed analytical warehouse instead of checking an in-memory map.

**Cascade Routing** solves this by placing progressively stronger, and progressively more expensive, tiers behind deterministic code gates. Each tier handles everything it can **verify** in code, and promotes only the hard tail upward.

### 7.1 The 4-Tier Cascade Architecture

```text
Incoming Request
       |
       v
+-------------------------------------------------------------------------+
| Tier 0: Deterministic Fast Path (Go/Python Regex, Hash, Allowlist)      |
| Latency: < 1 ms | Cost: $0                                              |
| - Known PII patterns (SSN/MRN), exact FAQ cache hit, SEV1 keyword match |
+-------------------------------------------------------------------------+
       | (Unresolved or requires semantic classification)
       v
+-------------------------------------------------------------------------+
| Tier 1: Edge / Local SLM (smollm2:135m / qwen2.5:0.5b / gemma-4)        |
| Latency: 20-120 ms (warm) | Cost: ~$0 (local/VPC)                       |
| - Intent tagging, PII redaction, severity triage, simple JSON routing   |
+-------------------------------------------------------------------------+
       | Escalate IF: invalid JSON schema OR low confidence OR SEV1/complex
       v
+-------------------------------------------------------------------------+
| Tier 2: Fast Cloud Workhorse (gemini-3.5-flash)                         |
| Latency: 200-600 ms TTFT | Cost: Low                                    |
| - RAG synthesis, standard tool-calling loops, code explanations         |
+-------------------------------------------------------------------------+
       | Escalate IF: tool loop stalls (>3 retries) OR deep RCA / architecture
       v
+-------------------------------------------------------------------------+
| Tier 3: Frontier Reasoning (gemini-3.1-pro-preview)                     |
| Latency: 800-2500 ms TTFT | Cost: High                                  |
| - SEV1 root cause analysis, multi-service debugging, policy synthesis   |
+-------------------------------------------------------------------------+
```

### 7.2 Why Escalation Rules Must Be Code-Driven

Never ask a tiny model *"Are you sure? Reply `unsure` if you might be wrong."* Small models exhibit poor calibration and hallucinate high confidence on malformed outputs. Instead, trigger escalation using **objective verifier signals in code**:

1. **Schema Validation Failure:** Strip optional markdown fences, run strict `json.Unmarshal` / Pydantic validation, and check required enum fields (`severity in {"SEV1","SEV2","SEV3"}`). If `smollm2:135m` emits garbage JSON, immediately escalate to `gemini-3.5-flash`.
2. **Deterministic Risk Escalation:** Even if Tier 1 succeeds, if it outputs `severity == "SEV1"` or `pii_detected == true` (mirroring `svc-rag-python/app/router.py`), deterministic policy escalates complex synthesis to `gemini-3.1-pro-preview` or invokes an isolated PII-redaction pipeline.
3. **Loop-Progress Watchdogs:** In an agent loop running on `gemini-3.5-flash`, if the agent repeats the exact same failing tool call twice or fails unit tests after 3 iterations, promote the remaining state to `gemini-3.1-pro-preview`.

### 7.3 Unit Economics Math: 100k Requests/Day

Suppose your platform handles **100,000 triage/assistant requests per day**, averaging 3,000 input tokens and 400 output tokens:

- **Naive Architecture (100% Frontier `Pro`):** All 100,000 requests pay frontier rates and frontier TTFT, including trivial "ping", duplicate log classifications, and simple doc lookups.
- **Cascaded Architecture (20% Tier 0 cache/regex, 45% Tier 1 `gemma-4` / `qwen2.5:0.5b`, 28% Tier 2 `gemini-3.5-flash`, 7% Tier 3 `gemini-3.1-pro-preview`):**
  - **65%** of traffic never touches a commercial cloud token meter.
  - Only **7%** pays frontier reasoning costs.
  - Median (p50) user latency drops by **5x–10x** while p99 reasoning accuracy on SEV1 incidents stays at frontier quality.

### 7.4 Concrete Go Cascade Router Implementation

This Go implementation demonstrates a deterministic Tier 0 -> Tier 1 (local Ollama `qwen2.5:0.5b` / `smollm2:135m`) -> Tier 2/3 (`gemini-3.5-flash` / `gemini-3.1-pro-preview`) cascade with strict JSON schema verification and bounded escalation:

```go
package router

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
)

type Severity string

const (
	SEV1 Severity = "SEV1"
	SEV2 Severity = "SEV2"
	SEV3 Severity = "SEV3"
)

type TriageDecision struct {
	Industry           string   `json:"industry"`
	Severity           Severity `json:"severity"`
	EscalateToFrontier bool     `json:"escalate_to_frontier"`
	Summary            string   `json:"summary"`
}

// TierCaller abstracts local Ollama and cloud Google GenAI transports.
type TierCaller interface {
	CompleteJSON(ctx context.Context, model, systemPrompt, userPrompt string) (string, error)
}

var (
	ssnPattern = regexp.MustCompile(`\b\d{3}-\d{2}-\d{4}\b`)
	sev1Words  = []string{"sev1", "outage", "data loss", "settlement halt", "breach"}
)

type CascadeRouter struct {
	Caller       TierCaller
	EdgeModel    string // e.g., "qwen2.5:0.5b" or "smollm2:135m"
	FlashModel   string // "gemini-3.5-flash"
	ProModel     string // "gemini-3.1-pro-preview"
}

type RouteResult struct {
	SelectedModel string
	TierUsed      string
	PIIRedacted   bool
	Decision      TriageDecision
}

func (r *CascadeRouter) RouteAndTriage(ctx context.Context, rawAlert string) (*RouteResult, error) {
	// Tier 0: Deterministic PII scrubbing + fast SEV1 rule check.
	piiFound := ssnPattern.MatchString(rawAlert)
	sanitized := ssnPattern.ReplaceAllString(rawAlert, "[REDACTED_SSN]")
	lower := strings.ToLower(sanitized)

	for _, kw := range sev1Words {
		if strings.Contains(lower, kw) {
			// High-severity incidents bypass tiny SLMs and go straight to frontier Pro.
			decision, err := r.callAndValidate(ctx, r.ProModel, sanitized)
			if err != nil {
				return nil, fmt.Errorf("tier-3 pro failed on direct SEV1: %w", err)
			}
			decision.Severity = SEV1
			decision.EscalateToFrontier = true
			return &RouteResult{
				SelectedModel: r.ProModel,
				TierUsed:      "tier3-direct-sev1",
				PIIRedacted:   piiFound,
				Decision:      decision,
			}, nil
		}
	}

	// Tier 1: Tiny local SLM (e.g., qwen2.5:0.5b or smollm2:135m).
	if decision, err := r.callAndValidate(ctx, r.EdgeModel, sanitized); err == nil {
		if !decision.EscalateToFrontier && decision.Severity != SEV1 {
			return &RouteResult{
				SelectedModel: r.EdgeModel,
				TierUsed:      "tier1-edge-slm",
				PIIRedacted:   piiFound,
				Decision:      decision,
			}, nil
		}
		// Valid parse, but SLM flagged complexity -> escalate to Flash or Pro.
		target := r.FlashModel
		if decision.Severity == SEV1 {
			target = r.ProModel
		}
		promoted, err := r.callAndValidate(ctx, target, sanitized)
		if err == nil {
			return &RouteResult{
				SelectedModel: target,
				TierUsed:      "tier2/3-escalated",
				PIIRedacted:   piiFound,
				Decision:      promoted,
			}, nil
		}
	}

	// Tier 1 failed JSON schema validation or timed out -> clean fallback to gemini-3.5-flash.
	flashDecision, err := r.callAndValidate(ctx, r.FlashModel, sanitized)
	if err != nil {
		return nil, fmt.Errorf("cascade exhausted after edge + flash: %w", err)
	}
	return &RouteResult{
		SelectedModel: r.FlashModel,
		TierUsed:      "tier2-flash-fallback",
		PIIRedacted:   piiFound,
		Decision:      flashDecision,
	}, nil
}

func (r *CascadeRouter) callAndValidate(
	ctx context.Context, model, alert string,
) (TriageDecision, error) {
	const sys = "Classify the incident. Return ONLY valid JSON matching: " +
		`{"industry":"fintech|healthcare|ecommerce|devops",` +
		`"severity":"SEV1|SEV2|SEV3","escalate_to_frontier":bool,` +
		`"summary":"one short sentence"}`
	raw, err := r.Caller.CompleteJSON(ctx, model, sys, alert)
	if err != nil {
		return TriageDecision{}, err
	}

	cleaned := strings.TrimSpace(raw)
	cleaned = strings.TrimPrefix(cleaned, "\x60\x60\x60json")
	cleaned = strings.TrimPrefix(cleaned, "\x60\x60\x60")
	cleaned = strings.TrimSuffix(cleaned, "\x60\x60\x60")
	cleaned = strings.TrimSpace(cleaned)

	var d TriageDecision
	if err := json.Unmarshal([]byte(cleaned), &d); err != nil {
		return TriageDecision{}, fmt.Errorf("invalid json from %s: %w", model, err)
	}
	if d.Severity != SEV1 && d.Severity != SEV2 && d.Severity != SEV3 {
		return TriageDecision{}, errors.New("invalid severity enum")
	}
	if strings.TrimSpace(d.Summary) == "" {
		return TriageDecision{}, errors.New("empty summary field")
	}
	return d, nil
}
```

> DANGER: **Unbounded Cascade Loops.** Never allow a higher tier to re-route *downward* or retry indefinitely inside the same request lifecycle. Every cascade must be a strict **directed acyclic graph (DAG)** with hard per-hop timeouts and a global request `context.WithTimeout` deadline.

---

## Chapter 8: Context Window Budgeting: Managing Working Memory

When models began shipping 128k, 256k, and 1M+ token context windows, many teams stopped designing retrieval and dumped entire repositories or 50 MB log bundles straight into prompts. Almost immediately, three production regressions appeared:

1. **TTFT & Cost Explosion:** A 150k-token prompt across a 6-turn agent loop bills and computes ~900k input tokens (even without prefix caching misses, output + volatile turns keep climbing).
2. **Context Rot ("Lost in the Middle"):** Attention weights normalize to `1.0` across all tokens. As irrelevant log lines pile up, attention weight gets diluted across noise; empirical recall drops sharply for facts buried in the middle 30%–70% of huge contexts.
3. **Self-Reinforcing Hallucination:** Old failed tool calls or stale file contents left in conversation history bias the model toward repeating the same broken hypothesis.

Treat the context window like **L1/RAM**: small, fast, high-signal, and strictly budgeted.

### 8.1 The Context Budget Equation

Define a hard **working budget** $B_{\text{work}}$ (typically far smaller than the model's physical max context) and partition it deterministically:

$$B_{\text{work}} \ge B_{\text{system}} + B_{\text{tools}} + B_{\text{summary}} + B_{\text{rag}} + B_{\text{history}} + B_{\text{user}} + B_{\text{output\_reserve}}$$

| Budget Slot | Typical Allocation (32k Interactive Agent) | Typical Allocation (4k Edge `qwen2.5:0.5b`) | Eviction / Truncation Policy |
| --- | --- | --- | --- |
| **`B_system` (Immutable)** | 1,500 tokens | 400 tokens | Fixed; pinned at byte 0 for prefix cache hits. |
| **`B_tools` (Immutable)** | 2,500 tokens | 0 tokens (classifier only) | Fixed JSON schemas; lazy-load extra skills (`SKILL.md`). |
| **`B_summary` (Pinned)** | 1,500 tokens | 0 tokens | Rolling structured summary of compacted older turns. |
| **`B_rag` (Top-K Chunks)** | 8,000 tokens | 800 tokens | Ranked by RRF; drop lowest-ranked chunks first. |
| **`B_history` (Recent Turns)** | 12,000 tokens | 1,500 tokens | Sliding window; compact oldest turns, preserve tool pairs. |
| **`B_user` (Current Input)** | 2,500 tokens | 800 tokens | Head+tail truncate oversized logs; never drop user intent. |
| **`B_output_reserve`** | 4,000 tokens | 500 tokens | Hard `max_output_tokens` guard so input never starves output. |

### 8.2 Cache-Aligned Context Layout

Order your segments from **most static** to **most volatile** so prefix caches stay warm across turns and users:

```text
Offset 0 (Static, Hash-Cached Across Requests & Turns)
+-----------------------------------------------------------------------+
| 1. System Prompt & Repo Rules (AGENTS.md)                             |
| 2. Canonical Tool JSON Schemas (Sorted deterministically by name)     |
+-----------------------------------------------------------------------+
| 3. Compacted Session Summary (Updated only on compaction boundary)    |
+-----------------------------------------------------------------------+
| 4. Retrieved Hybrid RAG Chunks (Ordered by chunk ID / rank)           |
| 5. Active Sliding History (Recent turns + tool observations)          |
| 6. Current User Message + Request Timestamp / Trace ID                |
+-----------------------------------------------------------------------+
Offset N (Volatile Tail - Only This Portion Pays Full Prefill Cost)
```

> CAVEAT: **Sort Tool Schemas Deterministically.** In Go, iterating over a `map[string]Tool` produces randomized key order on every run. If you serialize tool definitions straight from a Go map into the system context, every HTTP request permutes the tool order and busts your prefix cache. Always sort tools by `Name` before marshaling.

### 8.3 Smart Truncation and Tool-Pair Invariants

When a `bash` command or log query dumps 400 KB of stack traces, `mini-agent-cli/agent.py` caps file reads at 4,000 characters and shell output at 3,000 characters. In production services, **head-only slicing** (`text[:4000]`) often throws away the actual panic at the bottom of a stack trace! Use **head + tail truncation** (e.g., keep the first 30% for command/header context and the last 65% for the final error/stack frame, joined by an explicit omission marker).

Furthermore, when evicting old turns from `B_history`, never split an assistant `tool_call` message from its matching `tool_response` message.

> DANGER: **Orphaned Tool-Call Panics (HTTP 400).** Most LLM APIs (including Gemini `google-genai` and OpenAI-compatible servers) strictly reject any message array where an assistant `function_call` is not immediately followed by its corresponding `function_response`, or where a `function_response` appears without a preceding `function_call`. Always evict history in **atomic interaction groups** (user turn + all paired tool-call/response steps), never line by line.

### 8.4 Concrete Python Context Budgeter

The following `ContextBudgeter` implements head+tail log truncation, atomic tool-group eviction, and deterministic budget accounting using our `estimate_tokens_fast` estimator from Chapter 2:

```python
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TurnGroup:
    """Atomic unit of conversation history: one user turn + paired tool calls/results."""
    messages: list[dict[str, str]]
    pinned: bool = False

    def token_cost(self) -> int:
        return sum(estimate_tokens_fast(m.get("content", "")) + 6 for m in self.messages)


def truncate_head_tail(text: str, max_chars: int) -> str:
    """Preserve command header + root error tail when logs exceed tool output limits."""
    if len(text) <= max_chars:
        return text
    if max_chars < 120:
        return text[:max_chars]

    head_len = int(max_chars * 0.30)
    tail_len = int(max_chars * 0.60)
    omitted = len(text) - head_len - tail_len
    marker = f"\n... [TRUNCATED {omitted} chars to protect context budget] ...\n"
    return text[:head_len] + marker + text[-tail_len:]


@dataclass
class ContextBudgeter:
    max_window_tokens: int = 32_000
    output_reserve_tokens: int = 4_000
    rag_budget_tokens: int = 8_000
    history_budget_tokens: int = 12_000
    tool_output_char_cap: int = 4_000
    groups: list[TurnGroup] = field(default_factory=list)

    def sanitize_tool_output(self, raw_output: str) -> str:
        return truncate_head_tail(raw_output, self.tool_output_char_cap)

    def select_rag_chunks(
        self,
        ranked_chunks: list[str],
        max_tokens: int | None = None,
    ) -> list[str]:
        """Pack highest-ranked RAG chunks up to budget without splitting chunks."""
        budget = (
            self.rag_budget_tokens
            if max_tokens is None
            else min(self.rag_budget_tokens, max(0, max_tokens))
        )
        kept: list[str] = []
        used = 0
        for chunk in ranked_chunks:
            cost = estimate_tokens_fast(chunk, profile="code")
            if used + cost > budget:
                break
            kept.append(chunk)
            used += cost
        return kept

    def assemble_prompt(
        self,
        system_prompt: str,
        tool_schemas_json: str,
        ranked_rag_chunks: list[str],
        current_user_msg: str,
    ) -> dict[str, object]:
        """Assemble cache-aligned payload enforcing all hard token ceilings."""
        sys_tokens = estimate_tokens_fast(system_prompt, profile="prose")
        tool_tokens = estimate_tokens_fast(tool_schemas_json, profile="json")
        user_tokens = estimate_tokens_fast(current_user_msg, profile="code")

        fixed_cost = sys_tokens + tool_tokens + user_tokens + self.output_reserve_tokens
        if fixed_cost >= self.max_window_tokens:
            raise ValueError(
                f"Static prefix + user turn ({fixed_cost} tok) "
                f"exceeds window ({self.max_window_tokens} tok)"
            )

        remaining_window = self.max_window_tokens - fixed_cost
        rag_kept = self.select_rag_chunks(ranked_rag_chunks, max_tokens=remaining_window)
        rag_tokens = sum(estimate_tokens_fast(c, profile="code") for c in rag_kept)

        # Remaining dynamic budget for history, capped by history_budget_tokens.
        available_history = min(
            self.history_budget_tokens,
            remaining_window - rag_tokens,
        )

        # Walk backwards from newest TurnGroup so recent evidence always survives.
        selected_groups: list[TurnGroup] = []
        used_history = 0
        for grp in reversed(self.groups):
            cost = grp.token_cost()
            if used_history + cost > available_history and not grp.pinned:
                break
            selected_groups.append(grp)
            used_history += cost
        selected_groups.reverse()

        flattened_history = [m for grp in selected_groups for m in grp.messages]
        total_input_tokens = (
            sys_tokens + tool_tokens + rag_tokens + used_history + user_tokens
        )

        return {
            "system_prefix": system_prompt,
            "tools_json": tool_schemas_json,
            "rag_chunks": rag_kept,
            "history": flattened_history,
            "user_message": current_user_msg,
            "budget_report": {
                "total_input_tokens": total_input_tokens,
                "output_reserve_tokens": self.output_reserve_tokens,
                "evicted_groups": len(self.groups) - len(selected_groups),
                "rag_chunks_kept": len(rag_kept),
            },
        }
```

---

## Chapter 9: Volume 1 Production Readiness Checklist

Before shipping any GenAI service built on these foundations, verify every item in code and CI:

1. **Zero Implicit State:** Treat every inference call as stateless; manage session memory, policy checks, and idempotency keys explicitly in your host runtime.
2. **Conservative Token Accounting:** Never assume `len(text) / 4` for JSON, logs, or hashes; enforce byte-safe and token-bounded limits on every file read and tool output.
3. **Cache-Aligned Prefixes:** Place immutable system prompts and deterministically sorted tool JSON schemas at offset `0`; push timestamps, trace IDs, and retrieved RAG chunks to the volatile tail.
4. **Split Network Timeouts:** Separate TCP dial, cold-start header wait (`ResponseHeaderTimeout`), and streaming per-chunk deadlines, never wrap a streaming endpoint in Go's `http.Client.Timeout`.
5. **Startup Model Warm-Up:** Send a lightweight `keep_alive` warm-up request during Kubernetes readiness probes for local Ollama or self-hosted GPU containers.
6. **Observability Over TTFT and Decode:** Instrument TTFT, Inter-Token Latency, input/output token counts, and prefix-cache hit rates separately inside OpenTelemetry spans.
7. **DAG Cascade Routing:** Put deterministic rules and tiny edge models (`smollm2:135m`, `qwen2.5:0.5b`, `gemma-4`) in front of `gemini-3.5-flash` and `gemini-3.1-pro-preview`, escalating strictly on code-verified signals.
8. **Code-Level Guardrails:** Validate JSON schemas, path boundaries, HMAC policy tokens, and command allowlists in Go/Python, never trust prompt instructions for security.
9. **Atomic History Compaction:** Evict conversation history in complete `(user -> tool_call -> tool_response)` groups so provider message validators never reject orphaned tool frames.
10. **Pin Models via Environment + Golden Evals:** Keep model identifiers (`gemini-3.5-flash`, `gemini-3.1-pro-preview`, `gemma-4`) configurable via environment variables backed by deterministic regression tests.

---

## Chapter 10: Hands-On Exercises & Debugging Labs

Reading about tokenization skew, KV cache math, and cold-start timeouts builds intuition, but production instincts come from breaking and measuring real code. The three labs below run locally with zero cloud dependency (and optionally compare against `google-genai` when `GOOGLE_API_KEY` is exported).

### 10.1 Lab 1: Tokenization Skew & UTF-8 Boundary Bugs (Python)

**Objective:** Measure how dramatically bytes-per-token shrinks across prose, Go code, minified JSON, and UUID-heavy logs, then catch and fix a UTF-8 byte-slicing crash.

Run the following script against realistic engineering payloads. If `GOOGLE_API_KEY` is set, it queries `count_tokens` for `gemini-3.5-flash`; otherwise it prints conservative local estimates alongside exact UTF-8 byte lengths:

```python
from __future__ import annotations

import json
import os
import uuid


def truncate_utf8_bytes_broken(text: str, max_bytes: int) -> bytes:
    """Anti-pattern: raw byte slicing can split a multi-byte UTF-8 codepoint."""
    return text.encode("utf-8")[:max_bytes]


def truncate_utf8_bytes_safe(text: str, max_bytes: int) -> str:
    """Truncate on a valid UTF-8 character boundary without exceeding max_bytes."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    # Step backward from max_bytes while landing on UTF-8 continuation bytes (10xxxxxx).
    end = max_bytes
    while end > 0 and (raw[end] & 0xC0) == 0x80:
        end -= 1
    return raw[:end].decode("utf-8", errors="strict")


def run_token_skew_lab() -> None:
    prose = ("Kubernetes readiness probes isolate cold containers before routing live traffic. " * 20).strip()
    go_code = ('func CheckPolicy(ctx context.Context, id string) (bool, error) { return id != "", nil }\n' * 15).strip()
    log_rows = [
        {"ts": "2026-12-27T11:00:00Z", "pod": f"api-{uuid.uuid4()}", "err": "context deadline exceeded"}
        for _ in range(12)
    ]
    minified_json = json.dumps(log_rows, separators=(",", ":"))
    uuid_blob = "\n".join(str(uuid.uuid4()) for _ in range(40))

    samples = {
        "prose": prose,
        "go_code": go_code,
        "minified_json": minified_json,
        "uuid_blob": uuid_blob,
    }

    api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    client = None
    if api_key:
        from google import genai
        client = genai.Client(api_key=api_key)

    print(f"{'Payload':<15} | {'Bytes':>6} | {'Naive /4':>8} | {'Exact/Est':>9} | {'Bytes/Tok':>9}")
    print("-" * 60)
    for name, body in samples.items():
        b_len = len(body.encode("utf-8"))
        naive = b_len // 4
        if client is not None:
            tok = int(client.models.count_tokens(model="gemini-3.5-flash", contents=body).total_tokens)
        else:
            # Conservative fallback ratios matching Chapter 2 divisors.
            div = {"prose": 3.8, "go_code": 3.0, "minified_json": 2.3, "uuid_blob": 1.8}[name]
            tok = int(-(-b_len // div))
        print(f"{name:<15} | {b_len:>6} | {naive:>8} | {tok:>9} | {b_len / max(1, tok):>9.2f}")

    # Verify UTF-8 boundary truncation on multi-byte log symbols.
    tricky = "status=ok 🚀 deployment-ready ✅"
    broken = truncate_utf8_bytes_broken(tricky, 12)
    try:
        broken.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        print(f"\nBroken slice raised UnicodeDecodeError as expected: {exc}")

    safe = truncate_utf8_bytes_safe(tricky, 12)
    print(f"Safe UTF-8 slice (<=12 bytes): {safe!r} ({len(safe.encode('utf-8'))} bytes)")


if __name__ == "__main__":
    run_token_skew_lab()
```

**Expected Verification:**
1. Notice `uuid_blob` and `minified_json` consume roughly **1.8x to 2.2x** more tokens per kilobyte than `naive = len // 4` predicts.
2. Notice `truncate_utf8_bytes_broken(tricky, 12)` slices mid-way through the 4-byte rocket emoji (`\xf0\x9f\x9a\x80`) and triggers `UnicodeDecodeError`, whereas `truncate_utf8_bytes_safe` backs up to byte 10 (`status=ok `), preventing downstream JSON marshaler failures.

> NOTE: **Lab Extension.** Point `samples["real_logs"]` at a 10 KB Kubernetes event dump from your own cluster and compare `Naive /4` against `client.models.count_tokens`. Use the measured ratio to calibrate your service's local `estimate_tokens_fast` divisor table.

### 10.2 Lab 2: KV Cache Footprint & GPU Concurrency Sizer (Python)

**Objective:** Before provisioning GPU nodes for self-hosted `gemma-4` or `qwen2.5` via vLLM, calculate exact HBM budgets so you never hit unexpected KV-cache eviction thrashing or OOM crashes under concurrent load.

```python
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelArch:
    name: str
    num_layers: int
    num_kv_heads: int
    head_dim: int
    weights_gb: float


def kv_bytes_per_token(arch: ModelArch, kv_dtype_bytes: int) -> int:
    """2 (K and V) * L * H_kv * D_head * bytes_per_element."""
    return 2 * arch.num_layers * arch.num_kv_heads * arch.head_dim * kv_dtype_bytes


def max_concurrent_requests(
    arch: ModelArch,
    gpu_vram_gb: float,
    context_tokens: int,
    kv_dtype_bytes: int = 2,
    activation_overhead_gb: float = 3.0,
    paged_fragmentation_factor: float = 1.04,
) -> tuple[float, int]:
    """Return (single_req_kv_gb, max_concurrency) on a single GPU."""
    available_kv_bytes = (gpu_vram_gb - arch.weights_gb - activation_overhead_gb) * (1024**3)
    if available_kv_bytes <= 0:
        return 0.0, 0
    per_req_bytes = kv_bytes_per_token(arch, kv_dtype_bytes) * context_tokens * paged_fragmentation_factor
    per_req_gb = per_req_bytes / (1024**3)
    return round(per_req_gb, 3), int(available_kv_bytes // per_req_bytes)


if __name__ == "__main__":
    configs = [
        ("Legacy 7B MHA (BF16 KV)", ModelArch("7b-mha", 32, 32, 128, 14.0), 24.0, 2),
        ("Modern 27B GQA (BF16 KV)", ModelArch("27b-gqa-q4", 46, 16, 128, 18.0), 80.0, 2),
        ("Modern 27B GQA (FP8 KV)", ModelArch("27b-gqa-q4", 46, 16, 128, 18.0), 80.0, 1),
    ]
    for ctx in (4096, 32768):
        print(f"\nContext Window = {ctx} tokens")
        for label, arch, vram, b_elem in configs:
            req_gb, conc = max_concurrent_requests(arch, vram, ctx, kv_dtype_bytes=b_elem)
            print(f"  {label:<26} | GPU={vram:>4.0f} GiB | KV/req={req_gb:>6.3f} GiB | Max Concurrency={conc}")
```

| Architecture Profile | GPU VRAM | Context ($S$) | Single-Request KV | Max Safe Concurrency |
| --- | --- | --- | --- | --- |
| **Legacy 7B MHA (BF16 KV)** | 24 GiB | 4,096 | 2.080 GiB | 3 requests |
| **Legacy 7B MHA (BF16 KV)** | 24 GiB | 32,768 | 16.640 GiB | 0 requests (OOM) |
| **Modern 27B GQA Q4 (BF16 KV)** | 80 GiB | 4,096 | 1.495 GiB | 39 requests |
| **Modern 27B GQA Q4 (BF16 KV)** | 80 GiB | 32,768 | 11.960 GiB | 4 requests |
| **Modern 27B GQA Q4 (FP8 KV)** | 80 GiB | 32,768 | 5.980 GiB | 9 requests |

> CAVEAT: **Headroom Matters.** Always reserve 2 to 4 GB of HBM for CUDA graphs, PyTorch activation buffers, and NCCL communication buffers in tensor-parallel setups. Filling 99% of HBM with KV blocks leaves zero room for prefill intermediate tensors and causes sudden OOM crashes during bursty traffic.

### 10.3 Lab 3: Reproducing & Fixing Ollama Cold-Start Timeouts (Go)

**Objective:** Reproduce the exact `http.Client.Timeout` failure seen in `ollama-go-guide/main.go` by forcing Ollama to unload weights (`keep_alive: "0"`), then verify that split transport timeouts plus startup warm-up eliminate the error.

```go
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"time"
)

const ollamaURL = "http://localhost:11434/api/chat"

type reqBody struct {
	Model     string        `json:"model"`
	Messages  []map[string]string `json:"messages"`
	Stream    bool          `json:"stream"`
	KeepAlive string        `json:"keep_alive,omitempty"`
}

func unloadModel(model string) {
	b, _ := json.Marshal(reqBody{Model: model, Stream: false, KeepAlive: "0"})
	resp, err := http.Post(ollamaURL, "application/json", bytes.NewReader(b))
	if err == nil {
		resp.Body.Close()
	}
}

func runNaiveCall(model string, tightTimeout time.Duration) error {
	// Anti-pattern: Client.Timeout covers dial + model load + full stream read.
	client := &http.Client{Timeout: tightTimeout}
	b, _ := json.Marshal(reqBody{
		Model:     model,
		Messages:  []map[string]string{{"role": "user", "content": "Return the single word READY."}},
		Stream:    true,
		KeepAlive: "15m",
	})
	resp, err := client.Post(ollamaURL, "application/json", bytes.NewReader(b))
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	scanner := bufio.NewScanner(resp.Body)
	for scanner.Scan() {
	}
	return scanner.Err()
}

func runProductionCall(ctx context.Context, model string, coldHeaderBudget time.Duration) (time.Duration, error) {
	client := &http.Client{
		Transport: &http.Transport{
			DialContext:           (&net.Dialer{Timeout: 3 * time.Second}).DialContext,
			ResponseHeaderTimeout: coldHeaderBudget,
		},
	}
	start := time.Now()
	b, _ := json.Marshal(reqBody{
		Model:     model,
		Messages:  []map[string]string{{"role": "user", "content": "Return the single word READY."}},
		Stream:    true,
		KeepAlive: "15m",
	})
	req, _ := http.NewRequestWithContext(ctx, http.MethodPost, ollamaURL, bytes.NewReader(b))
	req.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()

	var ttft time.Duration
	scanner := bufio.NewScanner(resp.Body)
	for scanner.Scan() {
		var chunk struct {
			Message struct{ Content string } `json:"message"`
		}
		if json.Unmarshal(scanner.Bytes(), &chunk) == nil && chunk.Message.Content != "" && ttft == 0 {
			ttft = time.Since(start)
		}
	}
	return ttft, scanner.Err()
}

func main() {
	model := "qwen2.5:0.5b"
	unloadModel(model)

	// Step 1: Observe naive timeout failing on cold header wait or tight stream budget.
	if err := runNaiveCall(model, 1500*time.Millisecond); err != nil {
		fmt.Printf("[EXPECTED FAIL] naive Client.Timeout tripped: %v\n", err)
	}

	// Step 2: Cold production call with generous ResponseHeaderTimeout.
	unloadModel(model)
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	coldTTFT, err := runProductionCall(ctx, model, 30*time.Second)
	fmt.Printf("Cold TTFT: %v (err=%v)\n", coldTTFT, err)

	// Step 3: Warm production call immediately afterward (keep_alive=15m pinned weights).
	warmTTFT, err := runProductionCall(ctx, model, 30*time.Second)
	fmt.Printf("Warm TTFT: %v (err=%v)\n", warmTTFT, err)
}
```

> WARNING: **Do Not Use `keep_alive: "0"` in Production.** Setting `keep_alive: "0"` forces Ollama to evict weights from RAM immediately after every single request, turning every user request into a cold start. Use `keep_alive: "0"` strictly in chaos/lab scripts, and use `"15m"` (or `-1` for dedicated inference nodes) in production.

---

## Chapter 11: Production War Stories

Every principle in Chapters 1 through 8 exists because teams learned it the hard way during live incidents. Below are three recurring production failure modes and the exact telemetry signatures that expose them.

### 11.1 War Story 1: The 40-Turn Agent Context Blowup & HTTP 400 Crash

**Incident Summary:** An automated Kubernetes incident-triage agent built on `gemini-3.5-flash` performed cleanly during staging tests (3 to 5 turns per ticket). During its first real production spike, per-ticket inference cost jumped from $0.03 to $1.85, TTFT climbed past 11 seconds, and 28% of active investigations crashed midway with `HTTP 400 INVALID_ARGUMENT: function_call without matching function_response`.

**Root Cause (Two Compounding Bugs):**
1. **Uncapped Telemetry Reads:** The agent's `query_pod_logs` tool returned raw `kubectl logs` payloads up to 140 KB containing escaped JSON and UUIDs (~65,000 tokens per tool call). Across 15 turns, cumulative input tokens followed an arithmetic series: $65\text{k} + 130\text{k} + \dots$, burning millions of input tokens per session.
2. **Naive History Slicing:** When total tokens finally approached the service's 128k ceiling, a panic-patch engineer added `history = history[-10:]` to keep the last 10 messages. Whenever message `-10` landed on a `function_response` whose paired `function_call` sat at message `-11`, the provider API rejected the malformed turn sequence with HTTP 400.

**Permanent Fix:**
- Enforce head+tail truncation (`truncate_head_tail`) at the tool boundary before any observation enters conversation state.
- Replace raw message-list slicing with atomic `TurnGroup` eviction (Chapter 8.4), guaranteeing every `(user -> tool_call -> tool_response)` unit stays intact or gets evicted together.

> DANGER: **Never Retry HTTP 400 Schema Panics.** If your orchestrator sends an orphaned `function_response` or invalid UTF-8 string and gets `HTTP 400`, exponential backoff retries will fail deterministically every time while burning worker threads. Treat `400` as a non-retryable client-state bug and alert immediately.

### 11.2 War Story 2: Silent Prefix Cache Busting After an Observability Refactor

**Incident Summary:** After deploying an observability cleanup PR that touched zero prompt wording, P95 TTFT on a code-review assistant jumped from **340 ms to 2.35 s** and daily token spend doubled. Error rates stayed at `0%`, so standard health checks stayed green for four days.

**Root Cause:** The PR introduced two subtle byte-level mutations at offset `0` of the request payload:
1. A tracing middleware prepended `Trace-ID: <uuid> | Timestamp: <rfc3339>` to the top of `system_instruction` so engineers could correlate logs inside model debug traces.
2. A refactor moved tool definitions from a static JSON file into a Go `map[string]ToolSpec` and serialized them directly via `json.Marshal`. Go randomizes map iteration order per process and per loop, permuting the tool JSON array on every request.

Because prefix cache block hashes chain sequentially from token `0`, changing the first 20 tokens and shuffling the next 2,000 invalidated **100% of cached KV prefix blocks** on every single API call.

**Permanent Fix in Go:**

```go
package promptcache

import (
	"cmp"
	"encoding/json"
	"slices"
)

type ToolSpec struct {
	Name        string `json:"name"`
	Description string `json:"description"`
	SchemaJSON  string `json:"schema_json"`
}

// BuildCanonicalPrefix guarantees byte-identical prefix output across processes and turns.
// Volatile metadata (trace_id, timestamp, user_id) MUST go only in the trailing user turn.
func BuildCanonicalPrefix(baseSystemPrompt string, tools map[string]ToolSpec) (string, error) {
	ordered := make([]ToolSpec, 0, len(tools))
	for _, spec := range tools {
		ordered = append(ordered, spec)
	}
	slices.SortFunc(ordered, func(a, b ToolSpec) int {
		return cmp.Compare(a.Name, b.Name)
	})
	rawTools, err := json.Marshal(ordered)
	if err != nil {
		return "", err
	}
	return baseSystemPrompt + "\n\n# Registered Tools\n" + string(rawTools), nil
}
```

> NOTE: **Telemetry That Catches This in Minutes.** Export `cached_content_token_count / prompt_token_count` (or `prompt_eval_duration_ms` in self-hosted stacks) as a Prometheus gauge. A sudden drop in cache-hit ratio from `>80%` to `0%` on a high-prefix workload triggers an alert immediately after deploy.

### 11.3 War Story 3: The Cascade Misroute & Retry Storm

**Incident Summary:** During a downstream database slowdown, an incident-classification service backed by local `qwen2.5:0.5b` (Tier 1) and `gemini-3.5-flash` (Tier 2) spiked to 45 s p99 latency, exhausted worker pools, and caused Ollama's container to OOM-kill twice.

**Root Cause:**
1. Under load, tiny `qwen2.5:0.5b` intermittently wrapped JSON responses in conversational filler (`Here is the JSON:\n{"severity": ...}`).
2. The HTTP client retried JSON parse failures **3 times against the same local `qwen2.5:0.5b` model** with no per-request `context.WithTimeout`, multiplying local CPU queue depth by 3x during the spike.
3. Simultaneously, a "resiliency" fallback allowed `gemini-3.5-flash` `429 Rate Limit` errors to route *back down* to `qwen2.5:0.5b`, creating a bidirectional retry cycle that flooded local RAM with concurrent prefill contexts.

**Permanent Fix:**
- Enforce a strict **forward-only DAG cascade** (Tier 0 -> Tier 1 -> Tier 2 -> Tier 3). Higher tiers never fall back downward to weaker models on overload; instead they shed non-critical traffic or return deterministic Tier 0 rules.
- Give Tier 1 **exactly one attempt** with a strict deadline (e.g., `1500 ms` warm budget). Any timeout or JSON schema failure promotes immediately to Tier 2 (`gemini-3.5-flash`) inside the same parent `context.WithTimeout`.

| War Story | Primary Symptom | Root Cause | Decisive Telemetry Signal | Permanent Guardrail |
| --- | --- | --- | --- | --- |
| **Context Blowup** | $1.85/ticket + HTTP 400 crashes | Uncapped 140 KB logs + `messages[-10:]` slicing | Monotonic `prompt_token_count` growth + 400 error spike | Head+tail tool cap + atomic `TurnGroup` eviction |
| **Cache Busting** | 7x TTFT jump + 2x token spend | Trace ID at byte 0 + Go map tool ordering | `cached_token_ratio` drop from 85% to 0% | `slices.SortFunc` + volatile fields at tail only |
| **Cascade Storm** | 45 s p99 + Ollama OOM | 3x same-tier SLM retries + cyclic Tier 2 -> Tier 1 fallback | Ollama active queue depth + local retry rate | Strict forward-only DAG + 1-shot edge timeout |

---

## Chapter 12: FAQ & Interview Questions for Backend Engineers

### 12.1 Frequently Asked Engineering Questions

**Q1: Why not just pass `len(text) / 4` everywhere instead of writing profile-aware token estimators?**  
Because `len(text) / 4` undercounts minified JSON, stack traces, and UUIDs by 40% to 120%. In a tight 8k or 32k context budget, undercounting causes surprise `MAX_TOKENS` truncation or `HTTP 400` context-length overflows right when incidents produce the noisiest logs.

**Q2: When should I choose Prefix Caching vs. Hybrid RAG vs. Fine-Tuning?**  
Use **Prefix Caching** when the same static context (system rules, tool schemas, core API docs under ~50k tokens) repeats across many turns or users. Use **Hybrid RAG** when knowledge is large, multi-gigabyte, or changes continuously (incidents, tickets, live codebases). Use **Fine-Tuning** only when you need consistent output style, domain-specific behavior, or smaller-model latency on stable tasks where prompt examples alone plateau.

**Q3: Why does increasing batch size boost decode throughput without hurting TTFT proportionately?**  
During single-user decode (GEMV), the GPU spends almost all its time streaming gigabytes of model weights from HBM for a single token vector. Batching 16 concurrent decode tokens loads the weights **once** from HBM and multiplies them against 16 vectors in Tensor Cores, utilizing compute that was previously sitting idle behind memory bandwidth.

**Q4: Can prompt engineering alone stop a model from calling `create_incident` improperly?**  
No. Prompts guide expected behavior; they do not enforce authorization. Any untrusted log line, ticket body, or web snippet can inject conflicting instructions. Enforce policy checks, HMAC approval tokens, idempotency keys, and path sandboxes inside Go or Python code at tool execution time.

> NOTE: **Separating Inference Bugs from Harness Bugs.** In interviews and incident triage alike, always isolate whether a failure belongs to the **stateless forward pass** (tokenization, temperature, quantization loss) or the **user-space harness** (timeout config, prefix ordering, history eviction, guardrail validation). Over 80% of production GenAI outages live in the harness.

### 12.2 Backend GenAI Systems Interview Questions (With Answer Rubrics)

| Topic | Interview Question | What Strong Candidates Cover |
| --- | --- | --- |
| **Streaming Timeouts** | How do you configure `http.Client` in Go for a local or cloud streaming LLM gateway? | Never set `Client.Timeout` on streams; split `DialContext`, `ResponseHeaderTimeout` (cold-start load budget), per-chunk read deadlines, and `context.WithCancel` propagation. |
| **HBM Capacity Planning** | You need 64 concurrent users at 32k context on a 27B model. How do you size GPU memory? | Compute `2 * L * H_kv * D_head * S * B_dtype` per request; explain GQA vs MHA savings, FP8 KV trade-offs, PagedAttention fragmentation (<4%), and activation headroom. |
| **Latency & Cost Regression** | QPS is flat, prompt length is flat, yet TTFT tripled and spend doubled overnight. Where do you look? | Check prefix cache hit ratio (`cached_content_token_count`); audit offset-0 mutations (timestamps, request IDs, unsorted Go maps in tool schemas). |
| **Cascade Architecture** | Design a triage pipeline handling 100k events/day under strict p99 latency and cost budgets. | 4-tier DAG: Tier 0 regex/PII/cache -> Tier 1 edge SLM (`qwen2.5:0.5b` / `gemma-4`) -> Tier 2 (`gemini-3.5-flash`) -> Tier 3 (`gemini-3.1-pro-preview`), with code-verified JSON schemas and no downward cycles. |
| **Agent Memory Compaction** | Your tool-calling agent hits context limits on turn 20. How do you trim history safely? | Head+tail truncation on oversized tool outputs; atomic `TurnGroup` eviction keeping `(user, function_call, function_response)` indivisible; rolling summary slot. |
| **Tool-Execution Security** | A model must read workspace files and trigger PagerDuty incidents. How do you prevent prompt injection damage? | Treat tool outputs as untrusted data; resolve symlinks + check `filepath.Rel` workspace bounds; require code-minted HMAC `policy_approval_token` + `idempotency_key` inside `create_incident`. |

#### Deep-Dive Sample Q&A

**Question: "We switched from a 32k prompt to a 128k prompt on our self-hosted GQA model, and suddenly active concurrency collapsed from 32 users to 4 users while TTFT jumped nearly 10x. Explain the systems physics."**

*Strong Answer:*  
Two separate bottlenecks hit at once:
1. **Prefill Compute ($O(N^2)$ attention):** Even with FlashAttention reducing temporary HBM from $O(N^2)$ to $O(N)$, attention FLOPs still scale quadratically with sequence length $N$. Jumping 4x in prompt length increases attention FLOPs by up to ~16x (and projection FLOPs by 4x), explaining the ~10x TTFT jump unless prefix caching hits most of the prompt or chunked prefill isolates decode users.
2. **Linear KV Cache Growth ($O(N)$ HBM):** Each user's KV cache tensor grows linearly (`4x` larger at 128k than 32k). Even with GQA shrinking `H_kv`, at 128k tokens a single request consumes tens of gigabytes of HBM, leaving room for only ~4 concurrent sequences alongside static model weights. Mitigations include aggressive context budgeting (Chapter 8), Hybrid RAG instead of stuffing full logs, FP8 KV quantization, and prefix caching so shared system/doc blocks are stored once in HBM instead of duplicated across users.

**Question: "Why did our Go service start returning HTTP 400 errors only after we added conversation-history trimming?"**

*Strong Answer:*  
Provider chat APIs enforce a strict state machine on tool interactions: every assistant `function_call` must be immediately paired with a `function_response`, and a `function_response` cannot appear without its preceding `function_call`. Trimming by raw message count (`messages[-N:]`) or token count can slice right between a `function_call` and its `function_response`, leaving an orphaned frame. The fix is grouping messages into atomic `TurnGroup` units `(user_turn + all paired tool_call/tool_response messages)` and evicting only whole groups, while validating pair invariants in unit tests before shipping.

> WARNING: **Red Flag in Architecture Reviews.** Whenever a candidate's answer to context rot, cost spikes, or latency regressions is *"switch to a model with a 2M token window,"* probe immediately on prefill FLOPs, KV HBM math, lost-in-the-middle recall degradation, and per-turn quadratic compounding. Larger windows expand capacity; they do not repeal systems physics.
