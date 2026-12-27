package main

import (
	"encoding/json"
	"fmt"
	"log"
	"os"
	"strings"

	"github.com/genai-engineering-platform/mini-agent-go/internal/agent"
)

func main() {
	prompt := "Summarize this workspace for a backend engineer."
	if len(os.Args) > 1 {
		prompt = strings.Join(os.Args[1:], " ")
	}
	h := agent.NewHarness(".", os.Getenv("GEMINI_MODEL"), os.Getenv("GOOGLE_API_KEY"))
	res, err := h.Run(prompt)
	if err != nil {
		log.Fatalf("agent failed: %v", err)
	}
	out, _ := json.MarshalIndent(res, "", "  ")
	fmt.Println(string(out))
}
