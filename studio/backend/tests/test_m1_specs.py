import sqlite3
import pytest
from fastapi.testclient import TestClient

from app import auth, compiler, db, main


def _setup_test_app(tmp_path, monkeypatch):
    db_file = tmp_path / "studio.db"
    agents_dir = tmp_path / "generated_agents"
    agents_dir.mkdir()
    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    monkeypatch.setattr(main, "GENERATED_AGENTS_DIR", agents_dir)
    monkeypatch.setattr(main, "RUNNER_TOKEN", "a" * 32)
    monkeypatch.setenv("CHECKER_TOKEN", "b" * 32)
    monkeypatch.setattr(auth, "STUDIO_PASSWORD", "test-password-12345")
    db.init_db()
    token = auth.create_session_token()
    return db_file, agents_dir, {"Authorization": f"Bearer {token}"}


def test_m1_rejects_bad_id_and_newlines(tmp_path, monkeypatch):
    _, _, headers = _setup_test_app(tmp_path, monkeypatch)
    client = TestClient(main.app)

    # Bad ID with slash must return 422
    r1 = client.post(
        "/api/specs",
        headers=headers,
        json={"id": "a/b", "title": "Bad", "requirements": [], "checks": []},
    )
    assert r1.status_code == 422

    # Newlines in title, description, globs must return 422
    for field in ("title", "description", "globs"):
        payload = {"id": "valid-id", "title": "Ok", "description": "Ok", "globs": "*.py"}
        payload[field] = "line1\nline2"
        r = client.post("/api/specs", headers=headers, json=payload)
        assert r.status_code == 422, f"Expected 422 for newline in {field}"

    # Import with bad ID in frontmatter/filename must return 422
    r_imp = client.post(
        "/api/specs/import",
        headers=headers,
        json={"files": [{"filename": "bad.md", "content": "---\nid: a/b\ntitle: Bad\n---\n"}]},
    )
    assert r_imp.status_code == 422


def test_m1_quarantines_invalid_stored_specs_on_startup(tmp_path, monkeypatch):
    db_file = tmp_path / "studio.db"
    agents_dir = tmp_path / "generated_agents"
    agents_dir.mkdir()
    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    db.init_db()

    # Inject an invalid spec directly into SQLite (e.g. legacy "a/b" id)
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        INSERT INTO specs (id, title, version, description, mode, globs, priority, enabled, requirements_json, checks_json, updated_at)
        VALUES ('a/b', 'Corrupt Spec', '1.0.0', '', 'always', '', 100, 1, '[]', '[]', '2026-01-01T00:00:00Z')
        """
    )
    conn.commit()
    conn.close()

    # Re-running init_db + write_compiled_rules must NOT crash and must quarantine 'a/b'
    db.init_db()
    specs = db.list_specs()
    assert all(s["id"] != "a/b" for s in specs)
    quarantined = db.list_quarantined_specs()
    assert any(q["id"] == "a/b" for q in quarantined)
    compiler.write_compiled_rules(specs, agents_dir)


def test_m1_import_requires_overwrite_confirmation(tmp_path, monkeypatch):
    _, _, headers = _setup_test_app(tmp_path, monkeypatch)
    client = TestClient(main.app)

    md = "---\nid: security-baseline\ntitle: Overwritten Title\n---\n"
    r1 = client.post(
        "/api/specs/import",
        headers=headers,
        json={"files": [{"filename": "security-baseline.md", "content": md}]},
    )
    assert r1.status_code == 409

    r2 = client.post(
        "/api/specs/import",
        headers=headers,
        json={
            "files": [{"filename": "security-baseline.md", "content": md}],
            "confirm_overwrite": True,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["imported"][0]["title"] == "Overwritten Title"
