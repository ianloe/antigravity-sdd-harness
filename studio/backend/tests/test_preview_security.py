import asyncio
from pathlib import Path
from app import app_runner


def test_h5_preview_delegates_and_requires_explicit_target(monkeypatch, tmp_path: Path):
    """H5: Studio must delegate preview to isolated container and never default to workspace root."""
    assert hasattr(app_runner, "PREVIEW_SOCK"), "app_runner.PREVIEW_SOCK must be defined"

    async def fail_local(*args, **kwargs):
        raise AssertionError("Local subprocess execution inside studio is forbidden for H5")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fail_local)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", fail_local)

    runner = app_runner.AppPreviewRunner(tmp_path, port=8095)
    # Starting with empty command and empty root_dir must fail (never serve workspace root)
    try:
        asyncio.run(runner.start(command="", root_dir=""))
        assert False, "Expected ValueError when neither command nor root_dir is provided"
    except ValueError as exc:
        assert "build folder" in str(exc).lower() or "command" in str(exc).lower()
