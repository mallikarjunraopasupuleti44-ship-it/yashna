"""Strongly typed tool registry for YASHNA Phase 3."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import (
    ConversationActionOutput,
    EffectClass,
    MemoryListOutput,
    MemoryOperationOutput,
    MemorySearchOutput,
    PageActionOutput,
    PageStructureOutput,
    PageWaitOutput,
    TabHeadingsLinksOutput,
    TabMetadataOutput,
    TabNavigationOutput,
    TabSummaryOutput,
    TabSwitchOutput,
    TabTextOutput,
    TabTitleOutput,
    TabUrlOutput,
    WhatsAppMessageSendOutput,
    WhatsAppRecipientResolveOutput,
    WhatsAppSessionOutput,
    sanitize_http_url,
    sanitize_untrusted_text,
    sanitize_untrusted_title,
    validate_navigation_http_url,
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_OPAQUE_ELEMENT_ID_RE = re.compile(r"^el_[A-Za-z0-9_-]{2,64}$")
_SENSITIVE_FIELD_NAME_RE = re.compile(
    r"\b(?:password|passwd|passcode|pin|otp|one.?time|2fa|mfa|totp|verification\s*code|secret|token|api.?key|cookie|cvv|cvc|card.?number|credit.?card|debit|iban|routing|ssn|tax.?id|payment|billing|bank)\b",
    re.IGNORECASE,
)
_BLOCKED_ACTION_LABEL_RE = re.compile(
    r"\b(?:submit|pay\s*now|buy\s*now|purchase|checkout|place\s*order|confirm\s*payment|send\s*message|send\s*email|transfer|wire|delete\s*account|close\s*account)\b",
    re.IGNORECASE,
)


def _validate_opaque_element_id(value: str) -> str:
    if not _OPAQUE_ELEMENT_ID_RE.fullmatch(value):
        raise ValueError(
            "Element ID must be an opaque bound identifier (no CSS/XPath selectors)"
        )
    return value


def _validate_target_origin(value: str) -> str:
    if not value:
        return ""
    cleaned = sanitize_http_url(value, allow_blank=True)
    if not cleaned:
        return ""
    return "/".join(cleaned.split("/")[:3])


class _ElementTargetMixin(BaseModel):
    """Shared strict binding fields for opaque DOM element actions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    element_id: str = Field(min_length=5, max_length=68)
    expected_role: Literal[
        "button",
        "link",
        "textbox",
        "searchbox",
        "combobox",
        "checkbox",
        "radio",
    ]
    expected_name: str = Field(default="", max_length=160)
    target_origin: str = Field(default="", max_length=256)
    document_revision: int = Field(default=0, ge=0)

    @field_validator("element_id")
    @classmethod
    def _v_el_id(cls, value: str) -> str:
        return _validate_opaque_element_id(value)

    @field_validator("expected_name", mode="before")
    @classmethod
    def _v_name(cls, value: str) -> str:
        cleaned = sanitize_untrusted_title(value if isinstance(value, str) else "", 160)
        if _SENSITIVE_FIELD_NAME_RE.search(cleaned):
            raise ValueError("Sensitive credential/OTP/payment control is blocked")
        return cleaned

    @field_validator("target_origin", mode="before")
    @classmethod
    def _v_origin(cls, value: str) -> str:
        return _validate_target_origin(value if isinstance(value, str) else "")


class PageClickArgs(_ElementTargetMixin):
    """Click a bound, visible, non-sensitive, non-submit element."""

    @field_validator("expected_name")
    @classmethod
    def _v_safe_button(cls, value: str) -> str:
        if _BLOCKED_ACTION_LABEL_RE.search(value):
            raise ValueError(
                "Sensitive submit/payment/messaging/destructive click is blocked"
            )
        return value


class PageFocusArgs(_ElementTargetMixin):
    """Focus a bound visible non-sensitive control."""


class PageTypeArgs(_ElementTargetMixin):
    """Enter bounded user-approved text into a non-sensitive input or search box."""

    text: str = Field(min_length=1, max_length=500)
    clear_first: bool = True

    @field_validator("text")
    @classmethod
    def _v_text(cls, value: str) -> str:
        cleaned = sanitize_untrusted_text(value, 500)
        if not cleaned:
            raise ValueError("Input text must not be empty")
        return cleaned


class PageClearArgs(_ElementTargetMixin):
    """Clear a non-sensitive input/search field."""


class PageSelectOptionArgs(_ElementTargetMixin):
    """Select an option on an approved visible dropdown menu."""

    option_value: str = Field(default="", max_length=160)
    option_label: str = Field(default="", max_length=160)

    @field_validator("option_value", "option_label", mode="before")
    @classmethod
    def _v_opt(cls, value: str) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)


class PageToggleCheckboxArgs(_ElementTargetMixin):
    """Toggle or explicitly set/unset an approved checkbox or radio button."""

    target_checked: bool | None = None


class PageScrollArgs(BaseModel):
    """Scroll viewport of an authorized normal tab safely."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    direction: Literal["down", "up", "top", "bottom"] = "down"
    amount_px: int = Field(default=480, ge=80, le=2400)
    target_origin: str = Field(default="", max_length=256)
    document_revision: int = Field(default=0, ge=0)

    @field_validator("target_origin", mode="before")
    @classmethod
    def _v_scroll_origin(cls, value: str) -> str:
        return _validate_target_origin(value if isinstance(value, str) else "")


class PageWaitArgs(BaseModel):
    """Bounded polling for a visible element or text condition inside the authorized page."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str = Field(min_length=1, max_length=160)
    target_role: str = Field(default="", max_length=32)
    timeout_ms: int = Field(default=5000, ge=200, le=15000)
    target_origin: str = Field(default="", max_length=256)

    @field_validator("query", "target_role", mode="before")
    @classmethod
    def _v_wait_q(cls, value: str) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)

    @field_validator("target_origin", mode="before")
    @classmethod
    def _v_wait_origin(cls, value: str) -> str:
        return _validate_target_origin(value if isinstance(value, str) else "")


class WhatsAppResolveArgs(BaseModel):
    """Scoped WhatsApp contact search arguments (never harvests all contacts)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    recipient_query: str = Field(min_length=1, max_length=160)
    selected_chat_id: str = Field(default="", max_length=160)
    replace_draft: bool = False
    target_origin: str = Field(default="", max_length=256)

    @field_validator("recipient_query", "selected_chat_id", mode="before")
    @classmethod
    def _v_wa_q(cls, value: str) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)

    @field_validator("target_origin", mode="before")
    @classmethod
    def _v_wa_res_origin(cls, value: str) -> str:
        return _validate_target_origin(value if isinstance(value, str) else "")


class WhatsAppSendArgs(BaseModel):
    """Exact single-message dispatch arguments bound to verified individual conversation identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verified_chat_id: str = Field(min_length=1, max_length=160)
    verified_recipient_name: str = Field(min_length=1, max_length=160)
    recipient_kind: Literal["individual"] = "individual"
    exact_message_text: str = Field(min_length=1, max_length=500)
    replace_draft: bool = False
    target_origin: str = Field(min_length=8, max_length=256)
    document_revision: int = Field(ge=0)
    conversation_revision: str = Field(min_length=1, max_length=128)
    pre_dispatch_out_count: int = Field(default=0, ge=0)
    expected_last_signature: str = Field(default="", max_length=128)

    @field_validator(
        "verified_chat_id",
        "verified_recipient_name",
        "conversation_revision",
        mode="before",
    )
    @classmethod
    def _v_wa_id(cls, value: str) -> str:
        return sanitize_untrusted_title(value if isinstance(value, str) else "", 160)

    @field_validator("exact_message_text")
    @classmethod
    def _v_exact_msg(cls, value: str) -> str:
        cleaned = sanitize_untrusted_text(value, 500)
        if not cleaned.strip():
            raise ValueError("Outgoing message text cannot be empty")
        return cleaned

    @field_validator("target_origin", mode="before")
    @classmethod
    def _v_wa_send_origin(cls, value: str) -> str:
        return _validate_target_origin(value if isinstance(value, str) else "")


class MemoryProposeArgs(BaseModel):
    """Scoped personal memory proposal arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation: Literal["create", "update", "delete", "clear"] = "create"
    memory_id: str = Field(default="", max_length=128)
    category: Literal[
        "preference", "instruction", "site_alias", "fact", "correction"
    ] = "preference"
    key: str = Field(default="", max_length=160)
    summary: str = Field(default="", max_length=512)
    value: str = Field(default="", max_length=512)
    site_url: str = Field(default="", max_length=360)


class MemorySearchArgs(BaseModel):
    """Scoped deterministic personal memory query arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str = Field(default="", max_length=256)
    category: (
        Literal["preference", "instruction", "site_alias", "fact", "correction"] | None
    ) = None
    limit: int = Field(default=10, ge=1, le=50)


class MemoryListArgs(BaseModel):
    """Scoped personal memory listing arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category: (
        Literal["preference", "instruction", "site_alias", "fact", "correction"] | None
    ) = None
    limit: int = Field(default=25, ge=1, le=100)


class MemoryCreateArgs(BaseModel):
    """Confirmed explicit personal memory creation arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(min_length=1, max_length=160)
    summary: str = Field(min_length=1, max_length=512)
    value: str = Field(min_length=1, max_length=512)
    category: Literal[
        "preference", "instruction", "site_alias", "fact", "correction"
    ] = "preference"
    site_url: str = Field(default="", max_length=360)
    source: Literal[
        "explicit_user_command",
        "voice_command",
        "ui_memory_center",
        "imported_future_inferred",
    ] = "explicit_user_command"
    provenance: str = Field(default="Explicit user confirmation", max_length=160)
    retention_days: int = Field(default=90, ge=1, le=3650)
    consent_generation: int = Field(default=0, ge=0)


class MemoryUpdateArgs(BaseModel):
    """Confirmed revision-aware personal memory update arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    memory_id: str = Field(min_length=1, max_length=128)
    expected_revision: int = Field(ge=1)
    category: (
        Literal["preference", "instruction", "site_alias", "fact", "correction"] | None
    ) = None
    key: str = Field(default="", max_length=160)
    summary: str = Field(min_length=1, max_length=512)
    value: str = Field(min_length=1, max_length=512)
    site_url: str = Field(default="", max_length=360)
    source: Literal[
        "explicit_user_command",
        "voice_command",
        "ui_memory_center",
        "imported_future_inferred",
    ] = "explicit_user_command"
    consent_generation: int = Field(default=0, ge=0)


class MemoryDeleteArgs(BaseModel):
    """Confirmed single personal memory deletion arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    memory_id: str = Field(min_length=1, max_length=128)
    expected_revision: int | None = Field(default=None, ge=1)
    consent_generation: int = Field(default=0, ge=0)


class MemoryClearArgs(BaseModel):
    """Confirmed destructive bulk clear arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    confirm_clear_all: Literal[True] = True
    expected_count: int = Field(default=0, ge=0)
    consent_generation: int = Field(default=0, ge=0)


class CapabilityNotAllowedError(Exception):
    """Raised when a capability is unknown or blocked by milestone policy."""


class ReadOnlyTabArgs(BaseModel):
    """Strict empty argument schema preventing script, selector, or shell injection."""

    model_config = ConfigDict(extra="forbid", frozen=True)


ReadTitleArgs = ReadOnlyTabArgs


class NavigateArgs(BaseModel):
    """Explicit HTTP(S) destination URL for user-approved tab navigation or new tab."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    url: str = Field(min_length=8, max_length=2048)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        return validate_navigation_http_url(value)


class HistoryNavArgs(BaseModel):
    """Optional verified expectation for history back/forward navigation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    expected_url: str = Field(default="", max_length=512)
    document_revision: int = Field(default=0, ge=0)

    @field_validator("expected_url")
    @classmethod
    def _clean_expected(cls, value: str) -> str:
        return sanitize_http_url(value, allow_blank=True)


class SwitchTabArgs(BaseModel):
    """Explicit target tab ID for switching between authorized normal tabs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    target_tab_id: str = Field(min_length=1, max_length=128)

    @field_validator("target_tab_id")
    @classmethod
    def _validate_target(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid target_tab_id")
        return value


class ActivateLinkArgs(BaseModel):
    """Bound visible link target verified against current page text and links."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    link_url: str = Field(min_length=8, max_length=2048)
    link_text: str = Field(default="", max_length=120)
    document_revision: int = Field(default=0, ge=0)
    source_url: str = Field(default="", max_length=512)

    @field_validator("link_url")
    @classmethod
    def _validate_link_url(cls, value: str) -> str:
        return validate_navigation_http_url(value)

    @field_validator("link_text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        return sanitize_untrusted_title(value, 120)

    @field_validator("source_url")
    @classmethod
    def _clean_source(cls, value: str) -> str:
        return sanitize_http_url(value, allow_blank=True)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    effect_class: EffectClass
    allowed_scopes: frozenset[str]
    requires_authorized_tab: bool
    requires_broker: bool
    default_deadline_ms: int
    max_deadline_ms: int
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    requires_approval: bool = False


class ToolRegistry:
    """Typed capability catalog enforcing read-only and user-approved action boundaries."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        if register_defaults:
            for tool in (
                ToolDefinition(
                    name="tab.read_title",
                    description="Read the page title from an explicitly authorized normal browser tab.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabTitleOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="tab.read_url",
                    description="Read the sanitized HTTP(S) URL (without query or fragment) from an authorized normal tab.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabUrlOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="tab.read_text",
                    description="Read bounded visible text from an authorized normal tab, excluding passwords and hidden fields.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=8000,
                    max_deadline_ms=20000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabTextOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="tab.read_headings_links",
                    description="Extract visible headings and sanitized HTTP(S) links from an authorized normal tab.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=8000,
                    max_deadline_ms=20000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabHeadingsLinksOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="tab.read_metadata",
                    description="Retrieve permitted normal-tab navigation and loading metadata.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabMetadataOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="tab.summarize",
                    description="Summarize bounded visible webpage content from a prior tab.read_text step.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=False,
                    default_deadline_ms=20000,
                    max_deadline_ms=45000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabSummaryOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="tab.navigate",
                    description="Navigate an authorized normal tab to an explicitly user-approved HTTP(S) URL.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=20000,
                    max_deadline_ms=60000,
                    input_model=NavigateArgs,
                    output_model=TabNavigationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="tab.open_new",
                    description="Open an explicitly user-approved HTTP(S) website in a new normal tab.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=20000,
                    max_deadline_ms=60000,
                    input_model=NavigateArgs,
                    output_model=TabNavigationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="tab.reload",
                    description="Reload an explicitly authorized normal tab after user approval.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=20000,
                    max_deadline_ms=60000,
                    input_model=ReadOnlyTabArgs,
                    output_model=TabNavigationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="tab.go_back",
                    description="Navigate backward in an authorized normal tab when history destination is known and safe.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=20000,
                    max_deadline_ms=60000,
                    input_model=HistoryNavArgs,
                    output_model=TabNavigationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="tab.go_forward",
                    description="Navigate forward in an authorized normal tab when history destination is known and safe.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=20000,
                    max_deadline_ms=60000,
                    input_model=HistoryNavArgs,
                    output_model=TabNavigationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="tab.switch",
                    description="Switch focus to another explicitly authorized normal tab after user approval.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=SwitchTabArgs,
                    output_model=TabSwitchOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="tab.activate_link",
                    description="Open an explicitly approved visible HTTP(S) link on the current authorized normal tab.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=20000,
                    max_deadline_ms=60000,
                    input_model=ActivateLinkArgs,
                    output_model=TabNavigationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.inspect",
                    description="Inspect visible accessible buttons, links, inputs, search boxes, dropdowns, checkboxes, radios, and document structure on an authorized normal tab.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=8000,
                    max_deadline_ms=20000,
                    input_model=ReadOnlyTabArgs,
                    output_model=PageStructureOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="page.wait_for",
                    description="Poll with bounded timeout for a visible element or text condition inside an authorized normal tab.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=8000,
                    max_deadline_ms=20000,
                    input_model=PageWaitArgs,
                    output_model=PageWaitOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="page.click",
                    description="Click an explicitly approved, visible, non-sensitive, non-submit webpage control bound by opaque element ID.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=15000,
                    max_deadline_ms=45000,
                    input_model=PageClickArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.focus",
                    description="Focus an explicitly approved visible non-sensitive control bound by opaque element ID.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=PageFocusArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.type",
                    description="Enter user-approved text into a non-sensitive visible input or search box.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=15000,
                    max_deadline_ms=45000,
                    input_model=PageTypeArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.clear",
                    description="Clear a non-sensitive visible input or search box.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=PageClearArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.select_option",
                    description="Select an approved option in a visible non-sensitive dropdown menu.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=15000,
                    max_deadline_ms=45000,
                    input_model=PageSelectOptionArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.toggle_checkbox",
                    description="Toggle or set an approved visible checkbox or radio control.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=15000,
                    max_deadline_ms=45000,
                    input_model=PageToggleCheckboxArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="page.scroll",
                    description="Scroll the viewport within the authorized normal webpage.",
                    effect_class=EffectClass.USER_ACTION,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=PageScrollArgs,
                    output_model=PageActionOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="whatsapp.session_status",
                    description="Inspect authorized WhatsApp Web session login/QR readiness without exposing credentials.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=8000,
                    max_deadline_ms=20000,
                    input_model=ReadOnlyTabArgs,
                    output_model=WhatsAppSessionOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="whatsapp.resolve_recipient",
                    description="Search WhatsApp Web for a single recipient, distinguish individual vs group chats, and inspect draft state.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=12000,
                    max_deadline_ms=25000,
                    input_model=WhatsAppResolveArgs,
                    output_model=WhatsAppRecipientResolveOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="whatsapp.send_message",
                    description="Enter and submit an explicitly approved individual plain-text WhatsApp message and verify outgoing evidence.",
                    effect_class=EffectClass.EXTERNAL_MESSAGE,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    requires_broker=True,
                    default_deadline_ms=15000,
                    max_deadline_ms=35000,
                    input_model=WhatsAppSendArgs,
                    output_model=WhatsAppMessageSendOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="memory.propose",
                    description="Validate and prepare a personal memory proposal after sensitivity and conflict inspection.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=False,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=MemoryProposeArgs,
                    output_model=MemoryOperationOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="memory.search",
                    description="Search authorized personal memory deterministically using normalized keywords and categories.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=False,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=MemorySearchArgs,
                    output_model=MemorySearchOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="memory.list",
                    description="List active confirmed personal memories in the normal window.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=False,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=MemoryListArgs,
                    output_model=MemoryListOutput,
                    requires_approval=False,
                ),
                ToolDefinition(
                    name="memory.create",
                    description="Persist an explicitly confirmed personal memory record into encrypted memory.sqlite.",
                    effect_class=EffectClass.MEMORY_WRITE,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=MemoryCreateArgs,
                    output_model=MemoryOperationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="memory.update",
                    description="Update an existing personal memory with revision-aware confirmation into encrypted memory.sqlite.",
                    effect_class=EffectClass.MEMORY_WRITE,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=MemoryUpdateArgs,
                    output_model=MemoryOperationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="memory.delete",
                    description="Delete an explicitly identified personal memory record from encrypted memory.sqlite.",
                    effect_class=EffectClass.MEMORY_WRITE,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=MemoryDeleteArgs,
                    output_model=MemoryOperationOutput,
                    requires_approval=True,
                ),
                ToolDefinition(
                    name="memory.clear",
                    description="Permanently clear all saved personal memories after explicit destructive confirmation.",
                    effect_class=EffectClass.MEMORY_WRITE,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=False,
                    requires_broker=True,
                    default_deadline_ms=10000,
                    max_deadline_ms=30000,
                    input_model=MemoryClearArgs,
                    output_model=MemoryOperationOutput,
                    requires_approval=True,
                ),
            ):
                self.register(tool)

    def register(self, tool: ToolDefinition) -> None:
        if tool.effect_class == EffectClass.WRITE:
            raise CapabilityNotAllowedError(
                f"Write or privileged capability '{tool.name}' is disabled in this milestone"
            )
        if (
            tool.effect_class
            in {
                EffectClass.USER_ACTION,
                EffectClass.EXTERNAL_MESSAGE,
                EffectClass.MEMORY_WRITE,
            }
            and not tool.requires_approval
        ):
            raise CapabilityNotAllowedError(
                f"Capability '{tool.name}' must require explicit user approval"
            )
        if tool.allowed_scopes != frozenset({"normal"}):
            raise CapabilityNotAllowedError(
                f"Capability '{tool.name}' may only target the normal execution scope"
            )
        if tool.name in self._tools:
            raise ValueError(f"Duplicate capability registration: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, capability: str) -> ToolDefinition:
        tool = self._tools.get(capability)
        if tool is None:
            raise CapabilityNotAllowedError(
                f"Capability '{capability}' is not registered or not allowed"
            )
        return tool

    def list_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def planner_specs(self) -> list[dict[str, str]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "expected_output": tool.output_model.__name__,
                "requires_approval": "yes" if tool.requires_approval else "no",
            }
            for name in self.list_names()
            for tool in [self._tools[name]]
        ]


__all__ = [
    "ActivateLinkArgs",
    "CapabilityNotAllowedError",
    "ConversationActionOutput",
    "HistoryNavArgs",
    "NavigateArgs",
    "PageClearArgs",
    "PageClickArgs",
    "PageFocusArgs",
    "PageScrollArgs",
    "PageSelectOptionArgs",
    "PageToggleCheckboxArgs",
    "PageTypeArgs",
    "PageWaitArgs",
    "ReadOnlyTabArgs",
    "ReadTitleArgs",
    "SwitchTabArgs",
    "ToolDefinition",
    "ToolRegistry",
    "WhatsAppResolveArgs",
    "WhatsAppSendArgs",
]
