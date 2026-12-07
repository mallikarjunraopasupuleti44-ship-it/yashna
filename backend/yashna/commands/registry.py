"""Strongly typed read-only tool registry for YASHNA Phase 3."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from .models import (
    EffectClass,
    TabHeadingsLinksOutput,
    TabMetadataOutput,
    TabSummaryOutput,
    TabTextOutput,
    TabTitleOutput,
    TabUrlOutput,
)


class CapabilityNotAllowedError(Exception):
    """Raised when a capability is unknown or blocked by milestone policy."""


class ReadOnlyTabArgs(BaseModel):
    """Strict empty argument schema preventing script, selector, or shell injection."""

    model_config = ConfigDict(extra="forbid", frozen=True)


ReadTitleArgs = ReadOnlyTabArgs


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


class ToolRegistry:
    """Typed capability catalog enforcing read-only normal-scope boundaries."""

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
                ),
            ):
                self.register(tool)

    def register(self, tool: ToolDefinition) -> None:
        if tool.effect_class != EffectClass.READ_ONLY:
            raise CapabilityNotAllowedError(
                f"Write or privileged capability '{tool.name}' is disabled in this milestone"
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
            }
            for name in self.list_names()
            for tool in [self._tools[name]]
        ]
