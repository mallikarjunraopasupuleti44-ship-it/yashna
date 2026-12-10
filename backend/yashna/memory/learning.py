"""Extension interfaces for future Phase 6 Milestone 2+ behavioral learning and semantic retrieval."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class ActivityObservationEvent(BaseModel):
    """Sanitized activity telemetry schema for future consent-backed observation (inactive in M1)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str
    event_type: Literal[
        "tab_visit", "command_executed", "workflow_completed", "user_correction"
    ]
    origin: str = ""
    capability: str = ""
    execution_scope: Literal["normal"] = "normal"
    timestamp: str
    sanitized_label: str = ""


class WorkflowPatternCandidate(BaseModel):
    """Future inferred recurring pattern — never auto-activated or granted execution permissions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pattern_id: str
    description: str
    support_count: int = Field(ge=1)
    confidence: float = Field(ge=0.0, le=1.0)
    confirmed: Literal[False] = False
    requires_explicit_activation: Literal[True] = True
    can_grant_execution_permission: Literal[False] = False


class PreferenceInferenceResult(BaseModel):
    """Future inferred candidate preference kept strictly separate from explicit confirmed memories."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    inferred_value: str
    confidence: float = Field(ge=0.0, le=1.0)
    confirmed: Literal[False] = False


class RoutineSuggestion(BaseModel):
    """Future opt-in routine workflow suggestion presented for explicit user activation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    suggestion_id: str
    title: str
    proposed_steps: list[str] = Field(default_factory=list)
    approved_by_user: bool = False
    can_auto_execute: Literal[False] = False


class UserCorrectionFeedback(BaseModel):
    """Future explicit user feedback signal correcting an inference or assistant behavior."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    correction_id: str
    target_id: str
    feedback_kind: Literal["reject_suggestion", "edit_preference", "confirm_fact"]
    note: str = Field(default="", max_length=256)
    recorded_at: str


class BehavioralObserverProtocol(Protocol):
    """Future opt-in browser/command observation hook (always disabled in Milestone 1)."""

    def is_enabled(self) -> bool: ...

    def record_event(self, event: ActivityObservationEvent) -> bool: ...


class PreferenceInferencerProtocol(Protocol):
    """Future offline preference inference engine returning unconfirmed candidates only."""

    def infer(
        self, events: list[ActivityObservationEvent]
    ) -> list[PreferenceInferenceResult]: ...


class EmbeddingProviderProtocol(Protocol):
    """Future local embedding generator for semantic memory retrieval (not loaded in M1)."""

    def model_name(self) -> str: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class DisabledBehavioralObserver:
    """Default no-op Milestone 1 observer ensuring zero passive surveillance."""

    def is_enabled(self) -> bool:
        return False

    def record_event(self, event: ActivityObservationEvent) -> bool:
        _ = event
        return False
