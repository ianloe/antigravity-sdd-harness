import asyncio
import hmac
import json
import os
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Spec Studio Isolated Checker")

CHECKER_TOKEN = os.environ.get("CHECKER_TOKEN", "").strip()
if len(CHECKER_TOKEN) < 32 or CHECKER_TOKEN in {"specstudio-internal-checker-token", "changeme"} or CHECKER_TOKEN.lower().startswith("changeme"):
    raise RuntimeError("CHECKER_TOKEN must be at least 32 characters and not a default/example value")
SOCK_PATH = "/run/checker/exec.sock"


def verify_token(x_checker_token: str = Header(default="")) -> None:
    if not CHECKER_TOKEN or not hmac.compare_digest(x_checker_token, CHECKER_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized checker request")


class CheckRunRequest(BaseModel):
    command: str
    timeout: int = 60
    workdir: str = "."


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/run", dependencies=[Depends(verify_token)])
async def run_check(req: CheckRunRequest) -> dict[str, object]:
    reader, writer = await asyncio.open_unix_connection(SOCK_PATH)
    try:
        payload = json.dumps({"command": req.command, "timeout": req.timeout, "workdir": req.workdir}) + "\n"
        writer.write(payload.encode("utf-8"))
        await writer.drain()
        raw = await asyncio.wait_for(reader.readline(), timeout=min(req.timeout, 300) + 10)
        if not raw:
            return {"status": "failed", "returncode": -1, "output": "Worker closed connection"}
        return json.loads(raw.decode("utf-8"))
    finally:
        writer.close()
