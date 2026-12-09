"""Generic capability-scoped webpage adapter with strict ambiguity, sensitivity, and login-state checks."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .base import (
    AdapterElementMatch,
    AdapterLoginState,
    AdapterPageIdentification,
    AdapterVerificationResult,
    WebsiteAdapter,
    ensure_adapter_models_rebuilt,
)

if TYPE_CHECKING:
    from yashna.commands.models import PageElementDescriptor, PageStructureOutput

GENERIC_INTERACTION_CAPABILITIES = frozenset(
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
        "tab.activate_link",
        "page.inspect",
        "page.click",
        "page.focus",
        "page.type",
        "page.clear",
        "page.select_option",
        "page.toggle_checkbox",
        "page.scroll",
        "page.wait_for",
    }
)

_EXPIRED_LOGIN_RE = re.compile(
    r"\b(?:session\s+expired|login\s+expired|sign\s+in\s+again|re-?authenticate|logged\s+out)\b",
    re.IGNORECASE,
)
_CHALLENGE_RE = re.compile(
    r"\b(?:captcha|verify\s+you\s+are\s+human|security\s+challenge|two-?factor\s+required)\b",
    re.IGNORECASE,
)
_LOGGED_IN_SIGNALS = ("log out", "logout", "sign out", "my account")


def _normalize_label(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _element_label(el: PageElementDescriptor) -> str:
    return (el.accessible_name or el.selected_option or el.role).strip()


def _score_candidate(
    el: PageElementDescriptor,
    norm_query: str,
    preferred_roles: tuple[str, ...],
) -> int:
    name = _normalize_label(el.accessible_name)
    score = 0
    if norm_query:
        if name == norm_query:
            score += 100
        elif name.startswith(norm_query) and len(norm_query) >= 2:
            score += 75
        elif norm_query in name:
            score += 55
        elif el.role == "searchbox" and "search" in norm_query:
            score += 65
        elif el.role == "combobox" and any(
            w in norm_query for w in ("dropdown", "menu", "select")
        ):
            score += 60
        elif el.role == "checkbox" and "checkbox" in norm_query:
            score += 55
        else:
            tokens = [t for t in norm_query.split(" ") if len(t) > 1]
            if tokens and all(t in name for t in tokens):
                score += 50
            else:
                return 0
    else:
        score += 30

    if preferred_roles and el.role in preferred_roles:
        score += 20
    return score


class GenericWebAdapter(WebsiteAdapter):
    """Default adapter for standard HTTP(S) webpages using audited accessible descriptors."""

    adapter_id = "generic_web"
    adapter_version = "1.0.0"
    supported_origins = ("http://*", "https://*")
    supported_capabilities = GENERIC_INTERACTION_CAPABILITIES

    def __init__(self) -> None:
        ensure_adapter_models_rebuilt()

    def matches_origin(self, origin: str, title: str = "") -> bool:
        _ = title
        return origin.startswith(("http://", "https://")) or origin == ""

    def detect_page_state(
        self, snapshot: PageStructureOutput
    ) -> AdapterPageIdentification:
        surface_text = " ".join(
            [
                snapshot.title,
                *(h.text for h in snapshot.headings),
                snapshot.visible_alert_text,
            ]
        )
        element_labels = " ".join(_element_label(e).lower() for e in snapshot.elements)
        has_password_input = any(
            e.sensitivity_reason == "password" for e in snapshot.elements
        )

        login_state: AdapterLoginState = "unknown"
        page_state = "interactive_page"
        blocked_reason: str | None = None

        if _CHALLENGE_RE.search(surface_text):
            login_state = "challenge_required"
            page_state = "security_challenge"
            blocked_reason = "Website security verification or CAPTCHA requires manual user completion."
        elif _EXPIRED_LOGIN_RE.search(surface_text):
            login_state = "expired"
            page_state = "session_expired"
            blocked_reason = "Website login session appears expired. Sign in manually before automating actions."
        elif has_password_input and not any(
            sig in element_labels for sig in _LOGGED_IN_SIGNALS
        ):
            login_state = "logged_out"
            page_state = "login_prompt"
        elif any(sig in element_labels for sig in _LOGGED_IN_SIGNALS):
            login_state = "authenticated"
        elif not snapshot.elements and snapshot.headings:
            page_state = "read_only_document"

        warnings: list[str] = []
        if not snapshot.elements and snapshot.sanitized_url:
            warnings.append("No visible interactive controls were detected.")

        return AdapterPageIdentification(
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            origin=snapshot.origin,
            page_state=page_state,
            login_state=login_state,
            blocked_reason=blocked_reason,
            layout_warnings=warnings,
        )

    def resolve_element(
        self,
        snapshot: PageStructureOutput,
        *,
        query: str = "",
        preferred_roles: tuple[str, ...] = (),
        index: int | None = None,
    ) -> AdapterElementMatch:
        pool = list(snapshot.elements)
        if preferred_roles and not query:
            role_filtered = [el for el in pool if el.role in preferred_roles]
            if role_filtered:
                pool = role_filtered

        if index is not None:
            if not pool:
                return AdapterElementMatch(
                    status="missing",
                    reason="No matching visible elements were found on this page.",
                )
            if 0 <= index < len(pool):
                chosen = pool[index]
                return self._check_element_usability(chosen)
            return AdapterElementMatch(
                status="ambiguous",
                candidates=self._to_candidates(pool[:8]),
                reason=f"Element #{index + 1} was not found.",
            )

        norm_query = _normalize_label(query)
        if not norm_query:
            if len(pool) == 1:
                return self._check_element_usability(pool[0])
            if not pool:
                return AdapterElementMatch(
                    status="missing",
                    reason="No matching interactive element exists on the page.",
                )
            return AdapterElementMatch(
                status="ambiguous",
                candidates=self._to_candidates(pool[:8]),
                reason="Multiple visible controls match; please specify which one.",
            )

        scored: list[tuple[int, PageElementDescriptor]] = []
        for el in pool:
            sc = _score_candidate(el, norm_query, preferred_roles)
            if sc > 0:
                scored.append((sc, el))

        if not scored:
            alt = pool if preferred_roles else snapshot.elements
            return AdapterElementMatch(
                status="missing",
                candidates=self._to_candidates(alt[:6]),
                reason=f"No visible control matched '{query.strip()}'.",
            )

        top_score = max(sc for sc, _ in scored)
        top_matches = [el for sc, el in scored if sc >= top_score - 5]

        # Exact accessible name match wins over partial substring siblings.
        exact_matches = [
            el
            for el in top_matches
            if _normalize_label(el.accessible_name) == norm_query
        ]
        if len(exact_matches) == 1:
            return self._check_element_usability(exact_matches[0])
        if len(exact_matches) > 1:
            return AdapterElementMatch(
                status="ambiguous",
                candidates=self._to_candidates(exact_matches[:8]),
                reason=f"Multiple controls share the label '{query.strip()}'.",
            )

        if len(top_matches) == 1:
            return self._check_element_usability(top_matches[0])

        return AdapterElementMatch(
            status="ambiguous",
            candidates=self._to_candidates(top_matches[:8]),
            reason=f"Multiple controls matched '{query.strip()}'.",
        )

    @staticmethod
    def _check_element_usability(el: PageElementDescriptor) -> AdapterElementMatch:
        if el.sensitive:
            reason = el.sensitivity_reason or "sensitive"
            return AdapterElementMatch(
                status="sensitive",
                element=el,
                reason=(
                    f"Interaction blocked: '{_element_label(el)}' is classified as a protected {reason} field."
                ),
            )
        if not el.enabled:
            return AdapterElementMatch(
                status="disabled",
                element=el,
                reason=f"Control '{_element_label(el)}' is currently disabled.",
            )
        return AdapterElementMatch(status="matched", element=el)

    @staticmethod
    def _to_candidates(elements: list[PageElementDescriptor]) -> list[dict[str, str]]:
        return [
            {
                "kind": "element",
                "element_id": el.element_id,
                "role": el.role,
                "label": _element_label(el),
                "enabled": "true" if el.enabled else "false",
            }
            for el in elements
        ]

    def verify_action(
        self,
        capability: str,
        *,
        broker_data: dict[str, Any],
        before_doc_revision: int = 0,
    ) -> AdapterVerificationResult:
        _ = before_doc_revision
        if broker_data.get("uncertain"):
            reason = str(
                broker_data.get("uncertain_reason")
                or "Post-action webpage outcome could not be verified reliably."
            )
            return AdapterVerificationResult(
                status="uncertain",
                verified=False,
                uncertain=True,
                observed_detail=reason,
            )

        if broker_data.get("verified") is True:
            detail = str(
                broker_data.get("observed_detail")
                or f"Verified outcome for {capability}."
            )
            return AdapterVerificationResult(
                status="verified",
                verified=True,
                uncertain=False,
                observed_detail=detail,
            )

        if capability in {
            "page.click",
            "page.type",
            "page.clear",
            "page.select_option",
            "page.toggle_checkbox",
            "page.scroll",
        }:
            return AdapterVerificationResult(
                status="uncertain",
                verified=False,
                uncertain=True,
                observed_detail="Side-effecting action returned without explicit webpage state verification.",
            )

        return AdapterVerificationResult(
            status="verified",
            verified=True,
            uncertain=False,
            observed_detail=f"Completed {capability}.",
        )
