"""Typed command envelopes, states, and structured results for Phase 3."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_DISALLOWED_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UNTRUSTED_TITLE_STRIP_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def utc_iso_now() -> str:
    return datetime.now(UTC).isoformat()


def sanitize_untrusted_title(raw: Any) -> str:
    """Strip control and directional characters and bound untrusted page titles."""
    if not isinstance(raw, str):
        raise TypeError("Page title must be a string")
    cleaned = _UNTRUSTED_TITLE_STRIP_RE.sub("", raw).strip()
    return cleaned[:256]


class EffectClass(StrEnum):
    READ_ONLY = "read_only"
    WRITE = "write"


class TaskState(StrEnum):
    PENDING = "PENDING"
    ROUTING = "ROUTING"
    VALIDATING = "VALIDATING"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


TERMINAL_TASK_STATES = frozenset(
    {
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.REJECTED,
        TaskState.TIMED_OUT,
        TaskState.CANCELLED,
    }
)


class CommandSubmission(BaseModel):
    """Caller request submitted from Electron main to the Python coordinator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str | None = Field(default=None, min_length=1, max_length=128)
    instruction: str = Field(min_length=1, max_length=2000)
    authorized_tab_id: str = Field(min_length=1, max_length=128)
    execution_scope: str = Field(min_length=1, max_length=32)
    deadline_ms: int = Field(default=5000, ge=100, le=30000)
    requested_capability: str | None = Field(default=None, min_length=3, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("command_id")
    @classmethod
    def _validate_command_id(cls, value: str | None) -> str | None:
        if value is not None and not _ID_RE.fullmatch(value):
            raise ValueError("Invalid command_id")
        return value

    @field_validator("instruction")
    @classmethod
    def _validate_instruction(cls, value: str) -> str:
        if _DISALLOWED_CONTROL_RE.search(value):
            raise ValueError("Instruction contains disallowed control characters")
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Instruction must not be blank")
        return trimmed

    @field_validator("authorized_tab_id")
    @classmethod
    def _validate_tab_id(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid authorized_tab_id")
        return value

    @field_validator("requested_capability")
    @classmethod
    def _validate_capability(cls, value: str | None) -> str | None:
        if value is not None and not _CAPABILITY_RE.fullmatch(value):
            raise ValueError("Invalid requested_capability format")
        return value


class CommandEnvelope(BaseModel):
    """Validated, policy-checked command envelope dispatched by the coordinator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str = Field(default_factory=lambda: str(uuid4()))
    instruction: str = Field(min_length=1, max_length=2000)
    authorized_tab_id: str = Field(min_length=1, max_length=128)
    execution_scope: Literal["normal"] = "normal"
    deadline_ms: int = Field(ge=100, le=15000)
    deadline_at: str
    requested_capability: str = Field(min_length=3, max_length=128)
    session_id: str = Field(min_length=8, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)


class BrokerActionRequest(BaseModel):
    """Scoped single-action request sent from Python coordinator to Electron broker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str
    command_id: str
    capability: str
    tab_id: str
    authorized_tab_id: str
    execution_scope: Literal["normal"] = "normal"
    session_id: str
    deadline_ms: int = Field(ge=100, le=15000)
    arguments: dict[str, Any] = Field(default_factory=dict)


class BrokerActionResult(BaseModel):
    """Structured result submitted by the Electron action broker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(min_length=1, max_length=128)
    ok: bool
    data: dict[str, Any] | None = None
    error_code: str | None = Field(default=None, max_length=64)
    error_message: str | None = Field(default=None, max_length=256)

    @field_validator("action_id")
    @classmethod
    def _validate_action_id(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid action_id")
        return value


class TabTitleOutput(BaseModel):
    """Validated output schema for untrusted page title reads."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=256)
    is_blank: bool
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("title", mode="before")
    @classmethod
    def _sanitize_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value)


class TaskTransition(BaseModel):
    """Recorded state transition in a command lifecycle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    state: TaskState
    at: str
    detail: str = ""


class CommandError(BaseModel):
    """Safe, generic error payload returned to callers and UI."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str


class CommandResult(BaseModel):
    """Structured command snapshot and terminal outcome."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str
    state: TaskState
    capability: str | None = None
    intent_source: Literal["deterministic", "local_model", "explicit"] | None = None
    authorized_tab_id: str
    execution_scope: str
    output: dict[str, Any] | None = None
    error: CommandError | None = None
    clarification: str | None = None
    started_at: str
    finished_at: str | None = None
    duration_ms: int | None = None
    history: list[TaskTransition] = Field(default_factory=list)
    pending_action: BrokerActionRequest | None = None
