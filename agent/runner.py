import asyncio
import hmac
import json
import os
import re
import secrets
import signal
import uuid
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

RUNNER_TOKEN = os.environ.get("RUNNER_TOKEN", "").strip()
if len(RUNNER_TOKEN) < 32 or RUNNER_TOKEN in {"specstudio-internal-runner-token", "changeme"} or RUNNER_TOKEN.lower().startswith("changeme"):
    raise RuntimeError("RUNNER_TOKEN must be at least 32 characters and not a default/example value")
WORKSPACE_DIR = os.environ.get("WORKSPACE_DIR", "/workspace")

_run_lock = asyncio.Lock()
_active_proc: asyncio.subprocess.Process | None = None
_active_queue: asyncio.Queue[dict[str, Any] | None] | None = None
_active_hook_token: str = ""
_pending_approvals: dict[str, asyncio.Future[dict[str, str]]] = {}
_login_proc: asyncio.subprocess.Process | None = None

hook_app = FastAPI(title="Spec Studio Loopback Hook Bridge")


def verify_hook_token(x_hook_token: str = Header(default="")) -> None:
    if not _active_hook_token or not hmac.compare_digest(x_hook_token, _active_hook_token):
        raise HTTPException(status_code=401, detail="Invalid or missing per-turn hook token")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    cfg = uvicorn.Config(hook_app, host="127.0.0.1", port=8092, log_level="warning")
    srv = uvicorn.Server(cfg)
    task = asyncio.create_task(srv.serve())
    try:
        yield
    finally:
        srv.should_exit = True
        await task


app = FastAPI(title="Spec Studio Agent Runner", lifespan=lifespan)


def verify_runner_token(x_runner_token: str = Header(default="")) -> None:
    if not RUNNER_TOKEN or not hmac.compare_digest(x_runner_token, RUNNER_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized runner request")


class RunRequest(BaseModel):
    prompt: str
    conversation_id: str | None = None
    model: str | None = None
    mode: str = "default"
    timeout_seconds: int = 300


class HookApprovalRequest(BaseModel):
    tool_name: str
    args: dict[str, Any]
    reason: str = ""


class DecisionRequest(BaseModel):
    decision: str
    reason: str = ""


class LoginCodeRequest(BaseModel):
    code: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "agy_version": os.environ.get("AGY_VERSION", "unknown")}


@app.get("/auth/status", dependencies=[Depends(verify_runner_token)])
async def auth_status() -> dict[str, object]:
    proc = await asyncio.create_subprocess_exec(
        "agy", "login", "--status",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(proc.communicate(), timeout=10)
    detail = (out.decode() or err.decode()).strip()
    return {"signed_in": proc.returncode == 0, "detail": detail}


@app.post("/auth/login/start", dependencies=[Depends(verify_runner_token)])
async def auth_login_start() -> dict[str, str]:
    global _login_proc
    if _login_proc and _login_proc.returncode is None:
        _login_proc.kill()
        await _login_proc.wait()

    _login_proc = await asyncio.create_subprocess_exec(
        "agy", "login", "--no-browser",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    url = ""
    buf = ""
    deadline = asyncio.get_running_loop().time() + 10.0
    assert _login_proc.stdout is not None
    while asyncio.get_running_loop().time() < deadline:
        try:
            chunk = await asyncio.wait_for(_login_proc.stdout.read(512), timeout=1.0)
        except asyncio.TimeoutError:
            if "https://accounts.google.com" in buf:
                break
            continue
        if not chunk:
            break
        buf += chunk.decode("utf-8", errors="replace")
        m = re.search(r"https://accounts\.google\.com/\S+", buf)
        if m:
            url = m.group(0)
            if "Paste the authorization code" in buf:
                break
    if not url:
        raise HTTPException(status_code=500, detail=f"Failed to obtain OAuth URL: {buf}")
    return {"url": url}


@app.post("/auth/login/complete", dependencies=[Depends(verify_runner_token)])
async def auth_login_complete(req: LoginCodeRequest) -> dict[str, object]:
    global _login_proc
    if not _login_proc or _login_proc.returncode is not None or not _login_proc.stdin:
        raise HTTPException(status_code=400, detail="No active login process; start login first")
    _login_proc.stdin.write((req.code.strip() + "\n").encode("utf-8"))
    await _login_proc.stdin.drain()
    assert _login_proc.stdout is not None
    out = await asyncio.wait_for(_login_proc.stdout.read(), timeout=20.0)
    rc = await _login_proc.wait()
    text = out.decode("utf-8", errors="replace").strip()
    return {"signed_in": rc == 0, "detail": text}


@app.get("/models", dependencies=[Depends(verify_runner_token)])
async def list_models() -> dict[str, object]:
    proc = await asyncio.create_subprocess_exec(
        "agy", "models",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(proc.communicate(), timeout=15)
    if proc.returncode != 0:
        return {"models": [], "error": (err.decode() or out.decode()).strip()}
    models = []
    for line in out.decode().splitlines():
        line = line.strip()
        if not line or line.startswith("Fetching"):
            continue
        parts = line.split("\t", 1)
        if len(parts) == 2:
            models.append({"slug": parts[0].strip(), "label": parts[1].strip()})
        else:
            models.append({"slug": line, "label": line})
    return {"models": models}


@hook_app.post("/internal/hook-approval", dependencies=[Depends(verify_hook_token)])
async def internal_hook_approval(req: HookApprovalRequest) -> dict[str, str]:
    """Called by .agents/pre_tool_hook.py on 127.0.0.1:8092 with per-turn X-Hook-Token."""
    if _active_queue is None:
        raise HTTPException(status_code=409, detail="No active runner turn")
    approval_id = str(uuid.uuid4())
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[dict[str, str]] = loop.create_future()
    _pending_approvals[approval_id] = fut
    await _active_queue.put(
        {
            "event": "approval_request",
            "approval": {
                "approval_id": approval_id,
                "tool_name": req.tool_name,
                "args": req.args,
                "reason": req.reason,
            },
        }
    )
    try:
        return await asyncio.wait_for(fut, timeout=120.0)
    except asyncio.TimeoutError:
        return {"decision": "deny", "reason": "Timed out waiting for user approval"}
    finally:
        _pending_approvals.pop(approval_id, None)


@app.post("/hooks/decision/{approval_id}", dependencies=[Depends(verify_runner_token)])
async def submit_hook_decision(approval_id: str, req: DecisionRequest) -> dict[str, bool]:
    fut = _pending_approvals.get(approval_id)
    if fut and not fut.done():
        fut.set_result({"decision": req.decision, "reason": req.reason})
        return {"ok": True}
    raise HTTPException(status_code=404, detail="Pending approval not found")


@app.post("/cancel", dependencies=[Depends(verify_runner_token)])
async def cancel_run() -> dict[str, bool]:
    if _active_proc and _active_proc.returncode is None:
        try:
            _active_proc.send_signal(signal.SIGTERM)
        except ProcessLookupError:
            pass
        return {"canceled": True}
    return {"canceled": False}


def _build_settings_json() -> str:
    # Explicit permission rules; never --dangerously-skip-permissions.
    # Terminal sandbox is disabled inside Docker (container itself provides isolation).
    settings = {
        "enableTerminalSandbox": False,
        "allowNonWorkspaceAccess": False,
        "toolPermission": "request-review",
        "permissions": {
            "deny": [
                "read_file(/home/agent/.gemini)",
                "write_file(/home/agent/.gemini)",
                "read_file(/etc/shadow)",
                "command(rm -rf)",
                "command(sudo)",
                "command(git push)",
            ],
            "ask": [
                "command(pip)",
                "command(pip3)",
                "command(npm install)",
                "command(apt-get)",
            ],
            "allow": [
                "read_file(/workspace)",
                "write_file(/workspace)",
            ],
        },
    }
    return json.dumps(settings)


@app.post("/run", dependencies=[Depends(verify_runner_token)])
async def run_turn(req: RunRequest) -> StreamingResponse:
    if _run_lock.locked():
        raise HTTPException(status_code=409, detail="Runner is busy with another turn")

    async def stream():
        global _active_proc, _active_queue, _active_hook_token
        async with _run_lock:
            queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
            _active_queue = queue
            _active_hook_token = secrets.token_urlsafe(32)

            args = [
                "agy",
                "-p",
                req.prompt,
                "--output-format",
                "stream-json",
                "--settings",
                _build_settings_json(),
                "--print-timeout",
                f"{req.timeout_seconds}s",
            ]
            if req.conversation_id:
                args.extend(["--conversation", req.conversation_id])
            if req.model:
                args.extend(["--model", req.model])
            if req.mode and req.mode != "default":
                args.extend(["--mode", req.mode])

            clean_env = {k: v for k, v in os.environ.items() if k != "RUNNER_TOKEN"}
            clean_env["SPEC_STUDIO_HOOK_TOKEN"] = _active_hook_token
            proc = await asyncio.create_subprocess_exec(
                *args,
                cwd=WORKSPACE_DIR,
                env=clean_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _active_proc = proc

            async def pump_stdout() -> None:
                assert proc.stdout is not None
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", errors="replace").strip()
                    if not text:
                        continue
                    try:
                        await queue.put(json.loads(text))
                    except json.JSONDecodeError:
                        await queue.put({"event": "stderr", "line": text})

            async def pump_stderr() -> None:
                assert proc.stderr is not None
                while True:
                    line = await proc.stderr.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", errors="replace").strip()
                    if text:
                        await queue.put({"event": "stderr", "line": text})

            async def wait_proc() -> None:
                try:
                    await asyncio.gather(pump_stdout(), pump_stderr())
                    rc = await proc.wait()
                    await queue.put({"event": "process_exit", "returncode": rc})
                finally:
                    await queue.put(None)

            asyncio.create_task(wait_proc())

            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield (json.dumps(item) + "\n").encode("utf-8")
            finally:
                _active_proc = None
                _active_queue = None
                _active_hook_token = ""

    return StreamingResponse(stream(), media_type="application/x-ndjson")
