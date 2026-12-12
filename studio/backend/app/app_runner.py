import asyncio
import os
from collections import deque
from pathlib import Path
from typing import Any


class AppPreviewRunner:
    def __init__(self, workspace_dir: Path, port: int = 8095) -> None:
        self.workspace_dir = workspace_dir
        self.port = port
        self._proc: asyncio.subprocess.Process | None = None
        self._command: str = ""
        self._logs: deque[str] = deque(maxlen=400)
        self._reader_task: asyncio.Task[None] | None = None

    def _clean_env(self) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": "/tmp",
            "PORT": str(self.port),
            "LANG": "C.UTF-8",
        }

    async def start(self, command: str) -> dict[str, Any]:
        await self.stop()
        self._logs.clear()
        self._command = command.strip() or f"python3 -m http.server {self.port}"
        if os.geteuid() == 0:
            self._proc = await asyncio.create_subprocess_exec(
                "/usr/bin/setpriv",
                "--reuid=65534",
                "--regid=65534",
                "--clear-groups",
                "/bin/sh",
                "-c",
                self._command,
                cwd=str(self.workspace_dir),
                env=self._clean_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        else:
            self._proc = await asyncio.create_subprocess_shell(
                self._command,
                cwd=str(self.workspace_dir),
                env=self._clean_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        self._reader_task = asyncio.create_task(self._pump_logs())
        await asyncio.sleep(0.3)
        return self.status()

    async def _pump_logs(self) -> None:
        if not self._proc or not self._proc.stdout:
            return
        while True:
            line = await self._proc.stdout.readline()
            if not line:
                break
            self._logs.append(line.decode("utf-8", errors="replace").rstrip("\n"))

    async def stop(self) -> dict[str, Any]:
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                self._proc.kill()
                await self._proc.wait()
        if self._reader_task:
            self._reader_task.cancel()
            self._reader_task = None
        self._proc = None
        return self.status()

    def status(self) -> dict[str, Any]:
        running = self._proc is not None and self._proc.returncode is None
        return {
            "running": running,
            "pid": self._proc.pid if running and self._proc else None,
            "command": self._command,
            "port": self.port,
            "logs": list(self._logs),
        }
