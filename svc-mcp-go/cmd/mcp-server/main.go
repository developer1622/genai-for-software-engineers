package main

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"

	"github.com/genai-engineering-platform/svc-mcp-go/internal/mcp"
)

func main() {
	transport := flag.String("transport", "http", "transport mode: http or stdio")
	port := flag.String("port", os.Getenv("MCP_PORT"), "HTTP port")
	flag.Parse()
	if *port == "" {
		*port = "8002"
	}

	srv := mcp.NewServer(os.Getenv("MCP_HMAC_SECRET"))

	if *transport == "stdio" {
		scanner := bufio.NewScanner(os.Stdin)
		for scanner.Scan() {
			var req mcp.JSONRPCRequest
			if err := json.Unmarshal(scanner.Bytes(), &req); err != nil {
				continue
			}
			resp := srv.HandleRequest(req)
			b, _ := json.Marshal(resp)
			fmt.Println(string(b))
		}
		return
	}

	http.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]string{"status": "ok", "service": "svc-mcp-go"})
	})
	http.HandleFunc("/mcp", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		var req mcp.JSONRPCRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			w.WriteHeader(http.StatusBadRequest)
			_ = json.NewEncoder(w).Encode(map[string]string{"error": "invalid json-rpc request"})
			return
		}
		_ = json.NewEncoder(w).Encode(srv.HandleRequest(req))
	})

	log.Printf("svc-mcp-go listening on :%s", *port)
	log.Fatal(http.ListenAndServe(":"+*port, nil))
}
