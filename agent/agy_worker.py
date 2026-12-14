import asyncio
import json
import os
import re
import signal
from pathlib import Path
from typing import Any

SOCK_PATH = "/run/agent/agy.sock"
WORKSPACE_DIR = os.environ.get("WORKSPACE_DIR", "/workspace")
SETTINGS_PATH = Path("/home/agent/.gemini/antigravity-cli/settings.json")

_active_proc: asyncio.subprocess.Process | None = None
_login_proc: asyncio.subprocess.Process | None = None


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
    target.mkdir(parents=True, exist_ok=True)
    return str(target)


def _should_pass_gemini_key() -> bool:
    try:
        if SETTINGS_PATH.exists():
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            return data.get("modelProvider") == "gemini"
    except Exception:
        pass
    return False


def _agy_env(hook_token: str = "") -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("RUNNER_TOKEN", "GEMINI_API_KEY")
    }
    if _should_pass_gemini_key() and os.environ.get("GEMINI_API_KEY"):
        env["GEMINI_API_KEY"] = os.environ["GEMINI_API_KEY"]
    if hook_token:
        env["SPEC_STUDIO_HOOK_TOKEN"] = hook_token
    return env


def _build_settings_json() -> str:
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


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    global _active_proc, _login_proc
    try:
        raw = await reader.readline()
        if not raw:
            return
        req = json.loads(raw.decode("utf-8"))
        action = req.get("action")

        if action == "auth_status":
            proc = await asyncio.create_subprocess_exec(
                "agy", "login", "--status",
                env=_agy_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=10)
            resp = {"signed_in": proc.returncode == 0, "detail": (out.decode() or err.decode()).strip()}
            writer.write((json.dumps(resp) + "\n").encode("utf-8"))
            await writer.drain()
            return

        if action == "auth_login_start":
            if _login_proc and _login_proc.returncode is None:
                _login_proc.kill()
                await _login_proc.wait()
            _login_proc = await asyncio.create_subprocess_exec(
                "agy", "login", "--no-browser",
                env=_agy_env(),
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
            writer.write((json.dumps({"url": url, "error": "" if url else buf}) + "\n").encode("utf-8"))
            await writer.drain()
            return

        if action == "auth_login_complete":
            if not _login_proc or _login_proc.returncode is not None or not _login_proc.stdin:
                writer.write((json.dumps({"signed_in": False, "detail": "No active login process"}) + "\n").encode("utf-8"))
                await writer.drain()
                return
            _login_proc.stdin.write((req.get("code", "").strip() + "\n").encode("utf-8"))
            await _login_proc.stdin.drain()
            assert _login_proc.stdout is not None
            out = await asyncio.wait_for(_login_proc.stdout.read(), timeout=20.0)
            rc = await _login_proc.wait()
            writer.write((json.dumps({"signed_in": rc == 0, "detail": out.decode("utf-8", errors="replace").strip()}) + "\n").encode("utf-8"))
            await writer.drain()
            return

        if action == "models":
            proc = await asyncio.create_subprocess_exec(
                "agy", "models",
                env=_agy_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=15)
            if proc.returncode != 0:
                resp = {"models": [], "error": (err.decode() or out.decode()).strip()}
            else:
                models = []
                for line in out.decode().splitlines():
                    line = line.strip()
                    if not line or line.startswith("Fetching"):
                        continue
                    parts = line.split("\t", 1)
                    models.append(
                        {"slug": parts[0].strip(), "label": parts[1].strip()} if len(parts) == 2 else {"slug": line, "label": line}
                    )
                resp = {"models": models}
            writer.write((json.dumps(resp) + "\n").encode("utf-8"))
            await writer.drain()
            return

        if action == "cancel":
            if _active_proc and _active_proc.returncode is None:
                try:
                    _active_proc.send_signal(signal.SIGTERM)
                except ProcessLookupError:
                    pass
                writer.write(b'{"canceled":true}\n')
            else:
                writer.write(b'{"canceled":false}\n')
            await writer.drain()
            return

        if action == "run":
            args = [
                "agy",
                "-p",
                req["prompt"],
                "--output-format",
                "stream-json",
                "--settings",
                _build_settings_json(),
                "--print-timeout",
                f"{int(req.get('timeout_seconds', 300))}s",
            ]
            if req.get("conversation_id"):
                args.extend(["--conversation", req["conversation_id"]])
            if req.get("model"):
                args.extend(["--model", req["model"]])
            if req.get("mode") and req["mode"] != "default":
                args.extend(["--mode", req["mode"]])

            run_cwd = _resolve_workdir(req.get("workdir"))
            proc = await asyncio.create_subprocess_exec(
                *args,
                cwd=run_cwd,
                env=_agy_env(req.get("hook_token", "")),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _active_proc = proc

            q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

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
                        await q.put(json.loads(text))
                    except json.JSONDecodeError:
                        await q.put({"event": "stderr", "line": text})

            async def pump_stderr() -> None:
                assert proc.stderr is not None
                while True:
                    line = await proc.stderr.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", errors="replace").strip()
                    if text:
                        await q.put({"event": "stderr", "line": text})

            async def wait_proc() -> None:
                try:
                    await asyncio.gather(pump_stdout(), pump_stderr())
                    rc = await proc.wait()
                    await q.put({"event": "process_exit", "returncode": rc})
                finally:
                    await q.put(None)

            asyncio.create_task(wait_proc())
            while True:
                item = await q.get()
                if item is None:
                    break
                writer.write((json.dumps(item) + "\n").encode("utf-8"))
                await writer.drain()
            _active_proc = None
            return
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
