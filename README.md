![Google Antigravity Spec Studio](assets/spec-studio-banner.jpg)

# Spec Studio — Antigravity SDD Harness

A single-user web GUI and Dockerized execution harness for **spec-driven development (SDD)** powered by the official Antigravity CLI (`agy`).

Attach multiple Markdown specs as standing instructions, prompt the agent through a three-panel web UI, watch tool calls and diffs stream live, gate sensitive commands with interactive approval cards, and automatically verify and repair code against your specs.

### Why It's Hardened by Design
Spec Studio assumes the AI agent and any code it writes are **untrusted**:
- **4-Container Privilege Separation**: `studio` (control plane), `agent` (`agy` CLI), `checker` (isolated test runner on an `internal: true` network with no secrets), and `preview` (non-root `:ro` static/app server) run in separate containers.
- **Least-Privilege Linux Hardening**: Every service runs with `cap_drop: [ALL]`, `no-new-privileges:true`, and `read_only: true` root filesystems; `agent` and `checker` drop to unprivileged execution UIDs (`1000` / `1002`) so agent/check code cannot read service tokens or `/proc/1/environ`.
- **Tamper-Proof Rules & Steering Guard**: `.agents/` is mounted read-only into `agent`, git history lives in a private `--git-dir` with hooks/filters disabled, and any new/modified `AGENTS.md`, `GEMINI.md`, or nested `.agents/` file holds the next turn until you review the diff.
- **Zero-Trust Verification & Auth**: Check commands require exact-text approval and explicit `covers: [REQ-ID]` mapping (uncovered requirements stay `unverified`). Login enforces strong passwords, per-IP exponential backoff, SHA-256 hashed expiring tokens, CSP/security headers, and `TrustedHostMiddleware`.
- **Reproducible & Audited Supply Chain**: Digest-pinned `debian:bookworm-slim` base images, `npm ci` + `package-lock.json`, `--require-hashes` Python lockfiles, `pytest` excluded from production images, and **0 known vulnerabilities** in `pip-audit` and `npm audit`.

---

## Architecture

```text
Browser (127.0.0.1:8080)
   │  Bearer token (sessionStorage, no cookies) + CSP + TrustedHost
   ▼
┌──────────────────────────────────────────────────────────────────────┐
│ studio (UID 1000, read_only, cap_drop=ALL)                           │
│  • FastAPI + React/Vite + SQLite (hashed/expiring tokens)            │
│  • Atomic .agents/rules/*.md compiler + steering-file diff guard     │
│  • Private --git-dir (hooks/filters disabled), full-range revert     │
└───────┬──────────────────────────┬───────────────────────┬───────────┘
        │ :8090 (X-Runner-Token)   │ :8091 (internal net)  │ Unix sock
        ▼                          ▼                       ▼
┌───────────────────┐    ┌──────────────────┐    ┌──────────────────┐
│ agent (agy 1.5.29)│    │ checker          │    │ preview          │
│ • runner UID 1001 │    │ • svc UID 1001   │    │ • UID 1002       │
│ • agy    UID 1000 │    │ • exec UID 1002  │    │ • ./workspace:ro │
│ • .agents:ro      │    │ • no secrets     │    │ • 127.0.0.1:8095 │
│ • loop-only hook  │    │ • no outbound    │    │ • Host/dot guard │
└───────────────────┘    └──────────────────┘    └──────────────────┘
```
[![Architecture diagram of ianloe/antigravity-sdd-harness](https://gitdiagram.com/ianloe/antigravity-sdd-harness/diagram.png)](https://gitdiagram.com/ianloe/antigravity-sdd-harness?utm_source=readme&utm_medium=picture)

### Three-Panel UI

![Spec Studio Three-Panel Dashboard](assets/spec-studio-screenshot.jpg)

- **Specs (Left)**: Create, edit, duplicate, delete, search, toggle, and drag-and-drop import/export `.md` specs. Includes a bidirectional **Form ↔ Markdown** editor, priority ordering, token/byte budget warnings, and duplicate/conflict detection. Ships with `security-baseline`, `testing`, and `python-style` enabled by default, plus all **116 SpecCraft library specs** from [sdd.ianloehome.net](https://sdd.ianloehome.net) (across Architecture, Engineering, Security, Design, Data, Quality, Operations, and AI & agents) pre-loaded in `on_demand` mode ready to toggle on.
- **Prompt (Centre)**: Streaming chat with **Projects & Working Directories** (switch or create projects scoped to subdirectories under `/workspace` via `Project:` / `+ Project` / `Change Dir`, with isolated sessions, git history, checks, and previews), session **+ New / Rename / Delete**, **file & image uploads** (`+ Attach File`, drag-and-drop, or clipboard paste saved to `<project_workdir>/uploads/` with chat thumbnails), active spec chips, model selector (`agy models`), **Plan first** (`--mode plan`) with one-click **Approve & Run Plan**, Stop/cancel, and interactive **Approve / Deny** cards for gated commands.
- **Top Bar**: Backend switcher, `agy` OAuth sign-in, Project switcher, and **Light / Dark mode** toggle (`☀ Light` / `🌙 Dark`).
- **Preview (Right)**:
  - **Activity**: Live timeline of steps, tool calls, command output, `stderr` soft-denials, and token usage.
  - **Changes**: Per-turn git commit file tree, unified diffs, and one-click turn revert.
  - **Checks**: Requirement status (`passed`, `failed`, `unverified`) with logs and exact-text command approval gates.
  - **App**: Start/stop the generated app on `:8095` inside a sandboxed `<iframe sandbox="allow-scripts allow-forms">` with console logs.

---

## How Specs Guide the Agent

Before every turn, Spec Studio regenerates `./generated_agents/` (mounted read-only at `/workspace/.agents`):
1. **Rule compilation** (`spec-<id>.md`):
   - `always` → `trigger: always_on`
   - `glob` → `trigger: glob` with `globs: "..."`
   - `on_demand` → `trigger: model_decision` with `description: "..."`
2. **House rule** (`00-house-rule.md`, `always_on`): instructs `agy` to cite requirement IDs (e.g. `[SEC-1]`), stop and ask if a prompt conflicts with a spec, and resolve inter-spec conflicts by highest `priority`.
3. **Budgets**: Enforces the 24,000-byte per-rule limit and warns when `always_on` rules approach Antigravity's 20,000-token aggregate budget.
4. **Verification & Repair Loop**: After each successful non-plan turn, approved check commands run in a credential-free environment. If any check fails, Spec Studio continues the same `agy` conversation (`--conversation <id>`) with the failing `spec_id`, `requirement_id`, and error output for up to **3 repair rounds**.

---

## Quickstart

1. **Generate `.env` with strong random secrets**:
   ```bash
   ./scripts/setup-env.sh
   ```
   This writes random `STUDIO_PASSWORD`, `RUNNER_TOKEN`, and `CHECKER_TOKEN` values into `.env` (mode `0600`).
   - `AGENT_BACKEND=live` runs the real `agy` CLI (`fake` replays recorded events for tests).
   - Optional: `STUDIO_PORT` (default `8080`), `PREVIEW_PORT` (default `8095`).

2. **Start the stack**:
   ```bash
   docker compose up --build
   ```

3. **Sign in to Spec Studio**:
   Open `http://localhost:8080` and enter `STUDIO_PASSWORD`.

4. **Sign in to Antigravity CLI (`agy`) & switch to Live mode**:
   - Click **Sign in agy** in the top bar, open the Google OAuth URL, and paste the authorization code within 5 minutes (persists across restarts in `agy_home`).
   - Switch the top-left dropdown from **`Backend: Fake`** to **`Backend: Live (agy)`** (or set `AGENT_BACKEND=live` in `.env`), then start a new session with **`+ New`**.
   - *(Alternative)*: Set `GEMINI_API_KEY` in `.env` and configure `"modelProvider": "gemini"` in `~/.gemini/antigravity-cli/settings.json` inside `agy_home`.

---

## Security Model & Known Limitations

- **Localhost-only ports & host validation**: Studio (`:8080`) and App Preview (`:8095`) bind strictly to `127.0.0.1`, with `TrustedHostMiddleware` (`localhost`, `127.0.0.1`, `studio`) and `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Permissions-Policy` headers on Studio.
- **Hardened authentication**: Studio refuses to start with missing, weak, or example `STUDIO_PASSWORD` / `RUNNER_TOKEN` / `CHECKER_TOKEN` values. Login is rate-limited per IP with exponential backoff (`429`), session tokens are stored only as SHA-256 hashes with expiry (`24h` default), `POST /api/auth/logout` revokes active tokens, and the UI uses `Authorization: Bearer <token>` in `sessionStorage` (no cookies).
- **Container & privilege isolation**: All four services (`studio`, `agent`, `checker`, `preview`) run with `cap_drop: [ALL]` (retaining only `SETUID`/`SETGID` on `agent` and `checker` to drop privileges), `no-new-privileges:true`, and `read_only: true` root filesystems with `tmpfs` for `/tmp` and runtime sockets. Base images are pinned by digest, frontend builds use `npm ci` + `package-lock.json`, Python dependencies use `--require-hashes`, and `pytest` is excluded from the production `runtime` image.
- **No `--dangerously-skip-permissions`**: `agy` runs with explicit `permissions` (`deny`, `ask`, `allow`) and a `PreToolUse` hook (`pre_tool_hook.py`) that logs tool names/arg keys, denies unlisted tools and writes to `AGENTS.md`/`GEMINI.md`/`.agents`, restricts verified file tools to `/workspace`, auto-approves only a short arg-parsed allowlist, and fails closed to `deny` on errors. **Note**: `PreToolUse` is a convenience, not a security boundary—real containment comes from Docker user/container/network isolation and `--settings` `permissions.deny` (verified not overridden by `auto_approve`).
- **Read-only `.agents` mount & steering guard**: `./generated_agents` is mounted `:ro` at `/workspace/.agents`; spec IDs and fields are strictly validated (`^[a-z0-9][a-z0-9_-]{0,63}$`, no newlines), invalid DB specs are quarantined at startup, rules rebuild atomically, and new/modified `AGENTS.md`, `GEMINI.md`, or nested `.agents` files in `/workspace` hold the next turn until reviewed and accepted.
- **Isolated git & check execution**: Studio manages git history in a private `--git-dir` volume (`core.hooksPath=/dev/null`, `core.fsmonitor=false`, `info/attributes` `-filter -diff`), tracking full turn-to-repair commit ranges and flagging test/check modifications. Approved checks run in the `checker` container (`checker-exec` UID `1002`, `internal: true` network, no secrets) and only verify requirements explicitly listed in `covers`.
- **Hardened preview server**: `preview` runs in its own non-root container (`preview` UID `1002`, `./workspace:ro`, controlled via Unix socket), requires an explicit command or build folder, refuses dotfiles and symlinks escaping root, and enforces `Host` (`localhost`/`127.0.0.1`).

### Remaining Known Limitations
- **Same-UID `agy` shell vs. `agy_home`**: `agy` and its shell commands run as UID `1000` (`agent`), which owns `/home/agent/.gemini`. Use a **dedicated, limited Google account** for `agy` in Spec Studio, and only run `agy` on trusted workspaces.
- **Agent user separation & `GEMINI_API_KEY`**: The `runner` API runs as UID `1001` (`runner`) while `agy_worker` runs as UID `1000` (`agent`), so agent processes cannot read `RUNNER_TOKEN`, `/app/runner.py`, or decide approvals (`/internal/hook-approval` is loopback `127.0.0.1:8092` with per-turn `X-Hook-Token`). `GEMINI_API_KEY` is passed to `agy` only when `modelProvider` is `"gemini"`.
- **Checker-to-Studio network reachability**: Because `studio` and `checker` share `checker_net` (`internal: true`) for `studio -> checker:8091`, a compromised check process in `checker` can reach `studio:8080`'s unauthenticated endpoints (`/api/health`, `/api/auth/login` with rate limiting), though it has no `STUDIO_PASSWORD` or `studio_data` access.
- **Agent & Preview outbound traffic**: `agent_net` and `preview_net` retain outbound NAT access (for Google endpoints and published `127.0.0.1:8095` port binding); restrict `agent_net` egress at the host/firewall in production.

---

## Running Tests

- **Backend unit & security regression tests** (32 tests in the isolated `test` build stage):
  ```bash
  docker build --target test -t ag-harness-studio-test ./studio
  docker run --rm ag-harness-studio-test
  ```
- **Browser 3-panel E2E test** (Playwright + headless Chrome with `FakeBackend`):
  ```bash
  cd tests/e2e && npm install && npm test
  ```
