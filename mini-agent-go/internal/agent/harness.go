package agent

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

// Harness is a minimal Go replica of agy / Claude Code / Codex / VS Code Copilot Chat.
type Harness struct {
	Workspace string
	Model     string
	APIKey    string
	Client    *http.Client
}

type TraceEvent struct {
	Step        int    `json:"step"`
	Action      string `json:"action"`
	Observation string `json:"observation"`
}

type RunResult struct {
	Mode   string       `json:"mode"`
	Model  string       `json:"model"`
	Prompt string       `json:"prompt"`
	Trace  []TraceEvent `json:"trace"`
	Answer string       `json:"answer"`
}

func NewHarness(workspace, model, apiKey string) *Harness {
	abs, err := filepath.Abs(workspace)
	if err != nil {
		abs = workspace
	}
	if model == "" {
		model = "gemini-3.5-flash"
	}
	return &Harness{
		Workspace: abs,
		Model:     model,
		APIKey:    strings.TrimSpace(apiKey),
		Client:    &http.Client{Timeout: 25 * time.Second},
	}
}

// SafePath enforces workspace sandboxing so tools cannot traverse outside the repo root.
func (h *Harness) SafePath(rel string) (string, error) {
	target := filepath.Clean(filepath.Join(h.Workspace, rel))
	if target != h.Workspace && !strings.HasPrefix(target, h.Workspace+string(os.PathSeparator)) {
		return "", errors.New("path traversal blocked: outside workspace root")
	}
	return target, nil
}

func (h *Harness) ListFiles(subdir string) (string, error) {
	base, err := h.SafePath(subdir)
	if err != nil {
		return "", err
	}
	entries, err := os.ReadDir(base)
	if err != nil {
		return "", err
	}
	var names []string
	for _, e := range entries {
		if e.Name() == ".git" {
			continue
		}
		names = append(names, e.Name())
	}
	return strings.Join(names, "\n"), nil
}

func (h *Harness) ReadFile(rel string) (string, error) {
	target, err := h.SafePath(rel)
	if err != nil {
		return "", err
	}
	b, err := os.ReadFile(target)
	if err != nil {
		return "", err
	}
	const maxBytes = 4000
	if len(b) > maxBytes {
		b = b[:maxBytes]
	}
	return string(b), nil
}

func (h *Harness) RunShellReadonly(cmd string) (string, error) {
	allowed := []string{"ls", "pwd", "git status", "go test", "go version"}
	ok := false
	trimmed := strings.TrimSpace(cmd)
	for _, prefix := range allowed {
		if strings.HasPrefix(trimmed, prefix) {
			ok = true
			break
		}
	}
	if !ok {
		return "", fmt.Errorf("blocked command outside allowlist: %s", cmd)
	}
	parts := strings.Fields(trimmed)
	c := exec.Command(parts[0], parts[1:]...)
	c.Dir = h.Workspace
	out, err := c.CombinedOutput()
	if err != nil {
		return string(out), err
	}
	return string(out), nil
}

func (h *Harness) LoadSystemPrompt() string {
	agentsPath := filepath.Join(h.Workspace, "AGENTS.md")
	rules := "No AGENTS.md found."
	if b, err := os.ReadFile(agentsPath); err == nil {
		rules = string(b)
		if len(rules) > 1500 {
			rules = rules[:1500]
		}
	}
	return "You are mini-agent-go, a minimal coding agent.\nWorkspace rules:\n" + rules
}

func (h *Harness) Run(prompt string) (RunResult, error) {
	res := RunResult{
		Model:  h.Model,
		Prompt: prompt,
	}
	files, _ := h.ListFiles(".")
	res.Trace = append(res.Trace, TraceEvent{
		Step:        1,
		Action:      "list_files",
		Observation: files,
	})

	if h.APIKey == "" {
		res.Mode = "offline-demo"
		res.Answer = fmt.Sprintf("[offline-demo] Workspace files: %s", strings.ReplaceAll(files, "\n", ", "))
		return res, nil
	}

	// Call official Gemini generateContent REST endpoint
	url := fmt.Sprintf("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s", h.Model, h.APIKey)
	payload := map[string]any{
		"system_instruction": map[string]any{
			"parts": []map[string]string{{"text": h.LoadSystemPrompt()}},
		},
		"contents": []map[string]any{
			{"parts": []map[string]string{{"text": prompt + "\n\nWorkspace files:\n" + files}}},
		},
	}
	body, _ := json.Marshal(payload)
	httpResp, err := h.Client.Post(url, "application/json", bytes.NewReader(body))
	if err != nil {
		return res, err
	}
	defer httpResp.Body.Close()

	var parsed struct {
		Candidates []struct {
			Content struct {
				Parts []struct {
					Text string `json:"text"`
				} `json:"parts"`
			} `json:"content"`
		} `json:"candidates"`
	}
	if err := json.NewDecoder(httpResp.Body).Decode(&parsed); err != nil {
		return res, err
	}
	answer := "(empty response)"
	if len(parsed.Candidates) > 0 && len(parsed.Candidates[0].Content.Parts) > 0 {
		answer = parsed.Candidates[0].Content.Parts[0].Text
	}
	res.Mode = "live-gemini"
	res.Answer = answer
	res.Trace = append(res.Trace, TraceEvent{
		Step:        2,
		Action:      "gemini.generateContent",
		Observation: fmt.Sprintf("HTTP %d", httpResp.StatusCode),
	})
	return res, nil
}
