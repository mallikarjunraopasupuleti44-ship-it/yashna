"""Strongly typed tool registry for YASHNA Phase 3."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import (
    ConversationActionOutput,
    EffectClass,
    TabHeadingsLinksOutput,
    TabMetadataOutput,
    TabNavigationOutput,
    TabSummaryOutput,
    TabSwitchOutput,
    TabTextOutput,
    TabTitleOutput,
    TabUrlOutput,
    sanitize_http_url,
    sanitize_untrusted_title,
    validate_navigation_http_url,
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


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
            ):
                self.register(tool)

    def register(self, tool: ToolDefinition) -> None:
        if tool.effect_class == EffectClass.WRITE:
            raise CapabilityNotAllowedError(
                f"Write or privileged capability '{tool.name}' is disabled in this milestone"
            )
        if tool.effect_class == EffectClass.USER_ACTION and not tool.requires_approval:
            raise CapabilityNotAllowedError(
                f"User action capability '{tool.name}' must require explicit user approval"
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
    "ReadOnlyTabArgs",
    "ReadTitleArgs",
    "SwitchTabArgs",
    "ToolDefinition",
    "ToolRegistry",
]
