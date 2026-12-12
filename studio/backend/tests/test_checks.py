import asyncio
import os
from pathlib import Path
from app import checks


def test_clean_env_has_no_credentials(monkeypatch):
    monkeypatch.setenv("STUDIO_PASSWORD", "super-secret")
    monkeypatch.setenv("RUNNER_TOKEN", "runner-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "api-secret")
    env = checks.clean_check_env()
    assert "STUDIO_PASSWORD" not in env
    assert "RUNNER_TOKEN" not in env
    assert "GEMINI_API_KEY" not in env


def test_unapproved_checks_stay_unverified(monkeypatch, tmp_path: Path):
    class FakeResp:
        status_code = 200
        def json(self):
            return {"status": "passed", "returncode": 0, "output": "OK\n"}

    class FakeClient:
        def __init__(self, *a, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, headers=None, json=None):
            return FakeResp()

    monkeypatch.setattr(checks.httpx, "AsyncClient", FakeClient)

    specs = [
        {
            "id": "s1",
            "enabled": True,
            "requirements": [{"id": "R-1", "level": "MUST", "text": "Pass check"}],
            "checks": [{"name": "c1", "command": "echo OK", "timeout": 10, "covers": ["R-1"]}],
        }
    ]
    # No approval recorded
    res = asyncio.run(checks.evaluate_active_checks(tmp_path, specs, {}))
    assert res["checks"][0]["status"] == "unverified"
    assert res["checks"][0]["approved"] is False
    assert res["requirements"][0]["status"] == "unverified"

    # Changed command invalidates prior approval
    res2 = asyncio.run(checks.evaluate_active_checks(tmp_path, specs, {("s1", "c1"): "echo OLD"}))
    assert res2["checks"][0]["status"] == "unverified"
    assert res2["requirements"][0]["status"] == "unverified"

    # Exact approval runs and passes
    res3 = asyncio.run(checks.evaluate_active_checks(tmp_path, specs, {("s1", "c1"): "echo OK"}))
    assert res3["checks"][0]["status"] == "passed"
    assert res3["requirements"][0]["status"] == "passed"


def test_failed_check_and_repair_prompt(monkeypatch, tmp_path: Path):
    class FakeResp:
        status_code = 200
        def json(self):
            return {"status": "failed", "returncode": 1, "output": "FAIL_REASON\n"}

    class FakeClient:
        def __init__(self, *a, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, headers=None, json=None):
            return FakeResp()

    monkeypatch.setattr(checks.httpx, "AsyncClient", FakeClient)

    specs = [
        {
            "id": "testing",
            "enabled": True,
            "requirements": [{"id": "TEST-1", "level": "MUST", "text": "Tests pass"}],
            "checks": [{"name": "pytest", "command": "echo FAIL_REASON && exit 1", "timeout": 10, "covers": ["TEST-1"]}],
        }
    ]
    res = asyncio.run(checks.evaluate_active_checks(tmp_path, specs, {("testing", "pytest"): "echo FAIL_REASON && exit 1"}))
    assert res["has_failures"] is True
    assert res["requirements"][0]["status"] == "failed"

    prompt = checks.build_repair_prompt(res, 1)
    assert "testing" in prompt
    assert "TEST-1" in prompt
    assert "FAIL_REASON" in prompt


def test_c1_checks_delegate_to_isolated_checker(monkeypatch, tmp_path: Path):
    """C1: Checks must delegate to the remote checker service, never run locally in studio."""
    assert hasattr(checks, "CHECKER_URL"), "checks.CHECKER_URL must be defined"

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("Local subprocess execution inside studio is forbidden for C1")

    monkeypatch.setattr(asyncio, "create_subprocess_shell", fail_if_called)

    class FakeResp:
        status_code = 200
        def json(self):
            return {"status": "passed", "returncode": 0, "output": "ok"}

    class FakeClient:
        def __init__(self, *a, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, headers=None, json=None):
            assert url.endswith("/run")
            assert headers and "X-Checker-Token" in headers
            return FakeResp()

    monkeypatch.setattr(checks.httpx, "AsyncClient", FakeClient)
    res = asyncio.run(checks.run_single_check(tmp_path, "s1", "c1", "echo OK", 10))
    assert res["status"] == "passed"
