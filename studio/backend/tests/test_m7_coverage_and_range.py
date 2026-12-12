import asyncio
from pathlib import Path
from app import checks, compiler, db, git_ops


def test_m7_only_covered_requirements_pass():
    specs = [
        {
            "id": "demo",
            "title": "Demo",
            "enabled": True,
            "requirements": [
                {"id": "REQ-1", "level": "MUST", "text": "First", "verify": ""},
                {"id": "REQ-2", "level": "MUST", "text": "Second", "verify": ""},
            ],
            "checks": [
                {"name": "unit", "command": "echo ok", "timeout": 10, "covers": ["REQ-1"]},
            ],
        }
    ]
    # Simulate approved check passing via monkeypatch-free direct evaluation of run_single_check?
    # Better: monkeypatch run_single_check to return passed
    orig = checks.run_single_check

    async def fake_run(ws, sid, cname, cmd, timeout):
        return {
            "spec_id": sid,
            "check_name": cname,
            "command": cmd,
            "status": "passed",
            "returncode": 0,
            "output": "ok",
        }

    checks.run_single_check = fake_run
    try:
        res = asyncio.run(
            checks.evaluate_active_checks(Path("/tmp"), specs, {("demo", "unit"): "echo ok"})
        )
    finally:
        checks.run_single_check = orig

    by_id = {r["requirement_id"]: r["status"] for r in res["requirements"]}
    assert by_id["REQ-1"] == "passed"
    assert by_id["REQ-2"] == "unverified"


def test_m7_markdown_roundtrip_preserves_covers():
    spec = {
        "id": "demo",
        "title": "Demo",
        "version": "1.0.0",
        "description": "",
        "mode": "always",
        "globs": "",
        "priority": 100,
        "enabled": True,
        "requirements": [{"id": "REQ-1", "level": "MUST", "text": "First", "verify": ""}],
        "checks": [{"name": "unit", "command": "pytest", "timeout": 30, "covers": ["REQ-1"]}],
    }
    md = compiler.spec_to_markdown(spec)
    parsed = compiler.markdown_to_spec(md, fallback_id="demo")
    assert parsed["checks"][0]["covers"] == ["REQ-1"]


def test_m7_range_diff_and_revert_for_repaired_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_GIT_DIR", str(tmp_path / "workspace.git"))
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "app.py").write_text("v0\n", encoding="utf-8")
    git_ops.ensure_git_repo(ws)
    git_ops.commit_turn(ws, "turn0", "baseline")

    base_sha = git_ops.get_head_sha(ws)
    assert base_sha

    # Turn 1 initial edit
    (ws / "app.py").write_text("v1\n", encoding="utf-8")
    (ws / "test_app.py").write_text("assert True\n", encoding="utf-8")
    sha1, err1 = git_ops.commit_turn(ws, "turn1", "initial")
    assert not err1 and sha1

    # Repair round edit
    (ws / "app.py").write_text("v2\n", encoding="utf-8")
    sha2, err2 = git_ops.commit_turn(ws, "turn1-r1", "repair")
    assert not err2 and sha2

    diff_res = git_ops.get_turn_diff(ws, sha2, base_commit_sha=base_sha)
    paths = {f["path"] for f in diff_res["files"]}
    assert "app.py" in paths and "test_app.py" in paths
    assert git_ops.detect_test_or_check_changes(diff_res["files"]) is True

    rev = git_ops.revert_turn(ws, sha2, base_commit_sha=base_sha)
    assert rev["reverted"] is True
    assert (ws / "app.py").read_text(encoding="utf-8") == "v0\n"
    assert not (ws / "test_app.py").exists()
