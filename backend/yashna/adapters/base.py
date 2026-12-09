"""Modular website adapter interface for structured webpage understanding and verification."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from yashna.commands.models import PageElementDescriptor, PageStructureOutput

AdapterLoginState = Literal[
    "authenticated",
    "logged_out",
    "expired",
    "challenge_required",
    "unknown",
]


class AdapterPageIdentification(BaseModel):
    """Structured recognition of the current website adapter and login/page state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    adapter_id: str
    adapter_version: str
    origin: str
    page_state: str
    login_state: AdapterLoginState = "unknown"
    blocked_reason: str | None = None
    layout_warnings: list[str] = Field(default_factory=list)


class AdapterElementMatch(BaseModel):
    """Result of resolving a natural-language target against inspected elements."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal[
        "matched",
        "ambiguous",
        "missing",
        "disabled",
        "sensitive",
        "layout_changed",
    ]
    element: PageElementDescriptor | None = None
    candidates: list[dict[str, str]] = Field(default_factory=list)
    reason: str = ""


def ensure_adapter_models_rebuilt() -> None:
    """Resolve deferred PageElementDescriptor forward reference without import cycles."""
    if not AdapterElementMatch.__pydantic_complete__:
        from yashna.commands.models import PageElementDescriptor

        AdapterElementMatch.model_rebuild(
            _types_namespace={"PageElementDescriptor": PageElementDescriptor}
        )


class AdapterVerificationResult(BaseModel):
    """Post-action verification decision returned by an adapter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["verified", "failed", "uncertain"]
    verified: bool
    uncertain: bool = False
    observed_detail: str = ""


class WebsiteAdapter(ABC):
    """Base contract for capability-scoped, versioned website adapters."""

    adapter_id: str = "generic_web"
    adapter_version: str = "1.0.0"
    supported_origins: tuple[str, ...] = ("http://*", "https://*")
    supported_capabilities: frozenset[str] = frozenset()

    @abstractmethod
    def matches_origin(self, origin: str, title: str = "") -> bool:
        """Return True if this adapter handles the inspected HTTP(S) origin."""

    def metadata(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "supported_origins": list(self.supported_origins),
            "supported_capabilities": sorted(self.supported_capabilities),
        }

    @abstractmethod
    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        """Identify page workflow state, login expiry, or security challenges."""

    @abstractmethod
    def resolve_element(
        self,
        snapshot: PageStructureOutput,
        *,
        query: str = "",
        preferred_roles: tuple[str, ...] = (),
        index: int | None = None,
    ) -> AdapterElementMatch:
        """Resolve a single unambiguous, non-sensitive visible target element."""

    @abstractmethod
    def verify_action(
        self,
        capability: str,
        *,
        broker_data: dict[str, Any],
        before_doc_revision: int = 0,
    ) -> AdapterVerificationResult:
        """Verify observable webpage state after executing an approved action."""
