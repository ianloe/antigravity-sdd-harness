from pathlib import Path
from app import compiler


def test_m3_h3_hook_sends_per_turn_token_to_loopback(tmp_path: Path):
    """M3/H3: pre_tool_hook.py must call 127.0.0.1:8092/internal/hook-approval with X-Hook-Token."""
    compiler.write_hooks_config(tmp_path)
    hook_src = (tmp_path / "pre_tool_hook.py").read_text(encoding="utf-8")
    assert "127.0.0.1:8092/internal/hook-approval" in hook_src
    assert "X-Hook-Token" in hook_src
    assert "SPEC_STUDIO_HOOK_TOKEN" in hook_src
