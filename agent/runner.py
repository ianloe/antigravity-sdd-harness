import asyncio
import hmac
import json
import os
import secrets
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

SOCK_PATH = "/run/agent/agy.sock"

_run_lock = asyncio.Lock()
_active_queue: asyncio.Queue[dict[str, Any] | None] | None = None
_active_hook_token: str = ""
_pending_approvals: dict[str, asyncio.Future[dict[str, str]]] = {}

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
    workdir: str = "."


class HookApprovalRequest(BaseModel):
    tool_name: str
    args: dict[str, Any]
    reason: str = ""


class DecisionRequest(BaseModel):
    decision: str
    reason: str = ""


class LoginCodeRequest(BaseModel):
    code: str


async def _worker_rpc(payload: dict[str, Any], timeout: float = 25.0) -> dict[str, Any]:
    reader, writer = await asyncio.open_unix_connection(SOCK_PATH)
    try:
        writer.write((json.dumps(payload) + "\n").encode("utf-8"))
        await writer.drain()
        raw = await asyncio.wait_for(reader.readline(), timeout=timeout)
        if not raw:
            raise HTTPException(status_code=500, detail="Worker closed connection")
        return json.loads(raw.decode("utf-8"))
    finally:
        writer.close()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "agy_version": os.environ.get("AGY_VERSION", "unknown")}


@app.get("/auth/status", dependencies=[Depends(verify_runner_token)])
async def auth_status() -> dict[str, object]:
    return await _worker_rpc({"action": "auth_status"}, timeout=15.0)


@app.post("/auth/login/start", dependencies=[Depends(verify_runner_token)])
async def auth_login_start() -> dict[str, str]:
    res = await _worker_rpc({"action": "auth_login_start"}, timeout=15.0)
    if not res.get("url"):
        raise HTTPException(status_code=500, detail=f"Failed to obtain OAuth URL: {res.get('error', '')}")
    return {"url": res["url"]}


@app.post("/auth/login/complete", dependencies=[Depends(verify_runner_token)])
async def auth_login_complete(req: LoginCodeRequest) -> dict[str, object]:
    return await _worker_rpc({"action": "auth_login_complete", "code": req.code}, timeout=25.0)


@app.get("/models", dependencies=[Depends(verify_runner_token)])
async def list_models() -> dict[str, object]:
    return await _worker_rpc({"action": "models"}, timeout=20.0)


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
async def cancel_run() -> dict[str, object]:
    return await _worker_rpc({"action": "cancel"}, timeout=5.0)


@app.post("/run", dependencies=[Depends(verify_runner_token)])
async def run_turn(req: RunRequest) -> StreamingResponse:
    if _run_lock.locked():
        raise HTTPException(status_code=409, detail="Runner is busy with another turn")

    async def stream():
        global _active_queue, _active_hook_token
        async with _run_lock:
            queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
            _active_queue = queue
            _active_hook_token = secrets.token_urlsafe(32)

            reader, writer = await asyncio.open_unix_connection(SOCK_PATH)
            payload = {
                "action": "run",
                "prompt": req.prompt,
                "conversation_id": req.conversation_id,
                "model": req.model,
                "mode": req.mode,
                "timeout_seconds": req.timeout_seconds,
                "workdir": req.workdir,
                "hook_token": _active_hook_token,
            }
            writer.write((json.dumps(payload) + "\n").encode("utf-8"))
            await writer.drain()

            async def pump_worker() -> None:
                try:
                    while True:
                        raw = await reader.readline()
                        if not raw:
                            break
                        await queue.put(json.loads(raw.decode("utf-8")))
                finally:
                    writer.close()
                    await queue.put(None)

            asyncio.create_task(pump_worker())

            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield (json.dumps(item) + "\n").encode("utf-8")
            finally:
                _active_queue = None
                _active_hook_token = ""

    return StreamingResponse(stream(), media_type="application/x-ndjson")
