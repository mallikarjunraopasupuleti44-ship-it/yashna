"""Versioned WhatsApp Web adapter implementing safe session, contact, and send verification."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Literal

from .base import (
    AdapterElementMatch,
    AdapterPageIdentification,
    AdapterVerificationResult,
)
from .generic import GenericWebAdapter

if TYPE_CHECKING:
    from yashna.commands.models import PageStructureOutput

WHATSAPP_READ_CAPABILITIES = frozenset(
    {
        "tab.read_title",
        "tab.read_url",
        "tab.read_text",
        "tab.read_headings_links",
        "tab.read_metadata",
        "tab.summarize",
        "tab.navigate",
        "tab.open_new",
        "tab.reload",
        "tab.go_back",
        "tab.go_forward",
        "tab.switch",
        "page.inspect",
        "page.scroll",
        "page.wait_for",
        "whatsapp.session_status",
        "whatsapp.resolve_recipient",
    }
)

WHATSAPP_SEND_CAPABILITIES = frozenset(
    {
        *WHATSAPP_READ_CAPABILITIES,
        "whatsapp.send_message",
    }
)

_QR_LOGIN_RE = re.compile(
    r"\b(?:scan\s+qr|link\s+with\s+phone|steps\s+to\s+log\s+in|whatsapp\s+web\s+qr|use\s+here)\b",
    re.IGNORECASE,
)
_EXPIRED_SESSION_RE = re.compile(
    r"\b(?:session\s+expired|logged\s+out|phone\s+disconnected|trying\s+to\s+reach\s+phone|reconnect)\b",
    re.IGNORECASE,
)
_LAYOUT_CHANGE_RE = re.compile(
    r"\b(?:layout_changed|whatsapp_layout_v2|composer\s+missing|unsupported\s+layout)\b",
    re.IGNORECASE,
)
_GROUP_MARKER_RE = re.compile(r"(?:\bgroup\b|@\s*group)", re.IGNORECASE)


def _norm_contact(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", value)).strip().lower()


class WhatsAppWebAdapter(GenericWebAdapter):
    """Versioned WhatsApp Web adapter enforcing explicit opt-in, identity checks, and non-retry safety.

    Compliance notes (WhatsApp Terms of Service):
    - Supports single, personal, user-authorized plain-text messages triggered inside the normal Chromium
      profile against https://web.whatsapp.com (or explicitly identified local acceptance test fixtures).
    - Prohibits bulk/broadcast sends, recurring/scheduled messaging, media/attachments, group targeting,
      unsolicited contact scraping, cookie/key extraction, or unofficial endpoint access.
    """

    adapter_id = "whatsapp_web"
    adapter_version = "1.0.0"
    supported_origins = ("https://web.whatsapp.com",)

    def __init__(
        self,
        *,
        enabled: bool = False,
        allow_local_fixture: bool = True,
    ) -> None:
        super().__init__()
        self._enabled = enabled
        self._allow_local_fixture = allow_local_fixture
        self.supported_capabilities = (
            WHATSAPP_SEND_CAPABILITIES if enabled else WHATSAPP_READ_CAPABILITIES
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.supported_capabilities = (
            WHATSAPP_SEND_CAPABILITIES if self._enabled else WHATSAPP_READ_CAPABILITIES
        )

    def matches_origin(self, origin: str, title: str = "") -> bool:
        if origin == "https://web.whatsapp.com":
            return True
        return bool(
            self._allow_local_fixture
            and origin.startswith(("http://127.0.0.1", "http://localhost"))
            and "whatsapp" in title.lower()
        )

    @staticmethod
    def classify_environment(
        origin: str,
    ) -> Literal["live_whatsapp", "local_acceptance_fixture"]:
        if origin == "https://web.whatsapp.com":
            return "live_whatsapp"
        return "local_acceptance_fixture"

    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        base = super().detect_page_state(snapshot)
        text = " ".join(
            [
                snapshot.visible_alert_text,
                snapshot.title,
                *(h.text for h in snapshot.headings),
            ]
        ).strip()
        if _QR_LOGIN_RE.search(text):
            return base.model_copy(
                update={
                    "adapter_id": self.adapter_id,
                    "adapter_version": self.adapter_version,
                    "page_state": "qr_login_required",
                    "login_state": "logged_out",
                    "blocked_reason": "WhatsApp Web is waiting for manual QR or phone linking.",
                }
            )
        if _EXPIRED_SESSION_RE.search(text):
            return base.model_copy(
                update={
                    "adapter_id": self.adapter_id,
                    "adapter_version": self.adapter_version,
                    "page_state": "expired",
                    "login_state": "expired",
                    "blocked_reason": "WhatsApp session expired. Reconnect manually before sending.",
                }
            )
        if _LAYOUT_CHANGE_RE.search(text):
            return base.model_copy(
                update={
                    "adapter_id": self.adapter_id,
                    "adapter_version": self.adapter_version,
                    "page_state": "layout_changed",
                    "login_state": "unknown",
                    "blocked_reason": "WhatsApp Web layout changed and expected controls could not be verified.",
                    "layout_warnings": [
                        "WhatsApp interface controls changed unexpectedly."
                    ],
                }
            )
        if not self.matches_origin(snapshot.origin, snapshot.title):
            return base.model_copy(
                update={
                    "adapter_id": self.adapter_id,
                    "adapter_version": self.adapter_version,
                    "page_state": "not_whatsapp",
                    "blocked_reason": "Active tab is not an authorized WhatsApp Web page.",
                }
            )
        has_search = any(
            e.role in {"searchbox", "textbox"} and "search" in e.accessible_name.lower()
            for e in snapshot.elements
        )
        return base.model_copy(
            update={
                "adapter_id": self.adapter_id,
                "adapter_version": self.adapter_version,
                "page_state": "ready" if has_search else "whatsapp_loaded",
                "login_state": "authenticated" if has_search else base.login_state,
            }
        )

    def resolve_element(
        self,
        snapshot: PageStructureOutput,
        *,
        query: str = "",
        preferred_roles: tuple[str, ...] = (),
        index: int | None = None,
    ) -> AdapterElementMatch:
        ident = self.detect_page_state(snapshot)
        if ident.page_state in {"qr_login_required", "expired", "security_challenge"}:
            return AdapterElementMatch(
                status="missing",
                reason=ident.blocked_reason
                or "WhatsApp Web requires manual authentication first.",
            )
        return super().resolve_element(
            snapshot, query=query, preferred_roles=preferred_roles, index=index
        )

    @staticmethod
    def disambiguate_candidates(
        query: str,
        raw_candidates: list[dict[str, Any]],
        *,
        selected_chat_id: str | None = None,
    ) -> dict[str, Any]:
        """Resolve exact/normalized individual contacts strictly; never pick silently across matches."""
        q_raw = query.strip()
        q_lower = q_raw.lower()
        q_norm = _norm_contact(q_raw)
        parsed: list[dict[str, Any]] = []
        for item in raw_candidates[:10]:
            if not isinstance(item, dict):
                continue
            chat_id = str(item.get("chat_id", "")).strip()
            name = str(item.get("display_name", "")).strip()
            if not chat_id or not name:
                continue
            raw_kind = str(item.get("recipient_kind", "individual")).lower()
            kind = (
                "group"
                if raw_kind == "group" or _GROUP_MARKER_RE.search(name)
                else ("broadcast" if raw_kind == "broadcast" else "individual")
            )
            name_lower = name.lower()
            name_norm = _norm_contact(name)
            if name_lower == q_lower:
                mtype = "exact"
            elif name_norm == q_norm and q_norm:
                mtype = "normalized"
            elif (
                q_norm
                and (name_norm.startswith(q_norm) or q_norm in name_norm.split(" "))
            ) or (q_lower and q_lower in name_lower):
                mtype = "partial"
            else:
                continue
            parsed.append(
                {
                    "chat_id": chat_id,
                    "display_name": name,
                    "recipient_kind": kind,
                    "match_type": mtype,
                    "selected": bool(selected_chat_id and chat_id == selected_chat_id),
                }
            )

        if selected_chat_id:
            explicit = [c for c in parsed if c["chat_id"] == selected_chat_id]
            if not explicit:
                return {
                    "status": "not_found",
                    "candidates": parsed,
                    "reason": f"Selected conversation '{selected_chat_id}' is no longer visible.",
                }
            picked = explicit[0]
            if picked["recipient_kind"] != "individual":
                return {
                    "status": "group_only",
                    "candidates": [picked],
                    "reason": "Group and broadcast chats are disabled; select an individual conversation.",
                }
            return {"status": "matched", "selected": picked, "candidates": parsed}

        individuals = [c for c in parsed if c["recipient_kind"] == "individual"]
        groups = [c for c in parsed if c["recipient_kind"] != "individual"]
        if not individuals:
            if groups:
                return {
                    "status": "group_only",
                    "candidates": groups,
                    "reason": f"Only group/broadcast matches were found for '{q_raw}'. Group messaging is disabled.",
                }
            return {
                "status": "not_found",
                "candidates": [],
                "reason": f"No WhatsApp contact matched '{q_raw}'.",
            }

        exact = [c for c in individuals if c["match_type"] == "exact"]
        if len(exact) == 1 and len(individuals) == 1:
            return {"status": "matched", "selected": exact[0], "candidates": exact}

        normalized = [
            c for c in individuals if c["match_type"] in {"exact", "normalized"}
        ]
        if len(normalized) == 1 and len(individuals) == 1:
            return {
                "status": "matched",
                "selected": normalized[0],
                "candidates": normalized,
            }

        if len(individuals) == 1 and individuals[0]["match_type"] == "partial":
            # Never silently infer identity from a partial/approximate match alone.
            return {
                "status": "ambiguous",
                "candidates": individuals,
                "reason": (
                    f"Only a partial contact match '{individuals[0]['display_name']}' was found for '{q_raw}'."
                ),
            }

        return {
            "status": "ambiguous",
            "candidates": individuals,
            "reason": f"Multiple WhatsApp contacts match '{q_raw}'.",
        }

    def verify_message_send(
        self,
        *,
        broker_data: dict[str, Any],
        expected_chat_id: str,
        expected_recipient_name: str,
        expected_message_text: str,
        pre_doc_revision: int,
        pre_conv_revision: str,
    ) -> AdapterVerificationResult:
        """Strictly distinguish verified send, failed precheck, and uncertain dispatch."""
        if not broker_data:
            return AdapterVerificationResult(
                status="uncertain",
                verified=False,
                uncertain=True,
                observed_detail="Missing post-send verification response; automatic retry disabled.",
            )
        submitted = bool(broker_data.get("message_submitted"))
        observed = bool(broker_data.get("message_observed"))
        uncertain = bool(broker_data.get("uncertain"))
        got_chat = str(broker_data.get("verified_chat_id", ""))
        got_name = str(broker_data.get("verified_recipient_name", ""))
        delivery = str(broker_data.get("delivery_status", "not_exposed"))
        conv_rev = str(broker_data.get("conversation_revision", ""))

        if got_chat and expected_chat_id and got_chat != expected_chat_id:
            return AdapterVerificationResult(
                status="uncertain" if submitted else "failed",
                verified=False,
                uncertain=submitted,
                observed_detail=(
                    f"Active conversation changed to '{got_name or got_chat}' around dispatch."
                ),
            )
        if uncertain or (submitted and not observed):
            return AdapterVerificationResult(
                status="uncertain",
                verified=False,
                uncertain=True,
                observed_detail=str(
                    broker_data.get("observed_detail")
                    or "Message submission was dispatched, but outgoing message verification could not confirm delivery."
                ),
            )
        if observed and bool(broker_data.get("verified")):
            detail = (
                f"Outgoing message ({len(expected_message_text)} chars) observed in "
                f"{expected_recipient_name}'s chat"
            )
            if delivery in {
                "sent_single_check",
                "delivered_double_check",
                "read_blue_check",
            }:
                detail += f" ({delivery.replace('_', ' ')})"
            if conv_rev and conv_rev == pre_conv_revision:
                detail += "."
            else:
                detail += "."
            _ = pre_doc_revision
            return AdapterVerificationResult(
                status="verified",
                verified=True,
                uncertain=False,
                observed_detail=detail,
            )
        return AdapterVerificationResult(
            status="failed",
            verified=False,
            uncertain=False,
            observed_detail=str(
                broker_data.get("observed_detail")
                or "Message was not prepared or submitted."
            ),
        )

    def get_session_readiness(self, snapshot: PageStructureOutput) -> dict[str, object]:
        """Structured readiness status honoring explicit opt-in enablement."""
        ident = self.detect_page_state(snapshot)
        live_enabled = bool(
            self._enabled
            and ident.login_state == "authenticated"
            and ident.page_state == "ready"
        )
        return {
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "origin": snapshot.origin,
            "environment_mode": self.classify_environment(snapshot.origin),
            "page_state": ident.page_state,
            "login_state": ident.login_state,
            "live_messaging_enabled": live_enabled,
            "integration_opted_in": self._enabled,
            "blocked_reason": ident.blocked_reason,
            "supported_capabilities": sorted(self.supported_capabilities),
        }

    def verify_messaging_disabled(self) -> bool:
        """Return True unless user has explicitly opted in to WhatsApp messaging."""
        return not self._enabled
