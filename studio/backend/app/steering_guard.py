import difflib
import hashlib
import os
from pathlib import Path
from typing import Any

STEERING_FILENAMES = {"agents.md", "gemini.md"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
MAX_PREVIEW_BYTES = 16_384


def _is_steering_file(rel_parts: tuple[str, ...]) -> bool:
    if not rel_parts:
        return False
    # Ignore root /workspace/.agents (managed read-only mount)
    if rel_parts[0] == ".agents":
        return False
    if any(part.lower() == ".agents" for part in rel_parts):
        return True
    return rel_parts[-1].lower() in STEERING_FILENAMES


def scan_steering_files(workspace: Path) -> dict[str, dict[str, str]]:
    """Scan workspace for AGENTS.md, GEMINI.md, and nested .agents files."""
    if not workspace.exists():
        return {}
    found: dict[str, dict[str, str]] = {}
    for root, dirs, files in os.walk(workspace):
        rel_root = Path(root).relative_to(workspace)
        # Prune irrelevant dirs and root .agents mount
        pruned: list[str] = []
        for d in dirs:
            if d in SKIP_DIRS:
                continue
            if rel_root == Path(".") and d == ".agents":
                continue
            pruned.append(d)
        dirs[:] = sorted(pruned)

        for fname in sorted(files):
            fpath = Path(root) / fname
            rel = fpath.relative_to(workspace)
            if not _is_steering_file(rel.parts):
                continue
            try:
                raw = fpath.read_bytes()
            except OSError:
                continue
            digest = hashlib.sha256(raw).hexdigest()
            text = raw[:MAX_PREVIEW_BYTES].decode("utf-8", errors="replace")
            found[rel.as_posix()] = {"sha256": digest, "content": text}
    return found


def diff_steering_snapshots(
    baseline: dict[str, dict[str, str]],
    current: dict[str, dict[str, str]],
) -> list[dict[str, Any]]:
    """Return list of added/modified/deleted steering files with unified diffs."""
    changes: list[dict[str, Any]] = []
    all_paths = sorted(set(baseline.keys()) | set(current.keys()))
    for path in all_paths:
        old = baseline.get(path)
        new = current.get(path)
        if old and new and old.get("sha256") == new.get("sha256"):
            continue
        status = "added" if not old else ("deleted" if not new else "modified")
        old_lines = (old.get("content", "") if old else "").splitlines(keepends=True)
        new_lines = (new.get("content", "") if new else "").splitlines(keepends=True)
        diff_text = "".join(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )
        changes.append({"path": path, "status": status, "diff": diff_text})
    return changes
