# Software & Packages Installed During This Session

This report lists everything installed on the host machine while building the **GenAI-Driven Engineering Platform**, why each item was needed, and how to cleanly uninstall it.

## 1. `uv` (Python Package & Environment Manager)
- **Version installed**: `uv 0.14.0` (`~/.local/bin/uv`)
- **Why it was installed**: `uv` was missing during the Phase 0 environment preflight check. It is the standard fast package manager for Python 3.12+ services (`svc-rag-python/`, `svc-evals-observability-python/`, and `mini-agent-cli/`).
- **How to uninstall**:
  ```bash
  uv cache clean
  rm -rf ~/.local/bin/uv ~/.local/bin/uvx ~/.local/share/uv
  ```

## 2. `web-academy/node_modules` (Frontend Dependencies)
- **Location**: `genai-engineering-platform/web-academy/node_modules/`
- **Key packages**: `react`, `react-dom`, `vite`, `typescript`, `tailwindcss`, `lucide-react`, `html2canvas`, `jspdf`
- **Why they were installed**: Required to compile, serve (`http://localhost:5173`), and bundle the interactive React academy and its continuous single-page PDF export feature.
- **How to uninstall**:
  ```bash
  rm -rf /home/ramum/ai-for-engineers/genai-engineering-platform/web-academy/node_modules
  ```

## 3. Pre-Existing Host Tools (Not Installed by This Session)
These were already present and left untouched:
- **Go**: `go1.27.1 linux/amd64`
- **Python**: `3.12.3`
- **Node.js / npm**: `v22.14.0` / `10.9.2`
- **Docker**: `29.1.3`
- **git**: `2.43.0`

## 4. Not Installed
- **Ollama**: Checked and reported as `OLLAMA_NOT_INSTALLED`. A standalone Go client and install guide were placed in `ollama-go-guide/` instead.

## 5. Stop Background Dev Servers
If you want to stop the running dev servers started during this session (`:5173`, `:8000`, `:8002`), press `Ctrl+C` in their terminals or terminate them by port/process name (`vite`, `mcp-server`, `orchestrator`).
