import hmac
import os
import secrets
from fastapi import Depends, HTTPException, Request
from . import db

STUDIO_PASSWORD = os.environ.get("STUDIO_PASSWORD", "")

KNOWN_BAD_TOKENS = {
    "specstudio-internal-runner-token",
    "specstudio-internal-checker-token",
    "specstudio-dev-password",
}


def validate_secret_token(name: str, value: str | None) -> str:
    val = (value or "").strip()
    if not val:
        raise RuntimeError(f"{name} is required and cannot be empty")
    if len(val) < 32:
        raise RuntimeError(f"{name} must be at least 32 characters long")
    if val in KNOWN_BAD_TOKENS or val.lower().startswith("changeme"):
        raise RuntimeError(f"{name} must not use a known example/placeholder value")
    return val


def verify_password(password: str) -> bool:
    if not STUDIO_PASSWORD:
        return False
    return hmac.compare_digest(password, STUDIO_PASSWORD)


def create_session_token() -> str:
    token = secrets.token_urlsafe(32)
    db.save_token(token)
    return token


def require_auth(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = auth_header[7:].strip()
    if not token or not db.token_exists(token):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return token
