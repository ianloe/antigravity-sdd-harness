import os
import subprocess
import time
from pathlib import Path

RUN_DIR = Path("/run/checker")
SOCK_PATH = RUN_DIR / "exec.sock"


def _drop_to(uid: int, gid: int):
    def _fn() -> None:
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    return _fn


def main() -> None:
    # Spawn worker as UID 1002 (checker-exec), GID 1001 (checker-svc) with NO secrets
    worker_env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "WORKSPACE_DIR": os.environ.get("WORKSPACE_DIR", "/workspace"),
        "LANG": "C.UTF-8",
    }
    subprocess.Popen(
        ["python3", "/app/worker.py"],
        env=worker_env,
        preexec_fn=_drop_to(1002, 1001),
    )

    # Drop HTTP server to UID 1001 (checker-svc), GID 1001
    os.setgroups([])
    os.setgid(1001)
    os.setuid(1001)

    for _ in range(50):
        if SOCK_PATH.exists():
            break
        time.sleep(0.1)

    os.execvp("uvicorn", ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8091", "--app-dir", "/app"])


if __name__ == "__main__":
    main()
