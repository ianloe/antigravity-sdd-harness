import os
import subprocess
import time
from pathlib import Path

SOCK_PATH = Path("/run/agent/agy.sock")


def _drop_to(uid: int, gid: int):
    def _fn() -> None:
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    return _fn


def main() -> None:
    # Spawn agy_worker as UID 1000 (agent), GID 1000 (agent) with NO RUNNER_TOKEN
    worker_env = {
        k: v
        for k, v in os.environ.items()
        if k != "RUNNER_TOKEN"
    }
    worker_env["HOME"] = "/home/agent"
    worker_env["USER"] = "agent"

    subprocess.Popen(
        ["python3", "/app/agy_worker.py"],
        env=worker_env,
        preexec_fn=_drop_to(1000, 1001),
    )

    # Drop runner HTTP server to UID 1001 (runner), GID 1001 (runner)
    os.setgroups([])
    os.setgid(1001)
    os.setuid(1001)

    for _ in range(50):
        if SOCK_PATH.exists():
            break
        time.sleep(0.1)

    os.execvp("uvicorn", ["uvicorn", "runner:app", "--host", "0.0.0.0", "--port", "8090", "--app-dir", "/app"])


if __name__ == "__main__":
    main()
