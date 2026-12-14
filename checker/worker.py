import asyncio
import json
import os
import resource
import signal
import socket
from pathlib import Path

SOCK_PATH = "/run/checker/exec.sock"
WORKSPACE_DIR = os.environ.get("WORKSPACE_DIR", "/workspace")


def _clean_env() -> dict[str, str]:
    return {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": "/tmp",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _resolve_workdir(raw_workdir: str | None) -> str:
    base = Path(WORKSPACE_DIR).resolve()
    cleaned = (raw_workdir or ".").strip().replace("\\", "/")
    if not cleaned or cleaned == ".":
        return str(base)
    if cleaned.startswith("/") or "\x00" in cleaned or ".." in cleaned.split("/"):
        return str(base)
    target = (base / cleaned).resolve()
    if target != base and not str(target).startswith(str(base) + "/"):
        return str(base)
    return str(target) if target.is_dir() else str(base)


def _apply_limits() -> None:
    os.setsid()
    # 1 GiB virtual memory, 64 processes, 256 open files
    resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024 * 1024, 1024 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        raw = await reader.readline()
        if not raw:
            return
        req = json.loads(raw.decode("utf-8"))
        command = str(req.get("command", ""))
        timeout = max(1, min(int(req.get("timeout", 60)), 300))
        run_cwd = _resolve_workdir(req.get("workdir"))

        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=run_cwd,
            env=_clean_env(),
            preexec_fn=_apply_limits,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            resp = {
                "status": "passed" if proc.returncode == 0 else "failed",
                "returncode": proc.returncode,
                "output": out.decode("utf-8", errors="replace")[-8000:],
            }
        except asyncio.TimeoutError:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
            resp = {
                "status": "failed",
                "returncode": -1,
                "output": f"Check timed out after {timeout}s",
            }
        writer.write((json.dumps(resp) + "\n").encode("utf-8"))
        await writer.drain()
    except Exception as exc:
        writer.write((json.dumps({"status": "failed", "returncode": -1, "output": str(exc)}) + "\n").encode("utf-8"))
        await writer.drain()
    finally:
        writer.close()


async def main() -> None:
    sock = Path(SOCK_PATH)
    if sock.exists():
        sock.unlink()
    server = await asyncio.start_unix_server(handle_client, path=SOCK_PATH)
    os.chmod(SOCK_PATH, 0o660)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
