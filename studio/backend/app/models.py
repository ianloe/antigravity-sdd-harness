import re
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

SPEC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def validate_spec_id(value: str) -> str:
    if not isinstance(value, str) or not SPEC_ID_RE.match(value):
        raise ValueError("Spec id must match ^[a-z0-9][a-z0-9_-]{0,63}$")
    return value


def reject_newlines(value: str, field_name: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError(f"{field_name} must not contain newlines")
    return value


def validate_workdir(value: str) -> str:
    cleaned = value.strip().replace("\\", "/")
    if not cleaned or cleaned == ".":
        return "."
    if cleaned.startswith("/") or "\x00" in cleaned or "\n" in cleaned or "\r" in cleaned:
        raise ValueError("Working directory must be a relative path inside /workspace")
    parts = [p for p in cleaned.split("/") if p and p != "."]
    if not parts:
        return "."
    for part in parts:
        if part in ("..", ".git", ".agents"):
            raise ValueError(f"Invalid working directory segment: {part}")
    return "/".join(parts)


class LoginRequest(BaseModel):
    password: str


class Requirement(BaseModel):
    id: str
    level: Literal["MUST", "SHOULD", "MUST NOT"] = "MUST"
    text: str
    verify: str = ""


class CheckCommand(BaseModel):
    name: str
    command: str
    timeout: int = 60
    covers: list[str] = Field(default_factory=list)


class SpecItem(BaseModel):
    id: str
    title: str
    version: str = "1.0.0"
    description: str = ""
    mode: Literal["always", "glob", "on_demand"] = "always"
    globs: str = ""
    priority: int = 100
    enabled: bool = True
    requirements: list[Requirement] = Field(default_factory=list)
    checks: list[CheckCommand] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return validate_spec_id(v)

    @field_validator("title", "description", "globs")
    @classmethod
    def _check_no_newlines(cls, v: str, info) -> str:
        return reject_newlines(v, info.field_name)


class CreateProjectRequest(BaseModel):
    name: str
    workdir: str = "."
    id: str | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        v = reject_newlines(v.strip(), "name")
        if not v:
            raise ValueError("Project name cannot be empty")
        return v[:80]

    @field_validator("workdir")
    @classmethod
    def _check_workdir(cls, v: str) -> str:
        return validate_workdir(v)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_spec_id(v)


class UpdateProjectRequest(BaseModel):
    name: str | None = None
    workdir: str | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = reject_newlines(v.strip(), "name")
        if not v:
            raise ValueError("Project name cannot be empty")
        return v[:80]

    @field_validator("workdir")
    @classmethod
    def _check_workdir(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return validate_workdir(v)


class CreateSessionRequest(BaseModel):
    title: str = "New Session"
    model: str | None = None
    project_id: str = "default"


class UpdateSessionRequest(BaseModel):
    title: str | None = None
    project_id: str | None = None

    @field_validator("title")
    @classmethod
    def _check_title(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = reject_newlines(v.strip(), "title")
        if not v:
            raise ValueError("Session title cannot be empty")
        return v[:120]


class AttachmentItem(BaseModel):
    name: str
    rel_path: str
    content_type: str = "application/octet-stream"
    size: int = 0
    is_image: bool = False

    @field_validator("rel_path")
    @classmethod
    def _check_rel_path(cls, v: str) -> str:
        cleaned = v.strip().replace("\\", "/")
        if not cleaned.startswith("uploads/") or ".." in cleaned.split("/") or "\x00" in cleaned:
            raise ValueError("Attachment rel_path must be inside uploads/")
        return cleaned


class UploadFileItem(BaseModel):
    name: str
    content_type: str = "application/octet-stream"
    data_base64: str


class UploadFilesRequest(BaseModel):
    files: list[UploadFileItem] = Field(default_factory=list)


class PromptRequest(BaseModel):
    prompt: str
    model: str | None = None
    mode: Literal["default", "accept-edits", "auto", "plan"] = "default"
    attachments: list[AttachmentItem] = Field(default_factory=list)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["auto_approve", "deny"]
    reason: str = ""
