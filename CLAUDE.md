# CLAUDE.md

See [AGENTS.md](./AGENTS.md) for the complete architecture map and repository conventions.

## Quick Commands

- `make test-all` — Run Go race tests, Python pytest suites, and React production build.
- `make dev` — Print/launch instructions for all 5 services.
- `make evals` — Execute the Python evaluation harness against golden test cases.

## Conventions

- Python services are managed with `uv` and `pyproject.toml` (Python 3.12+).
- Go services use clean `cmd/<name>/main.go` + `internal/<pkg>/` layout with zero hidden global state.
- Frontend uses `Geist` / `Geist Mono` typography, Tailwind default type scale, Dark/Light theme switching, and continuous single-page PDF export (`pageCount === 1`).
