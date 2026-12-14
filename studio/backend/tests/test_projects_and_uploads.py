import base64
from fastapi.testclient import TestClient

from app import auth, db, main


def _setup_client(tmp_path, monkeypatch):
    db_file = tmp_path / "studio.db"
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    git_dir = tmp_path / "workspace.git"
    monkeypatch.setattr(db, "DB_PATH", str(db_file))
    monkeypatch.setattr(main, "WORKSPACE_DIR", ws)
    monkeypatch.setenv("STUDIO_GIT_DIR", str(git_dir))
    monkeypatch.setattr(auth, "STUDIO_PASSWORD", "StrongPassw0rd!99")
    auth._LOGIN_FAILURES.clear()
    db.init_db()
    client = TestClient(main.app)
    r = client.post("/api/auth/login", json={"password": "StrongPassw0rd!99"})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    return client, headers, ws


def test_projects_crud_and_workdir_validation(tmp_path, monkeypatch):
    client, headers, ws = _setup_client(tmp_path, monkeypatch)

    # Default project exists
    r_list = client.get("/api/projects", headers=headers)
    assert r_list.status_code == 200
    projects = r_list.json()["projects"]
    assert any(p["id"] == "default" and p["workdir"] == "." for p in projects)

    # Reject unsafe workdirs
    for bad in ("/etc/passwd", "../outside", "foo/../../bar", ".git", ".agents"):
        r_bad = client.post("/api/projects", json={"name": "Bad", "workdir": bad}, headers=headers)
        assert r_bad.status_code == 422

    # Create valid project
    r_create = client.post(
        "/api/projects",
        json={"name": "Landing Page", "workdir": "apps/landing-page"},
        headers=headers,
    )
    assert r_create.status_code == 200
    proj = r_create.json()["project"]
    assert proj["workdir"] == "apps/landing-page"
    assert (ws / "apps" / "landing-page").is_dir()

    # Workspace dirs lists created directory
    r_dirs = client.get("/api/workspace/dirs", headers=headers)
    assert r_dirs.status_code == 200
    assert "apps/landing-page" in r_dirs.json()["dirs"]

    # Sessions are scoped to project
    r_sess = client.post(
        "/api/sessions",
        json={"title": "Hero section", "project_id": proj["id"]},
        headers=headers,
    )
    assert r_sess.status_code == 200
    sess = r_sess.json()["session"]
    assert sess["project_id"] == proj["id"]

    r_sess_list = client.get(f"/api/sessions?project_id={proj['id']}", headers=headers)
    assert r_sess_list.status_code == 200
    assert [s["id"] for s in r_sess_list.json()["sessions"]] == [sess["id"]]

    # Rename and delete session
    r_ren = client.put(
        f"/api/sessions/{sess['id']}",
        json={"title": "Renamed Hero"},
        headers=headers,
    )
    assert r_ren.status_code == 200
    assert r_ren.json()["session"]["title"] == "Renamed Hero"

    r_del = client.delete(f"/api/sessions/{sess['id']}", headers=headers)
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True


def test_upload_file_and_prompt_attachments(tmp_path, monkeypatch):
    client, headers, ws = _setup_client(tmp_path, monkeypatch)

    r_create = client.post(
        "/api/projects",
        json={"name": "Brand Site", "workdir": "brand-site"},
        headers=headers,
    )
    assert r_create.status_code == 200
    proj = r_create.json()["project"]

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    r_up = client.post(
        f"/api/projects/{proj['id']}/uploads",
        json={"files": [{"name": "../logo.png", "content_type": "image/png", "data_base64": b64}]},
        headers=headers,
    )
    assert r_up.status_code == 200
    uploaded = r_up.json()["files"]
    assert len(uploaded) == 1
    att = uploaded[0]
    assert att["name"] == "logo.png"
    assert att["rel_path"] == "uploads/logo.png"
    assert att["is_image"] is True
    assert (ws / "brand-site" / "uploads" / "logo.png").read_bytes() == png_bytes

    # Fetch uploaded file back via authenticated endpoint
    r_get = client.get(f"/api/projects/{proj['id']}/uploads/logo.png", headers=headers)
    assert r_get.status_code == 200
    assert r_get.content == png_bytes

    # Create session and run prompt with attachment in FakeBackend
    sess = client.post(
        "/api/sessions",
        json={"title": "Logo prompt", "project_id": proj["id"]},
        headers=headers,
    ).json()["session"]

    r_prompt = client.post(
        f"/api/sessions/{sess['id']}/prompt",
        json={"prompt": "Use this logo in header", "mode": "default", "attachments": [att]},
        headers=headers,
    )
    assert r_prompt.status_code == 200
    assert "/workspace/brand-site" in r_prompt.text

    turns = client.get(f"/api/sessions/{sess['id']}/turns", headers=headers).json()["turns"]
    assert len(turns) == 1
    assert turns[0]["prompt"] == "Use this logo in header"
    assert len(turns[0]["attachments"]) == 1
    assert turns[0]["attachments"][0]["rel_path"] == "uploads/logo.png"
