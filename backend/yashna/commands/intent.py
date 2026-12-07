"""Deterministic English intent recognition with optional local model fallback."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider

from .registry import ToolRegistry

_READ_TITLE_EXACT = frozenset(
    {
        "title",
        "page title",
        "tab title",
        "current title",
        "current page title",
        "current tab title",
        "get title",
        "get the title",
        "get page title",
        "get the page title",
        "get tab title",
        "get the tab title",
        "read title",
        "read the title",
        "read page title",
        "read the page title",
        "read tab title",
        "read the tab title",
        "show title",
        "show the title",
        "show page title",
        "show the page title",
        "show tab title",
        "show the tab title",
        "check page title",
        "check tab title",
        "tell me the page title",
        "tell me the tab title",
        "tell me the title",
        "what is the title",
        "what is the page title",
        "what is the tab title",
        "what is this page title",
        "what is this pages title",
        "what is this tab title",
        "what is this tabs title",
        "what is the title of this page",
        "what is the title of this tab",
        "what is the current page title",
        "what is the current tab title",
        "whats the page title",
        "whats the tab title",
        "whats the title",
    }
)

_READ_TITLE_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+|would\s+you\s+)?"
    r"(?:(?:get|read|show|check|tell\s+me|fetch|return)\s+)?"
    r"(?:what\s+is\s+|what's\s+)?"
    r"(?:the\s+|this\s+)?"
    r"(?:current\s+|active\s+)?"
    r"(?:(?:page|tab|website|site)(?:'s|s)?\s+)?"
    r"title"
    r"(?:\s+(?:of|for)\s+(?:this|the|current|active)\s+(?:page|tab|website|site))?"
    r"(?:\s+please)?$"
)

_DISALLOWED_PATTERNS = (
    re.compile(
        r"\b(?:javascript|eval|execute\s+script|run\s+script|devtools|dom\s+inject)\b"
    ),
    re.compile(
        r"\b(?:shell|powershell|cmd|bash|terminal|subprocess|command\s+prompt)\b"
    ),
    re.compile(
        r"\b(?:cookie|cookies|password|passwords|credential|credentials|token|tokens|session\s+key)\b"
    ),
    re.compile(
        r"\b(?:send|submit|post|click|type|fill|buy|purchase|pay|transfer|delete|remove|write|download)\b"
    ),
    re.compile(r"\b(?:private\s+tab|private\s+window|incognito)\b"),
)

_AMBIGUOUS_PHRASES = frozenset(
    {
        "help",
        "do it",
        "do something",
        "check this",
        "check that",
        "read",
        "read this",
        "read it",
        "get",
        "get it",
        "info",
        "page",
        "tab",
    }
)


def normalize_instruction(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(r"[?.!,;:]+$", "", normalized).strip()
    normalized = normalized.replace("’", "'")
    return normalized


@dataclass(frozen=True)
class IntentResolution:
    status: Literal["matched", "disallowed", "ambiguous", "unsupported"]
    capability: str | None = None
    reason: str = ""
    clarification: str | None = None
    source: Literal["deterministic", "local_model", "explicit"] = "deterministic"


class IntentRecognizer:
    """Deterministic English router with policy-bounded local model interface."""

    def __init__(
        self,
        registry: ToolRegistry,
        local_model: LocalModelProvider | None = None,
    ) -> None:
        self._registry = registry
        self._local_model = local_model or DisabledLocalModelProvider()

    async def resolve(
        self,
        instruction: str,
        requested_capability: str | None = None,
        deadline_ms: int = 5000,
    ) -> IntentResolution:
        cleaned = normalize_instruction(instruction)
        if not cleaned:
            return IntentResolution(
                status="ambiguous",
                reason="Instruction is empty.",
                clarification="Enter a command such as 'What is the page title?'.",
            )

        # Security policy runs outside any language model.
        for pattern in _DISALLOWED_PATTERNS:
            if pattern.search(cleaned):
                return IntentResolution(
                    status="disallowed",
                    reason=(
                        "This action is not permitted in Phase 3 Milestone 1. "
                        "Only read-only page title inspection on an authorized normal tab is enabled."
                    ),
                )

        if cleaned in _READ_TITLE_EXACT or _READ_TITLE_PATTERN.fullmatch(cleaned):
            return IntentResolution(
                status="matched",
                capability="tab.read_title",
                source="deterministic",
            )

        if cleaned in _AMBIGUOUS_PHRASES:
            return IntentResolution(
                status="ambiguous",
                reason="Command is ambiguous.",
                clarification="Ask specifically for the current tab's page title, e.g. 'Get page title'.",
            )

        # If caller explicitly requests a disallowed capability, reject immediately.
        if (
            requested_capability is not None
            and requested_capability not in self._registry.list_names()
        ):
            return IntentResolution(
                status="disallowed",
                reason=f"Requested capability '{requested_capability}' is not enabled.",
            )

        if self._local_model.enabled and self._local_model.is_local:
            proposal = await self._local_model.classify_intent(
                instruction=instruction,
                allowed_capabilities=self._registry.list_names(),
                deadline_ms=deadline_ms,
            )
            if (
                proposal.capability is not None
                and proposal.confidence >= 0.7
                and proposal.capability in self._registry.list_names()
            ):
                return IntentResolution(
                    status="matched",
                    capability=proposal.capability,
                    source="local_model",
                )
            if proposal.clarification:
                return IntentResolution(
                    status="ambiguous",
                    reason="Clarification required.",
                    clarification=proposal.clarification,
                    source="local_model",
                )

        return IntentResolution(
            status="unsupported",
            reason=(
                "Unsupported command. In this milestone, YASHNA can read the page title "
                "from the active authorized normal tab (for example: 'What is the page title?')."
            ),
            clarification="Try asking: 'What is the page title?'",
        )
