package mcp

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sync"
	"time"
)

type JSONRPCRequest struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      any             `json:"id"`
	Method  string          `json:"method"`
	Params  json.RawMessage `json:"params,omitempty"`
}

type JSONRPCResponse struct {
	JSONRPC string        `json:"jsonrpc"`
	ID      any           `json:"id"`
	Result  any           `json:"result,omitempty"`
	Error   *JSONRPCError `json:"error,omitempty"`
}

type JSONRPCError struct {
	Code    int    `json:"code"`
	Message string `json:"message"`
}

type Server struct {
	hmacSecret  []byte
	mu          sync.Mutex
	incidents   map[string]map[string]any
	tokenIssued map[string]bool
}

func NewServer(secret string) *Server {
	if secret == "" {
		secret = "dev-local-hmac-secret-change-in-prod"
	}
	return &Server{
		hmacSecret:  []byte(secret),
		incidents:   make(map[string]map[string]any),
		tokenIssued: make(map[string]bool),
	}
}

func (s *Server) signToken(service, severity string) string {
	payload := fmt.Sprintf("%s:%s:%d", service, severity, time.Now().Unix()/300)
	mac := hmac.New(sha256.New, s.hmacSecret)
	mac.Write([]byte(payload))
	sig := hex.EncodeToString(mac.Sum(nil))
	return fmt.Sprintf("pol_%s", sig[:24])
}

func (s *Server) HandleRequest(req JSONRPCRequest) JSONRPCResponse {
	if req.JSONRPC == "" {
		req.JSONRPC = "2.0"
	}
	switch req.Method {
	case "tools/list":
		return JSONRPCResponse{
			JSONRPC: "2.0",
			ID:      req.ID,
			Result: map[string]any{
				"tools": []map[string]any{
					{"name": "check_escalation_policy", "description": "Evaluates severity policy and mints HMAC policy_approval_token"},
					{"name": "create_incident", "description": "Enforces idempotency_key deduplication and validates HMAC policy_approval_token"},
					{"name": "query_service_telemetry", "description": "Returns simulated latency and error metrics"},
				},
			},
		}
	case "tools/call":
		var params struct {
			Name      string         `json:"name"`
			Arguments map[string]any `json:"arguments"`
		}
		if err := json.Unmarshal(req.Params, &params); err != nil {
			return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Error: &JSONRPCError{Code: -32602, Message: "invalid params"}}
		}
		return s.HandleToolCall(req.ID, params.Name, params.Arguments)
	case "resources/read":
		var params struct {
			URI string `json:"uri"`
		}
		_ = json.Unmarshal(req.Params, &params)
		switch params.URI {
		case "policy://escalation-matrix":
			return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Result: map[string]any{"uri": params.URI, "contents": map[string]any{"SEV1": "HITL + VP Engineering + 5m SLA", "SEV2": "On-Call Lead + 15m SLA", "SEV3": "Slack ticket + next business day"}}}
		case "catalog://services-topology":
			return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Result: map[string]any{"uri": params.URI, "contents": []string{"payments-ledger", "fhir-gateway", "eks-platform", "checkout-api"}}}
		default:
			return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Error: &JSONRPCError{Code: -32002, Message: "resource not found"}}
		}
	case "prompts/get":
		var params struct {
			Name      string         `json:"name"`
			Arguments map[string]any `json:"arguments"`
		}
		_ = json.Unmarshal(req.Params, &params)
		svc, _ := params.Arguments["service"].(string)
		sev, _ := params.Arguments["severity"].(string)
		return JSONRPCResponse{
			JSONRPC: "2.0",
			ID:      req.ID,
			Result: map[string]any{
				"name":   "incident-triage-runbook",
				"prompt": fmt.Sprintf("Triage %s incident on %s: 1) Check telemetry 2) Search hybrid RAG 3) Mint policy token 4) Enforce HITL if SEV1.", sev, svc),
			},
		}
	default:
		return JSONRPCResponse{JSONRPC: "2.0", ID: req.ID, Error: &JSONRPCError{Code: -32601, Message: "method not found"}}
	}
}

func (s *Server) HandleToolCall(id any, name string, args map[string]any) JSONRPCResponse {
	switch name {
	case "check_escalation_policy":
		service, _ := args["service"].(string)
		severity, _ := args["severity"].(string)
		if service == "" {
			service = "payments-ledger"
		}
		if severity == "" {
			severity = "SEV2"
		}
		token := s.signToken(service, severity)
		s.mu.Lock()
		s.tokenIssued[token] = true
		s.mu.Unlock()
		return JSONRPCResponse{
			JSONRPC: "2.0",
			ID:      id,
			Result: map[string]any{
				"service":               service,
				"severity":              severity,
				"requires_hitl":         severity == "SEV1",
				"policy_approval_token": token,
			},
		}
	case "create_incident":
		idemKey, _ := args["idempotency_key"].(string)
		token, _ := args["policy_approval_token"].(string)
		service, _ := args["service"].(string)
		severity, _ := args["severity"].(string)
		if idemKey == "" {
			return JSONRPCResponse{JSONRPC: "2.0", ID: id, Error: &JSONRPCError{Code: -32010, Message: "missing idempotency_key"}}
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		if !s.tokenIssued[token] {
			return JSONRPCResponse{JSONRPC: "2.0", ID: id, Error: &JSONRPCError{Code: -32011, Message: "invalid or missing HMAC policy_approval_token"}}
		}
		if existing, ok := s.incidents[idemKey]; ok {
			return JSONRPCResponse{JSONRPC: "2.0", ID: id, Result: map[string]any{"deduplicated": true, "incident": existing}}
		}
		incident := map[string]any{
			"incident_id":     fmt.Sprintf("INC-%d", len(s.incidents)+1001),
			"service":         service,
			"severity":        severity,
			"idempotency_key": idemKey,
			"status":          "open",
		}
		s.incidents[idemKey] = incident
		return JSONRPCResponse{JSONRPC: "2.0", ID: id, Result: map[string]any{"deduplicated": false, "incident": incident}}
	case "query_service_telemetry":
		service, _ := args["service"].(string)
		return JSONRPCResponse{
			JSONRPC: "2.0",
			ID:      id,
			Result: map[string]any{
				"service":    service,
				"p99_ms":     482,
				"error_rate": 0.021,
				"status":     "degraded",
			},
		}
	default:
		return JSONRPCResponse{JSONRPC: "2.0", ID: id, Error: &JSONRPCError{Code: -32601, Message: "unknown tool"}}
	}
}
