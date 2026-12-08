"""Deterministic English intent routing, multi-turn clarification, and local-model planning."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider

from .conversation import (
    ClarificationKind,
    ConversationSession,
    PendingClarification,
)
from .models import (
    BrowserContextSnapshot,
    ExecutionPlan,
    PlanStep,
    TabSummaryContext,
    validate_navigation_http_url,
)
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
        "read its title",
        "what is its title",
    }
)

_READ_TITLE_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+|would\s+you\s+)?"
    r"(?:(?:get|read|show|check|tell\s+me|fetch|return)\s+)?"
    r"(?:what\s+is\s+|what's\s+)?"
    r"(?:the\s+|this\s+|its\s+)?"
    r"(?:current\s+|active\s+)?"
    r"(?:(?:web\s*page|webpage|page|tab|website|site)(?:'s|s)?\s+)?"
    r"title"
    r"(?:\s+(?:of|for)\s+(?:this|the|current|active)\s+(?:web\s*page|webpage|page|tab|website|site))?"
    r"(?:\s+please)?$"
)

_READ_URL_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:(?:get|read|show|check|tell\s+me)\s+)?"
    r"(?:what\s+is\s+|what's\s+)?"
    r"(?:the\s+|this\s+|its\s+)?"
    r"(?:current\s+|active\s+|sanitized\s+)?"
    r"(?:(?:web\s*page|webpage|page|tab|website|site)\s+)?"
    r"(?:url|web\s+address|website\s+address|address)"
    r"(?:\s+(?:of|for)\s+(?:this|the|current|active)\s+(?:web\s*page|webpage|page|tab|website|site))?"
    r"(?:\s+please)?$"
)

_READ_TEXT_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|extract)\s+"
    r"(?:the\s+|its\s+)?"
    r"(?:visible\s+)?(?:web\s*page\s+|webpage\s+|page\s+|tab\s+|website\s+)?text"
    r"(?:\s+(?:on|of|from)\s+(?:this|the|current)\s+(?:web\s*page|webpage|page|tab|website))?"
    r"(?:\s+please)?$"
)

_READ_HEADINGS_LINKS_PATTERN = re.compile(
    r"^(?:please\s+)?"
    r"(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:get|read|show|extract|list)\s+"
    r"(?:the\s+)?"
    r"(?:visible\s+|page\s+)?"
    r"(?:headings(?:\s+and\s+links)?|links(?:\s+and\s+headings)?|outline)"
    r"(?:\s+(?:on|of|from)\s+(?:this|the|current)\s+(?:web\s*page|webpage|page|tab|website))?"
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
    r"(?:(?:summarize|summarise|give\s+(?:me\s+)?a\s+summary\s+of)\s+"
    r"(?:(?:this\s+|the\s+|current\s+)?(?:web\s*page|webpage|page|tab|website|site|content)|it|that))"
    r"(?:\s+please)?$"
)

_TITLE_AND_URL_PATTERN = re.compile(
    r"^(?:please\s+)?(?:get|read|show)\s+(?:the\s+)?(?:page\s+|tab\s+)?title\s+and\s+(?:sanitized\s+)?url$"
)

_RESET_CONTEXT_PATTERN = re.compile(
    r"^(?:please\s+)?(?:reset|clear|forget|restart|start\s+over)\s+"
    r"(?:this\s+|the\s+|our\s+)?(?:conversation|context|chat|session)$|"
    r"^(?:new\s+conversation|new\s+chat|start\s+over|clear\s+chat)$"
)

_CANCEL_CLARIFICATION_PATTERN = re.compile(
    r"^(?:cancel|stop|never\s*mind|nevermind|forget\s+it|abort)$"
)

_CANCEL_COMMAND_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:cancel|stop|abort)\s+(?:the\s+)?(?:(?:current|active)\s+)?"
    r"(?:task|command|action|request|operation)(?:\s+please)?$"
)

_OPEN_BLANK_NEW_TAB_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"open\s+(?:a\s+)?new\s+tab(?:\s+please)?$"
)

_RELOAD_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:reload|refresh)"
    r"(?:\s+(?:(?:this|the|current|active|selected)\s+)?(?:web\s*page|webpage|page|tab|site|it|that))?"
    r"(?:\s+please)?$"
)

_GO_BACK_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:go\s+back|navigate\s+back|back|previous\s+page|take\s+me\s+back)"
    r"(?:\s+(?:one\s+page|a\s+page|in\s+this\s+tab))?"
    r"(?:\s+please)?$"
)

_GO_FORWARD_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:go\s+forward|navigate\s+forward|forward|next\s+page(?:\s+in\s+history)?)"
    r"(?:\s+(?:one\s+page|a\s+page|in\s+this\s+tab))?"
    r"(?:\s+please)?$"
)

_SWITCH_TAB_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:switch|change|go|move|focus)\s+(?:to\s+)?"
    r"(?:(?:the\s+)?(next|previous|prev|first|second|third|fourth|fifth|last)\s+tab|"
    r"tab\s+#?(\d+)|"
    r"(?:the\s+)?(.+?)\s+tab|"
    r"tab\s+(.+))$",
    re.IGNORECASE,
)

_LINK_INTERACTION_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:click|open|follow|visit)\s+"
    r"(?:(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+link|"
    r"link\s+#?(\d+)|"
    r"(?:the\s+)?(?:visible\s+)?(.+?)\s+link|"
    r"(?:the\s+)?link\s+(?:named|labeled|titled|to)?\s*(.+?))"
    r"(?:\s+on\s+(?:this|the|current)\s+(?:page|tab))?"
    r"(?:\s+please)?$",
    re.IGNORECASE,
)

_NAVIGATE_PREFIX_PATTERN = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?"
    r"(?:open|navigate\s+to|go\s+to|visit|load|browse\s+to)\s+(.+)$",
    re.IGNORECASE,
)

_URL_IN_TEXT_RE = re.compile(r"(https?://[^\s<>'\"`]+)", re.IGNORECASE)
_UNSAFE_SCHEME_RE = re.compile(
    r"\b(?:javascript|vbscript|data|file|about|chrome|electron):[^\s]*",
    re.IGNORECASE,
)
_EMBEDDED_CREDS_URL_RE = re.compile(r"https?://[^/\s]+:[^/\s]+@[^\s]+", re.IGNORECASE)
_DOMAIN_LIKE_RE = re.compile(
    r"^([a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d{1,5})?(?:/[^\s<>'\"]*)?)$",
    re.IGNORECASE,
)
_LOOPBACK_HOST_RE = re.compile(
    r"^(?:localhost|127\.0\.0\.1)(?::\d{1,5})?(?:/[^\s<>'\"]*)?$",
    re.IGNORECASE,
)
_ORDINAL_WORDS = {
    "1": 0,
    "1st": 0,
    "first": 0,
    "one": 0,
    "the first one": 0,
    "the 1st one": 0,
    "2": 1,
    "2nd": 1,
    "second": 1,
    "two": 1,
    "the second one": 1,
    "the 2nd one": 1,
    "3": 2,
    "3rd": 2,
    "third": 2,
    "three": 2,
    "the third one": 2,
    "4": 3,
    "4th": 3,
    "fourth": 3,
    "four": 3,
    "5": 4,
    "5th": 4,
    "fifth": 4,
    "five": 4,
}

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
        r"\b(?:send|submit|post|type|fill|buy|purchase|pay|transfer|delete|remove|write|download|checkout|button|form|input\s+field)\b"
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
        "switch",
        "switch tab",
        "open",
        "navigate",
    }
)


def normalize_instruction(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(r"[?.!,;:]+$", "", normalized).strip()
    normalized = normalized.replace("’", "'")
    return normalized


def _extract_explicit_url(raw_text: str) -> str | None:
    match = _URL_IN_TEXT_RE.search(raw_text)
    if match:
        candidate = match.group(1).rstrip(".,!?;:)]}'\"")
        return validate_navigation_http_url(candidate)
    stripped = raw_text.strip().rstrip(".,!?;:)]}'\"").strip("'\"")
    if _LOOPBACK_HOST_RE.fullmatch(stripped):
        return validate_navigation_http_url("http://" + stripped)
    if _DOMAIN_LIKE_RE.fullmatch(stripped):
        return validate_navigation_http_url("https://" + stripped)
    return None


@dataclass(frozen=True)
class IntentResolution:
    status: Literal["matched", "disallowed", "ambiguous", "unsupported"]
    capability: str | None = None
    reason: str = ""
    clarification: str | None = None
    source: Literal["deterministic", "local_model", "explicit"] = "deterministic"


@dataclass(frozen=True)
class PendingLinkLookup:
    link_query: str = ""
    link_index: int | None = None
    interpretation: str = "Open visible webpage link"


@dataclass(frozen=True)
class PlanResolution:
    status: Literal[
        "matched",
        "disallowed",
        "ambiguous",
        "unsupported",
        "conversation_reset",
        "cancel_active",
        "needs_link_lookup",
    ]
    plan: ExecutionPlan | None = None
    reason: str = ""
    clarification: str | None = None
    clarification_kind: ClarificationKind = "general"
    clarification_subject: str = ""
    intended_capability: str | None = None
    open_in_new_tab: bool = False
    candidates: list[dict[str, str]] = field(default_factory=list)
    link_lookup: PendingLinkLookup | None = None
    source: Literal["deterministic", "local_model", "explicit"] = "deterministic"
    model_name: str | None = None
    model_latency_ms: int | None = None
    raw_steps: list[dict[str, object]] = field(default_factory=list)


class IntentRecognizer:
    """Deterministic multi-turn English planner with policy-bounded local Ollama fallback."""

    def __init__(
        self,
        registry: ToolRegistry,
        local_model: LocalModelProvider | None = None,
    ) -> None:
        self._registry = registry
        self._local_model = local_model or DisabledLocalModelProvider()

    def _step(
        self,
        step_id: str,
        capability: str,
        authorized_tab_id: str,
        *,
        depends_on: list[str] | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> PlanStep:
        tool = self._registry.get(capability)
        return PlanStep(
            step_id=step_id,
            capability=capability,
            depends_on=depends_on or [],
            authorized_tab_id=authorized_tab_id,
            execution_scope="normal",
            expected_output=tool.output_model.__name__,
            requires_approval=tool.requires_approval,
            arguments=arguments or {},
        )

    def _plan(
        self,
        command_id: str,
        authorized_tab_id: str,
        interpretation: str,
        steps: list[PlanStep],
        *,
        source: Literal["deterministic", "local_model"] = "deterministic",
        model_name: str | None = None,
    ) -> ExecutionPlan:
        return ExecutionPlan(
            command_id=command_id,
            authorized_tab_id=authorized_tab_id,
            execution_scope="normal",
            interpretation=interpretation,
            source=source,
            model_name=model_name,
            requires_approval=any(s.requires_approval for s in steps),
            steps=steps,
        )

    def _check_policy_blocks(self, raw_text: str, cleaned: str) -> str | None:
        if _UNSAFE_SCHEME_RE.search(raw_text) or _EMBEDDED_CREDS_URL_RE.search(
            raw_text
        ):
            return "Unsafe URL scheme or embedded URL credentials are not allowed."

        has_click_verb = bool(re.search(r"\b(?:click|press|tap)\b", cleaned))
        has_link_word = bool(re.search(r"\blink\b", cleaned))
        if has_click_verb and not has_link_word:
            return (
                "Arbitrary DOM clicks are disabled. Only explicit proposals for visible HTTP(S) webpage links "
                "are permitted in Milestone 3."
            )

        for pattern in _DISALLOWED_PATTERNS:
            if pattern.search(cleaned):
                return (
                    "This action is not permitted in Phase 3 Milestone 3. "
                    "Only read-only inspection and user-approved navigation, reload, history, tab switching, "
                    "and visible link proposals on authorized normal tabs are enabled."
                )
        return None

    def _build_read_only_steps(
        self, cleaned: str, authorized_tab_id: str
    ) -> tuple[str, list[PlanStep]] | None:
        if cleaned in _READ_TITLE_EXACT or _READ_TITLE_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's page title",
                [self._step("s1", "tab.read_title", authorized_tab_id)],
            )
        if _READ_URL_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's sanitized HTTP(S) URL",
                [self._step("s1", "tab.read_url", authorized_tab_id)],
            )
        if _READ_TEXT_PATTERN.fullmatch(cleaned):
            return (
                "Read bounded visible text from the active normal tab",
                [self._step("s1", "tab.read_text", authorized_tab_id)],
            )
        if _READ_HEADINGS_LINKS_PATTERN.fullmatch(cleaned):
            return (
                "Extract visible headings and sanitized links from the active normal tab",
                [self._step("s1", "tab.read_headings_links", authorized_tab_id)],
            )
        if _READ_METADATA_PATTERN.fullmatch(cleaned):
            return (
                "Read permitted navigation metadata for the active normal tab",
                [self._step("s1", "tab.read_metadata", authorized_tab_id)],
            )
        if _TITLE_AND_URL_PATTERN.fullmatch(cleaned):
            return (
                "Read the active normal tab's title and sanitized URL",
                [
                    self._step("s1", "tab.read_title", authorized_tab_id),
                    self._step("s2", "tab.read_url", authorized_tab_id),
                ],
            )
        if _SUMMARIZE_PATTERN.fullmatch(cleaned):
            return (
                "Read visible webpage text and summarize it",
                [
                    self._step("s1", "tab.read_text", authorized_tab_id),
                    self._step(
                        "s2",
                        "tab.summarize",
                        authorized_tab_id,
                        depends_on=["s1"],
                    ),
                ],
            )
        return None

    def _resolve_tab_switch(
        self,
        command_id: str,
        cleaned: str,
        authorized_tab_id: str,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        match = _SWITCH_TAB_PATTERN.fullmatch(cleaned)
        if not match:
            return None

        keyword, num_str, named_tab, bare_name = match.groups()
        tabs: list[TabSummaryContext] = (
            list(browser_context.open_tabs) if browser_context else []
        )
        if not tabs:
            return PlanResolution(
                status="unsupported",
                reason="Cannot switch tabs because no open normal tab list is available.",
                clarification="Open another normal tab first, then specify which tab to switch to.",
            )

        active_idx = next(
            (i for i, t in enumerate(tabs) if t.tab_id == authorized_tab_id), 0
        )
        selected: TabSummaryContext | None = None

        if keyword:
            kw = keyword.lower()
            idx_map = {
                "first": 0,
                "second": 1,
                "third": 2,
                "fourth": 3,
                "fifth": 4,
                "last": len(tabs) - 1,
                "next": (active_idx + 1) % len(tabs),
                "prev": (active_idx - 1) % len(tabs),
                "previous": (active_idx - 1) % len(tabs),
            }
            target_idx = idx_map.get(kw, -1)
            if target_idx < 0 or target_idx >= len(tabs):
                return PlanResolution(
                    status="ambiguous",
                    reason="Requested tab position does not exist.",
                    clarification=self._format_tab_options(tabs),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(tabs),
                )
            selected = tabs[target_idx]
        elif num_str:
            target_idx = int(num_str) - 1
            if target_idx < 0 or target_idx >= len(tabs):
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Tab {num_str} is out of range.",
                    clarification=self._format_tab_options(tabs),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(tabs),
                )
            selected = tabs[target_idx]
        else:
            query = normalize_instruction(named_tab or bare_name or "")
            matches = [
                t
                for t in tabs
                if query
                and (
                    query in (t.title or "").lower()
                    or query in (t.sanitized_url or "").lower()
                )
            ]
            if not matches:
                return PlanResolution(
                    status="ambiguous",
                    reason=f"No open normal tab matched '{query}'.",
                    clarification=self._format_tab_options(tabs),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(tabs),
                )
            if len(matches) > 1:
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Multiple open normal tabs match '{query}'.",
                    clarification="Which tab should I switch to? "
                    + self._format_tab_options(matches),
                    clarification_kind="ambiguous_tab",
                    intended_capability="tab.switch",
                    candidates=self._tab_candidates(matches),
                )
            selected = matches[0]

        if selected.tab_id == authorized_tab_id and len(tabs) == 1:
            return PlanResolution(
                status="unsupported",
                reason="Only one normal tab is currently open.",
                clarification="Open another normal tab or ask to navigate to a website.",
            )
        if selected.tab_id == authorized_tab_id:
            return PlanResolution(
                status="unsupported",
                reason="That normal tab is already active.",
            )

        label = selected.title or selected.sanitized_url or "Blank tab"
        step = self._step(
            "s1",
            "tab.switch",
            authorized_tab_id,
            arguments={"target_tab_id": selected.tab_id},
        )
        return PlanResolution(
            status="matched",
            plan=self._plan(
                command_id,
                authorized_tab_id,
                f"Propose switching to normal tab '{label}'",
                [step],
            ),
            source="deterministic",
        )

    @staticmethod
    def _tab_candidates(tabs: list[TabSummaryContext]) -> list[dict[str, str]]:
        return [
            {
                "kind": "tab",
                "tab_id": t.tab_id,
                "label": t.title or t.sanitized_url or "Blank tab",
                "url": t.sanitized_url,
            }
            for t in tabs[:8]
        ]

    @staticmethod
    def _format_tab_options(tabs: list[TabSummaryContext]) -> str:
        opts = [
            f"{i}. {t.title or t.sanitized_url or 'Blank tab'}"
            for i, t in enumerate(tabs[:8], start=1)
        ]
        return "Choose a tab number: " + ", ".join(opts)

    def _build_navigation_resolution(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        open_in_new_tab: bool,
        subject: str,
    ) -> PlanResolution:
        try:
            explicit_url = _extract_explicit_url(raw_instruction)
        except ValueError as exc:
            return PlanResolution(
                status="disallowed",
                reason=str(exc),
            )

        capability = "tab.open_new" if open_in_new_tab else "tab.navigate"
        if explicit_url:
            verb = (
                "Open a new normal tab to"
                if open_in_new_tab
                else "Navigate the active normal tab to"
            )
            step = self._step(
                "s1",
                capability,
                authorized_tab_id,
                arguments={"url": explicit_url},
            )
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    f"Propose action: {verb} {explicit_url}",
                    [step],
                ),
                source="deterministic",
            )

        clean_subj = re.sub(
            r"^(?:the|my|a|an|this|that)\s+", "", subject.strip(), flags=re.IGNORECASE
        ).strip()
        if not clean_subj or clean_subj in {
            "site",
            "website",
            "page",
            "portal",
            "url",
            "link",
        }:
            noun = clean_subj or "website"
            return PlanResolution(
                status="ambiguous",
                reason="Destination website is unspecified.",
                clarification=f"Which {noun} should I open? Provide its name or exact http(s) URL.",
                clarification_kind="missing_target",
                clarification_subject=subject.strip(),
                intended_capability=capability,
                open_in_new_tab=open_in_new_tab,
            )

        # Vague descriptive target such as "my college portal" or "student portal" without domain/URL.
        vague_terms = (
            "portal",
            "dashboard",
            "account",
            "profile",
            "course",
            "portal page",
        )
        if len(clean_subj.split()) <= 3 and (
            any(clean_subj.lower().endswith(t) for t in vague_terms)
            or subject.lower().startswith("my ")
        ):
            return PlanResolution(
                status="ambiguous",
                reason=f"Need clarification for '{subject.strip()}'.",
                clarification=f"Which {clean_subj} should I open?",
                clarification_kind="missing_target",
                clarification_subject=clean_subj,
                intended_capability=capability,
                open_in_new_tab=open_in_new_tab,
            )

        return PlanResolution(
            status="ambiguous",
            reason=f"Exact destination URL for '{clean_subj}' is unknown.",
            clarification=f"What is the exact HTTP or HTTPS destination URL for '{clean_subj}'?",
            clarification_kind="missing_destination_url",
            clarification_subject=clean_subj,
            intended_capability=capability,
            open_in_new_tab=open_in_new_tab,
        )

    def _resolve_deterministic_command(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        ro = self._build_read_only_steps(cleaned, authorized_tab_id)
        if ro is not None:
            interpretation, steps = ro
            return PlanResolution(
                status="matched",
                plan=self._plan(command_id, authorized_tab_id, interpretation, steps),
                source="deterministic",
            )

        if _RELOAD_PATTERN.fullmatch(cleaned):
            step = self._step("s1", "tab.reload", authorized_tab_id)
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose reloading the active normal tab",
                    [step],
                ),
                source="deterministic",
            )

        if _GO_BACK_PATTERN.fullmatch(cleaned):
            step = self._step("s1", "tab.go_back", authorized_tab_id)
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose navigating back in tab history",
                    [step],
                ),
                source="deterministic",
            )

        if _GO_FORWARD_PATTERN.fullmatch(cleaned):
            step = self._step("s1", "tab.go_forward", authorized_tab_id)
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    "Propose navigating forward in tab history",
                    [step],
                ),
                source="deterministic",
            )

        tab_switch = self._resolve_tab_switch(
            command_id, cleaned, authorized_tab_id, browser_context
        )
        if tab_switch is not None:
            return tab_switch

        link_match = _LINK_INTERACTION_PATTERN.fullmatch(cleaned)
        if link_match:
            ord_word, num_word, labeled_before, labeled_after = link_match.groups()
            link_index: int | None = None
            query = ""
            if ord_word:
                link_index = _ORDINAL_WORDS.get(ord_word.lower())
            elif num_word:
                link_index = max(0, int(num_word) - 1)
            else:
                query = (labeled_before or labeled_after or "").strip()
            return PlanResolution(
                status="needs_link_lookup",
                link_lookup=PendingLinkLookup(
                    link_query=query,
                    link_index=link_index,
                    interpretation=(
                        f"Resolve visible link #{link_index + 1}"
                        if link_index is not None
                        else f"Resolve visible link matching '{query}'"
                    ),
                ),
                source="deterministic",
            )

        if _OPEN_BLANK_NEW_TAB_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="ambiguous",
                reason="Destination website is unspecified for the new tab.",
                clarification=(
                    "Which website should I open in the new tab? Provide its name or exact http(s) URL."
                ),
                clarification_kind="missing_target",
                clarification_subject="new tab",
                intended_capability="tab.open_new",
                open_in_new_tab=True,
                source="deterministic",
            )

        nav_match = _NAVIGATE_PREFIX_PATTERN.fullmatch(raw_instruction.strip())
        if nav_match:
            tail = nav_match.group(1).strip().rstrip("?.!,;:")
            new_tab_match = re.search(
                r"\s+(?:in|into)\s+(?:a\s+)?new\s+tab$", tail, re.IGNORECASE
            )
            open_in_new_tab = bool(new_tab_match)
            target_phrase = (
                tail[: new_tab_match.start()].strip() if new_tab_match else tail
            )
            return self._build_navigation_resolution(
                command_id,
                target_phrase,
                normalize_instruction(target_phrase),
                authorized_tab_id,
                open_in_new_tab,
                target_phrase,
            )

        if re.fullmatch(
            r"(?:please\s+)?open\s+(?:a\s+)?new\s+tab\s+(?:for|to|with)\s+(.+)",
            cleaned,
        ):
            m2 = re.match(
                r"^(?:please\s+)?open\s+(?:a\s+)?new\s+tab\s+(?:for|to|with)\s+(.+)$",
                raw_instruction.strip(),
                re.IGNORECASE,
            )
            phrase = (m2.group(1) if m2 else "").strip().rstrip("?.!,;:")
            return self._build_navigation_resolution(
                command_id,
                phrase,
                normalize_instruction(phrase),
                authorized_tab_id,
                True,
                phrase,
            )

        return None

    def _resolve_pending_clarification(
        self,
        command_id: str,
        raw_instruction: str,
        cleaned: str,
        authorized_tab_id: str,
        pending: PendingClarification,
        browser_context: BrowserContextSnapshot | None,
    ) -> PlanResolution | None:
        if _CANCEL_CLARIFICATION_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="conversation_reset",
                reason="Pending clarification cancelled.",
            )

        # If the user entered a fresh unambiguous standalone command, honor it instead.
        standalone = self._resolve_deterministic_command(
            command_id, raw_instruction, cleaned, authorized_tab_id, browser_context
        )
        if standalone is not None and standalone.status in {
            "matched",
            "needs_link_lookup",
        }:
            return standalone

        kind = pending.clarification_kind
        if kind in {"missing_target", "missing_destination_url"}:
            try:
                explicit_url = _extract_explicit_url(raw_instruction)
            except ValueError as exc:
                return PlanResolution(status="disallowed", reason=str(exc))

            cap = pending.intended_capability or (
                "tab.open_new" if pending.open_in_new_tab else "tab.navigate"
            )
            if explicit_url:
                step = self._step(
                    "s1", cap, authorized_tab_id, arguments={"url": explicit_url}
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose navigating to clarified destination {explicit_url}",
                        [step],
                    ),
                    source="deterministic",
                )

            refined = re.sub(
                r"^(?:i\s+mean|it's|its|open|my)\s+",
                "",
                raw_instruction.strip().rstrip("?.!,;:"),
                flags=re.IGNORECASE,
            ).strip()
            display_subject = refined or pending.subject or "destination"
            if kind == "missing_target":
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Destination URL needed for '{display_subject}'.",
                    clarification=f"What is the exact HTTP or HTTPS destination URL for '{display_subject}'?",
                    clarification_kind="missing_destination_url",
                    clarification_subject=display_subject,
                    intended_capability=cap,
                    open_in_new_tab=pending.open_in_new_tab,
                )
            return PlanResolution(
                status="ambiguous",
                reason="A valid HTTP or HTTPS address is still required.",
                clarification=(
                    f"I still don't have a web address for '{pending.subject or display_subject}'. "
                    "Enter an https:// or http:// URL, or say 'cancel'."
                ),
                clarification_kind="missing_destination_url",
                clarification_subject=pending.subject or display_subject,
                intended_capability=cap,
                open_in_new_tab=pending.open_in_new_tab,
            )

        if kind in {"ambiguous_tab", "ambiguous_link"} and pending.candidates:
            idx = _ORDINAL_WORDS.get(cleaned)
            if idx is None:
                m_num = re.search(r"\b(\d+)\b", cleaned)
                if m_num:
                    idx = int(m_num.group(1)) - 1
            chosen: dict[str, str] | None = None
            if idx is not None and 0 <= idx < len(pending.candidates):
                chosen = pending.candidates[idx]
            else:
                matches = [
                    c
                    for c in pending.candidates
                    if cleaned in c.get("label", "").lower()
                    or cleaned in c.get("url", "").lower()
                ]
                if len(matches) == 1:
                    chosen = matches[0]

            if chosen is None:
                return PlanResolution(
                    status="ambiguous",
                    reason="Clarification choice did not match an option.",
                    clarification="Reply with an option number (e.g. '1' or '2') or exact label, or say 'cancel'.",
                    clarification_kind=kind,
                    intended_capability=pending.intended_capability,
                    candidates=pending.candidates,
                )

            if kind == "ambiguous_tab":
                target_id = chosen["tab_id"]
                step = self._step(
                    "s1",
                    "tab.switch",
                    authorized_tab_id,
                    arguments={"target_tab_id": target_id},
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose switching to tab '{chosen.get('label', target_id)}'",
                        [step],
                    ),
                    source="deterministic",
                )

            link_url = chosen["url"]
            step = self._step(
                "s1",
                "tab.activate_link",
                authorized_tab_id,
                arguments={
                    "link_url": link_url,
                    "link_text": chosen.get("label", ""),
                    "document_revision": pending.document_revision,
                    "source_url": pending.page_url,
                },
            )
            return PlanResolution(
                status="matched",
                plan=self._plan(
                    command_id,
                    authorized_tab_id,
                    f"Propose opening visible link '{chosen.get('label', link_url)}'",
                    [step],
                ),
                source="deterministic",
            )

        return None

    async def plan(
        self,
        command_id: str,
        instruction: str,
        authorized_tab_id: str,
        requested_capability: str | None = None,
        deadline_ms: int = 20000,
        conversation: ConversationSession | None = None,
        browser_context: BrowserContextSnapshot | None = None,
    ) -> PlanResolution:
        cleaned = normalize_instruction(instruction)
        if not cleaned:
            return PlanResolution(
                status="ambiguous",
                reason="Instruction is empty.",
                clarification="Ask for a browser action such as 'What is the page title?', 'Open https://example.org', or 'Summarize this page'.",
                clarification_kind="missing_action",
            )

        if _RESET_CONTEXT_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="conversation_reset",
                reason="Conversational context reset.",
            )

        if _CANCEL_COMMAND_PATTERN.fullmatch(cleaned):
            return PlanResolution(
                status="cancel_active",
                reason="Cancelled active task and cleared pending clarification.",
                source="deterministic",
            )

        blocked_reason = self._check_policy_blocks(instruction, cleaned)
        if blocked_reason is not None:
            return PlanResolution(
                status="disallowed",
                reason=blocked_reason,
            )

        if (
            requested_capability is not None
            and requested_capability not in self._registry.list_names()
        ):
            return PlanResolution(
                status="disallowed",
                reason=f"Requested capability '{requested_capability}' is not enabled.",
            )

        # Follow up on active clarification first when applicable.
        if conversation is not None and conversation.pending_clarification is not None:
            followup = self._resolve_pending_clarification(
                command_id,
                instruction,
                cleaned,
                authorized_tab_id,
                conversation.pending_clarification,
                browser_context,
            )
            if followup is not None:
                return followup

        det = self._resolve_deterministic_command(
            command_id, instruction, cleaned, authorized_tab_id, browser_context
        )
        if det is not None:
            return det

        # Context-aware contextual references like "open the first link" or "follow that link"
        # already routed via _LINK_INTERACTION_PATTERN; handle "open it" / "open that".
        if (
            cleaned in {"open that", "open it"}
            and conversation
            and conversation.last_url
        ):
            try:
                target_url = validate_navigation_http_url(conversation.last_url)
                step = self._step(
                    "s1",
                    "tab.navigate",
                    authorized_tab_id,
                    arguments={"url": target_url},
                )
                return PlanResolution(
                    status="matched",
                    plan=self._plan(
                        command_id,
                        authorized_tab_id,
                        f"Propose navigating to recent page {target_url}",
                        [step],
                    ),
                    source="deterministic",
                )
            except ValueError:
                pass

        if cleaned in _AMBIGUOUS_PHRASES:
            return PlanResolution(
                status="ambiguous",
                reason="Command is ambiguous.",
                clarification="Specify what to do, such as reading the title/summary, reloading, going back, switching tabs, or opening an https:// website.",
                clarification_kind="missing_action",
            )

        if self._local_model.enabled and self._local_model.is_local:
            conv_ctx: dict[str, Any] = {}
            if conversation is not None:
                prior_turns = [t for t in conversation.turns[:-1]]
                if (
                    prior_turns
                    or conversation.pending_clarification is not None
                    or conversation.last_links
                ):
                    conv_ctx = conversation.compact_for_model()
            if browser_context is not None and (
                len(browser_context.open_tabs) > 1
                or browser_context.back_url
                or browser_context.forward_url
            ):
                conv_ctx["open_tabs"] = [
                    {
                        "tab_id": t.tab_id,
                        "title": t.title[:80],
                        "url": t.sanitized_url[:120],
                        "is_active": t.is_active,
                    }
                    for t in browser_context.open_tabs[:8]
                ]
                conv_ctx["can_go_back"] = bool(browser_context.back_url)
                conv_ctx["can_go_forward"] = bool(browser_context.forward_url)
            proposal = await self._local_model.plan_command(
                instruction=instruction,
                capability_specs=self._registry.planner_specs(),
                deadline_ms=deadline_ms,
                conversation_context=conv_ctx or None,
            )
            if proposal.status == "clarify":
                return PlanResolution(
                    status="ambiguous",
                    reason="Clarification required.",
                    clarification=proposal.clarification
                    or "Could you clarify which browser action or destination URL you want?",
                    clarification_kind="general",
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )
            if proposal.status == "plan" and proposal.steps:
                candidate_steps: list[PlanStep] = []
                for idx, raw_step in enumerate(proposal.steps, start=1):
                    cap = raw_step.capability
                    known_tool = (
                        self._registry.get(cap)
                        if cap in self._registry.list_names()
                        else None
                    )
                    expected = raw_step.expected_output or (
                        known_tool.output_model.__name__
                        if known_tool
                        else "UnknownOutput"
                    )
                    requires_approval = (
                        known_tool.requires_approval if known_tool else False
                    )
                    try:
                        candidate_steps.append(
                            PlanStep(
                                step_id=raw_step.step_id or f"s{idx}",
                                capability=cap,
                                depends_on=raw_step.depends_on,
                                authorized_tab_id=authorized_tab_id,
                                execution_scope="normal",
                                expected_output=expected,
                                requires_approval=requires_approval,
                                arguments=dict(raw_step.arguments),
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
                        or "Local model planned browser operation",
                        source="local_model",
                        model_name=proposal.model_name,
                        requires_approval=any(
                            s.requires_approval for s in candidate_steps
                        ),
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
                        "Unsupported command. Only read-only inspection, summarization, "
                        "and user-approved navigation, reload, history, tab switch, or visible link proposals are enabled."
                    ),
                    clarification="Try 'What is the page title?', 'Open https://example.org', 'Go back', or 'Summarize this page'.",
                    source="local_model",
                    model_name=proposal.model_name,
                    model_latency_ms=proposal.latency_ms,
                )

        return PlanResolution(
            status="unsupported",
            reason=(
                "Unsupported command. YASHNA can read/summarize a normal tab or propose user-approved "
                "navigation, new tab, reload, back/forward, tab switch, or visible link opening."
            ),
            clarification="Try asking: 'What is the page title?', 'Open https://example.org', or 'Summarize this page'.",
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
            status="unsupported"
            if res.status
            in {"conversation_reset", "cancel_active", "needs_link_lookup"}
            else res.status,
            capability=cap,
            reason=res.reason,
            clarification=res.clarification,
            source=res.source,
        )
