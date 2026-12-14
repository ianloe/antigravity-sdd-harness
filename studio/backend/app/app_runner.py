import os
from pathlib import Path
from typing import Any

import httpx

PREVIEW_SOCK = os.environ.get("PREVIEW_SOCK", "/run/preview/ctrl.sock")


class AppPreviewRunner:
    def __init__(self, workspace_dir: Path, port: int = 8095) -> None:
        self.workspace_dir = workspace_dir
        self.port = port

    def _client(self) -> httpx.AsyncClient:
        transport = httpx.AsyncHTTPTransport(uds=PREVIEW_SOCK)
        return httpx.AsyncClient(transport=transport, base_url="http://preview", timeout=15.0)

    async def start(self, command: str = "", root_dir: str = "", workdir: str = ".") -> dict[str, Any]:
        if not command.strip() and not root_dir.strip():
            raise ValueError("Specify a build folder (e.g. dist, build, public) or an explicit command.")
        async with self._client() as client:
            resp = await client.post("/start", json={"command": command, "root_dir": root_dir, "workdir": workdir})
            if resp.status_code != 200:
                detail = resp.json().get("detail") if resp.headers.get("content-type", "").startswith("application/json") else resp.text
                raise ValueError(detail or f"Preview start failed ({resp.status_code})")
            return resp.json()

    async def stop(self) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post("/stop")
            return resp.json()

    async def status(self) -> dict[str, Any]:
        try:
            async with self._client() as client:
                resp = await client.get("/status")
                return resp.json()
        except Exception as exc:
            return {
                "running": False,
                "pid": None,
                "command": "",
                "root_dir": "",
                "port": self.port,
                "logs": [f"Preview service unavailable: {exc}"],
            }
