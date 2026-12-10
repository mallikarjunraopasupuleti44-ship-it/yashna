"""Typed command envelopes, multi-step plans, proposals, states, and structured results."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..memory.models import MemoryProposal

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_DISALLOWED_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UNTRUSTED_STRIP_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]"
)
_UNTRUSTED_SINGLELINE_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def utc_iso_now() -> str:
    return datetime.now(UTC).isoformat()


def sanitize_untrusted_title(raw: Any, max_len: int = 256) -> str:
    """Strip control and directional characters and bound untrusted single-line text."""
    if not isinstance(raw, str):
        raise TypeError("Text value must be a string")
    cleaned = _UNTRUSTED_SINGLELINE_RE.sub("", raw).strip()
    return cleaned[:max_len]


def sanitize_untrusted_text(raw: Any, max_len: int = 4000) -> str:
    """Strip unsafe control/directional characters while preserving safe line breaks."""
    if not isinstance(raw, str):
        raise TypeError("Page text must be a string")
    cleaned = _UNTRUSTED_STRIP_RE.sub("", raw).replace("\r\n", "\n").strip()
    return cleaned[:max_len]


def sanitize_http_url(raw: Any, *, allow_blank: bool = False) -> str:
    """Keep only HTTP(S) origin and path without credentials, queries, or fragments."""
    if not isinstance(raw, str):
        raise TypeError("URL must be a string")
    trimmed = _UNTRUSTED_SINGLELINE_RE.sub("", raw).strip()
    if not trimmed or trimmed == "about:blank":
        if allow_blank:
            return ""
        raise ValueError("Blank URL is not allowed")
    parsed = urlparse(trimmed)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Only HTTP(S) URLs without credentials are allowed")
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    path = parsed.path or "/"
    return f"{parsed.scheme}://{netloc}{path}"[:512]


def validate_navigation_http_url(raw: Any) -> str:
    """Validate an explicit HTTP(S) navigation URL without credentials or control chars."""
    if not isinstance(raw, str):
        raise TypeError("Navigation URL must be a string")
    trimmed = _UNTRUSTED_SINGLELINE_RE.sub("", raw).strip()
    if not trimmed or trimmed == "about:blank" or len(trimmed) > 2048:
        raise ValueError("Navigation URL must be a valid non-blank HTTP(S) address")
    if any(ch.isspace() for ch in trimmed):
        raise ValueError("Navigation URL must not contain whitespace")
    parsed = urlparse(trimmed)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Only HTTP(S) navigation URLs without credentials are allowed")
    return trimmed


class EffectClass(StrEnum):
    READ_ONLY = "read_only"
    USER_ACTION = "user_action"
    EXTERNAL_MESSAGE = "external_message"
    MEMORY_WRITE = "memory_write"
    WRITE = "write"


class TaskState(StrEnum):
    PENDING = "PENDING"
    QUEUED = "QUEUED"
    ROUTING = "ROUTING"
    PLANNING = "PLANNING"
    VALIDATING = "VALIDATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    EXECUTING = "EXECUTING"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    INTERRUPTED = "INTERRUPTED"
    UNCERTAIN = "UNCERTAIN"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


TERMINAL_TASK_STATES = frozenset(
    {
        TaskState.COMPLETED,
        TaskState.INTERRUPTED,
        TaskState.UNCERTAIN,
        TaskState.FAILED,
        TaskState.REJECTED,
        TaskState.TIMED_OUT,
        TaskState.CANCELLED,
    }
)


class TabSummaryContext(BaseModel):
    """Sanitized open normal-tab metadata supplied by Electron main."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=256)
    sanitized_url: str = Field(default="", max_length=512)
    is_active: bool = False
    is_blank: bool = True
    loading: bool = False
    can_go_back: bool = False
    can_go_forward: bool = False
    doc_revision: int = Field(default=0, ge=0)

    @field_validator("tab_id")
    @classmethod
    def _validate_tab_id(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid tab_id")
        return value

    @field_validator("title", mode="before")
    @classmethod
    def _clean_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _clean_url(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )


class BrowserContextSnapshot(BaseModel):
    """Trusted browser-shell snapshot of authorized normal tabs and active navigation state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    active_tab_id: str = Field(default="", max_length=128)
    doc_revision: int = Field(default=0, ge=0)
    back_url: str = Field(default="", max_length=512)
    back_title: str = Field(default="", max_length=256)
    forward_url: str = Field(default="", max_length=512)
    forward_title: str = Field(default="", max_length=256)
    open_tabs: list[TabSummaryContext] = Field(default_factory=list, max_length=64)

    @field_validator("back_url", "forward_url", mode="before")
    @classmethod
    def _clean_history_url(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )

    @field_validator("back_title", "forward_title", mode="before")
    @classmethod
    def _clean_history_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)


class CommandSubmission(BaseModel):
    """Caller request submitted from Electron main to the Python coordinator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str | None = Field(default=None, min_length=1, max_length=128)
    task_id: str | None = Field(default=None, min_length=1, max_length=128)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=128)
    instruction: str = Field(min_length=1, max_length=2000)
    authorized_tab_id: str = Field(min_length=1, max_length=128)
    execution_scope: str = Field(min_length=1, max_length=32)
    execution_mode: Literal["foreground", "background"] = "foreground"
    priority: int = Field(default=5, ge=1, le=10)
    deadline_ms: int = Field(default=45000, ge=100, le=120000)
    approval_ttl_ms: int = Field(default=30000, ge=100, le=120000)
    requested_capability: str | None = Field(default=None, min_length=3, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    browser_context: BrowserContextSnapshot | None = None
    workflow_id: str | None = Field(default=None, min_length=1, max_length=128)
    workflow_version: str | None = Field(default=None, min_length=1, max_length=32)
    schedule_id: str | None = Field(default=None, min_length=1, max_length=128)
    task_owned_tab_id: str | None = Field(default=None, min_length=1, max_length=128)
    release_task_tab_on_finish: bool = False
    depends_on_task_ids: list[str] = Field(default_factory=list, max_length=6)

    @field_validator(
        "command_id",
        "task_id",
        "conversation_id",
        "workflow_id",
        "schedule_id",
        "task_owned_tab_id",
    )
    @classmethod
    def _validate_ids(cls, value: str | None) -> str | None:
        if value is not None and not _ID_RE.fullmatch(value):
            raise ValueError("Invalid identifier")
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
    deadline_ms: int = Field(ge=100, le=120000)
    deadline_at: str
    requested_capability: str = Field(min_length=3, max_length=128)
    session_id: str = Field(min_length=8, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)


class PlanStep(BaseModel):
    """Single validated step inside an execution plan."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str = Field(min_length=1, max_length=32)
    action_id: str = Field(default_factory=lambda: str(uuid4()))
    capability: str = Field(min_length=3, max_length=128)
    depends_on: list[str] = Field(default_factory=list, max_length=6)
    authorized_tab_id: str = Field(min_length=1, max_length=128)
    target_element_id: str | None = Field(default=None, max_length=128)
    target_origin: str = Field(default="", max_length=256)
    expected_doc_revision: int = Field(default=0, ge=0)
    execution_scope: Literal["normal"] = "normal"
    expected_output: str = Field(min_length=1, max_length=64)
    requires_approval: bool = False
    arguments: dict[str, Any] = Field(default_factory=dict)
    preconditions: list[str] = Field(default_factory=list, max_length=12)
    expected_postconditions: list[str] = Field(default_factory=list, max_length=12)
    deadline_ms: int = Field(default=15000, ge=100, le=60000)
    verification_method: str = Field(
        default="schema_and_metadata_recheck", max_length=64
    )

    @property
    def approved_parameters(self) -> dict[str, Any]:
        return dict(self.arguments)

    @field_validator("step_id")
    @classmethod
    def _validate_step_id(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid step_id")
        return value


class ExecutionPlan(BaseModel):
    """Immutable, pre-validated multi-step execution plan."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str = Field(default_factory=lambda: str(uuid4()))
    command_id: str = Field(min_length=1, max_length=128)
    authorized_tab_id: str = Field(min_length=1, max_length=128)
    execution_scope: Literal["normal"] = "normal"
    interpretation: str = Field(min_length=1, max_length=256)
    source: Literal["deterministic", "local_model"]
    model_name: str | None = Field(default=None, max_length=128)
    requires_approval: bool = False
    steps: list[PlanStep] = Field(min_length=1, max_length=6)


class ApprovedActionStepSummary(BaseModel):
    """Exact bound metadata for one user-approved interactive step inside an ActionProposal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str = Field(min_length=1, max_length=32)
    action_id: str = Field(min_length=1, max_length=128)
    capability: str = Field(min_length=3, max_length=128)
    action_label: str = Field(min_length=1, max_length=128)
    target_element_id: str | None = Field(default=None, max_length=128)
    target_origin: str = Field(default="", max_length=256)
    expected_doc_revision: int = Field(default=0, ge=0)
    parameters: dict[str, Any] = Field(default_factory=dict)
    expected_effect: str = Field(min_length=1, max_length=256)
    verification_method: str = Field(default="", max_length=64)


class ActionProposal(BaseModel):
    """Explicit single-use confirmation payload bound to exact target, revision, and deadline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str = Field(default_factory=lambda: str(uuid4()))
    command_id: str = Field(min_length=1, max_length=128)
    step_id: str = Field(min_length=1, max_length=32)
    capability: str = Field(min_length=3, max_length=128)
    action_label: str = Field(min_length=1, max_length=128)
    target_tab_id: str = Field(min_length=1, max_length=128)
    target_tab_title: str = Field(default="", max_length=256)
    target_scope: Literal["normal"] = "normal"
    destination: str = Field(min_length=1, max_length=2048)
    destination_tab_id: str | None = Field(default=None, max_length=128)
    expected_effect: str = Field(min_length=1, max_length=256)
    parameters: dict[str, Any] = Field(default_factory=dict)
    approved_steps: list[ApprovedActionStepSummary] = Field(
        default_factory=list, max_length=6
    )
    document_revision: int = Field(ge=0)
    page_url: str = Field(default="", max_length=512)
    session_id: str = Field(min_length=8, max_length=128)
    binding_digest: str = Field(min_length=32, max_length=128)
    created_at: str
    expires_at: str
    single_use: Literal[True] = True
    status: Literal["pending", "approved", "rejected", "expired", "consumed"] = (
        "pending"
    )


MessageDispatchStage = Literal[
    "PREPARED",
    "AWAITING_APPROVAL",
    "AUTHORIZED",
    "DISPATCHING",
    "VERIFYING",
    "SENT",
    "REJECTED",
    "CANCELLED",
    "FAILED",
    "UNCERTAIN",
]


class MessagingIntent(BaseModel):
    """Typed external messaging intent extracted without rewriting user message wording."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    application: Literal["whatsapp"] = "whatsapp"
    recipient: str = Field(default="", max_length=160)
    message_text: str = Field(default="", max_length=500)
    command_id: str = Field(min_length=1, max_length=128)
    authorized_session_id: str = Field(default="", max_length=128)
    execution_mode: Literal["foreground", "background"] = "background"
    required_capabilities: list[str] = Field(default_factory=list, max_length=8)


class MessageProposal(BaseModel):
    """Immutable single-use authorization contract for an individual WhatsApp message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str = Field(default_factory=lambda: str(uuid4()))
    command_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=8, max_length=128)
    authorized_tab_id: str = Field(min_length=1, max_length=128)
    origin: str = Field(min_length=8, max_length=256)
    environment_mode: Literal["live_whatsapp", "local_acceptance_fixture"] = (
        "live_whatsapp"
    )
    verified_recipient_name: str = Field(min_length=1, max_length=160)
    verified_chat_id: str = Field(min_length=1, max_length=160)
    recipient_kind: Literal["individual"] = "individual"
    exact_message_text: str = Field(min_length=1, max_length=500)
    replace_draft: bool = False
    document_revision: int = Field(ge=0)
    conversation_revision: str = Field(min_length=1, max_length=128)
    emergency_generation: int = Field(default=0, ge=0)
    created_at: str
    expires_at: str
    single_use: Literal[True] = True
    binding_digest: str = Field(min_length=32, max_length=128)
    status: Literal["pending", "approved", "rejected", "expired", "consumed"] = (
        "pending"
    )


class ApprovalDecisionSubmission(BaseModel):
    """User approval/rejection submission from trusted Electron main UI."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str = Field(min_length=1, max_length=128)
    binding_digest: str | None = Field(default=None, min_length=32, max_length=128)


class BrokerActionRequest(BaseModel):
    """Scoped single-action request sent from Python coordinator to Electron broker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str
    command_id: str
    step_id: str = "s1"
    capability: str
    tab_id: str
    authorized_tab_id: str
    execution_scope: Literal["normal"] = "normal"
    session_id: str
    deadline_ms: int = Field(ge=100, le=120000)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_token: dict[str, Any] | None = None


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
        return sanitize_untrusted_title(value, 256)


class TabUrlOutput(BaseModel):
    """Validated output schema for sanitized normal-tab URLs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    sanitized_url: str = Field(max_length=512)
    origin: str = Field(max_length=256)
    pathname: str = Field(max_length=256)
    is_blank: bool
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _sanitize_url(cls, value: Any) -> str:
        return sanitize_http_url(value, allow_blank=True)

    @field_validator("origin", "pathname", mode="before")
    @classmethod
    def _sanitize_parts(cls, value: Any) -> str:
        return sanitize_untrusted_title(value, 256)


class TabTextOutput(BaseModel):
    """Validated output schema for bounded visible page text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=256)
    sanitized_url: str = Field(max_length=512)
    text: str = Field(max_length=4000)
    char_count: int = Field(ge=0, le=4000)
    truncated: bool
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("title", mode="before")
    @classmethod
    def _sanitize_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value, 256)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _sanitize_url(cls, value: Any) -> str:
        return sanitize_http_url(value, allow_blank=True)

    @field_validator("text", mode="before")
    @classmethod
    def _sanitize_body(cls, value: Any) -> str:
        return sanitize_untrusted_text(value, 4000)


class PageHeading(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    level: int = Field(ge=1, le=6)
    text: str = Field(min_length=1, max_length=160)

    @field_validator("text", mode="before")
    @classmethod
    def _sanitize_heading(cls, value: Any) -> str:
        return sanitize_untrusted_title(value, 160)


class PageLink(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(max_length=120)
    sanitized_url: str = Field(min_length=1, max_length=512)

    @field_validator("text", mode="before")
    @classmethod
    def _sanitize_label(cls, value: Any) -> str:
        return sanitize_untrusted_title(value, 120)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _sanitize_href(cls, value: Any) -> str:
        return sanitize_http_url(value, allow_blank=False)


class TabHeadingsLinksOutput(BaseModel):
    """Validated output schema for visible headings and sanitized HTTP(S) links."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    headings: list[PageHeading] = Field(default_factory=list, max_length=25)
    links: list[PageLink] = Field(default_factory=list, max_length=30)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"


class TabMetadataOutput(BaseModel):
    """Validated output schema for permitted normal-tab metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=256)
    sanitized_url: str = Field(max_length=512)
    loading: bool
    can_go_back: bool
    can_go_forward: bool
    has_error: bool
    doc_revision: int = Field(default=0, ge=0)
    back_url: str = Field(default="", max_length=512)
    back_title: str = Field(default="", max_length=256)
    forward_url: str = Field(default="", max_length=512)
    forward_title: str = Field(default="", max_length=256)
    execution_scope: Literal["normal"] = "normal"
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("title", "back_title", "forward_title", mode="before")
    @classmethod
    def _sanitize_titles(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)

    @field_validator("sanitized_url", "back_url", "forward_url", mode="before")
    @classmethod
    def _sanitize_urls(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )


class TabSummaryOutput(BaseModel):
    """Validated output schema for webpage summaries treated as untrusted data."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=256)
    sanitized_url: str = Field(max_length=512)
    summary: str = Field(max_length=1200)
    key_points: list[str] = Field(default_factory=list, max_length=5)
    summary_source: Literal["deterministic", "local_model"]
    model_name: str | None = Field(default=None, max_length=128)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("title", mode="before")
    @classmethod
    def _sanitize_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value, 256)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _sanitize_url(cls, value: Any) -> str:
        return sanitize_http_url(value, allow_blank=True)

    @field_validator("summary", mode="before")
    @classmethod
    def _sanitize_summary(cls, value: Any) -> str:
        return sanitize_untrusted_text(value, 1200)

    @field_validator("key_points", mode="before")
    @classmethod
    def _sanitize_points(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            raise TypeError("key_points must be a list")
        return [
            sanitize_untrusted_title(item, 240)
            for item in value[:5]
            if isinstance(item, str) and item.strip()
        ]


class TabNavigationOutput(BaseModel):
    """Validated output schema for verified normal-tab navigation or reload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    created_tab_id: str | None = Field(default=None, max_length=128)
    action: Literal[
        "navigate", "open_new", "reload", "go_back", "go_forward", "activate_link"
    ]
    requested_url: str = Field(default="", max_length=2048)
    sanitized_final_url: str = Field(max_length=512)
    title: str = Field(max_length=256)
    redirected: bool = False
    verified: Literal[True] = True
    document_revision: int = Field(default=0, ge=0)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("title", mode="before")
    @classmethod
    def _sanitize_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)

    @field_validator("sanitized_final_url", mode="before")
    @classmethod
    def _sanitize_final(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )

    @field_validator("requested_url", mode="before")
    @classmethod
    def _clean_requested(cls, value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            return ""
        return validate_navigation_http_url(value)


class TabSwitchOutput(BaseModel):
    """Validated output schema for switching between authorized normal tabs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    previous_tab_id: str = Field(min_length=1, max_length=128)
    target_tab_id: str = Field(min_length=1, max_length=128)
    target_title: str = Field(default="", max_length=256)
    sanitized_url: str = Field(default="", max_length=512)
    verified: Literal[True] = True
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("target_title", mode="before")
    @classmethod
    def _sanitize_title(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _sanitize_url(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )


class SelectOptionDescriptor(BaseModel):
    """Sanitized visible option for dropdown/combobox inspection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: str = Field(default="", max_length=160)
    label: str = Field(default="", max_length=160)
    selected: bool = False
    disabled: bool = False

    @field_validator("value", "label", mode="before")
    @classmethod
    def _clean_opt(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)


class PageElementDescriptor(BaseModel):
    """Structured representation of a visible webpage control bound to tab, origin, and revision."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    element_id: str = Field(min_length=3, max_length=128)
    role: Literal[
        "button",
        "link",
        "textbox",
        "searchbox",
        "combobox",
        "checkbox",
        "radio",
    ]
    tag: str = Field(default="", max_length=32)
    accessible_name: str = Field(default="", max_length=160)
    enabled: bool = True
    visible: Literal[True] = True
    in_viewport: bool = True
    sensitive: bool = False
    sensitivity_reason: str = Field(default="", max_length=64)
    checked: bool | None = None
    value_preview: str = Field(default="", max_length=160)
    has_value: bool = False
    selected_option: str = Field(default="", max_length=160)
    options: list[SelectOptionDescriptor] = Field(default_factory=list, max_length=40)
    heading_context: str = Field(default="", max_length=160)

    @field_validator(
        "accessible_name",
        "sensitivity_reason",
        "value_preview",
        "selected_option",
        "heading_context",
        mode="before",
    )
    @classmethod
    def _clean_fields(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)


class PageStructureOutput(BaseModel):
    """Structured untrusted representation of an authorized webpage for planning."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=256)
    sanitized_url: str = Field(default="", max_length=512)
    origin: str = Field(default="", max_length=256)
    document_revision: int = Field(default=0, ge=0)
    loading: bool = False
    adapter_id: str = Field(default="generic_web", max_length=64)
    adapter_version: str = Field(default="1.0.0", max_length=32)
    page_state: str = Field(default="interactive_page", max_length=64)
    login_state: str = Field(default="unknown", max_length=32)
    blocked_reason: str | None = Field(default=None, max_length=256)
    visible_alert_text: str = Field(default="", max_length=512)
    landmarks: list[str] = Field(default_factory=list, max_length=16)
    headings: list[PageHeading] = Field(default_factory=list, max_length=25)
    elements: list[PageElementDescriptor] = Field(default_factory=list, max_length=60)
    inspect_latency_ms: int = Field(default=0, ge=0)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("title", "visible_alert_text", "origin", mode="before")
    @classmethod
    def _clean_page_text(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 512)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _clean_url(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )


class ActionVerificationReport(BaseModel):
    """Structured precondition/postcondition audit outcome for a step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: str = Field(default="metadata_recheck", max_length=64)
    preconditions_met: bool = True
    postconditions_met: bool = True
    verified: bool = True
    uncertain: bool = False
    detail: str = Field(default="", max_length=256)
    verify_latency_ms: int = Field(default=0, ge=0)


class WhatsAppCandidate(BaseModel):
    """Bounded visible WhatsApp chat search candidate (never harvests address book)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chat_id: str = Field(min_length=1, max_length=160)
    display_name: str = Field(min_length=1, max_length=160)
    recipient_kind: Literal["individual", "group", "broadcast"] = "individual"
    match_type: Literal["exact", "normalized", "partial"] = "partial"
    selected: bool = False

    @field_validator("display_name", mode="before")
    @classmethod
    def _clean_disp(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)


class WhatsAppSessionOutput(BaseModel):
    """Validated session-readiness output for WhatsApp Web or test fixture."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    sanitized_url: str = Field(default="", max_length=512)
    origin: str = Field(default="", max_length=256)
    environment_mode: Literal["live_whatsapp", "local_acceptance_fixture"] = (
        "live_whatsapp"
    )
    adapter_version: str = Field(default="1.0.0", max_length=32)
    page_state: Literal[
        "ready",
        "qr_login_required",
        "expired",
        "security_challenge",
        "layout_changed",
        "not_whatsapp",
    ]
    login_state: Literal[
        "authenticated",
        "logged_out",
        "expired",
        "challenge_required",
        "unknown",
    ]
    active_chat_id: str = Field(default="", max_length=160)
    active_recipient_name: str = Field(default="", max_length=160)
    active_recipient_kind: Literal["individual", "group", "none"] = "none"
    has_unsent_draft: bool = False
    draft_char_count: int = Field(default=0, ge=0)
    document_revision: int = Field(default=0, ge=0)
    conversation_revision: str = Field(default="", max_length=128)
    pre_dispatch_out_count: int = Field(default=0, ge=0)
    blocked_reason: str | None = Field(default=None, max_length=256)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("active_recipient_name", mode="before")
    @classmethod
    def _clean_active_name(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)

    @field_validator("sanitized_url", mode="before")
    @classmethod
    def _clean_wa_url(cls, value: Any) -> str:
        return sanitize_http_url(
            value if isinstance(value, str) else "", allow_blank=True
        )


class WhatsAppRecipientResolveOutput(BaseModel):
    """Validated recipient disambiguation and active-chat preflight output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    sanitized_url: str = Field(default="", max_length=512)
    origin: str = Field(default="", max_length=256)
    environment_mode: Literal["live_whatsapp", "local_acceptance_fixture"] = (
        "live_whatsapp"
    )
    query: str = Field(default="", max_length=160)
    page_state: str = Field(default="ready", max_length=64)
    resolution_status: Literal[
        "matched",
        "ambiguous",
        "not_found",
        "group_only",
        "draft_conflict",
        "logged_out",
        "expired",
        "layout_changed",
        "unsupported",
    ]
    verified_chat_id: str = Field(default="", max_length=160)
    verified_recipient_name: str = Field(default="", max_length=160)
    recipient_kind: Literal["individual", "group", "none"] = "none"
    candidates: list[WhatsAppCandidate] = Field(default_factory=list, max_length=10)
    has_unsent_draft: bool = False
    draft_char_count: int = Field(default=0, ge=0)
    document_revision: int = Field(default=0, ge=0)
    conversation_revision: str = Field(default="", max_length=128)
    pre_dispatch_out_count: int = Field(default=0, ge=0)
    last_outgoing_signature: str = Field(default="", max_length=128)
    reason: str = Field(default="", max_length=256)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("verified_recipient_name", "query", mode="before")
    @classmethod
    def _clean_rec(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)


class WhatsAppMessageSendOutput(BaseModel):
    """Minimal, privacy-safe verified result of dispatching one WhatsApp message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    origin: str = Field(default="", max_length=256)
    environment_mode: Literal["live_whatsapp", "local_acceptance_fixture"] = (
        "live_whatsapp"
    )
    verified_chat_id: str = Field(min_length=1, max_length=160)
    verified_recipient_name: str = Field(min_length=1, max_length=160)
    recipient_kind: Literal["individual"] = "individual"
    exact_message_length: int = Field(ge=1, le=500)
    dispatch_stage: MessageDispatchStage
    message_prepared: bool
    message_submitted: bool
    message_observed: bool
    delivery_status: Literal[
        "not_exposed",
        "sent_single_check",
        "delivered_double_check",
        "read_blue_check",
        "uncertain",
    ] = "not_exposed"
    verified: bool
    uncertain: bool = False
    document_revision: int = Field(default=0, ge=0)
    conversation_revision: str = Field(default="", max_length=128)
    observed_detail: str = Field(default="", max_length=256)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator("verified_recipient_name", mode="before")
    @classmethod
    def _clean_sent_name(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)


class PageActionOutput(BaseModel):
    """Validated verified outcome for controlled webpage DOM/UI interactions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    action: Literal[
        "click",
        "focus",
        "type",
        "clear",
        "select_option",
        "toggle_checkbox",
        "scroll",
    ]
    element_id: str | None = Field(default=None, max_length=128)
    element_role: str = Field(default="", max_length=32)
    element_name: str = Field(default="", max_length=160)
    origin: str = Field(default="", max_length=256)
    document_revision: int = Field(default=0, ge=0)
    value_preview: str = Field(default="", max_length=160)
    checked: bool | None = None
    selected_option: str = Field(default="", max_length=160)
    scroll_y: int = Field(default=0, ge=0)
    verified: bool = True
    uncertain: bool = False
    uncertain_reason: str | None = Field(default=None, max_length=256)
    observed_detail: str = Field(default="", max_length=256)
    post_text_preview: str = Field(default="", max_length=600)
    adapter_id: str = Field(default="generic_web", max_length=64)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator(
        "element_name",
        "origin",
        "value_preview",
        "selected_option",
        "observed_detail",
        mode="before",
    )
    @classmethod
    def _clean_single(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)

    @field_validator("post_text_preview", mode="before")
    @classmethod
    def _clean_post(cls, value: Any) -> str:
        return sanitize_untrusted_text(value if isinstance(value, str) else "", 600)


class PageWaitOutput(BaseModel):
    """Validated outcome from bounded dynamic DOM wait condition polling."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tab_id: str = Field(min_length=1, max_length=128)
    query: str = Field(default="", max_length=160)
    target_role: str = Field(default="", max_length=32)
    origin: str = Field(default="", max_length=256)
    document_revision: int = Field(default=0, ge=0)
    found: bool = True
    matched_element_id: str | None = Field(default=None, max_length=128)
    matched_label: str = Field(default="", max_length=160)
    waited_ms: int = Field(default=0, ge=0)
    verified: Literal[True] = True
    observed_detail: str = Field(default="", max_length=256)
    untrusted: Literal[True] = True
    source: Literal["normal_browser_tab"] = "normal_browser_tab"

    @field_validator(
        "query", "origin", "matched_label", "observed_detail", mode="before"
    )
    @classmethod
    def _clean_wait(cls, value: Any) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 256)


class ExecutionMetrics(BaseModel):
    """Timing breakdown across understand, inspect, plan, execute, and verify stages."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inspect_latency_ms: int = Field(default=0, ge=0)
    resolution_latency_ms: int = Field(default=0, ge=0)
    planning_latency_ms: int = Field(default=0, ge=0)
    execution_latency_ms: int = Field(default=0, ge=0)
    verification_latency_ms: int = Field(default=0, ge=0)
    total_latency_ms: int = Field(default=0, ge=0)


class ConversationActionOutput(BaseModel):
    """Validated output schema for local conversation and task-control actions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal[
        "reset", "cancel", "list_tasks", "pause", "resume", "memory_consent"
    ] = "reset"
    conversation_id: str
    message: str
    cancelled_command_ids: list[str] = Field(default_factory=list)
    affected_task_ids: list[str] = Field(default_factory=list)
    tasks: list[dict[str, Any]] = Field(default_factory=list)
    untrusted: Literal[False] = False
    source: Literal["assistant_session"] = "assistant_session"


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


class PlanStepResult(BaseModel):
    """Execution progress and verified output for a single plan step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str
    action_id: str = ""
    capability: str
    depends_on: list[str] = Field(default_factory=list)
    target_element_id: str | None = None
    target_origin: str = ""
    expected_doc_revision: int = 0
    preconditions: list[str] = Field(default_factory=list)
    expected_postconditions: list[str] = Field(default_factory=list)
    verification_method: str = ""
    expected_output: str
    requires_approval: bool = False
    state: TaskState = TaskState.PENDING
    outcome_status: Literal["pending", "verified", "failed", "uncertain"] = "pending"
    verification: ActionVerificationReport | None = None
    duration_ms: int | None = None
    output: dict[str, Any] | None = None
    error: CommandError | None = None


class MemoryListOutput(BaseModel):
    """Privacy-safe list of active confirmed personal memories."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool = True
    consent_generation: int = 0
    total_count: int = 0
    records: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""
    untrusted: Literal[True] = True
    source: Literal["personal_memory"] = "personal_memory"


class MemorySearchOutput(BaseModel):
    """Deterministic retrieval output over active authorized personal memory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool = True
    consent_generation: int = 0
    query: str = ""
    total_matches: int = 0
    items: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""
    untrusted: Literal[True] = True
    source: Literal["personal_memory"] = "personal_memory"


class MemoryOperationOutput(BaseModel):
    """Structured result for proposing, creating, updating, deleting, or clearing personal memory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool = True
    operation: str = "propose"
    memory_id: str | None = None
    revision: int | None = None
    consent_generation: int = 0
    affected_count: int = 0
    summary: str = ""
    record: dict[str, Any] | None = None
    candidate: dict[str, Any] | None = None
    persisted_in_electron: bool = False
    untrusted: Literal[True] = True
    source: Literal["personal_memory"] = "personal_memory"


class CommandResult(BaseModel):
    """Structured command snapshot, multi-step plan progress, and terminal outcome."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str
    task_id: str | None = None
    conversation_id: str | None = None
    state: TaskState
    outcome_status: Literal[
        "pending",
        "verified",
        "failed",
        "uncertain",
        "rejected",
        "cancelled",
        "timed_out",
        "interrupted",
    ] = "pending"
    capability: str | None = None
    intent_source: Literal["deterministic", "local_model", "explicit"] | None = None
    interpretation: str | None = None
    model_name: str | None = None
    model_latency_ms: int | None = None
    authorized_tab_id: str
    execution_scope: str
    execution_mode: Literal["foreground", "background"] = "foreground"
    priority: int = 5
    workflow_id: str | None = None
    workflow_version: str | None = None
    schedule_id: str | None = None
    task_owned_tab_id: str | None = None
    emergency_generation: int = 0
    paused_at_step_id: str | None = None
    completed_step_ids: list[str] = Field(default_factory=list)
    dispatched_side_effect: bool = False
    recoverable: bool = False
    target_origin: str = ""
    target_url: str = ""
    target_title: str = ""
    plan: ExecutionPlan | None = None
    steps: list[PlanStepResult] = Field(default_factory=list)
    proposal: ActionProposal | None = None
    message_proposal: MessageProposal | None = None
    memory_proposal: MemoryProposal | None = None
    memory_context_used: list[dict[str, Any]] = Field(default_factory=list)
    dispatch_stage: MessageDispatchStage | None = None
    messaging_intent: MessagingIntent | None = None
    output: dict[str, Any] | None = None
    error: CommandError | None = None
    clarification: str | None = None
    metrics: ExecutionMetrics | None = None
    started_at: str
    finished_at: str | None = None
    duration_ms: int | None = None
    history: list[TaskTransition] = Field(default_factory=list)
    pending_action: BrokerActionRequest | None = None
