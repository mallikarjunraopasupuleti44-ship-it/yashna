"""Strongly typed tool registry for YASHNA Phase 3."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from .models import EffectClass, TabTitleOutput


class CapabilityNotAllowedError(Exception):
    """Raised when a capability is unknown or blocked by milestone policy."""


class ReadTitleArgs(BaseModel):
    """Arguments for reading the title of an authorized normal browser tab."""

    model_config = ConfigDict(extra="forbid", frozen=True)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    effect_class: EffectClass
    allowed_scopes: frozenset[str]
    requires_authorized_tab: bool
    default_deadline_ms: int
    max_deadline_ms: int
    input_model: type[BaseModel]
    output_model: type[BaseModel]


class ToolRegistry:
    """Typed capability catalog enforcing milestone read-only boundaries."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        if register_defaults:
            self.register(
                ToolDefinition(
                    name="tab.read_title",
                    description="Read the page title from an explicitly authorized normal browser tab.",
                    effect_class=EffectClass.READ_ONLY,
                    allowed_scopes=frozenset({"normal"}),
                    requires_authorized_tab=True,
                    default_deadline_ms=5000,
                    max_deadline_ms=15000,
                    input_model=ReadTitleArgs,
                    output_model=TabTitleOutput,
                )
            )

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
