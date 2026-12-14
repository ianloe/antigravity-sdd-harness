import asyncio
import base64
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from . import auth, checks, compiler, db, git_ops, steering_guard
from .agent_client import AgentBackend, FakeBackend, LiveAgentBackend
from .app_runner import AppPreviewRunner
from .models import (
    ApprovalDecisionRequest,
    CreateProjectRequest,
    CreateSessionRequest,
    LoginRequest,
    PromptRequest,
    SpecItem,
    UpdateProjectRequest,
    UpdateSessionRequest,
    UploadFilesRequest,
    validate_spec_id,
    validate_workdir,
)

RUNNER_URL = os.environ.get("RUNNER_URL", "http://agent:8090")
RUNNER_TOKEN = os.environ.get("RUNNER_TOKEN", "")
AGENT_BACKEND_MODE = os.environ.get("AGENT_BACKEND", "fake")
WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR", "/workspace"))
GENERATED_AGENTS_DIR = Path(os.environ.get("GENERATED_AGENTS_DIR", "/generated_agents"))
PREVIEW_PORT = int(os.environ.get("PREVIEW_PORT", "8095"))

fake_backend = FakeBackend()
live_backend = LiveAgentBackend(RUNNER_URL, RUNNER_TOKEN)
app_runner = AppPreviewRunner(WORKSPACE_DIR, port=PREVIEW_PORT)
latest_checks_eval: dict[str, Any] = {"checks": [], "requirements": [], "has_failures": False}


def get_backend() -> AgentBackend:
    return live_backend if AGENT_BACKEND_MODE == "live" else fake_backend


active_runs: dict[str, asyncio.Event] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    auth.validate_studio_password(auth.STUDIO_PASSWORD)
    auth.validate_secret_token("RUNNER_TOKEN", RUNNER_TOKEN)
    auth.validate_secret_token("CHECKER_TOKEN", os.environ.get("CHECKER_TOKEN", ""))
    db.init_db()
    git_ops.ensure_git_repo(WORKSPACE_DIR)
    if db.get_setting("steering_baseline") is None:
        db.set_setting("steering_baseline", json.dumps(steering_guard.scan_steering_files(WORKSPACE_DIR)))
    compiler.write_compiled_rules(db.list_specs(), GENERATED_AGENTS_DIR)
    yield


app = FastAPI(title="Spec Studio", lifespan=lifespan)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", "studio", "testserver"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-src http://127.0.0.1:* http://localhost:*; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


@app.get("/api/health")
async def health() -> dict[str, Any]:
    agent_ok = False
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.get(f"{RUNNER_URL}/health")
            agent_ok = r.status_code == 200
    except Exception:
        agent_ok = False
    return {
        "status": "ok",
        "backend": AGENT_BACKEND_MODE,
        "agent_reachable": agent_ok,
    }


@app.post("/api/auth/login")
async def login(req: LoginRequest, request: Request) -> dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    retry_after = auth.check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed login attempts. Retry after {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )
    if not auth.verify_password(req.password):
        auth.record_login_failure(client_ip)
        raise HTTPException(status_code=401, detail="Invalid password")
    auth.reset_login_failures(client_ip)
    token = auth.create_session_token()
    return {"token": token}


@app.post("/api/auth/logout")
async def logout(token: str = Depends(auth.require_auth)) -> dict[str, bool]:
    auth.revoke_session_token(token)
    return {"signed_out": True}


@app.get("/api/auth/me", dependencies=[Depends(auth.require_auth)])
async def auth_me() -> dict[str, bool]:
    return {"authenticated": True}


@app.post("/api/settings/backend", dependencies=[Depends(auth.require_auth)])
async def set_backend_mode(mode: str) -> dict[str, str]:
    global AGENT_BACKEND_MODE
    if mode not in ("fake", "live"):
        raise HTTPException(status_code=400, detail="mode must be 'fake' or 'live'")
    AGENT_BACKEND_MODE = mode
    return {"backend": AGENT_BACKEND_MODE}


@app.get("/api/agy/auth/status", dependencies=[Depends(auth.require_auth)])
async def agy_auth_status() -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{RUNNER_URL}/auth/status", headers={"X-Runner-Token": RUNNER_TOKEN})
            return r.json()
    except Exception as exc:
        return {"signed_in": False, "detail": str(exc)}


@app.post("/api/agy/auth/login/start", dependencies=[Depends(auth.require_auth)])
async def agy_auth_login_start() -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(f"{RUNNER_URL}/auth/login/start", headers={"X-Runner-Token": RUNNER_TOKEN})
        if r.status_code != 200:
            raise HTTPException(status_code=r.status_code, detail=r.text)
        return r.json()


class AgyLoginCode(BaseModel):
    code: str


@app.post("/api/agy/auth/login/complete", dependencies=[Depends(auth.require_auth)])
async def agy_auth_login_complete(req: AgyLoginCode) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=25.0) as client:
        r = await client.post(
            f"{RUNNER_URL}/auth/login/complete",
            headers={"X-Runner-Token": RUNNER_TOKEN},
            json={"code": req.code},
        )
        if r.status_code != 200:
            raise HTTPException(status_code=r.status_code, detail=r.text)
        return r.json()


@app.get("/api/models", dependencies=[Depends(auth.require_auth)])
async def list_models() -> dict[str, Any]:
    try:
        return {"models": await get_backend().list_models()}
    except Exception as exc:
        return {"models": await fake_backend.list_models(), "warning": str(exc)}


class ImportFile(BaseModel):
    filename: str
    content: str


class ImportSpecsRequest(BaseModel):
    files: list[ImportFile]
    confirm_overwrite: bool = False


class MarkdownPayload(BaseModel):
    markdown: str
    fallback_id: str = "spec"


def _ensure_no_active_turn() -> None:
    if active_runs:
        raise HTTPException(
            status_code=409,
            detail="Cannot modify specs or regenerate rules while a turn is running.",
        )


def _validate_path_spec_id(spec_id: str) -> str:
    try:
        return validate_spec_id(spec_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/specs", dependencies=[Depends(auth.require_auth)])
async def get_specs() -> dict[str, Any]:
    specs = db.list_specs()
    return {
        "specs": specs,
        "analysis": compiler.analyze_specs(specs),
        "quarantined": db.list_quarantined_specs(),
    }


@app.post("/api/specs", dependencies=[Depends(auth.require_auth)])
async def save_spec(spec: SpecItem) -> dict[str, Any]:
    _ensure_no_active_turn()
    saved = db.upsert_spec(spec.model_dump())
    specs = db.list_specs()
    compiler.write_compiled_rules(specs, GENERATED_AGENTS_DIR)
    return {"spec": saved, "analysis": compiler.analyze_specs(specs)}


@app.delete("/api/specs/{spec_id}", dependencies=[Depends(auth.require_auth)])
async def remove_spec(spec_id: str) -> dict[str, Any]:
    _validate_path_spec_id(spec_id)
    _ensure_no_active_turn()
    if not db.delete_spec(spec_id):
        raise HTTPException(status_code=404, detail="Spec not found")
    specs = db.list_specs()
    compiler.write_compiled_rules(specs, GENERATED_AGENTS_DIR)
    return {"deleted": True, "analysis": compiler.analyze_specs(specs)}


@app.post("/api/specs/{spec_id}/duplicate", dependencies=[Depends(auth.require_auth)])
async def duplicate_spec(spec_id: str) -> dict[str, Any]:
    _validate_path_spec_id(spec_id)
    src = db.get_spec(spec_id)
    if not src:
        raise HTTPException(status_code=404, detail="Spec not found")
    existing_ids = {s["id"] for s in db.list_specs()}
    idx = 2
    new_id = f"{spec_id}-copy"
    while new_id in existing_ids:
        new_id = f"{spec_id}-copy-{idx}"
        idx += 1
    dup = {**src, "id": new_id, "title": f"{src['title']} (Copy)", "enabled": False}
    saved = db.upsert_spec(dup)
    specs = db.list_specs()
    return {"spec": saved, "analysis": compiler.analyze_specs(specs)}


@app.get("/api/specs/{spec_id}/export", dependencies=[Depends(auth.require_auth)])
async def export_spec(spec_id: str) -> PlainTextResponse:
    _validate_path_spec_id(spec_id)
    spec = db.get_spec(spec_id)
    if not spec:
        raise HTTPException(status_code=404, detail="Spec not found")
    md = compiler.spec_to_markdown(spec)
    return PlainTextResponse(
        md,
        headers={"Content-Disposition": f'attachment; filename="{spec_id}.md"'},
    )


@app.post("/api/specs/import", dependencies=[Depends(auth.require_auth)])
async def import_specs(req: ImportSpecsRequest) -> dict[str, Any]:
    _ensure_no_active_turn()
    parsed_items: list[dict[str, Any]] = []
    for item in req.files:
        stem = Path(item.filename).stem
        raw = compiler.markdown_to_spec(item.content, fallback_id=stem)
        try:
            validated = SpecItem(**raw)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=json.loads(exc.json())) from exc
        parsed_items.append(validated.model_dump())

    existing_ids = {s["id"] for s in db.list_specs()}
    conflicts = [p["id"] for p in parsed_items if p["id"] in existing_ids]
    if conflicts and not req.confirm_overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"Import would overwrite existing specs: {', '.join(conflicts)}. Confirm overwrite to proceed.",
        )

    imported = [db.upsert_spec(p) for p in parsed_items]
    specs = db.list_specs()
    compiler.write_compiled_rules(specs, GENERATED_AGENTS_DIR)
    return {"imported": imported, "specs": specs, "analysis": compiler.analyze_specs(specs)}


@app.post("/api/specs/to-markdown", dependencies=[Depends(auth.require_auth)])
async def spec_to_md(spec: SpecItem) -> dict[str, str]:
    return {"markdown": compiler.spec_to_markdown(spec.model_dump())}


@app.post("/api/specs/from-markdown", dependencies=[Depends(auth.require_auth)])
async def md_to_spec(payload: MarkdownPayload) -> dict[str, Any]:
    raw = compiler.markdown_to_spec(payload.markdown, fallback_id=payload.fallback_id)
    try:
        validated = SpecItem(**raw)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    return {"spec": validated.model_dump()}


@app.post("/api/specs/{spec_id}/toggle", dependencies=[Depends(auth.require_auth)])
async def toggle_spec(spec_id: str, enabled: bool) -> dict[str, Any]:
    _validate_path_spec_id(spec_id)
    _ensure_no_active_turn()
    spec = db.toggle_spec(spec_id, enabled)
    if not spec:
        raise HTTPException(status_code=404, detail="Spec not found")
    specs = db.list_specs()
    compiler.write_compiled_rules(specs, GENERATED_AGENTS_DIR)
    return {"spec": spec, "analysis": compiler.analyze_specs(specs)}


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
SKIP_DIR_SCAN = {".git", ".agents", "node_modules", "__pycache__", ".venv", "venv", "uploads"}


def _resolve_project(project_id: str | None = None) -> tuple[dict[str, Any], Path]:
    pid = project_id or "default"
    proj = db.get_project(pid)
    if not proj:
        proj = db.get_project("default") or {"id": "default", "name": "Workspace Root", "workdir": "."}
    workdir = validate_workdir(proj.get("workdir", "."))
    base = WORKSPACE_DIR.resolve()
    target = base if workdir == "." else (base / workdir).resolve()
    if target != base and not target.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Project working directory escapes /workspace")
    target.mkdir(parents=True, exist_ok=True)
    return proj, target


def _sanitize_upload_filename(raw_name: str) -> str:
    base = Path(raw_name.replace("\\", "/")).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not cleaned:
        cleaned = f"file-{uuid.uuid4().hex[:8]}"
    return cleaned[:120]


@app.get("/api/projects", dependencies=[Depends(auth.require_auth)])
async def list_projects() -> dict[str, Any]:
    return {"projects": db.list_projects()}


@app.post("/api/projects", dependencies=[Depends(auth.require_auth)])
async def create_project(req: CreateProjectRequest) -> dict[str, Any]:
    proj = db.create_project(req.name, req.workdir, req.id)
    _, pdir = _resolve_project(proj["id"])
    git_ops.ensure_git_repo(pdir, project_id=proj["id"])
    return {"project": proj}


@app.put("/api/projects/{project_id}", dependencies=[Depends(auth.require_auth)])
async def update_project(project_id: str, req: UpdateProjectRequest) -> dict[str, Any]:
    validate_spec_id(project_id)
    proj = db.update_project(project_id, name=req.name, workdir=req.workdir)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    _, pdir = _resolve_project(proj["id"])
    git_ops.ensure_git_repo(pdir, project_id=proj["id"])
    return {"project": proj}


@app.delete("/api/projects/{project_id}", dependencies=[Depends(auth.require_auth)])
async def delete_project(project_id: str) -> dict[str, bool]:
    if project_id == "default":
        raise HTTPException(status_code=400, detail="Cannot delete default project")
    validate_spec_id(project_id)
    if not db.delete_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True}


@app.get("/api/workspace/dirs", dependencies=[Depends(auth.require_auth)])
async def list_workspace_dirs() -> dict[str, Any]:
    base = WORKSPACE_DIR.resolve()
    base.mkdir(parents=True, exist_ok=True)
    dirs = ["."]
    for first in sorted(base.iterdir()):
        if not first.is_dir() or first.name.startswith(".") or first.name in SKIP_DIR_SCAN:
            continue
        rel1 = first.relative_to(base).as_posix()
        dirs.append(rel1)
        try:
            for second in sorted(first.iterdir()):
                if not second.is_dir() or second.name.startswith(".") or second.name in SKIP_DIR_SCAN:
                    continue
                dirs.append(second.relative_to(base).as_posix())
        except OSError:
            continue
    return {"dirs": dirs}


@app.post("/api/projects/{project_id}/uploads", dependencies=[Depends(auth.require_auth)])
async def upload_project_files(project_id: str, req: UploadFilesRequest) -> dict[str, Any]:
    validate_spec_id(project_id)
    proj = db.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    _, pdir = _resolve_project(project_id)
    uploads_dir = (pdir / "uploads").resolve()
    uploads_dir.mkdir(parents=True, exist_ok=True)

    saved: list[dict[str, Any]] = []
    for item in req.files:
        raw_b64 = item.data_base64.split(",", 1)[-1]
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid base64 data for {item.name}")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail=f"File {item.name} exceeds 10 MB limit")

        safe_name = _sanitize_upload_filename(item.name)
        dest = (uploads_dir / safe_name).resolve()
        if dest.exists():
            stem = Path(safe_name).stem
            suffix = Path(safe_name).suffix
            safe_name = f"{stem}-{uuid.uuid4().hex[:6]}{suffix}"
            dest = (uploads_dir / safe_name).resolve()
        if not dest.is_relative_to(uploads_dir):
            raise HTTPException(status_code=400, detail="Invalid upload filename")
        dest.write_bytes(raw_bytes)
        ctype = (item.content_type or "application/octet-stream").strip()
        is_image = ctype.startswith("image/") or dest.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
        saved.append(
            {
                "name": safe_name,
                "rel_path": f"uploads/{safe_name}",
                "content_type": ctype,
                "size": len(raw_bytes),
                "is_image": is_image,
            }
        )
    return {"files": saved}


@app.get("/api/projects/{project_id}/uploads/{filename}", dependencies=[Depends(auth.require_auth)])
async def get_project_upload(project_id: str, filename: str) -> FileResponse:
    validate_spec_id(project_id)
    _, pdir = _resolve_project(project_id)
    uploads_dir = (pdir / "uploads").resolve()
    safe_name = Path(filename).name
    target = (uploads_dir / safe_name).resolve()
    if not target.is_relative_to(uploads_dir) or not target.is_file():
        raise HTTPException(status_code=404, detail="Uploaded file not found")
    return FileResponse(target)


@app.get("/api/sessions", dependencies=[Depends(auth.require_auth)])
async def get_sessions(project_id: str | None = None) -> dict[str, Any]:
    if project_id:
        validate_spec_id(project_id)
    sessions = db.list_sessions(project_id=project_id)
    if not sessions:
        pid = project_id or "default"
        sessions = [db.create_session("Default Session", project_id=pid)]
    return {"sessions": sessions}


@app.post("/api/sessions", dependencies=[Depends(auth.require_auth)])
async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
    validate_spec_id(req.project_id)
    if not db.get_project(req.project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"session": db.create_session(req.title, req.model, project_id=req.project_id)}


@app.put("/api/sessions/{session_id}", dependencies=[Depends(auth.require_auth)])
async def update_session_endpoint(session_id: str, req: UpdateSessionRequest) -> dict[str, Any]:
    if req.project_id is not None:
        validate_spec_id(req.project_id)
        if not db.get_project(req.project_id):
            raise HTTPException(status_code=404, detail="Project not found")
    sess = db.update_session(session_id, title=req.title, project_id=req.project_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session": sess}


@app.delete("/api/sessions/{session_id}", dependencies=[Depends(auth.require_auth)])
async def delete_session_endpoint(session_id: str) -> dict[str, bool]:
    if session_id in active_runs:
        raise HTTPException(status_code=409, detail="Cannot delete session while a turn is running")
    if not db.delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True}


@app.get("/api/sessions/{session_id}/turns", dependencies=[Depends(auth.require_auth)])
async def get_turns(session_id: str) -> dict[str, Any]:
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session": session, "turns": db.list_turns(session_id)}


@app.post("/api/sessions/{session_id}/cancel", dependencies=[Depends(auth.require_auth)])
async def cancel_turn(session_id: str) -> dict[str, bool]:
    ev = active_runs.get(session_id)
    if ev:
        ev.set()
        return {"canceled": True}
    return {"canceled": False}


@app.post("/api/approvals/{approval_id}", dependencies=[Depends(auth.require_auth)])
async def submit_approval(approval_id: str, req: ApprovalDecisionRequest) -> dict[str, bool]:
    ok = await get_backend().submit_approval(approval_id, req.decision, req.reason)
    if not ok:
        raise HTTPException(status_code=404, detail="Pending approval not found")
    return {"ok": True}


@app.get("/api/turns/{turn_id}/diff", dependencies=[Depends(auth.require_auth)])
async def turn_diff(turn_id: str) -> dict[str, Any]:
    turn = db.get_turn(turn_id)
    if not turn:
        raise HTTPException(status_code=404, detail="Turn not found")
    session = db.get_session(turn["session_id"])
    proj, pdir = _resolve_project(session.get("project_id") if session else "default")
    return git_ops.get_turn_diff(pdir, turn.get("commit_sha"), turn.get("base_commit_sha"), project_id=proj["id"])


class CheckApproveRequest(BaseModel):
    spec_id: str
    check_name: str
    command: str


class AppStartRequest(BaseModel):
    command: str = ""
    root_dir: str = ""
    project_id: str = "default"


@app.get("/api/checks/latest", dependencies=[Depends(auth.require_auth)])
async def get_latest_checks() -> dict[str, Any]:
    return latest_checks_eval


@app.post("/api/checks/approve", dependencies=[Depends(auth.require_auth)])
async def approve_check_cmd(req: CheckApproveRequest) -> dict[str, bool]:
    db.approve_check(req.spec_id, req.check_name, req.command.strip())
    return {"approved": True}


@app.post("/api/checks/run", dependencies=[Depends(auth.require_auth)])
async def run_checks_now(project_id: str = "default") -> dict[str, Any]:
    global latest_checks_eval
    proj, pdir = _resolve_project(project_id)
    latest_checks_eval = await checks.evaluate_active_checks(
        pdir, db.list_specs(), db.get_approved_checks(), workdir=proj["workdir"]
    )
    return latest_checks_eval


@app.get("/api/app/status", dependencies=[Depends(auth.require_auth)])
async def get_app_status() -> dict[str, Any]:
    return await app_runner.status()


@app.post("/api/app/start", dependencies=[Depends(auth.require_auth)])
async def start_app_preview(req: AppStartRequest) -> dict[str, Any]:
    try:
        proj, _ = _resolve_project(req.project_id)
        return await app_runner.start(req.command, req.root_dir, workdir=proj["workdir"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/app/stop", dependencies=[Depends(auth.require_auth)])
async def stop_app_preview() -> dict[str, Any]:
    return await app_runner.stop()


@app.post("/api/turns/{turn_id}/revert", dependencies=[Depends(auth.require_auth)])
async def turn_revert(turn_id: str) -> dict[str, Any]:
    turn = db.get_turn(turn_id)
    if not turn or not turn.get("commit_sha"):
        raise HTTPException(status_code=404, detail="No commit recorded for this turn")
    session = db.get_session(turn["session_id"])
    proj, pdir = _resolve_project(session.get("project_id") if session else "default")
    return git_ops.revert_turn(pdir, turn["commit_sha"], turn.get("base_commit_sha"), project_id=proj["id"])


def _steering_setting_key(project_id: str) -> str:
    return "steering_baseline" if project_id == "default" else f"steering_baseline:{project_id}"


def _get_steering_changes(project_id: str = "default") -> list[dict[str, Any]]:
    proj, pdir = _resolve_project(project_id)
    raw = db.get_setting(_steering_setting_key(proj["id"]))
    baseline = json.loads(raw) if raw is not None else {}
    current = steering_guard.scan_steering_files(pdir)
    return steering_guard.diff_steering_snapshots(baseline, current)


@app.get("/api/steering/status", dependencies=[Depends(auth.require_auth)])
async def steering_status(project_id: str = "default") -> dict[str, Any]:
    changes = _get_steering_changes(project_id)
    return {"pending": len(changes) > 0, "changes": changes}


@app.post("/api/steering/accept", dependencies=[Depends(auth.require_auth)])
async def steering_accept(project_id: str = "default") -> dict[str, Any]:
    proj, pdir = _resolve_project(project_id)
    current = steering_guard.scan_steering_files(pdir)
    db.set_setting(_steering_setting_key(proj["id"]), json.dumps(current))
    return {"accepted": True, "files": sorted(current.keys())}


@app.post("/api/sessions/{session_id}/prompt", dependencies=[Depends(auth.require_auth)])
async def run_prompt(session_id: str, req: PromptRequest) -> StreamingResponse:
    session = db.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_id in active_runs:
        raise HTTPException(status_code=409, detail="A turn is already running for this session")
    proj, pdir = _resolve_project(session.get("project_id"))
    project_id = proj["id"]
    workdir = proj["workdir"]
    steering_changes = _get_steering_changes(project_id)
    if steering_changes:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Steering files (AGENTS.md / GEMINI.md / nested .agents) changed and require review before continuing.",
                "changes": steering_changes,
            },
        )

    attachments_dicts = [a.model_dump() for a in req.attachments]
    agent_prompt = req.prompt
    if attachments_dicts:
        lines = [
            f"- {a['rel_path']} ({a.get('content_type', 'application/octet-stream')}, {a.get('size', 0)} bytes)"
            for a in attachments_dicts
        ]
        agent_prompt = (
            f"{req.prompt}\n\n"
            f"[Attached files saved in the project working directory:\n"
            + "\n".join(lines)
            + "\n]"
        )

    turn_id = str(uuid.uuid4())
    all_specs = db.list_specs()
    compiler.write_compiled_rules(all_specs, GENERATED_AGENTS_DIR)
    active_specs = [
        {"id": s["id"], "version": s["version"], "title": s["title"], "mode": s["mode"]}
        for s in all_specs
        if s["enabled"]
    ]
    cancel_event = asyncio.Event()
    active_runs[session_id] = cancel_event
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    recorded_events: list[dict[str, Any]] = []

    async def on_event(evt: dict[str, Any]) -> None:
        recorded_events.append(evt)
        await queue.put(evt)

    async def worker() -> None:
        global latest_checks_eval
        base_commit_sha = git_ops.get_head_sha(pdir, project_id=project_id)
        try:
            result = await get_backend().run_turn(
                prompt=agent_prompt,
                conversation_id=session.get("agy_conversation_id"),
                model=req.model or session.get("model"),
                mode=req.mode,
                on_event=on_event,
                cancel_event=cancel_event,
                workdir=workdir,
            )
            new_cid = result.get("conversation_id") if AGENT_BACKEND_MODE == "live" else None
            commit_sha, git_err = git_ops.commit_turn(pdir, turn_id, req.prompt, project_id=project_id)
            if git_err:
                await queue.put({"event": "git_error", "error": git_err})

            # Run approved checks & up to 3 repair rounds on failure (skip in plan mode)
            if result.get("status") == "SUCCESS" and req.mode != "plan" and not cancel_event.is_set():
                eval_res = await checks.evaluate_active_checks(
                    pdir, all_specs, db.get_approved_checks(), workdir=workdir
                )
                latest_checks_eval = eval_res
                await queue.put({"event": "checks_update", "checks": eval_res})

                for round_num in range(1, 4):
                    if not eval_res["has_failures"] or cancel_event.is_set():
                        break
                    repair_prompt = checks.build_repair_prompt(eval_res, round_num)
                    await queue.put({"event": "repair_round", "round": round_num, "prompt": repair_prompt})
                    result = await get_backend().run_turn(
                        prompt=repair_prompt,
                        conversation_id=new_cid,
                        model=req.model or session.get("model"),
                        mode="default",
                        on_event=on_event,
                        cancel_event=cancel_event,
                        workdir=workdir,
                    )
                    new_cid = result.get("conversation_id") if AGENT_BACKEND_MODE == "live" else None or new_cid
                    r_sha, r_err = git_ops.commit_turn(pdir, turn_id, f"repair r{round_num}: {req.prompt}", project_id=project_id)
                    if r_err:
                        await queue.put({"event": "git_error", "error": r_err})
                    commit_sha = r_sha or commit_sha
                    eval_res = await checks.evaluate_active_checks(
                        pdir, all_specs, db.get_approved_checks(), workdir=workdir
                    )
                    latest_checks_eval = eval_res
                    await queue.put({"event": "checks_update", "checks": eval_res})

            modified_tests = False
            if commit_sha:
                diff_info = git_ops.get_turn_diff(pdir, commit_sha, base_commit_sha, project_id=project_id)
                modified_tests = git_ops.detect_test_or_check_changes(diff_info.get("files", []))

            title_update = req.prompt[:48] if session.get("title") in ("New Session", "Default Session") else None
            db.update_session_conversation(session_id, new_cid, req.model, title_update)
            db.save_turn(
                turn_id=turn_id,
                session_id=session_id,
                prompt=req.prompt,
                mode=req.mode,
                model=req.model,
                status=result.get("status", "ERROR"),
                response=result.get("response", ""),
                events=recorded_events,
                active_specs=active_specs,
                usage=result.get("usage"),
                error=result.get("error"),
                commit_sha=commit_sha,
                base_commit_sha=base_commit_sha,
                modified_tests=modified_tests,
                attachments=attachments_dicts,
            )
            await queue.put({"event": "turn_saved", "turn_id": turn_id, "commit_sha": commit_sha, "modified_tests": modified_tests})
        except Exception as exc:
            err_evt = {"event": "result", "result": {"status": "ERROR", "error": str(exc), "response": ""}}
            recorded_events.append(err_evt)
            await queue.put(err_evt)
            db.save_turn(
                turn_id=turn_id,
                session_id=session_id,
                prompt=req.prompt,
                mode=req.mode,
                model=req.model,
                status="ERROR",
                response="",
                events=recorded_events,
                active_specs=active_specs,
                usage=None,
                error=str(exc),
                attachments=attachments_dicts,
            )
        finally:
            active_runs.pop(session_id, None)
            await queue.put(None)

    asyncio.create_task(worker())

    async def sse_stream():
        meta = {"event": "turn_meta", "turn_id": turn_id, "active_specs": active_specs}
        yield f"data: {json.dumps(meta)}\n\n"
        while True:
            item = await queue.get()
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(sse_stream(), media_type="text/event-stream")


static_dir = Path("/app/static")
if static_dir.exists():
    assets_dir = static_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        index = static_dir / "index.html"
        if index.exists():
            return FileResponse(str(index))
        raise HTTPException(status_code=404, detail="Frontend not built")
