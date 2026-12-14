import asyncio
import os
from collections import deque
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Spec Studio Isolated Preview")

WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR", "/workspace")).resolve()
PREVIEW_PORT = int(os.environ.get("PREVIEW_PORT", "8095"))

_proc: asyncio.subprocess.Process | None = None
_command: str = ""
_root_dir: str = ""
_logs: deque[str] = deque(maxlen=400)
_reader_task: asyncio.Task[None] | None = None


class StartRequest(BaseModel):
    command: str = ""
    root_dir: str = ""
    workdir: str = "."


def _resolve_project_root(raw_workdir: str | None) -> Path:
    base = WORKSPACE_DIR
    cleaned = (raw_workdir or ".").strip().replace("\\", "/")
    if not cleaned or cleaned == ".":
        return base
    if cleaned.startswith("/") or "\x00" in cleaned or ".." in cleaned.split("/"):
        return base
    target = (base / cleaned).resolve()
    if target != base and not str(target).startswith(str(base) + "/"):
        return base
    return target if target.is_dir() else base


def _clean_env() -> dict[str, str]:
    return {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": "/tmp",
        "PORT": str(PREVIEW_PORT),
        "LANG": "C.UTF-8",
    }


def _status() -> dict[str, Any]:
    running = _proc is not None and _proc.returncode is None
    return {
        "running": running,
        "pid": _proc.pid if running and _proc else None,
        "command": _command,
        "root_dir": _root_dir,
        "port": PREVIEW_PORT,
        "logs": list(_logs),
    }


async def _pump_logs() -> None:
    if not _proc or not _proc.stdout:
        return
    while True:
        line = await _proc.stdout.readline()
        if not line:
            break
        _logs.append(line.decode("utf-8", errors="replace").rstrip("\n"))


@app.on_event("startup")
def _fix_sock_perms() -> None:
    sock = Path("/run/preview/ctrl.sock")
    if sock.exists():
        os.chmod(sock, 0o660)


@app.get("/status")
def status() -> dict[str, Any]:
    return _status()


@app.post("/stop")
async def stop() -> dict[str, Any]:
    global _proc, _reader_task
    if _proc and _proc.returncode is None:
        _proc.terminate()
        try:
            await asyncio.wait_for(_proc.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            _proc.kill()
            await _proc.wait()
    if _reader_task:
        _reader_task.cancel()
        _reader_task = None
    _proc = None
    return _status()


@app.post("/start")
async def start(req: StartRequest) -> dict[str, Any]:
    global _proc, _command, _root_dir, _reader_task
    await stop()
    _logs.clear()

    cmd = req.command.strip()
    root = req.root_dir.strip()
    project_root = _resolve_project_root(req.workdir)

    if not cmd:
        if not root:
            raise HTTPException(
                status_code=400,
                detail="Specify a build folder (e.g. dist, build, public) or an explicit command.",
            )
        target = (project_root / root).resolve()
        if target == WORKSPACE_DIR or not str(target).startswith(str(WORKSPACE_DIR) + "/"):
            raise HTTPException(
                status_code=400,
                detail="Build folder must be a subdirectory inside /workspace (never workspace root).",
            )
        if not target.is_dir():
            raise HTTPException(status_code=400, detail=f"Build folder does not exist: {root}")
        _root_dir = root
        _command = f"python3 /app/static_server.py {target} {PREVIEW_PORT}"
        _proc = await asyncio.create_subprocess_exec(
            "python3",
            "/app/static_server.py",
            str(target),
            str(PREVIEW_PORT),
            cwd=str(target),
            env=_clean_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    else:
        _root_dir = root
        _command = cmd
        _proc = await asyncio.create_subprocess_shell(
            cmd,
            cwd=str(project_root),
            env=_clean_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

    _reader_task = asyncio.create_task(_pump_logs())
    await asyncio.sleep(0.3)
    return _status()
