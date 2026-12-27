.PHONY: help dev test-all test-go test-python build-web evals docker-up docker-down

help:
	@echo "GenAI-Driven Engineering Platform — Root Makefile"
	@echo "  make test-all    Run Go race tests, Python pytest, and React build"
	@echo "  make test-go     Run go test -race ./... in Go services"
	@echo "  make test-python Run pytest in Python services"
	@echo "  make build-web   Build web-academy production bundle"
	@echo "  make evals       Run golden evaluation harness"
	@echo "  make dev         Start web-academy dev server"
	@echo "  make docker-up   Start full stack via docker-compose"

test-go:
	cd svc-mcp-go && go test -race -v ./...
	cd svc-adk-orchestrator-go && go test -race -v ./...

test-python:
	cd svc-rag-python && python3 -m pytest -v
	cd svc-evals-observability-python && python3 -m pytest -v

build-web:
	cd web-academy && npm run build

test-all: test-go test-python build-web
	@echo "All Go, Python, and React checks passed!"

evals:
	cd svc-evals-observability-python && python3 -m evals.runner

dev:
	cd web-academy && npm run dev

docker-up:
	docker compose up --build

docker-down:
	docker compose down
