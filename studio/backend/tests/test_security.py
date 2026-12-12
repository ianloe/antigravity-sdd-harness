import json
import subprocess
from pathlib import Path
from app import compiler


def _run_hook(hook_path: Path, payload: dict) -> dict:
    proc = subprocess.run(
        ["python3", str(hook_path)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_pre_tool_hook_blocks_traversal_and_secrets(tmp_path: Path):
    compiler.write_hooks_config(tmp_path)
    hook = tmp_path / "pre_tool_hook.py"

    # Path traversal via ..
    res = _run_hook(hook, {"toolCall": {"name": "view_file", "args": {"Path": "/workspace/../etc/passwd"}}})
    assert res["decision"] == "deny"

    res2 = _run_hook(hook, {"toolCall": {"name": "list_dir", "args": {"DirectoryPath": "../../etc"}}})
    assert res2["decision"] == "deny"

    # Tilde / .gemini / env / proc leaks in run_command
    for cmd in [
        "cat ~/.gemini/antigravity-cli/settings.json",
        "printenv",
        "cat /proc/1/environ",
        "echo $RUNNER_TOKEN",
        "rm -rf /workspace",
    ]:
        r = _run_hook(hook, {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}})
        assert r["decision"] == "deny", f"Expected deny for {cmd}, got {r}"

    # Valid workspace path & safe command allowed
    ok_file = _run_hook(hook, {"toolCall": {"name": "view_file", "args": {"Path": "/workspace/main.py"}}})
    assert ok_file["decision"] == "allow"

    ok_cmd = _run_hook(hook, {"toolCall": {"name": "run_command", "args": {"CommandLine": "pytest -q"}}})
    assert ok_cmd["decision"] == "auto_approve"
