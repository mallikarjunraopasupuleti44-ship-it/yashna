"""Deterministic English intent routing and multi-step planning."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider

from .models import ExecutionPlan, PlanStep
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

_READ_URL_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:get|read|show|check|tell\s+me)\s+)?"
    r"(?:what\s+is\s+|what's\s+)?"
    r"(?:the\s+|this\s+)?"
    r"(?:current\s+|active\s+|sanitized\s+)?"
    r"(?:(?:page|tab|website|site)\s+)?"
    r"(?:url|web\s+address|website\s+address|address)"
    r"(?:\s+(?:of|for)\s+(?:this|the|current|active)\s+(?:page|tab|website|site))?"
    r"(?:\s+please)?$"
)

_READ_TEXT_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|extract)\s+"
    r"(?:the\s+)?"
    r"(?:visible\s+)?(?:page\s+|tab\s+|website\s+)?text"
    r"(?:\s+(?:on|of|from)\s+(?:this|the|current)\s+(?:page|tab|website))?"
    r"(?:\s+please)?$"
)

_READ_HEADINGS_LINKS_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|extract|list)\s+"
    r"(?:the\s+)?"
    r"(?:visible\s+|page\s+)?"
    r"(?:headings(?:\s+and\s+links)?|links(?:\s+and\s+headings)?|outline)"
    r"(?:\s+(?:on|of|from)\s+(?:this|the|current)\s+(?:page|tab|website))?"
    r"(?:\s+please)?$"
)

_READ_METADATA_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|check)\s+"
    r"(?:the\s+)?"
    r"(?:tab\s+|page\s+)?"
    r"(?:metadata|tab\s+info|tab\s+status)"
    r"(?:\s+please)?$"
)

_SUMMARIZE_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:summarize|summarise|give\s+(?:me\s+)?a\s+summary\s+of)\s+"
    r"(?:this\s+|the\s+|current\s+)?"
    r"(?:page|tab|website|site|content)"
    r"(?:\s+please)?$"
)

_TITLE_AND_URL_PATTERN = re.compile(
    r"^(?:please\s+)?(?:get|read|show)\s+(?:the\s+)?(?:page\s+|tab\s+)?title\s+and\s+(?:sanitized\s+)?url$"
)

_DISALLOWED_PATTERNS = (
    re.compile(
        r"\b(?:javascript|eval|execute\s+script|run\s+script|devtools|dom\s+inject)\b"
    ),
    re.compile(
        r"\b(?:shell|powershell|cmd|bash|terminal|subprocess|command\s+prompt)\b"
    ),
    re.compile(
        r"\b(?:cookie|cookies|password|passwords|credential|credentials|token|tokens|hidden\s+fields?|secret|secrets|session\s+key)\b"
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
        "summarize",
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


@dataclass(frozen=True)
class PlanResolution:
    status: Literal["matched", "disallowed", "ambiguous", "unsupported"]
    plan: ExecutionPlan | None = None
    reason: str = ""
    clarification: str | None = None
    source: Literal["deterministic", "local_model", "explicit"] = "deterministic"
    model_name: str | None = None
    model_latency_ms: int | None = None
    raw_steps: list[dict[str, object]] = field(default_factory=list)


class IntentRecognizer:
    """Deterministic English planner with policy-bounded local Ollama fallback."""

    def __init__(
        self,
        registry: ToolRegistry,
        local_model: LocalModelProvider | None = None,
    ) -> None:
        self._registry = registry
        self._local_model = local_model or DisabledLocalModelProvider()

    def _build_deterministic_steps(
        self, cleaned: str, authorized_tab_id: str
    ) -> tuple[str, list[PlanStep]] | None:
        def step(
            step_id: str,
            capability: str,
            depends_on: list[str] | None = None,
        ) -> PlanStep:
            tool = self._registry.get(capability)
            return PlanStep(
                step_id=step_id,
                capability=capability,
                depends_on=depends_on or [],
                authorized_tab_id=authorized_tab_id,
                execution_scope="normal",
                expected_output=tool.output_model.__name__,
                arguments={},
            )

        if cleaned in _READ_TITLE_EXACT or _READ_TITLE_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's page title",
                [step("s1", "tab.read_title")],
            )
        if _READ_URL_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's sanitized HTTP(S) URL",
                [step("s1", "tab.read_url")],
            )
        if _READ_TEXT_PATTERN.fullmatch(cleaned):
            return (
                "Read bounded visible text from the active normal tab",
                [step("s1", "tab.read_text")],
            )
        if _READ_HEADINGS_LINKS_PATTERN.fullmatch(cleaned):
            return (
                "Extract visible headings and sanitized links from the active normal tab",
                [step("s1", "tab.read_headings_links")],
            )
        if _READ_METADATA_PATTERN.fullmatch(cleaned):
            return (
                "Read permitted navigation metadata for the active normal tab",
                [step("s1", "tab.read_metadata")],
            )
        if _TITLE_AND_URL_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's title and sanitized URL",
                [step("s1", "tab.read_title"), step("s2", "tab.read_url")],
            )
        if _SUMMARIZE_PATTERN.fullmatch(cleaned):
            return (
                "Read visible webpage text and summarize it",
                [
                    step("s1", "tab.read_text"),
                    step("s2", "tab.summarize", depends_on=["s1"]),
                ],
            )
        return None

    async def plan(
        self,
        command_id: str,
        instruction: str,
        authorized_tab_id: str,
        requested_capability: str | None = None,
        deadline_ms: int = 20000,
    ) -> PlanResolution:
        cleaned = normalize_instruction(instruction)
        if not cleaned:
            return PlanResolution(
                status="ambiguous",
                reason="Instruction is empty.",
                clarification="Ask for a read-only browser action such as 'What is the page title?' or 'Summarize this page'.",
            )

        # Security policy runs outside any language model.
        for pattern in _DISALLOWED_PATTERNS:
            if pattern.search(cleaned):
                return PlanResolution(
                    status="disallowed",
                    reason=(
                        "This action is not permitted in Phase 3 Milestone 2. "
                        "Only read-only inspection and summarization on an authorized normal tab are enabled."
                    ),
                )

        if (
            requested_capability is not None
            and requested_capability not in self._registry.list_names()
        ):
            return PlanResolution(
                status="disallowed",
                reason=f"Requested capability '{requested_capability}' is not enabled.",
            )

        det = self._build_deterministic_steps(cleaned, authorized_tab_id)
        if det is not None:
            interpretation, steps = det
            return PlanResolution(
                status="matched",
                plan=ExecutionPlan(
                    command_id=command_id,
                    authorized_tab_id=authorized_tab_id,
                    execution_scope="normal",
                    interpretation=interpretation,
                    source="deterministic",
                    steps=steps,
                ),
                source="deterministic",
            )

        if cleaned in _AMBIGUOUS_PHRASES:
            return PlanResolution(
                status="ambiguous",
                reason="Command is ambiguous.",
                clarification="Specify whether to read the title, sanitized URL, visible text, headings and links, metadata, or summarize this page.",
            )

        if self._local_model.enabled and self._local_model.is_local:
            proposal = await self._local_model.plan_command(
                instruction=instruction,
                capability_specs=self._registry.planner_specs(),
                deadline_ms=deadline_ms,
            )
            if proposal.status == "clarify":
                return PlanResolution(
                    status="ambiguous",
                    reason="Clarification required.",
                    clarification=proposal.clarification
                    or "Could you clarify which read-only page details you want?",
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )
            if proposal.status == "plan" and proposal.steps:
                candidate_steps: list[PlanStep] = []
                for idx, raw_step in enumerate(proposal.steps, start=1):
                    # Convert untrusted model output; PlanValidator checks capabilities & DAG.
                    expected = raw_step.expected_output
                    if (
                        not expected
                        and raw_step.capability in self._registry.list_names()
                    ):
                        expected = self._registry.get(
                            raw_step.capability
                        ).output_model.__name__
                    try:
                        candidate_steps.append(
                            PlanStep(
                                step_id=raw_step.step_id or f"s{idx}",
                                capability=raw_step.capability,
                                depends_on=raw_step.depends_on,
                                authorized_tab_id=authorized_tab_id,
                                execution_scope="normal",
                                expected_output=expected or "UnknownOutput",
                                arguments={},
                            )
                        )
                    except ValueError:
                        return PlanResolution(
                            status="disallowed",
                            reason="Model proposed an invalid plan step.",
                            source="local_model",
                            model_name=proposal.model_name,
                            model_latency_ms=proposal.latency_ms,
                        )
                return PlanResolution(
                    status="matched",
                    plan=ExecutionPlan(
                        command_id=command_id,
                        authorized_tab_id=authorized_tab_id,
                        execution_scope="normal",
                        interpretation=proposal.interpretation
                        or "Local model read-only plan",
                        source="local_model",
                        model_name=proposal.model_name,
                        steps=candidate_steps,
                    ),
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )
            if proposal.model_name is not None and proposal.status == "unsupported":
                return PlanResolution(
                    status="unsupported",
                    reason=(
                        "Unsupported command. Only read-only normal-tab inspection and summarization are enabled."
                    ),
                    clarification="Try 'What is the page title?', 'Get headings and links', or 'Summarize this page'.",
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )

        return PlanResolution(
            status="unsupported",
            reason=(
                "Unsupported command. YASHNA can read title, sanitized URL, visible text, headings and links, metadata, or summarize an authorized normal tab."
            ),
            clarification="Try asking: 'What is the page title?' or 'Summarize this page'.",
        )

    async def resolve(
        self,
        instruction: str,
        requested_capability: str | None = None,
        deadline_ms: int = 5000,
    ) -> IntentResolution:
        """Backward-compatible single-step resolution wrapper."""
        res = await self.plan(
            command_id="resolve-check",
            instruction=instruction,
            authorized_tab_id="tab-check",
            requested_capability=requested_capability,
            deadline_ms=deadline_ms,
        )
        cap = (
            res.plan.steps[0].capability
            if res.plan and len(res.plan.steps) == 1
            else (res.plan.steps[-1].capability if res.plan else None)
        )
        return IntentResolution(
            status=res.status,
            capability=cap,
            reason=res.reason,
            clarification=res.clarification,
            source=res.source,
        )
