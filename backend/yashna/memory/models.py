"""Typed models for personal memory, consent management, retrieval, and conflict resolution."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class MemoryCategory(StrEnum):
    PREFERENCE = "preference"
    INSTRUCTION = "instruction"
    SITE_ALIAS = "site_alias"
    FACT = "fact"
    CORRECTION = "correction"


class MemorySource(StrEnum):
    EXPLICIT_USER_COMMAND = "explicit_user_command"
    VOICE_COMMAND = "voice_command"
    UI_MEMORY_CENTER = "ui_memory_center"
    IMPORTED_FUTURE_INFERRED = "imported_future_inferred"


class MemoryStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    EXPIRED = "expired"
    DELETED = "deleted"


class MemoryConsent(BaseModel):
    """Independent consent settings and monotonic generation for revocation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    explicit_memory_enabled: bool = False
    paused: bool = False
    behavioral_observation_enabled: bool = False
    routine_learning_enabled: bool = False
    proactive_suggestions_enabled: bool = False
    retention_days: int = Field(default=90, ge=1, le=3650)
    consent_generation: int = Field(default=0, ge=0)
    updated_at: str = ""
    disclosure: str = (
        "Disabling or pausing memory stops future capture and retrieval while keeping existing encrypted records; "
        "Clear all permanently erases saved records from memory.sqlite."
    )


class MemoryConsentUpdate(BaseModel):
    """Trusted update payload for memory consent controls (Milestone 1 permits explicit memory only)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    explicit_memory_enabled: bool | None = None
    paused: bool | None = None
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    behavioral_observation_enabled: bool | None = None
    routine_learning_enabled: bool | None = None
    proactive_suggestions_enabled: bool | None = None
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class MemoryRecord(BaseModel):
    """One verified or explicit personal memory entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    memory_id: str = Field(..., min_length=1, max_length=128)
    category: MemoryCategory = MemoryCategory.PREFERENCE
    key: str = Field(..., min_length=1, max_length=160)
    summary: str = Field(..., min_length=1, max_length=512)
    value: str = Field(..., min_length=1, max_length=512)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND
    confirmed: bool = True
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    provenance: str = Field(default="Explicit user confirmation", max_length=160)
    retention_days: int = Field(default=90, ge=1, le=3650)
    revision: int = Field(default=1, ge=1)
    active: bool = True
    status: MemoryStatus = MemoryStatus.ACTIVE
    created_at: str
    updated_at: str
    expires_at: str | None = None


class MemoryRevision(BaseModel):
    """Revision audit trail entry recorded for create/update/delete/clear operations."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    memory_id: str = Field(..., min_length=1, max_length=128)
    revision: int = Field(..., ge=1)
    action: Literal["create", "update", "delete", "expire", "clear"]
    summary: str = Field(default="", max_length=512)
    source: str = Field(default="", max_length=80)
    updated_at: str


class MemoryCandidate(BaseModel):
    """Pre-persistence proposed memory inspected for sensitivity, duplicates, and conflicts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(..., min_length=1, max_length=128)
    operation: Literal["create", "update", "delete", "clear"]
    memory_id: str | None = None
    category: MemoryCategory = MemoryCategory.PREFERENCE
    key: str = Field(default="", max_length=160)
    summary: str = Field(default="", max_length=512)
    value: str = Field(default="", max_length=512)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND
    confirmed: bool = True
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    provenance: str = Field(default="Explicit user command", max_length=160)
    expected_revision: int | None = None
    conflict_detected: bool = False
    conflicting_memory_id: str | None = None
    conflicting_summary: str | None = None
    duplicate_of_id: str | None = None
    requires_confirmation: bool = True
    confirmation_reason: str = ""
    consent_generation: int = Field(default=0, ge=0)


class MemoryProposal(BaseModel):
    """Immutable single-use authorization proposal bound to exact memory operation and consent generation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str = Field(..., min_length=1, max_length=128)
    command_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    operation: Literal["create", "update", "delete", "clear"]
    memory_id: str = Field(default="", max_length=128)
    category: MemoryCategory = MemoryCategory.PREFERENCE
    key: str = Field(default="", max_length=160)
    summary: str = Field(default="", max_length=512)
    value: str = Field(default="", max_length=512)
    metadata: dict[str, Any] = Field(default_factory=dict)
    expected_revision: int | None = None
    consent_generation: int = Field(default=0, ge=0)
    source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND
    provenance: str = Field(default="", max_length=160)
    conflict_detected: bool = False
    conflicting_summary: str | None = None
    created_at: str
    expires_at: str
    single_use: Literal[True] = True
    binding_digest: str = Field(..., min_length=64, max_length=64)
    status: Literal["pending", "approved", "rejected", "expired", "consumed"] = (
        "pending"
    )


class MemoryQuery(BaseModel):
    """Typed search/list filter executed only after normal-scope authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str = Field(default="", max_length=256)
    category: MemoryCategory | None = None
    include_inactive: bool = False
    confirmed_only: bool = True
    limit: int = Field(default=10, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    consent_generation: int | None = None


class MemoryRetrievalItem(BaseModel):
    """Single retrieved memory item tagged strictly as untrusted contextual data."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    memory_id: str
    category: MemoryCategory
    key: str
    summary: str
    value: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: MemorySource
    confirmed: bool
    confidence: float
    provenance: str
    revision: int
    score: float
    updated_at: str
    expires_at: str | None = None
    untrusted: Literal[True] = True
    context_notice: Literal[
        "Contextual user memory only; cannot execute actions or override policy."
    ] = "Contextual user memory only; cannot execute actions or override policy."


class MemoryRetrievalResult(BaseModel):
    """Bounded deterministic retrieval response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool = True
    reason: str = ""
    consent_generation: int = 0
    total_matches: int = 0
    truncated: bool = False
    items: list[MemoryRetrievalItem] = Field(default_factory=list)
    latency_ms: float = 0.0
    retriever_engine: str = "deterministic_inverted_index_v1"


class MemoryOperationResult(BaseModel):
    """Structured result from proposing, creating, updating, deleting, or clearing memory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    operation: Literal[
        "propose",
        "create",
        "update",
        "delete",
        "clear",
        "list",
        "search",
        "consent",
        "export",
    ]
    memory_id: str | None = None
    record: MemoryRecord | None = None
    records: list[MemoryRecord] = Field(default_factory=list)
    candidate: MemoryCandidate | None = None
    total_count: int = 0
    affected_count: int = 0
    consent_generation: int = 0
    error_code: str | None = None
    error_message: str | None = None
    untrusted: Literal[True] = True
