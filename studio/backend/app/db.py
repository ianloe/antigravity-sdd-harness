import hashlib
import json
import logging
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import SPEC_ID_RE

logger = logging.getLogger(__name__)
DB_PATH = os.environ.get("DB_PATH", "/data/studio.db")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_conn() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass
    return conn


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS auth_tokens (
                token TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                expires_at TEXT
            );

            CREATE TABLE IF NOT EXISTS specs (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                version TEXT NOT NULL,
                description TEXT NOT NULL,
                mode TEXT NOT NULL,
                globs TEXT NOT NULL,
                priority INTEGER NOT NULL,
                enabled INTEGER NOT NULL,
                requirements_json TEXT NOT NULL,
                checks_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                workdir TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT 'default',
                agy_conversation_id TEXT,
                model TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS turns (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                prompt TEXT NOT NULL,
                mode TEXT NOT NULL,
                model TEXT,
                status TEXT NOT NULL,
                response TEXT NOT NULL,
                events_json TEXT NOT NULL,
                active_specs_json TEXT NOT NULL,
                usage_json TEXT,
                error TEXT,
                commit_sha TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS approved_checks (
                spec_id TEXT NOT NULL,
                check_name TEXT NOT NULL,
                command TEXT NOT NULL,
                approved_at TEXT NOT NULL,
                PRIMARY KEY (spec_id, check_name)
            );

            CREATE TABLE IF NOT EXISTS quarantined_specs (
                id TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                reason TEXT NOT NULL,
                quarantined_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        tcols = [r["name"] for r in conn.execute("PRAGMA table_info(auth_tokens)").fetchall()]
        if "expires_at" not in tcols:
            conn.execute("ALTER TABLE auth_tokens ADD COLUMN expires_at TEXT")
            # Clear legacy unhashed/non-expiring tokens
            conn.execute("DELETE FROM auth_tokens")
            conn.commit()
        scols = [r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
        if "project_id" not in scols:
            conn.execute("ALTER TABLE sessions ADD COLUMN project_id TEXT NOT NULL DEFAULT 'default'")
            conn.commit()
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(turns)").fetchall()]
        if "commit_sha" not in cols:
            conn.execute("ALTER TABLE turns ADD COLUMN commit_sha TEXT")
            conn.commit()
        if "base_commit_sha" not in cols:
            conn.execute("ALTER TABLE turns ADD COLUMN base_commit_sha TEXT")
            conn.commit()
        if "modified_tests" not in cols:
            conn.execute("ALTER TABLE turns ADD COLUMN modified_tests INTEGER NOT NULL DEFAULT 0")
            conn.commit()
        if "attachments_json" not in cols:
            conn.execute("ALTER TABLE turns ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]'")
            conn.commit()
        # Seed default project
        if not conn.execute("SELECT 1 FROM projects WHERE id = 'default'").fetchone():
            now = _now()
            conn.execute(
                "INSERT INTO projects (id, name, workdir, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                ("default", "Workspace Root", ".", now, now),
            )
            conn.commit()
        # M7 migration: ensure every check entry in specs.checks_json has a `covers` list
        for srow in conn.execute("SELECT id, checks_json FROM specs").fetchall():
            try:
                chks = json.loads(srow["checks_json"])
            except Exception:
                continue
            if isinstance(chks, list) and any(isinstance(c, dict) and "covers" not in c for c in chks):
                updated = [{**c, "covers": list(c.get("covers") or [])} if isinstance(c, dict) else c for c in chks]
                conn.execute("UPDATE specs SET checks_json = ? WHERE id = ?", (json.dumps(updated), srow["id"]))
        conn.commit()
        quarantine_invalid_specs(conn)
        seed_starter_specs(conn)
        seed_library_specs(conn)
    finally:
        conn.close()


def quarantine_invalid_specs(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM specs").fetchall()
    quarantined: list[dict] = []
    for r in rows:
        reasons: list[str] = []
        sid = r["id"]
        if not isinstance(sid, str) or not SPEC_ID_RE.match(sid):
            reasons.append("invalid spec id")
        for field in ("title", "description", "globs"):
            val = r[field] or ""
            if "\n" in val or "\r" in val:
                reasons.append(f"newline in {field}")
        try:
            json.loads(r["requirements_json"])
            json.loads(r["checks_json"])
        except Exception:
            reasons.append("invalid JSON payload")
        if reasons:
            reason = "; ".join(reasons)
            raw = json.dumps({k: r[k] for k in r.keys()})
            now = _now()
            conn.execute(
                "INSERT INTO quarantined_specs (id, raw_json, reason, quarantined_at) VALUES (?, ?, ?, ?)",
                (str(sid), raw, reason, now),
            )
            conn.execute("DELETE FROM specs WHERE id = ?", (sid,))
            logger.warning("Quarantined invalid spec %r: %s", sid, reason)
            quarantined.append({"id": str(sid), "reason": reason, "quarantined_at": now})
    if quarantined:
        conn.commit()
    return quarantined


def list_quarantined_specs() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT id, reason, quarantined_at FROM quarantined_specs ORDER BY quarantined_at DESC"
        ).fetchall()
        return [{"id": r["id"], "reason": r["reason"], "quarantined_at": r["quarantined_at"]} for r in rows]
    finally:
        conn.close()


def seed_starter_specs(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) FROM specs").fetchone()[0]
    if count > 0:
        return
    starters = [
        {
            "id": "security-baseline",
            "title": "Security Baseline",
            "version": "1.0.0",
            "description": "Core security hygiene for generated code and secrets.",
            "mode": "always",
            "globs": "",
            "priority": 100,
            "enabled": 1,
            "requirements": [
                {
                    "id": "SEC-1",
                    "level": "MUST NOT",
                    "text": "Never hardcode API keys, passwords, or tokens in source files.",
                    "verify": "Inspect diff and source files for secret literals.",
                },
                {
                    "id": "SEC-2",
                    "level": "MUST",
                    "text": "Validate and sanitize all external inputs before use.",
                    "verify": "Check request handlers and subprocess arguments.",
                },
            ],
            "checks": [],
        },
        {
            "id": "testing",
            "title": "Testing Standards",
            "version": "1.0.0",
            "description": "Require automated tests for new behavior and bug fixes.",
            "mode": "always",
            "globs": "",
            "priority": 90,
            "enabled": 1,
            "requirements": [
                {
                    "id": "TEST-1",
                    "level": "MUST",
                    "text": "Add or update unit tests covering new behavior and edge cases.",
                    "verify": "Run test suite and verify all new tests pass.",
                }
            ],
            "checks": [],
        },
        {
            "id": "python-style",
            "title": "Python Style",
            "version": "1.0.0",
            "description": "Type annotations and clean structure for Python modules.",
            "mode": "glob",
            "globs": "*.py, **/*.py",
            "priority": 80,
            "enabled": 1,
            "requirements": [
                {
                    "id": "PY-1",
                    "level": "SHOULD",
                    "text": "Use type hints on public functions and keep functions focused.",
                    "verify": "Review function signatures in modified .py files.",
                }
            ],
            "checks": [],
        },
    ]
    now = _now()
    for s in starters:
        conn.execute(
            """
            INSERT INTO specs (id, title, version, description, mode, globs, priority, enabled, requirements_json, checks_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s["id"],
                s["title"],
                s["version"],
                s["description"],
                s["mode"],
                s["globs"],
                s["priority"],
                s["enabled"],
                json.dumps(s["requirements"]),
                json.dumps(s["checks"]),
                now,
            ),
        )
    conn.commit()


def seed_library_specs(conn: sqlite3.Connection) -> None:
    lib_path = Path(__file__).parent / "library_specs.json"
    if not lib_path.exists():
        return
    items = json.loads(lib_path.read_text(encoding="utf-8"))
    now = _now()
    for s in items:
        conn.execute(
            """
            INSERT OR IGNORE INTO specs
            (id, title, version, description, mode, globs, priority, enabled, requirements_json, checks_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s["id"],
                s["title"],
                s.get("version", "1.0.0"),
                s.get("description", ""),
                s.get("mode", "on_demand"),
                s.get("globs", ""),
                int(s.get("priority", 60)),
                1 if s.get("enabled", False) else 0,
                json.dumps(s.get("requirements", [])),
                json.dumps(s.get("checks", [])),
                now,
            ),
        )
    conn.commit()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def save_token(token: str, ttl_seconds: int = 86400) -> None:
    conn = get_conn()
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO auth_tokens (token, created_at, expires_at) VALUES (?, ?, ?)",
            (_hash_token(token), now.isoformat(), expires_at),
        )
        conn.commit()
    finally:
        conn.close()


def token_exists(token: str) -> bool:
    conn = get_conn()
    token_hash = _hash_token(token)
    try:
        row = conn.execute(
            "SELECT expires_at FROM auth_tokens WHERE token = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return False
        exp = row["expires_at"]
        if not exp or exp <= _now():
            conn.execute("DELETE FROM auth_tokens WHERE token = ?", (token_hash,))
            conn.commit()
            return False
        return True
    finally:
        conn.close()


def delete_token(token: str) -> None:
    conn = get_conn()
    try:
        conn.execute("DELETE FROM auth_tokens WHERE token = ?", (_hash_token(token),))
        conn.commit()
    finally:
        conn.close()


def list_specs() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM specs ORDER BY priority DESC, id ASC"
        ).fetchall()
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "version": r["version"],
                "description": r["description"],
                "mode": r["mode"],
                "globs": r["globs"],
                "priority": r["priority"],
                "enabled": bool(r["enabled"]),
                "requirements": json.loads(r["requirements_json"]),
                "checks": json.loads(r["checks_json"]),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def toggle_spec(spec_id: str, enabled: bool) -> dict | None:
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE specs SET enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, _now(), spec_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_spec(spec_id)


def get_spec(spec_id: str) -> dict | None:
    for s in list_specs():
        if s["id"] == spec_id:
            return s
    return None


def upsert_spec(spec: dict) -> dict:
    conn = get_conn()
    now = _now()
    try:
        conn.execute(
            """
            INSERT INTO specs (id, title, version, description, mode, globs, priority, enabled, requirements_json, checks_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                version=excluded.version,
                description=excluded.description,
                mode=excluded.mode,
                globs=excluded.globs,
                priority=excluded.priority,
                enabled=excluded.enabled,
                requirements_json=excluded.requirements_json,
                checks_json=excluded.checks_json,
                updated_at=excluded.updated_at
            """,
            (
                spec["id"],
                spec["title"],
                spec.get("version", "1.0.0"),
                spec.get("description", ""),
                spec.get("mode", "always"),
                spec.get("globs", ""),
                int(spec.get("priority", 100)),
                1 if spec.get("enabled", True) else 0,
                json.dumps(spec.get("requirements", [])),
                json.dumps(spec.get("checks", [])),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_spec(spec["id"])  # type: ignore[return-value]


def delete_spec(spec_id: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM specs WHERE id = ?", (spec_id,))
        conn.execute("DELETE FROM approved_checks WHERE spec_id = ?", (spec_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_approved_checks() -> dict[tuple[str, str], str]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT spec_id, check_name, command FROM approved_checks").fetchall()
        return {(r["spec_id"], r["check_name"]): r["command"] for r in rows}
    finally:
        conn.close()


def approve_check(spec_id: str, check_name: str, command: str) -> None:
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO approved_checks (spec_id, check_name, command, approved_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(spec_id, check_name) DO UPDATE SET
                command=excluded.command,
                approved_at=excluded.approved_at
            """,
            (spec_id, check_name, command, _now()),
        )
        conn.commit()
    finally:
        conn.close()


def _slugify_project_id(name: str) -> str:
    import re
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")
    if not slug or not slug[0].isalnum():
        slug = f"proj-{uuid.uuid4().hex[:6]}"
    return slug[:64]


def list_projects() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM projects ORDER BY (id = 'default') DESC, updated_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_project(project_id: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_project(name: str, workdir: str, project_id: str | None = None) -> dict:
    pid = project_id or _slugify_project_id(name)
    now = _now()
    conn = get_conn()
    try:
        if conn.execute("SELECT 1 FROM projects WHERE id = ?", (pid,)).fetchone():
            pid = f"{pid[:56]}-{uuid.uuid4().hex[:6]}"
        conn.execute(
            "INSERT INTO projects (id, name, workdir, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (pid, name, workdir, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def update_project(project_id: str, name: str | None = None, workdir: str | None = None) -> dict | None:
    conn = get_conn()
    try:
        existing = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not existing:
            return None
        new_name = name if name is not None else existing["name"]
        new_workdir = workdir if workdir is not None else existing["workdir"]
        conn.execute(
            "UPDATE projects SET name = ?, workdir = ?, updated_at = ? WHERE id = ?",
            (new_name, new_workdir, _now(), project_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_project(project_id: str) -> bool:
    if project_id == "default":
        return False
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_sessions(project_id: str | None = None) -> list[dict]:
    conn = get_conn()
    try:
        if project_id:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_session(title: str = "New Session", model: str | None = None, project_id: str = "default") -> dict:
    sid = str(uuid.uuid4())
    now = _now()
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO sessions (id, title, project_id, agy_conversation_id, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sid, title, project_id, None, model, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def get_session(session_id: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_session(session_id: str, title: str | None = None, project_id: str | None = None) -> dict | None:
    conn = get_conn()
    try:
        existing = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not existing:
            return None
        new_title = title if title is not None else existing["title"]
        new_pid = project_id if project_id is not None else existing["project_id"]
        conn.execute(
            "UPDATE sessions SET title = ?, project_id = ?, updated_at = ? WHERE id = ?",
            (new_title, new_pid, _now(), session_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_session(session_id: str) -> bool:
    conn = get_conn()
    try:
        conn.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
        cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def update_session_conversation(session_id: str, agy_conversation_id: str | None, model: str | None = None, title: str | None = None) -> None:
    conn = get_conn()
    try:
        if title:
            conn.execute(
                "UPDATE sessions SET agy_conversation_id = COALESCE(?, agy_conversation_id), model = COALESCE(?, model), title = ?, updated_at = ? WHERE id = ?",
                (agy_conversation_id, model, title, _now(), session_id),
            )
        else:
            conn.execute(
                "UPDATE sessions SET agy_conversation_id = COALESCE(?, agy_conversation_id), model = COALESCE(?, model), updated_at = ? WHERE id = ?",
                (agy_conversation_id, model, _now(), session_id),
            )
        conn.commit()
    finally:
        conn.close()


def list_turns(session_id: str) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM turns WHERE session_id = ? ORDER BY created_at ASC",
            (session_id,),
        ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "id": r["id"],
                    "session_id": r["session_id"],
                    "prompt": r["prompt"],
                    "mode": r["mode"],
                    "model": r["model"],
                    "status": r["status"],
                    "response": r["response"],
                    "events": json.loads(r["events_json"]),
                    "active_specs": json.loads(r["active_specs_json"]),
                    "usage": json.loads(r["usage_json"]) if r["usage_json"] else None,
                    "error": r["error"],
                    "commit_sha": r["commit_sha"],
                    "base_commit_sha": r["base_commit_sha"],
                    "modified_tests": bool(r["modified_tests"]) if "modified_tests" in r.keys() else False,
                    "attachments": json.loads(r["attachments_json"]) if ("attachments_json" in r.keys() and r["attachments_json"]) else [],
                    "created_at": r["created_at"],
                }
            )
        return out
    finally:
        conn.close()


def get_turn(turn_id: str) -> dict | None:
    conn = get_conn()
    try:
        r = conn.execute("SELECT * FROM turns WHERE id = ?", (turn_id,)).fetchone()
        if not r:
            return None
        return {
            "id": r["id"],
            "session_id": r["session_id"],
            "prompt": r["prompt"],
            "mode": r["mode"],
            "model": r["model"],
            "status": r["status"],
            "response": r["response"],
            "events": json.loads(r["events_json"]),
            "active_specs": json.loads(r["active_specs_json"]),
            "usage": json.loads(r["usage_json"]) if r["usage_json"] else None,
            "error": r["error"],
            "commit_sha": r["commit_sha"],
            "base_commit_sha": r["base_commit_sha"],
            "modified_tests": bool(r["modified_tests"]) if "modified_tests" in r.keys() else False,
            "attachments": json.loads(r["attachments_json"]) if ("attachments_json" in r.keys() and r["attachments_json"]) else [],
            "created_at": r["created_at"],
        }
    finally:
        conn.close()


def save_turn(
    turn_id: str,
    session_id: str,
    prompt: str,
    mode: str,
    model: str | None,
    status: str,
    response: str,
    events: list[dict],
    active_specs: list[dict],
    usage: dict | None,
    error: str | None,
    commit_sha: str | None = None,
    base_commit_sha: str | None = None,
    modified_tests: bool = False,
    attachments: list[dict] | None = None,
) -> None:
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO turns
            (id, session_id, prompt, mode, model, status, response, events_json, active_specs_json, usage_json, error, commit_sha, base_commit_sha, modified_tests, attachments_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                turn_id,
                session_id,
                prompt,
                mode,
                model,
                status,
                response,
                json.dumps(events),
                json.dumps(active_specs),
                json.dumps(usage) if usage else None,
                error,
                commit_sha,
                base_commit_sha,
                1 if modified_tests else 0,
                json.dumps(attachments or []),
                _now(),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_setting(key: str) -> str | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()
