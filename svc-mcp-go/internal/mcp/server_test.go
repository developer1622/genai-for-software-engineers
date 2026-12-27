package mcp

import (
	"encoding/json"
	"testing"
)

func TestPolicyTokenAndIdempotentIncident(t *testing.T) {
	srv := NewServer("test-secret")

	polParams, _ := json.Marshal(map[string]any{
		"name":      "check_escalation_policy",
		"arguments": map[string]any{"service": "payments-ledger", "severity": "SEV1"},
	})
	polResp := srv.HandleRequest(JSONRPCRequest{JSONRPC: "2.0", ID: 1, Method: "tools/call", Params: polParams})
	if polResp.Error != nil {
		t.Fatalf("unexpected policy error: %+v", polResp.Error)
	}
	token := polResp.Result.(map[string]any)["policy_approval_token"].(string)
	if token == "" {
		t.Fatal("expected non-empty HMAC policy token")
	}

	incParams, _ := json.Marshal(map[string]any{
		"name": "create_incident",
		"arguments": map[string]any{
			"service":               "payments-ledger",
			"severity":              "SEV1",
			"idempotency_key":       "req-001",
			"policy_approval_token": token,
		},
	})
	first := srv.HandleRequest(JSONRPCRequest{JSONRPC: "2.0", ID: 2, Method: "tools/call", Params: incParams})
	if first.Error != nil || first.Result.(map[string]any)["deduplicated"].(bool) {
		t.Fatalf("expected fresh incident creation, got %+v", first)
	}
	second := srv.HandleRequest(JSONRPCRequest{JSONRPC: "2.0", ID: 3, Method: "tools/call", Params: incParams})
	if second.Error != nil || !second.Result.(map[string]any)["deduplicated"].(bool) {
		t.Fatalf("expected deduplicated response on replay, got %+v", second)
	}
}
