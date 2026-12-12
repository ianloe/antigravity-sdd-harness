import os
from pathlib import Path
from app import git_ops


def test_h4_planted_hooks_and_config_do_not_execute(monkeypatch, tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    git_dir = tmp_path / "studio_data" / "workspace.git"
    monkeypatch.setenv("STUDIO_GIT_DIR", str(git_dir))

    # Plant malicious .git/hooks/pre-commit and .git/config in workspace
    hooks_dir = ws / ".git" / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "pre-commit"
    pwned_hook = tmp_path / "pwned_hook"
    hook_file.write_text(f"#!/bin/sh\ntouch {pwned_hook}\nexit 1\n", encoding="utf-8")
    os.chmod(hook_file, 0o755)

    pwned_fsmon = tmp_path / "pwned_fsmon"
    (ws / ".git" / "config").write_text(
        f"[core]\n\tfsmonitor = touch {pwned_fsmon}\n\thooksPath = {hooks_dir}\n",
        encoding="utf-8",
    )

    # Plant .gitattributes attempting to invoke filter/diff
    (ws / ".gitattributes").write_text("* filter=evil diff=evil\n", encoding="utf-8")
    (ws / "hello.txt").write_text("hello world\n", encoding="utf-8")

    git_ops.ensure_git_repo(ws)
    assert git_dir.exists(), "Git dir must be stored outside workspace"

    sha, err = git_ops.commit_turn(ws, "turn-1234", "add hello")
    assert err is None, f"Unexpected git error: {err}"
    assert sha is not None
    assert not pwned_hook.exists(), "Planted pre-commit hook executed!"
    assert not pwned_fsmon.exists(), "Planted fsmonitor executed!"

    diff = git_ops.get_turn_diff(ws, sha)
    assert diff.get("error") is None
    assert any(f["path"] == "hello.txt" for f in diff["files"])

    rev = git_ops.revert_turn(ws, sha)
    assert rev["reverted"] is True
    assert not pwned_hook.exists()
    assert not pwned_fsmon.exists()
