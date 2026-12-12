import hmac
import os
import secrets
from fastapi import Depends, HTTPException, Request
from . import db

STUDIO_PASSWORD = os.environ.get("STUDIO_PASSWORD", "")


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
