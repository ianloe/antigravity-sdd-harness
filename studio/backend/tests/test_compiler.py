from pathlib import Path
from app import compiler


def test_compile_triggers():
    always = {"id": "a", "title": "A", "mode": "always", "description": "Always desc", "requirements": []}
    glob_s = {"id": "g", "title": "G", "mode": "glob", "globs": "*.py, **/*.py", "description": "Glob desc", "requirements": []}
    demand = {"id": "d", "title": "D", "mode": "on_demand", "description": "On demand desc", "requirements": []}

    assert "trigger: always_on" in compiler.compile_rule_markdown(always)
    g_md = compiler.compile_rule_markdown(glob_s)
    assert "trigger: glob" in g_md and 'globs: "*.py, **/*.py"' in g_md
    d_md = compiler.compile_rule_markdown(demand)
    assert "trigger: model_decision" in d_md and 'description: "On demand desc"' in d_md


def test_house_rule():
    hr = compiler.house_rule_markdown()
    assert "trigger: always_on" in hr
    assert "Cite requirement IDs" in hr
    assert "Stop on prompt conflict" in hr
    assert "Priority resolution" in hr


def test_24kb_limit_and_warnings():
    huge = {
        "id": "huge",
        "title": "Huge Spec",
        "mode": "always",
        "enabled": True,
        "requirements": [{"id": "BIG-1", "level": "MUST", "text": "x" * 30000, "verify": ""}],
    }
    compiled = compiler.compile_rule_markdown(huge)
    assert len(compiled.encode("utf-8")) <= compiler.MAX_RULE_BYTES
    assert "TRUNCATED" in compiled

    analysis = compiler.analyze_specs([huge])
    assert any("24,000 byte limit" in w for w in analysis["warnings"])


def test_duplicate_id_and_conflict_detection():
    s1 = {
        "id": "s1",
        "title": "S1",
        "mode": "always",
        "enabled": True,
        "requirements": [{"id": "DUP-1", "level": "MUST", "text": "Always log database query errors to stdout", "verify": ""}],
    }
    s2 = {
        "id": "s2",
        "title": "S2",
        "mode": "always",
        "enabled": True,
        "requirements": [{"id": "DUP-1", "level": "MUST NOT", "text": "Never log database query errors to stdout", "verify": ""}],
    }
    analysis = compiler.analyze_specs([s1, s2])
    assert any("Duplicate requirement ID 'DUP-1'" in w for w in analysis["warnings"])
    assert any("Potential conflict" in w for w in analysis["warnings"])


def test_markdown_roundtrip():
    spec = {
        "id": "api-rules",
        "title": "API Rules",
        "version": "1.2.0",
        "description": "HTTP API standards",
        "mode": "glob",
        "globs": "*.py",
        "priority": 75,
        "enabled": True,
        "requirements": [
            {"id": "API-1", "level": "MUST", "text": "Return JSON errors.", "verify": "Check 4xx responses."},
        ],
        "checks": [{"name": "pytest", "command": "pytest -q", "timeout": 45}],
    }
    md = compiler.spec_to_markdown(spec)
    parsed = compiler.markdown_to_spec(md)
    assert parsed["id"] == "api-rules"
    assert parsed["mode"] == "glob"
    assert parsed["globs"] == "*.py"
    assert parsed["priority"] == 75
    assert parsed["requirements"][0]["id"] == "API-1"
    assert parsed["requirements"][0]["verify"] == "Check 4xx responses."
    assert parsed["checks"][0]["command"] == "pytest -q"


def test_write_compiled_rules_cleans_stale(tmp_path: Path):
    s1 = {"id": "one", "title": "One", "mode": "always", "enabled": True, "priority": 100, "requirements": []}
    s2 = {"id": "two", "title": "Two", "mode": "always", "enabled": False, "priority": 90, "requirements": []}
    (tmp_path / "rules").mkdir(parents=True)
    (tmp_path / "rules" / "spec-stale.md").write_text("old")

    written = compiler.write_compiled_rules([s1, s2], tmp_path)
    assert "00-house-rule.md" in written
    assert "spec-one.md" in written
    assert "spec-two.md" not in written
    assert not (tmp_path / "rules" / "spec-stale.md").exists()
