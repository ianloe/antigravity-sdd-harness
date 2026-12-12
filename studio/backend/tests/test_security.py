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


def test_h2_invert_hook_logic_and_fail_closed(tmp_path: Path):
    """H2: Deny unknown tools, default-ASK for commands, strict arg allowlist, fail-closed on bad input."""
    compiler.write_hooks_config(tmp_path)
    hook = tmp_path / "pre_tool_hook.py"

    # Unknown tool must be denied
    unk = _run_hook(hook, {"toolCall": {"name": "totally_unknown_tool", "args": {}}})
    assert unk["decision"] == "deny"

    # Dangerous / sneaky commands must NEVER be auto-approved
    for cmd in [
        "rm -fr .",
        "git -C . push",
        "env",
        "cat ~/.gemini/*",
        "git status && rm -rf .",
        "pytest $(whoami)",
        "ls > out.txt",
        "ls ~/.gemini/*",
    ]:
        r = _run_hook(hook, {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}})
        assert r["decision"] != "auto_approve", f"Command should NOT be auto-approved: {cmd}"

    # Bad JSON input must fail closed with deny
    bad = subprocess.run(
        ["python3", str(hook)],
        input="not-json",
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert bad.returncode == 0
    assert json.loads(bad.stdout)["decision"] == "deny"


def test_m6_tool_names_and_arg_keys(tmp_path):
    """M6: Verified agy 1.5.29 tool names and all path arg keys are checked; unlisted denied."""
    compiler.write_hooks_config(tmp_path)
    hook = tmp_path / "pre_tool_hook.py"

    # Verified agy 1.5.29 file tools with outside paths must be denied
    for tool_name, args in [
        ("read_file", {"Path": "/etc/passwd"}),
        ("write_file", {"Path": "/tmp/m6_outside.txt", "Content": "x"}),
        ("edit_file", {"Path": "/tmp/m6_outside.txt", "Target": "a", "Replacement": "b"}),
        ("view_file", {"AbsolutePath": "/etc/passwd"}),
        ("write_to_file", {"TargetFile": "/tmp/m6_outside.txt"}),
        ("read_file", {"FilePath": "/etc/passwd"}),
    ]:
        res = _run_hook(hook, {"toolCall": {"name": tool_name, "args": args}})
        assert res["decision"] == "deny", f"Expected deny for {tool_name} {args}, got {res}"

    # Unlisted tools (even in agy init.tools, e.g. notebook_edit) must be denied
    unlisted = _run_hook(hook, {"toolCall": {"name": "notebook_edit", "args": {"Path": "/workspace/a.ipynb"}}})
    assert unlisted["decision"] == "deny"
