"""In-memory conversational session context for multi-turn clarification and follow-ups."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from .models import utc_iso_now

ClarificationKind = Literal[
    "missing_action",
    "missing_target",
    "missing_destination_url",
    "ambiguous_tab",
    "ambiguous_link",
    "ambiguous_element",
    "ambiguous_contact",
    "missing_message_text",
    "missing_recipient",
    "missing_messaging_app",
    "confirm_replace_draft",
    "whatsapp_not_logged_in",
    "memory_disabled",
    "memory_ambiguous_match",
    "memory_conflict_confirm",
    "memory_missing_detail",
    "general",
]


@dataclass(frozen=True)
class ConversationTurn:
    role: Literal["user", "assistant"]
    text: str
    at: str
    command_id: str | None = None
    capability: str | None = None
    tab_id: str | None = None
    url: str | None = None
    title: str | None = None
    state: str | None = None


@dataclass
class PendingClarification:
    command_id: str
    original_instruction: str
    clarification_kind: ClarificationKind
    question: str
    authorized_tab_id: str
    intended_capability: str | None = None
    open_in_new_tab: bool = False
    subject: str = ""
    candidates: list[dict[str, str]] = field(default_factory=list)
    document_revision: int = 0
    page_url: str = ""
    pending_page_actions: list[dict[str, Any]] = field(default_factory=list)
    ambiguous_action_index: int = 0
    pending_messaging: dict[str, Any] = field(default_factory=dict)
    pending_memory: dict[str, Any] = field(default_factory=dict)


@dataclass
class ConversationSession:
    conversation_id: str
    session_id: str
    turns: list[ConversationTurn] = field(default_factory=list)
    pending_clarification: PendingClarification | None = None
    last_tab_id: str | None = None
    last_url: str = ""
    last_title: str = ""
    last_capability: str | None = None
    last_links: list[dict[str, str]] = field(default_factory=list)

    def add_turn(
        self,
        role: Literal["user", "assistant"],
        text: str,
        *,
        command_id: str | None = None,
        capability: str | None = None,
        tab_id: str | None = None,
        url: str | None = None,
        title: str | None = None,
        state: str | None = None,
    ) -> None:
        self.turns.append(
            ConversationTurn(
                role=role,
                text=text[:400],
                at=utc_iso_now(),
                command_id=command_id,
                capability=capability,
                tab_id=tab_id,
                url=url,
                title=title,
                state=state,
            )
        )
        if len(self.turns) > 12:
            self.turns = self.turns[-12:]
        if tab_id:
            self.last_tab_id = tab_id
        if url:
            self.last_url = url
        if title:
            self.last_title = title
        if capability:
            self.last_capability = capability

    def summary(self) -> dict[str, object]:
        return {
            "conversation_id": self.conversation_id,
            "turn_count": len(self.turns),
            "pending_clarification": (
                {
                    "kind": self.pending_clarification.clarification_kind,
                    "subject": self.pending_clarification.subject,
                    "intended_capability": self.pending_clarification.intended_capability,
                    "question": self.pending_clarification.question,
                }
                if self.pending_clarification is not None
                else None
            ),
            "last_tab_id": self.last_tab_id,
            "last_url": self.last_url,
            "last_title": self.last_title,
        }

    def compact_for_model(self) -> dict[str, object]:
        return {
            "recent_turns": [
                {
                    "role": t.role,
                    "text": t.text[:160],
                    "capability": t.capability,
                    "url": t.url,
                }
                for t in self.turns[-4:]
            ],
            "pending_clarification": (
                {
                    "kind": self.pending_clarification.clarification_kind,
                    "original_instruction": self.pending_clarification.original_instruction[
                        :160
                    ],
                    "subject": self.pending_clarification.subject[:120],
                    "intended_capability": self.pending_clarification.intended_capability,
                }
                if self.pending_clarification is not None
                else None
            ),
            "last_url": self.last_url[:200],
            "last_title": self.last_title[:120],
            "recent_links": [
                {
                    "index": idx + 1,
                    "text": str(item.get("text", ""))[:60],
                    "sanitized_url": str(item.get("sanitized_url", ""))[:160],
                }
                for idx, item in enumerate(self.last_links[:8])
            ],
        }


class ConversationStore:
    """Ephemeral in-memory store for active session conversational state (never persisted)."""

    def __init__(self, max_sessions: int = 8) -> None:
        self._sessions: dict[tuple[str, str], ConversationSession] = {}
        self._active_by_session: dict[str, str] = {}
        self._max_sessions = max(2, max_sessions)

    def get_or_create(
        self, session_id: str, conversation_id: str | None = None
    ) -> ConversationSession:
        cid = conversation_id or self._active_by_session.get(session_id) or str(uuid4())
        self._active_by_session[session_id] = cid
        key = (session_id, cid)
        existing = self._sessions.get(key)
        if existing is not None:
            return existing
        session = ConversationSession(conversation_id=cid, session_id=session_id)
        self._sessions[key] = session
        while len(self._sessions) > self._max_sessions:
            oldest_key = next(iter(self._sessions))
            if oldest_key != key:
                del self._sessions[oldest_key]
            else:
                break
        return session

    def reset(
        self, session_id: str, conversation_id: str | None = None
    ) -> ConversationSession:
        old_cid = conversation_id or self._active_by_session.get(session_id)
        if old_cid:
            self._sessions.pop((session_id, old_cid), None)
        new_cid = str(uuid4())
        self._active_by_session[session_id] = new_cid
        fresh = ConversationSession(conversation_id=new_cid, session_id=session_id)
        self._sessions[(session_id, new_cid)] = fresh
        return fresh
