package agents

import "testing"

func TestNewOrchestratorRunTriage(t *testing.T) {
	o := NewOrchestrator("http://localhost:8001", "http://localhost:8002", "http://localhost:8003")
	steps := o.RunTriage("SEV1 payments settlement latency")
	if len(steps) != 3 {
		t.Fatalf("expected 3 multi-agent trace steps, got %d", len(steps))
	}
}
