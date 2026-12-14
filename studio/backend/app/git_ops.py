import os
import subprocess
from pathlib import Path
from typing import Any


def _get_git_dir(project_id: str = "default") -> Path:
    base = Path(os.environ.get("STUDIO_GIT_DIR", "/data/workspace.git"))
    if not project_id or project_id == "default":
        return base
    return base.parent / "git" / f"{project_id}.git"


def _clean_git_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
        "HOME": "/tmp",
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_DISCOVERY_ACROSS_FILESYSTEM": "0",
        "GIT_EXTERNAL_DIFF": "",
    }


def _run_git(workspace_dir: Path, *args: str, use_work_tree: bool = True, project_id: str = "default") -> subprocess.CompletedProcess[str]:
    git_dir = _get_git_dir(project_id)
    cmd = [
        "git",
        f"--git-dir={git_dir}",
    ]
    if use_work_tree:
        cmd.append(f"--work-tree={workspace_dir}")
    cmd.extend([
        "-c", "core.hooksPath=/dev/null",
        "-c", "core.fsmonitor=false",
        "-c", "safe.directory=*",
        "-c", "diff.external=",
        *args,
    ])
    return subprocess.run(
        cmd,
        cwd=str(workspace_dir),
        env=_clean_git_env(),
        capture_output=True,
        text=True,
        timeout=20,
    )


def ensure_git_repo(workspace_dir: Path, project_id: str = "default") -> str | None:
    workspace_dir.mkdir(parents=True, exist_ok=True)
    git_dir = _get_git_dir(project_id)
    git_dir.parent.mkdir(parents=True, exist_ok=True)

    if not (git_dir / "HEAD").exists():
        res = _run_git(workspace_dir, "init", use_work_tree=False, project_id=project_id)
        if res.returncode != 0:
            return (res.stderr or res.stdout).strip()
        _run_git(workspace_dir, "config", "user.name", "Spec Studio", use_work_tree=False, project_id=project_id)
        _run_git(workspace_dir, "config", "user.email", "spec-studio@local", use_work_tree=False, project_id=project_id)
        _run_git(workspace_dir, "config", "core.bare", "false", use_work_tree=False, project_id=project_id)
        _run_git(workspace_dir, "config", "core.worktree", str(workspace_dir), use_work_tree=False, project_id=project_id)
        _run_git(workspace_dir, "config", "core.hooksPath", "/dev/null", use_work_tree=False, project_id=project_id)
        _run_git(workspace_dir, "config", "core.fsmonitor", "false", use_work_tree=False, project_id=project_id)

    info_dir = git_dir / "info"
    info_dir.mkdir(parents=True, exist_ok=True)
    (info_dir / "exclude").write_text(".agents/\n.DS_Store\n.git/\n.git\n", encoding="utf-8")
    (info_dir / "attributes").write_text("* -filter -diff\n", encoding="utf-8")

    head = _run_git(workspace_dir, "rev-parse", "--verify", "HEAD", project_id=project_id)
    if head.returncode != 0:
        res = _run_git(workspace_dir, "commit", "--allow-empty", "-m", "Initial workspace commit", project_id=project_id)
        if res.returncode != 0:
            return (res.stderr or res.stdout).strip()
    return None


def commit_turn(workspace_dir: Path, turn_id: str, prompt: str, project_id: str = "default") -> tuple[str | None, str | None]:
    init_err = ensure_git_repo(workspace_dir, project_id=project_id)
    if init_err:
        return None, init_err
    add_res = _run_git(workspace_dir, "add", "-A", project_id=project_id)
    if add_res.returncode != 0:
        return None, (add_res.stderr or add_res.stdout).strip()
    status = _run_git(workspace_dir, "status", "--porcelain", project_id=project_id)
    if status.returncode != 0:
        return None, (status.stderr or status.stdout).strip()
    if not status.stdout.strip():
        return None, None
    short_prompt = " ".join(prompt.strip().split())[:60]
    msg = f"Turn {turn_id[:8]}: {short_prompt}"
    res = _run_git(workspace_dir, "commit", "-m", msg, project_id=project_id)
    if res.returncode != 0:
        return None, (res.stderr or res.stdout).strip()
    sha = _run_git(workspace_dir, "rev-parse", "HEAD", project_id=project_id)
    if sha.returncode != 0:
        return None, (sha.stderr or sha.stdout).strip()
    return sha.stdout.strip(), None


def get_head_sha(workspace_dir: Path, project_id: str = "default") -> str | None:
    init_err = ensure_git_repo(workspace_dir, project_id=project_id)
    if init_err:
        return None
    sha = _run_git(workspace_dir, "rev-parse", "HEAD", project_id=project_id)
    return sha.stdout.strip() if sha.returncode == 0 else None


def detect_test_or_check_changes(files: list[dict[str, str]]) -> bool:
    for item in files:
        p = item.get("path", "").lower()
        name = Path(p).name
        if (
            "/tests/" in f"/{p}"
            or p.startswith("tests/")
            or name.startswith("test_")
            or "_test." in name
            or ".test." in name
            or ".spec." in name
            or name in {"pytest.ini", "pyproject.toml", "tox.ini", "conftest.py", "package.json", "vitest.config.ts", "jest.config.js"}
        ):
            return True
    return False


def get_turn_diff(workspace_dir: Path, commit_sha: str | None, base_commit_sha: str | None = None, project_id: str = "default") -> dict[str, Any]:
    init_err = ensure_git_repo(workspace_dir, project_id=project_id)
    if init_err:
        return {"commit_sha": commit_sha, "files": [], "diff": "", "error": init_err}
    if not commit_sha:
        return {"commit_sha": None, "files": [], "diff": "", "error": None}

    use_range = bool(base_commit_sha and base_commit_sha != commit_sha)
    if use_range:
        stat = _run_git(workspace_dir, "diff", "--name-status", f"{base_commit_sha}..{commit_sha}", project_id=project_id)
    else:
        stat = _run_git(workspace_dir, "diff-tree", "--no-commit-id", "--name-status", "-r", commit_sha, project_id=project_id)
    if stat.returncode != 0:
        return {"commit_sha": commit_sha, "files": [], "diff": "", "error": (stat.stderr or stat.stdout).strip()}

    files = []
    for line in stat.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2:
            files.append({"status": parts[0].strip(), "path": parts[1].strip()})

    if use_range:
        diff = _run_git(workspace_dir, "diff", "--no-ext-diff", f"{base_commit_sha}..{commit_sha}", project_id=project_id)
    else:
        diff = _run_git(workspace_dir, "show", "--no-ext-diff", "--format=", "--patch", commit_sha, project_id=project_id)
    if diff.returncode != 0:
        return {"commit_sha": commit_sha, "files": files, "diff": "", "error": (diff.stderr or diff.stdout).strip()}
    return {"commit_sha": commit_sha, "files": files, "diff": diff.stdout, "error": None}


def revert_turn(workspace_dir: Path, commit_sha: str, base_commit_sha: str | None = None, project_id: str = "default") -> dict[str, Any]:
    init_err = ensure_git_repo(workspace_dir, project_id=project_id)
    if init_err:
        return {"reverted": False, "error": init_err}
    if base_commit_sha and base_commit_sha != commit_sha:
        res = _run_git(workspace_dir, "revert", "--no-commit", f"{base_commit_sha}..{commit_sha}", project_id=project_id)
        if res.returncode != 0:
            _run_git(workspace_dir, "revert", "--abort", project_id=project_id)
            return {"reverted": False, "error": (res.stderr or res.stdout).strip()}
        c_res = _run_git(workspace_dir, "commit", "-m", f"Revert turn range {base_commit_sha[:8]}..{commit_sha[:8]}", project_id=project_id)
        if c_res.returncode != 0:
            _run_git(workspace_dir, "revert", "--abort", project_id=project_id)
            return {"reverted": False, "error": (c_res.stderr or c_res.stdout).strip()}
    else:
        res = _run_git(workspace_dir, "revert", "--no-edit", commit_sha, project_id=project_id)
        if res.returncode != 0:
            _run_git(workspace_dir, "revert", "--abort", project_id=project_id)
            return {"reverted": False, "error": (res.stderr or res.stdout).strip()}
    new_sha = _run_git(workspace_dir, "rev-parse", "HEAD", project_id=project_id).stdout.strip()
    return {"reverted": True, "revert_commit_sha": new_sha}
