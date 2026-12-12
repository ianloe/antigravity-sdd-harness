from typing import Any, Literal
from pydantic import BaseModel, Field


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
