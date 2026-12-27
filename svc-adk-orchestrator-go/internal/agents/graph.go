package agents

import (
	"fmt"
	"time"
)

type TraceStep struct {
	Agent     string `json:"agent"`
	Action    string `json:"action"`
	Detail    string `json:"detail"`
	Timestamp string `json:"timestamp"`
}

type Orchestrator struct {
	RAGServiceURL   string
	MCPServiceURL   string
	EvalsServiceURL string
}

func NewOrchestrator(ragURL, mcpURL, evalsURL string) *Orchestrator {
	return &Orchestrator{
		RAGServiceURL:   ragURL,
		MCPServiceURL:   mcpURL,
		EvalsServiceURL: evalsURL,
	}
}

// RunTriage simulates the ADK v2 multi-agent graph: Coordinator -> RAG Researcher -> Policy & Action Agent (HITL for SEV1).
func (o *Orchestrator) RunTriage(query string) []TraceStep {
	now := time.Now().UTC().Format(time.RFC3339)
	return []TraceStep{
		{
			Agent:     "coordinator-agent (gemini-2.5-pro)",
			Action:    "route_request",
			Detail:    fmt.Sprintf("Classified request: %q -> delegating to rag-researcher & policy-action sub-agents", query),
			Timestamp: now,
		},
		{
			Agent:     "rag-researcher (svc-rag-python)",
			Action:    "hybrid_search_rrf",
			Detail:    fmt.Sprintf("POST %s/rag/search (BM25 + Dense Cosine + RRF k=60 + Reranker)", o.RAGServiceURL),
			Timestamp: now,
		},
		{
			Agent:     "policy-action-agent (svc-mcp-go)",
			Action:    "mcp_check_escalation_policy",
			Detail:    fmt.Sprintf("POST %s/mcp JSON-RPC 2.0 tools/call -> minted HMAC policy_approval_token (HITL pause ready for SEV1)", o.MCPServiceURL),
			Timestamp: now,
		},
	}
}
