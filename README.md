![Google Antigravity Spec Studio](assets/spec-studio-banner.jpg)

# Spec Studio — Antigravity SDD Harness

A single-user web GUI and Dockerized execution harness for **spec-driven development (SDD)** powered by the official Antigravity CLI (`agy`).

Attach multiple Markdown specs as standing instructions, prompt the agent through a three-panel web UI, watch tool calls and diffs stream live, gate sensitive commands with interactive approval cards, and automatically verify and repair code against your specs.

---

## Architecture

```text
Browser (127.0.0.1:8080)
   │  Bearer token (sessionStorage, no cookies)
   ▼
┌───────────────────────────────────────────────────────────┐
│ studio container (FastAPI + React/Vite + SQLite)          │
│  • Owns specs, sessions, turns, check approvals           │
│  • Compiles active specs -> generated_agents/rules/*.md   │
│  • Generates PreToolUse hook -> generated_agents/         │
│  • Git per-turn commits, diffs, revert, check runner      │
│  • App preview runner (127.0.0.1:8095, setpriv nobody)    │
└─────────────────────────┬─────────────────────────────────┘
                          │ Internal Docker network (:8090)
                          │ X-Runner-Token + NDJSON stream
                          ▼
┌───────────────────────────────────────────────────────────┐
│ agent container (non-root `agent`, pinned agy 1.5.29)     │
│  • Mounts ./workspace:/workspace:rw                       │
│  • Mounts ./generated_agents:/workspace/.agents:ro (RO!)  │
│  • Named volume agy_home:/home/agent/.gemini              │
│  • Runs `agy -p ... --output-format stream-json`          │
└───────────────────────────────────────────────────────────┘
```

### Three-Panel UI

![Spec Studio Three-Panel Dashboard](assets/spec-studio-screenshot.jpg)

- **Specs (Left)**: Create, edit, duplicate, delete, search, toggle, and drag-and-drop import/export `.md` specs. Includes a bidirectional **Form ↔ Markdown** editor, priority ordering, token/byte budget warnings, and duplicate/conflict detection. Ships with `security-baseline`, `testing`, and `python-style` enabled by default, plus all **116 SpecCraft library specs** from [sdd.ianloehome.net](https://sdd.ianloehome.net) (across Architecture, Engineering, Security, Design, Data, Quality, Operations, and AI & agents) pre-loaded in `on_demand` mode ready to toggle on.
- **Prompt (Centre)**: Streaming chat with session history, active spec chips, model selector (`agy models`), **Plan first** (`--mode plan`) with one-click **Approve & Run Plan**, Stop/cancel, and interactive **Approve / Deny** cards for gated commands.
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

- **Localhost-only ports**: Studio (`:8080`) and App Preview (`:8095`) bind strictly to `127.0.0.1`.
- **Bearer token auth**: Uses `Authorization: Bearer <token>` in `sessionStorage` (no cookies), preventing the sandboxed preview iframe (`sandbox="allow-scripts allow-forms"`) from reusing your Studio session.
- **No `--dangerously-skip-permissions`**: `agy` runs with explicit `permissions` (`deny`, `ask`, `allow`) and a `PreToolUse` hook (`pre_tool_hook.py`) that:
  - Canonicalizes file/directory paths with `os.path.realpath` to block `..` traversal outside `/workspace`.
  - Blocks `.gemini`, `/proc/`, `printenv`, `RUNNER_TOKEN`, `rm -rf`, `sudo`, and `git push`.
  - Routes package installs and network commands (`pip`, `npm install`, `apt-get`, `curl`, `wget`) to Spec Studio's Approve/Deny cards.
- **Read-only `.agents` mount**: `./generated_agents` is mounted `:ro` at `/workspace/.agents`; the `agent` container cannot alter rules or hooks.
- **Exact-text check approvals & privilege drop**: Check commands never run until approved by exact command text, run with credentials stripped, `studio.db` is `0600`, and `AppPreviewRunner` drops privileges to `nobody` (`setpriv --reuid=65534 --regid=65534`).

### Remaining Known Limitations
- **Same-UID `agy` shell vs. `agy_home`**: `agy` and its shell commands run as UID `1000` (`agent`), which owns `/home/agent/.gemini`. Hook and permission rules mitigate direct reads, but `agy` should only be used on trusted workspaces.
- **Same-container preview app network**: The preview app runs as `nobody` with a stripped environment and an opaque-origin sandboxed iframe, but shares the `studio` container's network namespace. Moving it to a separate network-isolated container is the next hardening step for untrusted code.

---

## Running Tests

- **Backend unit & security regression tests** (12 tests covering compiler, stream parser, checks/repair loop, and `PreToolUse` security):
  ```bash
  docker exec ag-harness-studio-1 python3 -m pytest -v /app/tests/
  ```
- **Browser 3-panel E2E test** (Playwright + headless Chrome with `FakeBackend`):
  ```bash
  cd tests/e2e && npm install && npm test
  ```
