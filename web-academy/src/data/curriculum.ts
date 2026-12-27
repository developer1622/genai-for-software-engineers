export interface ConceptModule {
  id: string;
  number: string;
  title: string;
  subtitle: string;
  osAnalogy: string;
  wh: {
    what: string;
    why: string;
    when: string;
    where: string;
    who: string;
    how: string;
  };
  comparison: {
    dimension: string;
    openSource: string;
    googleCloud: string;
  }[];
  codeRef: {
    file: string;
    symbol: string;
    language: 'python' | 'go' | 'markdown';
    explanation: string;
    snippet: string;
  };
}

export const EUREKA_MAPPINGS = [
  { os: 'Stateless CPU', ai: 'LLM (Gemini 2.5)', role: 'Pure reasoning & token prediction per forward pass with zero implicit state.' },
  { os: 'L1 Cache / RAM', ai: 'Context Window', role: 'Fast, bounded working memory holding system rules, history, and retrieved chunks.' },
  { os: 'Virtual Memory & Disk', ai: 'Hybrid RAG + Vectors', role: 'Paged external knowledge retrieved via BM25 + dense cosine + RRF reranking.' },
  { os: 'POSIX Syscalls & Drivers', ai: 'Tools & MCP Server', role: 'Typed JSON-RPC 2.0 interfaces exposing Resources, Tools, and Prompts safely.' },
  { os: 'OS Kernel & Scheduler', ai: 'Agent Harness & ADK', role: 'Coordinates loops, sandboxes shells, compacts memory, and enforces HITL gates.' },
];

export const EVOLUTION_TIMELINE = [
  { step: '01', label: 'Raw Next Token', detail: 'Stateless text completion' },
  { step: '02', label: 'Structured JSON', detail: 'Schema contracts' },
  { step: '03', label: 'Function Calling', detail: 'Typed tool invocation' },
  { step: '04', label: 'Hybrid RAG + RRF', detail: 'BM25 + vector + rerank' },
  { step: '05', label: 'MCP Protocol', detail: 'Tools, Resources, Prompts' },
  { step: '06', label: 'Agent Harnesses', detail: 'AGENTS.md & SKILL.md' },
  { step: '07', label: 'Multi Agent Graphs', detail: 'Go ADK & A2A routing' },
  { step: '08', label: 'Evals & Telemetry', detail: 'Golden sets & OTel traces' },
];

export const CONCEPTS: ConceptModule[] = [
  {
    id: 'models-slm-llm',
    number: '01',
    title: 'Foundation Models: LLMs vs. SLMs (Gemini vs. Gemma)',
    subtitle: 'Cascade routing for low latency, cost control, and edge PII scrubbing',
    osAnalogy: 'Big.LITTLE CPU cores (fast efficiency core vs. heavy performance core)',
    wh: {
      what: 'Pairing fast Small Language Models (Gemma 3) for routing and PII detection with frontier reasoning LLMs (Gemini 2.5 Pro and Flash).',
      why: 'Sending every classification or scrubbing call to a frontier model wastes TTFT latency and token budget.',
      when: 'Use SLMs on every ingress request; escalate to Gemini 2.5 Pro for multi step root cause analysis or SEV1 incidents.',
      where: 'Inside svc-rag-python/app/router.py before retrieval or tool execution.',
      who: 'Platform engineers and SRE teams owning latency SLOs and cloud spend.',
      how: 'Run regex plus Gemma classification, inspect severity and complexity, and emit a typed RouteDecision.',
    },
    comparison: [
      { dimension: 'Deployment', openSource: 'Gemma 3/4 via local Ollama or vLLM', googleCloud: 'Gemini 2.5 Pro / Flash via Vertex AI' },
      { dimension: 'Latency (TTFT)', openSource: 'Ultra low (edge / VPC)', googleCloud: 'Low to medium (managed TPU fleet)' },
      { dimension: 'Best Role', openSource: 'Routing, tagging, PII scrubbing', googleCloud: 'Deep reasoning, synthesis, coding' },
    ],
    codeRef: {
      file: 'svc-rag-python/app/router.py',
      symbol: 'classify_with_gemma()',
      language: 'python',
      explanation: 'Detects domain, severity, and PII first; escalates SEV1 or complex reasoning to gemini-2.5-pro while keeping routine triage on gemma-3-4b-it.',
      snippet: `def classify_with_gemma(query: str) -> RouteDecision:\n    q = query.lower()\n    pii_detected = any(p.search(query) for p in PII_PATTERNS)\n    severity = "SEV1" if "sev1" in q or "outage" in q else "SEV2" if "latency" in q else "SEV3"\n    if "root cause" in q or severity == "SEV1":\n        return RouteDecision(\n            selected_model=os.getenv("GEMINI_PRO_MODEL", "gemini-2.5-pro"),\n            tier="llm", industry="fintech", severity=severity, pii_detected=pii_detected,\n            reason="Complex reasoning or SEV1 detected; escalating to Gemini 2.5 Pro.",\n        )\n    return RouteDecision(\n        selected_model=os.getenv("GEMMA_ROUTER_MODEL", "gemma-3-4b-it"),\n        tier="slm", industry="devops", severity=severity, pii_detected=pii_detected,\n        reason="Handled directly by Gemma SLM to save latency and cost.",\n    )`,
    },
  },
  {
    id: 'hybrid-rag-rrf',
    number: '02',
    title: 'RAG in Plain English (Search First, Then Answer)',
    subtitle: 'Give the model the right paragraphs from your docs before it writes an answer',
    osAnalogy: 'SQL WHERE clause + search index before formatting a response',
    wh: {
      what: 'Look up relevant snippets from your own docs (by keyword + meaning), paste them into the prompt, and ask the model to answer using only those snippets.',
      why: 'Models do not know your internal runbooks or recent changes, and they guess when missing context.',
      when: 'Whenever the answer lives in private docs, tickets, or policies that change frequently.',
      where: 'svc-rag-python/app/hybrid_rag.py behind POST /rag/search and POST /rag/answer.',
      who: 'Backend engineers who want grounded answers with clickable source links.',
      how: '1) Split docs into small chunks. 2) Filter by who can see them (ACL). 3) Find top matches using keywords + embeddings. 4) Merge the two lists and pass the top chunks to Gemini.',
    },
    comparison: [
      { dimension: 'Vector Store', openSource: 'pgvector, Qdrant, Milvus', googleCloud: 'Vertex AI Vector Search, AlloyDB' },
      { dimension: 'Embeddings', openSource: 'Local open embedding models', googleCloud: 'text-embedding-004 / gemini-embedding-001' },
      { dimension: 'ACL Safety', openSource: 'App level SQL WHERE clause', googleCloud: 'Pre filter metadata namespaces' },
    ],
    codeRef: {
      file: 'svc-rag-python/app/hybrid_rag.py',
      symbol: 'reciprocal_rank_fusion()',
      language: 'python',
      explanation: 'Combines dense vector ranks and lexical BM25 ranks with constant k=60 so neither signal dominates outlier scores.',
      snippet: `def reciprocal_rank_fusion(\n    vector_ranks: dict[str, int],\n    bm25_ranks: dict[str, int],\n    k: int = 60,\n) -> dict[str, float]:\n    all_ids = set(vector_ranks) | set(bm25_ranks)\n    scores: dict[str, float] = {}\n    for cid in all_ids:\n        score = 0.0\n        if cid in vector_ranks:\n            score += 1.0 / (k + vector_ranks[cid])\n        if cid in bm25_ranks:\n            score += 1.0 / (k + bm25_ranks[cid])\n        scores[cid] = round(score, 6)\n    return scores`,
    },
  },
  {
    id: 'mcp-guardrails',
    number: '03',
    title: 'Model Context Protocol (MCP) & Code Level Guardrails',
    subtitle: 'JSON RPC 2.0 Tools, Resources, and Prompts with HMAC policy tokens and idempotency keys',
    osAnalogy: 'POSIX syscall boundary with kernel capability checks',
    wh: {
      what: 'A standard protocol exposing Tools (model controlled), Resources (app controlled), and Prompts (user controlled).',
      why: 'Prompt only safety instructions can be bypassed; code level HMAC tokens and idempotency keys cannot.',
      when: 'Every time an agent reads live topology or mutates production state (e.g., creating an incident).',
      where: 'svc-mcp-go/internal/mcp/server.go running over stdio or Streamable HTTP POST /mcp.',
      who: 'Security and backend engineers exposing enterprise systems to AI agents.',
      how: 'Mint a signed HMAC token in check_escalation_policy and verify both the token and idempotency_key inside create_incident.',
    },
    comparison: [
      { dimension: 'Transport', openSource: 'stdio JSON RPC 2.0 (local CLI)', googleCloud: 'Streamable HTTP behind Cloud Run IAM' },
      { dimension: 'Guardrails', openSource: 'Go HMAC + mutex idempotency map', googleCloud: 'Cloud Armor + PostgreSQL ledger' },
      { dimension: 'Primitives', openSource: 'Tools, Resources, Prompts', googleCloud: 'Same open MCP spec' },
    ],
    codeRef: {
      file: 'svc-mcp-go/internal/mcp/server.go',
      symbol: 'HandleToolCall()',
      language: 'go',
      explanation: 'Validates the HMAC policy_approval_token and deduplicates idempotency_key in Go code before creating any incident.',
      snippet: `if !s.tokenIssued[token] {\n    return JSONRPCResponse{\n        JSONRPC: "2.0", ID: id,\n        Error: &JSONRPCError{Code: -32011, Message: "invalid or missing HMAC policy_approval_token"},\n    }\n}\nif existing, ok := s.incidents[idemKey]; ok {\n    return JSONRPCResponse{\n        JSONRPC: "2.0", ID: id,\n        Result: map[string]any{"deduplicated": true, "incident": existing},\n    }\n}`,
    },
  },
  {
    id: 'harnesses-skills',
    number: '04',
    title: 'Agent Harnesses, Context Engineering & Skills',
    subtitle: 'How AGENTS.md, CLAUDE.md, .mcp.json, and SKILL.md shape reliable agent execution',
    osAnalogy: 'Init scripts, environment configs, and dynamically loaded kernel modules',
    wh: {
      what: 'Structured Markdown and JSON workspace artifacts that ground coding agents without bloating every prompt.',
      why: 'Progressive disclosure keeps the context window lean while giving agents exact runbooks only when needed.',
      when: 'On every repository initialized for modern CLI or IDE coding agents.',
      where: 'Root AGENTS.md, CLAUDE.md, .mcp.json, and .claude/skills/incident-triage/SKILL.md.',
      who: 'Engineering leads standardizing agent behavior across teams.',
      how: 'The Go orchestrator exposes /api/harness/inspect so operators and UIs can audit live workspace artifacts.',
    },
    comparison: [
      { dimension: 'Rules File', openSource: 'AGENTS.md / CLAUDE.md', googleCloud: 'Managed workspace instructions' },
      { dimension: 'Tool Wiring', openSource: '.mcp.json stdio/HTTP config', googleCloud: 'Authenticated MCP gateway URL' },
      { dimension: 'Playbooks', openSource: 'Progressive SKILL.md folders', googleCloud: 'Versioned skill registries' },
    ],
    codeRef: {
      file: '.claude/skills/incident-triage/SKILL.md',
      symbol: 'Incident Triage Skill',
      language: 'markdown',
      explanation: 'Defines the exact 5 step triage sequence loaded on demand instead of stuffing every runbook into the system prompt.',
      snippet: `## Step 1: Classify Intent & Sensitivity\nCall POST /router/classify on svc-rag-python using Gemma.\n## Step 2: Retrieve Grounded Evidence\nCall POST /rag/search with caller acl_group (BM25 + RRF).\n## Step 3: Mint Policy Token\nCall MCP check_escalation_policy on svc-mcp-go.\n## Step 4: Enforce HITL Gate for SEV1`,
    },
  },
  {
    id: 'multi-agent-evals',
    number: '05',
    title: 'Multi Agent Orchestration (Go ADK), Evals & OTel',
    subtitle: 'Coordinating polyglot Go and Python services with golden eval suites and traceparent waterfalls',
    osAnalogy: 'Microservices mesh with distributed tracing and contract tests',
    wh: {
      what: 'A Go ADK orchestrator routing across Python RAG and Go MCP, verified by 16 golden eval cases and OTel traces.',
      why: 'Unmeasured agent prompts regress silently; distributed spans reveal exactly where latency and token cost spike.',
      when: 'Continuously in CI/CD (make evals) and in production dashboards.',
      where: 'svc-adk-orchestrator-go/internal/agents/graph.go and svc-evals-observability-python/.',
      who: 'Staff engineers and platform teams operating production GenAI stacks.',
      how: 'Stream agent hops over SSE (/api/chat) while collecting W3C traceparent spans and deterministic plus rubric eval scores.',
    },
    comparison: [
      { dimension: 'Orchestration', openSource: 'Go ADK v2 graph + A2A', googleCloud: 'Vertex AI Agent Engine' },
      { dimension: 'Evaluations', openSource: 'pytest + golden JSON cases', googleCloud: 'Gemini LLM as a Judge rubric' },
      { dimension: 'Observability', openSource: 'OpenTelemetry traceparent', googleCloud: 'Cloud Trace & Monitoring' },
    ],
    codeRef: {
      file: 'svc-adk-orchestrator-go/internal/agents/graph.go',
      symbol: 'RunTriage()',
      language: 'go',
      explanation: 'Demonstrates the polyglot hop order: Coordinator Agent -> Python Hybrid RAG -> Go MCP Policy & Action Agent.',
      snippet: `func (o *Orchestrator) RunTriage(query string) []TraceStep {\n    return []TraceStep{\n        {Agent: "coordinator-agent (gemini-2.5-pro)", Action: "route_request"},\n        {Agent: "rag-researcher (svc-rag-python)", Action: "hybrid_search_rrf"},\n        {Agent: "policy-action-agent (svc-mcp-go)", Action: "mcp_check_escalation_policy"},\n    }\n}`,
    },
  },
];

export const INDUSTRY_BLUEPRINTS = [
  {
    id: 'fintech',
    name: 'FinTech & Banking',
    service: 'payments-ledger',
    scenario: 'SEV1 settlement p99 latency exceeds 450ms for 5 minutes',
    guardrail: 'Mandatory idempotency_key + HMAC policy_approval_token before retry or escalation',
    ragQuery: 'settlement p99 latency idempotency',
    sampleResponse: 'Hybrid RRF matched fin-settlement-sla (rrf=0.032787). HITL gate armed for SEV1.',
  },
  {
    id: 'healthcare',
    name: 'Healthcare & Life Sciences',
    service: 'fhir-gateway',
    scenario: 'FHIR 5xx error spike containing patient SSN / MRN fields',
    guardrail: 'Edge Gemma SLM scrubs PII/PHI before escalating root cause reasoning to Gemini 2.5 Pro',
    ragQuery: 'FHIR HIPAA scrub MRN',
    sampleResponse: 'PII detected and flagged. Routed to HIPAA On Call Lead runbook with zero raw PHI leak.',
  },
  {
    id: 'devops',
    name: 'DevOps & Cloud SRE',
    service: 'eks-platform',
    scenario: 'CrashLoopBackOff after rollout due to OOMKilled containers',
    guardrail: 'Human in the Loop approval pause required prior to SEV1 rollback incident creation',
    ragQuery: 'CrashLoopBackOff OOMKilled rollback',
    sampleResponse: 'Retrieved ops-k8s-runbook. Telemetry shows p99=482ms, error_rate=2.1%.',
  },
  {
    id: 'ecommerce',
    name: 'E-Commerce & Retail',
    service: 'checkout-api',
    scenario: 'Cart to order conversion drops 8% over 10 minutes',
    guardrail: 'Read only Redis lock inspection first; graceful degradation banner recommended',
    ragQuery: 'checkout Redis lock contention',
    sampleResponse: 'Matched ecom-checkout-slo. Escalated complex root cause analysis to gemini-2.5-pro.',
  },
];
