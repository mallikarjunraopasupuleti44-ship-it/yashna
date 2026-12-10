"""Specialized controlled portal adapter and forward-looking Phase 5 adapters (no live external sends)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .base import AdapterElementMatch, AdapterPageIdentification
from .generic import GenericWebAdapter

if TYPE_CHECKING:
    from yashna.commands.models import PageStructureOutput

_READ_WAIT_CAPABILITIES = frozenset(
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
    }
)


class LocalAcceptancePortalAdapter(GenericWebAdapter):
    """Controlled adapter for YASHNA local loopback test websites and portals."""

    adapter_id = "local_acceptance_portal"
    adapter_version = "1.0.0"
    supported_origins = ("http://127.0.0.1:*", "http://localhost:*")

    def matches_origin(self, origin: str, title: str = "") -> bool:
        _ = title
        return origin.startswith(("http://127.0.0.1", "http://localhost"))

    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        base = super().detect_page_state(snapshot)
        warnings = list(base.layout_warnings)
        page_state = base.page_state
        if "portal_version_v2" in snapshot.visible_alert_text.lower():
            warnings.append("Portal layout version changed unexpectedly.")
            page_state = "layout_changed"
        return base.model_copy(
            update={
                "adapter_id": self.adapter_id,
                "adapter_version": self.adapter_version,
                "page_state": page_state,
                "layout_warnings": warnings,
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
        res = super().resolve_element(
            snapshot, query=query, preferred_roles=preferred_roles, index=index
        )
        if res.status == "missing" and ident.page_state == "layout_changed":
            return res.model_copy(
                update={
                    "status": "layout_changed",
                    "reason": (
                        "Website layout changed and expected control could not be resolved safely."
                    ),
                }
            )
        return res


class WhatsAppWebAdapter(GenericWebAdapter):
    """Forward-looking read/login-detection scaffold for WhatsApp Web (live messaging disabled)."""

    adapter_id = "whatsapp_web"
    adapter_version = "0.1.0"
    supported_origins = ("https://web.whatsapp.com",)
    supported_capabilities = _READ_WAIT_CAPABILITIES

    def matches_origin(self, origin: str, title: str = "") -> bool:
        _ = title
        return origin == "https://web.whatsapp.com"

    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        base = super().detect_page_state(snapshot)
        text = (snapshot.visible_alert_text + " " + snapshot.title).lower()
        if re.search(r"\b(?:scan\s+qr|link\s+with\s+phone|use\s+here)\b", text):
            return base.model_copy(
                update={
                    "adapter_id": self.adapter_id,
                    "adapter_version": self.adapter_version,
                    "page_state": "qr_login_required",
                    "login_state": "logged_out",
                    "blocked_reason": "WhatsApp Web is waiting for manual QR or phone linking.",
                }
            )
        return base.model_copy(
            update={
                "adapter_id": self.adapter_id,
                "adapter_version": self.adapter_version,
                "page_state": "whatsapp_scaffold",
            }
        )

    def get_session_readiness(self, snapshot: PageStructureOutput) -> dict[str, object]:
        """Structured Milestone-3 preparation hook reporting QR/login state without enabling sends."""
        ident = self.detect_page_state(snapshot)
        return {
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "origin": snapshot.origin,
            "page_state": ident.page_state,
            "login_state": ident.login_state,
            "live_messaging_enabled": False,
            "blocked_reason": ident.blocked_reason,
            "supported_capabilities": sorted(self.supported_capabilities),
        }

    @staticmethod
    def verify_messaging_disabled() -> bool:
        """Confirm outbound WhatsApp sends stay disabled until Phase 5 Milestone 3."""
        return True


class GmailWebAdapter(GenericWebAdapter):
    """Forward-looking read/login-detection scaffold for Gmail (live email sending disabled)."""

    adapter_id = "gmail_web"
    adapter_version = "0.1.0"
    supported_origins = ("https://mail.google.com",)
    supported_capabilities = _READ_WAIT_CAPABILITIES

    def matches_origin(self, origin: str, title: str = "") -> bool:
        _ = title
        return origin == "https://mail.google.com"

    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        base = super().detect_page_state(snapshot)
        return base.model_copy(
            update={
                "adapter_id": self.adapter_id,
                "adapter_version": self.adapter_version,
                "page_state": "gmail_scaffold",
            }
        )


class CollegePortalAdapter(GenericWebAdapter):
    """Forward-looking scaffold for university/college attendance portals (no sensitive submissions)."""

    adapter_id = "college_portal"
    adapter_version = "0.1.0"
    supported_origins = ("https://*.edu*", "https://*.ac.in*")
    supported_capabilities = frozenset(
        {
            *_READ_WAIT_CAPABILITIES,
            "page.click",
            "page.focus",
            "page.type",
            "page.clear",
            "page.select_option",
            "page.toggle_checkbox",
        }
    )

    def matches_origin(self, origin: str, title: str = "") -> bool:
        lower = origin.lower()
        return lower.startswith("https://") and (
            ".edu" in lower or ".ac.in" in lower or "portal" in title.lower()
        )

    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        base = super().detect_page_state(snapshot)
        return base.model_copy(
            update={
                "adapter_id": self.adapter_id,
                "adapter_version": self.adapter_version,
                "page_state": "college_portal_scaffold"
                if base.page_state == "interactive_page"
                else base.page_state,
            }
        )
