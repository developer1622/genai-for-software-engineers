package agent

import (
	"testing"
)

func TestSafePathBlocksTraversal(t *testing.T) {
	h := NewHarness(".", "gemini-2.5-flash", "")
	if _, err := h.SafePath("../../etc/passwd"); err == nil {
		t.Fatal("expected traversal error, got nil")
	}
}

func TestShellAllowlistBlocksDestructiveCommand(t *testing.T) {
	h := NewHarness(".", "gemini-2.5-flash", "")
	if _, err := h.RunShellReadonly("rm -rf /"); err == nil {
		t.Fatal("expected allowlist error for rm -rf /")
	}
}

func TestRunOfflineDemo(t *testing.T) {
	h := NewHarness("../..", "gemini-2.5-flash", "")
	res, err := h.Run("Summarize workspace")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if res.Mode != "offline-demo" {
		t.Fatalf("expected offline-demo, got %s", res.Mode)
	}
	if len(res.Trace) == 0 || res.Answer == "" {
		t.Fatal("expected non-empty trace and answer")
	}
}
