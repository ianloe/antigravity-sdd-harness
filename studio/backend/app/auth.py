import hmac
import os
import secrets
import time
from fastapi import Depends, HTTPException, Request
from . import db

STUDIO_PASSWORD = os.environ.get("STUDIO_PASSWORD", "")
TOKEN_TTL_SECONDS = int(os.environ.get("STUDIO_TOKEN_TTL_SECONDS", "86400"))

KNOWN_BAD_TOKENS = {
    "specstudio-internal-runner-token",
    "specstudio-internal-checker-token",
    "specstudio-dev-password",
}

KNOWN_BAD_PASSWORDS = {
    "specstudio",
    "specstudio-dev-password",
    "password",
    "admin",
    "123456789012",
}

# {client_ip: (consecutive_failures, locked_until_monotonic)}
_LOGIN_FAILURES: dict[str, tuple[int, float]] = {}


def validate_secret_token(name: str, value: str | None) -> str:
    val = (value or "").strip()
    if not val:
        raise RuntimeError(f"{name} is required and cannot be empty")
    if len(val) < 32:
        raise RuntimeError(f"{name} must be at least 32 characters long")
    if val in KNOWN_BAD_TOKENS or val.lower().startswith("changeme"):
        raise RuntimeError(f"{name} must not use a known example/placeholder value")
    return val


def validate_studio_password(value: str | None) -> str:
    val = (value or "").strip()
    if not val:
        raise RuntimeError("STUDIO_PASSWORD is required and cannot be empty")
    if len(val) < 12:
        raise RuntimeError("STUDIO_PASSWORD must be at least 12 characters long")
    if val.lower() in KNOWN_BAD_PASSWORDS or val.lower().startswith("changeme"):
        raise RuntimeError("STUDIO_PASSWORD must not use an example or weak password")
    if len(set(val)) < 4:
        raise RuntimeError("STUDIO_PASSWORD is too repetitive/weak")
    return val


def check_login_rate_limit(client_ip: str) -> int | None:
    count, locked_until = _LOGIN_FAILURES.get(client_ip, (0, 0.0))
    now = time.monotonic()
    if locked_until > now:
        return max(1, int(locked_until - now) + 1)
    return None


def record_login_failure(client_ip: str) -> None:
    count, _ = _LOGIN_FAILURES.get(client_ip, (0, 0.0))
    count += 1
    if count >= 5:
        delay = min(300, 2 ** (count - 5))
        _LOGIN_FAILURES[client_ip] = (count, time.monotonic() + delay)
    else:
        _LOGIN_FAILURES[client_ip] = (count, 0.0)


def reset_login_failures(client_ip: str) -> None:
    _LOGIN_FAILURES.pop(client_ip, None)


def verify_password(password: str) -> bool:
    if not STUDIO_PASSWORD:
        return False
    return hmac.compare_digest(password, STUDIO_PASSWORD)


def create_session_token() -> str:
    token = secrets.token_urlsafe(32)
    db.save_token(token, ttl_seconds=TOKEN_TTL_SECONDS)
    return token


def revoke_session_token(token: str) -> None:
    db.delete_token(token)


def require_auth(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = auth_header[7:].strip()
    if not token or not db.token_exists(token):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return token
