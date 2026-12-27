# Running Local Small Models with Ollama + Go

**Host check result:** `ollama` is not currently installed on this machine. Follow the steps below to install it and run the Go client in this folder.

## 1. Install Ollama & Pull the Smallest Model
```bash
# Linux / macOS
curl -fsSL https://ollama.com/install.sh | sh

# Start the server (listens on http://localhost:11434)
ollama serve

# Pull the smallest widely-available LLM on Ollama (~135M params, tiny RAM footprint)
ollama pull smollm2:135m
# (Alternative tiny models: gemma3:270m, qwen2.5:0.5b, gemma3:1b)
```

## 2. Why Pair Local Ollama (Gemma) with Cloud Gemini in Go?
- **Zero API cost & ultra-low latency** for routine intent routing, tagging, and PII scrubbing.
- **Data stays on your machine** for sensitive healthcare/FinTech payloads before anything leaves your VPC.
- **Same Go HTTP pattern**: Ollama exposes a simple local REST API (`POST http://localhost:11434/api/chat`), so your Go router just switches URLs when escalating complex reasoning to `gemini-2.5-pro`.

## 3. Run the Go Client
```bash
cd ollama-go-guide
go run . "Classify severity: payments-ledger p99 latency spiked to 600ms"
```

Override the model anytime via `OLLAMA_MODEL` (default: `gemma3:1b`) and endpoint via `OLLAMA_URL` (default: `http://localhost:11434`).
