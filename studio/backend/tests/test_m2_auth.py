import sqlite3
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient

from app import auth, db, main


def test_m2_rejects_example_and_weak_passwords():
    for bad in ("", "specstudio", "specstudio-dev-password", "short", "changeme12345", "aaaaaaaaaaaa"):
        with pytest.raises(RuntimeError):
            auth.validate_studio_password(bad)
    assert auth.validate_studio_password("X9!kL2#mP8$qR5vW") == "X9!kL2#mP8$qR5vW"


def test_m2_hashed_tokens_expiry_rate_limit_and_logout(tmp_path, monkeypatch):
    db_file = tmp_path / "studio.db"
    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    monkeypatch.setattr(auth, "STUDIO_PASSWORD", "StrongPassw0rd!99")
    auth._LOGIN_FAILURES.clear()
    db.init_db()
    client = TestClient(main.app)

    # 1. Login succeeds and stores ONLY token hash, never raw token
    r_ok = client.post("/api/auth/login", json={"password": "StrongPassw0rd!99"})
    assert r_ok.status_code == 200
    raw_token = r_ok.json()["token"]

    conn = sqlite3.connect(str(db_file))
    rows = conn.execute("SELECT token FROM auth_tokens").fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][0] != raw_token

    # 2. Sign-out revokes token
    r_out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {raw_token}"})
    assert r_out.status_code == 200
    r_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {raw_token}"})
    assert r_me.status_code == 401

    # 3. Expired token is rejected
    t2 = auth.create_session_token()
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    conn = sqlite3.connect(str(db_file))
    conn.execute("UPDATE auth_tokens SET expires_at = ?", (past,))
    conn.commit()
    conn.close()
    assert db.token_exists(t2) is False

    # 4. Repeated failed logins trigger 429 rate-limit with Retry-After
    statuses = []
    for _ in range(7):
        resp = client.post("/api/auth/login", json={"password": "wrong-password"})
        statuses.append(resp.status_code)
    assert 429 in statuses
