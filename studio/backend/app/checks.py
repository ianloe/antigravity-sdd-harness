import os
from pathlib import Path
from typing import Any

import httpx

CHECKER_URL = os.environ.get("CHECKER_URL", "http://checker:8091")
CHECKER_TOKEN = os.environ.get("CHECKER_TOKEN", "")


def clean_check_env() -> dict[str, str]:
    """Return a minimal environment with NO credentials or secrets."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": "/tmp",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


async def run_single_check(
    workspace_dir: Path,
    spec_id: str,
    check_name: str,
    command: str,
    timeout: int = 60,
    workdir: str = ".",
) -> dict[str, Any]:
    """Run an approved check command in the isolated checker container."""
    try:
        async with httpx.AsyncClient(timeout=max(10.0, float(timeout) + 15.0)) as client:
            resp = await client.post(
                f"{CHECKER_URL.rstrip('/')}/run",
                headers={"X-Checker-Token": CHECKER_TOKEN},
                json={"command": command, "timeout": timeout, "workdir": workdir},
            )
            if resp.status_code != 200:
                return {
                    "spec_id": spec_id,
                    "check_name": check_name,
                    "command": command,
                    "status": "failed",
                    "returncode": -1,
                    "output": f"Checker error {resp.status_code}",
                }
            data = resp.json()
            return {
                "spec_id": spec_id,
                "check_name": check_name,
                "command": command,
                "status": data.get("status", "failed"),
                "returncode": data.get("returncode", -1),
                "output": data.get("output", ""),
            }
    except Exception as exc:
        return {
            "spec_id": spec_id,
            "check_name": check_name,
            "command": command,
            "status": "failed",
            "returncode": -1,
            "output": str(exc),
        }


async def evaluate_active_checks(
    workspace_dir: Path,
    specs: list[dict[str, Any]],
    approved_map: dict[tuple[str, str], str],
    workdir: str = ".",
) -> dict[str, Any]:
    """Run approved checks for enabled specs; unapproved/missing checks stay unverified."""
    check_results: list[dict[str, Any]] = []
    requirement_statuses: list[dict[str, Any]] = []

    for spec in specs:
        if not spec.get("enabled"):
            continue
        sid = spec["id"]
        spec_checks = spec.get("checks", [])
        spec_check_outcomes: list[dict[str, Any]] = []

        for chk in spec_checks:
            cname = chk.get("name", "check")
            cmd = chk.get("command", "").strip()
            timeout = int(chk.get("timeout", 60))
            if not cmd:
                continue
            approved_cmd = approved_map.get((sid, cname))
            if approved_cmd != cmd:
                res = {
                    "spec_id": sid,
                    "check_name": cname,
                    "command": cmd,
                    "status": "unverified",
                    "approved": False,
                    "returncode": None,
                    "output": "Waiting for exact command approval before execution.",
                }
            else:
                if workdir and workdir != ".":
                    res = await run_single_check(workspace_dir, sid, cname, cmd, timeout, workdir=workdir)
                else:
                    res = await run_single_check(workspace_dir, sid, cname, cmd, timeout)
                res["approved"] = True
            res["covers"] = [str(c).strip() for c in chk.get("covers", []) if str(c).strip()]
            check_results.append(res)
            spec_check_outcomes.append(res)

        # Map requirements: only checks explicitly listing req id in `covers` can verify it
        for req in spec.get("requirements", []):
            rid = req.get("id", "")
            covering = [c for c in spec_check_outcomes if rid and rid in c.get("covers", [])]
            if not covering:
                req_status = "unverified"
                log = "No check command covers this requirement."
            elif any(c["status"] == "failed" for c in covering):
                req_status = "failed"
                failed = [c for c in covering if c["status"] == "failed"]
                log = "\n".join(f"[{c['check_name']}] {c['output']}" for c in failed)
            elif any(c["status"] == "unverified" for c in covering):
                req_status = "unverified"
                log = "One or more covering check commands await exact approval."
            else:
                req_status = "passed"
                log = "\n".join(f"[{c['check_name']}] {c['output']}" for c in covering)

            requirement_statuses.append(
                {
                    "spec_id": sid,
                    "requirement_id": rid,
                    "level": req.get("level", "MUST"),
                    "text": req.get("text", ""),
                    "status": req_status,
                    "log": log,
                }
            )

    has_failures = any(c["status"] == "failed" for c in check_results)
    return {
        "checks": check_results,
        "requirements": requirement_statuses,
        "has_failures": has_failures,
    }


def build_repair_prompt(evaluation: dict[str, Any], round_num: int) -> str:
    failed_checks = [c for c in evaluation["checks"] if c["status"] == "failed"]
    failed_reqs = [r for r in evaluation["requirements"] if r["status"] == "failed"]
    lines = [
        f"Automated check verification failed (repair round {round_num}/3). Fix the issues below:",
        "",
    ]
    for c in failed_checks:
        req_ids = [r["requirement_id"] for r in failed_reqs if r["spec_id"] == c["spec_id"]]
        req_str = ", ".join(req_ids) if req_ids else "all"
        lines.append(f"- Spec `{c['spec_id']}` (requirements: {req_str}), check `{c['check_name']}` (`{c['command']}`):")
        lines.append(f"```\n{c['output'][-2000:]}\n```")
    return "\n".join(lines)
