package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"strings"
	"time"
)

type chatRequest struct {
	Model    string        `json:"model"`
	Messages []chatMessage `json:"messages"`
	Stream   bool          `json:"stream"`
}

type chatMessage struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

type chatResponse struct {
	Message chatMessage `json:"message"`
	Done    bool        `json:"done"`
}

func envOr(k, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(k)); v != "" {
		return v
	}
	return fallback
}

func main() {
	baseURL := envOr("OLLAMA_URL", "http://localhost:11434")
	model := envOr("OLLAMA_MODEL", "smollm2:135m")
	prompt := "Classify severity (SEV1/SEV2/SEV3): payments-ledger p99 latency spiked to 600ms"
	if len(os.Args) > 1 {
		prompt = strings.Join(os.Args[1:], " ")
	}

	reqBody, _ := json.Marshal(chatRequest{
		Model:  model,
		Stream: false,
		Messages: []chatMessage{
			{Role: "system", Content: "You are a concise incident router. Reply with JSON: {industry, severity, escalate_to_gemini}."},
			{Role: "user", Content: prompt},
		},
	})

	client := &http.Client{Timeout: 90 * time.Second}
	resp, err := client.Post(baseURL+"/api/chat", "application/json", bytes.NewReader(reqBody))
	if err != nil {
		log.Fatalf("could not reach Ollama at %s (is `ollama serve` running?): %v", baseURL, err)
	}
	defer resp.Body.Close()

	var out chatResponse
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		log.Fatalf("decode error: %v", err)
	}
	fmt.Printf("Model: %s\nResponse:\n%s\n", model, out.Message.Content)
}
