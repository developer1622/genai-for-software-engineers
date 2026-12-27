package main

import (
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"path/filepath"

	"github.com/genai-engineering-platform/svc-adk-orchestrator-go/internal/agents"
)

func envOr(k, fallback string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return fallback
}

func main() {
	port := envOr("ORCHESTRATOR_PORT", "8000")
	workspace := envOr("WORKSPACE_ROOT", "..")
	orch := agents.NewOrchestrator(
		envOr("RAG_SERVICE_URL", "http://localhost:8001"),
		envOr("MCP_SERVICE_URL", "http://localhost:8002"),
		envOr("EVALS_SERVICE_URL", "http://localhost:8003"),
	)

	http.HandleFunc("/api/health", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Access-Control-Allow-Origin", "*")
		_ = json.NewEncoder(w).Encode(map[string]string{"status": "ok", "service": "svc-adk-orchestrator-go"})
	})

	http.HandleFunc("/api/chat", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("Access-Control-Allow-Origin", "*")
		q := r.URL.Query().Get("q")
		if q == "" {
			q = "SEV1 payments settlement p99 latency spike"
		}
		flusher, _ := w.(http.Flusher)
		for _, step := range orch.RunTriage(q) {
			b, _ := json.Marshal(step)
			_, _ = fmt.Fprintf(w, "data: %s\n\n", string(b))
			if flusher != nil {
				flusher.Flush()
			}
		}
	})

	http.HandleFunc("/api/harness/inspect", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Access-Control-Allow-Origin", "*")
		files := []string{"AGENTS.md", "CLAUDE.md", ".mcp.json", ".claude/skills/incident-triage/SKILL.md"}
		out := map[string]string{}
		for _, rel := range files {
			if data, err := os.ReadFile(filepath.Join(workspace, rel)); err == nil {
				out[rel] = string(data)
			}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"workspace": workspace, "artifacts": out})
	})

	http.HandleFunc("/api/mcp/inspect", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Access-Control-Allow-Origin", "*")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"mcp_url":   orch.MCPServiceURL,
			"tools":     []string{"check_escalation_policy", "create_incident", "query_service_telemetry"},
			"resources": []string{"policy://escalation-matrix", "catalog://services-topology"},
			"prompts":   []string{"incident-triage-runbook"},
		})
	})

	log.Printf("svc-adk-orchestrator-go listening on :%s", port)
	log.Fatal(http.ListenAndServe(":"+port, nil))
}
