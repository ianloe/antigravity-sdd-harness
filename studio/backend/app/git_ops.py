import subprocess
from pathlib import Path
from typing import Any


def _run_git(workspace_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(workspace_dir),
        capture_output=True,
        text=True,
        timeout=20,
    )


def ensure_git_repo(workspace_dir: Path) -> None:
    workspace_dir.mkdir(parents=True, exist_ok=True)
    if not (workspace_dir / ".git").exists():
        _run_git(workspace_dir, "init")
        _run_git(workspace_dir, "config", "user.name", "Spec Studio")
        _run_git(workspace_dir, "config", "user.email", "spec-studio@local")

    gitignore = workspace_dir / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".agents/\n.DS_Store\n", encoding="utf-8")
    else:
        content = gitignore.read_text(encoding="utf-8")
        additions = [p for p in (".agents/", ".DS_Store") if p not in content]
        if additions:
            with gitignore.open("a", encoding="utf-8") as f:
                f.write("\n" + "\n".join(additions) + "\n")

    head = _run_git(workspace_dir, "rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        _run_git(workspace_dir, "add", "-A")
        _run_git(workspace_dir, "commit", "--allow-empty", "-m", "Initial workspace commit")


def commit_turn(workspace_dir: Path, turn_id: str, prompt: str) -> str | None:
    ensure_git_repo(workspace_dir)
    _run_git(workspace_dir, "add", "-A")
    status = _run_git(workspace_dir, "status", "--porcelain")
    if not status.stdout.strip():
        return None
    short_prompt = " ".join(prompt.strip().split())[:60]
    msg = f"Turn {turn_id[:8]}: {short_prompt}"
    res = _run_git(workspace_dir, "commit", "-m", msg)
    if res.returncode != 0:
        return None
    sha = _run_git(workspace_dir, "rev-parse", "HEAD")
    return sha.stdout.strip() if sha.returncode == 0 else None


def get_turn_diff(workspace_dir: Path, commit_sha: str | None) -> dict[str, Any]:
    ensure_git_repo(workspace_dir)
    if not commit_sha:
        return {"commit_sha": None, "files": [], "diff": ""}

    stat = _run_git(workspace_dir, "diff-tree", "--no-commit-id", "--name-status", "-r", commit_sha)
    files = []
    for line in stat.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2:
            files.append({"status": parts[0].strip(), "path": parts[1].strip()})

    diff = _run_git(workspace_dir, "show", "--format=", "--patch", commit_sha)
    return {"commit_sha": commit_sha, "files": files, "diff": diff.stdout}


def revert_turn(workspace_dir: Path, commit_sha: str) -> dict[str, Any]:
    ensure_git_repo(workspace_dir)
    res = _run_git(workspace_dir, "revert", "--no-edit", commit_sha)
    if res.returncode != 0:
        _run_git(workspace_dir, "revert", "--abort")
        return {"reverted": False, "error": (res.stderr or res.stdout).strip()}
    new_sha = _run_git(workspace_dir, "rev-parse", "HEAD").stdout.strip()
    return {"reverted": True, "revert_commit_sha": new_sha}
