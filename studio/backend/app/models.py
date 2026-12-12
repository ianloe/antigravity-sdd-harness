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


class CreateSessionRequest(BaseModel):
    title: str = "New Session"
    model: str | None = None


class PromptRequest(BaseModel):
    prompt: str
    model: str | None = None
    mode: Literal["default", "accept-edits", "auto", "plan"] = "default"


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["auto_approve", "deny"]
    reason: str = ""
