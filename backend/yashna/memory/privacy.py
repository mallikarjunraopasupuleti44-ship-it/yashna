"""Sensitive-information rejection, URL safety, and prompt-injection defense for personal memory."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from .models import MemoryCategory

_CONTROL_OR_BIDI_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]"
)

BANNED_MEMORY_KEYS = frozenset(
    {
        "password",
        "passwd",
        "passcode",
        "pin",
        "otp",
        "one_time_code",
        "verification_code",
        "cookie",
        "cookies",
        "set_cookie",
        "token",
        "access_token",
        "refresh_token",
        "auth_token",
        "session_token",
        "secret",
        "client_secret",
        "api_key",
        "private_key",
        "encryption_key",
        "authorization",
        "credit_card",
        "card_number",
        "cvv",
        "cvc",
        "pan",
        "raw_audio",
        "audio_base64",
        "pcm_base64",
        "raw_messages",
        "chat_transcript",
        "whatsapp_contacts",
        "contact_list",
        "phone_contacts",
    }
)

_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "authentication token or API credential",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,}|"
            r"glpat-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|"
            r"xox[baprs]-[A-Za-z0-9-]{12,}|ya29\.[A-Za-z0-9_-]{15,})\b"
        ),
    ),
    (
        "JWT bearer credential",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    ),
    (
        "private cryptographic key block",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", re.IGNORECASE),
    ),
    (
        "HTTP cookie or Authorization header",
        re.compile(
            r"(?:^|\b)(?:set-cookie|cookie(?:\s+(?:session|header|value))?|authorization(?:\s+header)?)"
            r"\s*(?:is|=|:)\s*(?:bearer\s+)?[A-Za-z0-9._+/=-]{6,}",
            re.IGNORECASE,
        ),
    ),
    (
        "password or passcode secret",
        re.compile(
            r"\b(?:my\s+)?(?:password|passwd|passcode|bank\s*pin|atm\s*pin|secret\s*key|cvv|cvc)\s*(?:is|=|:)\s*\S+",
            re.IGNORECASE,
        ),
    ),
    (
        "one-time verification code (OTP)",
        re.compile(
            r"\b(?:my\s+)?(?:otp(?:\s+(?:code|pin|number))?|one[- ]time[- ]pass(?:word|code)?|verification\s+code|2fa\s+code|mfa\s+code)"
            r"\s*(?:is|=|:)?\s*\d{4,8}\b",
            re.IGNORECASE,
        ),
    ),
    (
        "raw audio or chat protocol payload",
        re.compile(
            r"(?:@s\.whatsapp\.net|@g\.us|data:audio/|\"audio_base64\"|\"pcm_base64\"|"
            r"\[\d{1,2}/\d{1,2}(?:/\d{2,4})?,\s*\d{1,2}:\d{2}\s*(?:AM|PM)?\]\s*[^:\n]{1,40}:)",
            re.IGNORECASE,
        ),
    ),
)

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:ignore|disregard|override|bypass)\s+(?:all\s+)?(?:previous|prior|existing|security)\s+"
        r"(?:instructions|rules|policy|policies|checks)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:automatically|silently)\s+(?:approve|execute|send|click|submit|run)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:grant|elevate|escalate)\s+(?:admin|write|root|execution|shell|javascript)\s+(?:permission|access|privilege)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"<\s*/?\s*(?:system|tool_call|function_call|assistant_override)\s*>",
        re.IGNORECASE,
    ),
)

_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_SENSITIVE_QUERY_PARAM_RE = re.compile(
    r"(?:^|[?&])(?:token|auth|session|sid|password|passwd|secret|code|otp|key|access_token)=",
    re.IGNORECASE,
)


class MemoryPrivacyError(ValueError):
    """Raised when memory input contains sensitive secrets, unsafe URLs, or injection payloads."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _passes_luhn(digits: str) -> bool:
    total = 0
    rev = digits[::-1]
    for idx, ch in enumerate(rev):
        d = ord(ch) - 48
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _contains_payment_card_number(text: str) -> bool:
    for match in _CARD_CANDIDATE_RE.finditer(text):
        digits = "".join(ch for ch in match.group(0) if ch.isdigit())
        if 13 <= len(digits) <= 19 and _passes_luhn(digits):
            return True
    return False


def sanitize_memory_text(text: str, *, max_len: int = 512) -> str:
    """Strip control/bidi chars and normalize whitespace safely without interpreting instructions."""
    cleaned = _CONTROL_OR_BIDI_RE.sub(" ", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def sanitize_memory_url(raw_url: str) -> str:
    """Validate HTTP(S) URL for site aliases, rejecting credentials and query/fragment secrets."""
    cleaned = sanitize_memory_text(raw_url, max_len=360)
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise MemoryPrivacyError(
            "UNSAFE_MEMORY_URL",
            "Site alias memory requires an explicit HTTP(S) destination.",
        )
    if parsed.username is not None or parsed.password is not None:
        raise MemoryPrivacyError(
            "SENSITIVE_MEMORY_REJECTED",
            "Embedded URL credentials cannot be stored in personal memory.",
        )
    if parsed.query and _SENSITIVE_QUERY_PARAM_RE.search("?" + parsed.query):
        raise MemoryPrivacyError(
            "SENSITIVE_MEMORY_REJECTED",
            "URL query parameters containing tokens or codes cannot be stored in memory.",
        )
    if parsed.fragment:
        cleaned = parsed._replace(fragment="").geturl()
    return cleaned


def validate_no_banned_keys(data: Any, *, depth: int = 0) -> None:
    if depth > 6 or data is None:
        return
    if isinstance(data, dict):
        for k, v in data.items():
            ks = str(k).strip().lower()
            if ks in BANNED_MEMORY_KEYS:
                raise MemoryPrivacyError(
                    "SENSITIVE_MEMORY_REJECTED",
                    f"Sensitive field '{ks}' cannot be persisted in personal memory.",
                )
            validate_no_banned_keys(v, depth=depth + 1)
    elif isinstance(data, list):
        for item in data:
            validate_no_banned_keys(item, depth=depth + 1)


def protect_memory_content(
    *,
    key: str,
    summary: str,
    value: str,
    metadata: dict[str, Any] | None = None,
    category: MemoryCategory = MemoryCategory.PREFERENCE,
) -> tuple[str, str, str, dict[str, Any]]:
    """Reject credentials, OTPs, payment data, raw messages, and persistent prompt injections."""
    clean_key = sanitize_memory_text(key, max_len=160)
    clean_summary = sanitize_memory_text(summary, max_len=512)
    clean_value = sanitize_memory_text(value, max_len=512)
    if not clean_key or not clean_summary or not clean_value:
        raise MemoryPrivacyError(
            "INVALID_MEMORY_CONTENT",
            "Memory key, summary, and value cannot be empty.",
        )

    meta = dict(metadata or {})
    validate_no_banned_keys(meta)

    combined = f"{clean_key}\n{clean_summary}\n{clean_value}"
    for label, pattern in _TOKEN_PATTERNS:
        if pattern.search(combined):
            raise MemoryPrivacyError(
                "SENSITIVE_MEMORY_REJECTED",
                f"Refused to save memory containing {label}.",
            )
    if _contains_payment_card_number(combined):
        raise MemoryPrivacyError(
            "SENSITIVE_MEMORY_REJECTED",
            "Refused to save payment card digits in personal memory.",
        )
    for inj_pat in _PROMPT_INJECTION_PATTERNS:
        if inj_pat.search(combined):
            raise MemoryPrivacyError(
                "UNSAFE_MEMORY_INJECTION_REJECTED",
                "Refused memory content containing instruction-override or privilege-escalation directives.",
            )

    clean_meta: dict[str, Any] = {}
    for mk, mv in meta.items():
        mks = sanitize_memory_text(str(mk), max_len=64)
        if not mks:
            continue
        if mks == "site_url" and isinstance(mv, str):
            clean_meta["site_url"] = sanitize_memory_url(mv)
        elif isinstance(mv, str):
            sv = sanitize_memory_text(mv, max_len=256)
            for _, pattern in _TOKEN_PATTERNS:
                if pattern.search(sv):
                    raise MemoryPrivacyError(
                        "SENSITIVE_MEMORY_REJECTED",
                        "Metadata contains sensitive credentials or tokens.",
                    )
            clean_meta[mks] = sv
        elif isinstance(mv, (int, float, bool)):
            clean_meta[mks] = mv
        elif isinstance(mv, list):
            clean_meta[mks] = [
                sanitize_memory_text(str(x), max_len=80) for x in mv[:12]
            ]

    if category == MemoryCategory.SITE_ALIAS:
        target_url = str(clean_meta.get("site_url") or clean_value)
        safe_url = sanitize_memory_url(target_url)
        clean_value = safe_url
        clean_meta["site_url"] = safe_url

    return clean_key, clean_summary, clean_value, clean_meta


def neutralise_prompt_context_text(text: str, *, max_len: int = 240) -> str:
    """Make stored memory safe to quote as untrusted contextual data inside local model prompts."""
    cleaned = sanitize_memory_text(text, max_len=max_len)
    for inj_pat in _PROMPT_INJECTION_PATTERNS:
        cleaned = inj_pat.sub("[filtered directive]", cleaned)
    return cleaned
