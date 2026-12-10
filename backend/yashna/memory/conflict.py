"""Canonical preference/fact slot extraction, duplicate suppression, and conflict resolution."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import MemoryCategory, MemoryRecord, MemoryStatus


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")
    return s[:80] or "general"


_PROG_LANG_RE = re.compile(
    r"\b(?:preferred\s+(?:programming|coding)\s+language|"
    r"favorite\s+(?:programming|coding)\s+language|"
    r"(?:programming|coding)\s+language(?:\s+preference)?)\b",
    re.IGNORECASE,
)
_PROG_LANG_VALUES = {
    "c++",
    "cpp",
    "python",
    "typescript",
    "javascript",
    "rust",
    "go",
    "java",
    "c#",
    "kotlin",
    "swift",
    "c",
}
_RESPONSE_STYLE_RE = re.compile(
    r"\b(?:(?:short|concise|brief|detailed|verbose|long)\s+(?:answers?|responses?|replies|explanations?)|"
    r"answer\s+style|response\s+style)\b",
    re.IGNORECASE,
)
_KV_RE = re.compile(
    r"^(?:that\s+)?(?:my\s+)?(?P<subj>[a-z][a-z0-9\s_-]{2,48}?)\s+(?:is(?:\s+at)?|are)\s+(?P<val>.+)$",
    re.IGNORECASE,
)
_PREFER_VAL_RE = re.compile(
    r"^(?:that\s+)?(?:i\s+)?(?:prefer|use|like)\s+(?P<val>.+?)(?:\s+as\s+my\s+(?P<subj>[a-z][a-z0-9\s_-]{2,48}))?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ConflictAnalysis:
    duplicate_of_id: str | None = None
    conflict_detected: bool = False
    conflicting_record: MemoryRecord | None = None
    reason: str = ""


def extract_memory_slot(
    *,
    summary: str,
    value: str = "",
    category: MemoryCategory = MemoryCategory.PREFERENCE,
    hint_key: str = "",
) -> tuple[str, str, str]:
    """Map natural preference/fact/alias phrasing into canonical comparison keys."""
    clean_summary = " ".join(summary.split()).strip()
    clean_value = " ".join((value or summary).split()).strip()
    low_sum = clean_summary.lower()
    low_val = clean_value.lower().strip(" .!")

    if hint_key.strip():
        return (
            _slug(hint_key.replace(":", "_"))
            if ":" not in hint_key
            else hint_key.strip().lower(),
            clean_summary,
            clean_value,
        )

    if category == MemoryCategory.SITE_ALIAS:
        alias_match = re.search(
            r"(?:my\s+)?([a-z0-9][a-z0-9\s_-]{1,40})\s+(?:is(?:\s+at)?|url|site)",
            low_sum,
        )
        alias_name = alias_match.group(1).strip() if alias_match else "saved_site"
        return f"site_alias:{_slug(alias_name)}", clean_summary, clean_value

    if _PROG_LANG_RE.search(clean_summary) or low_val in _PROG_LANG_VALUES:
        return "preference:programming_language", clean_summary, clean_value

    if _RESPONSE_STYLE_RE.search(clean_summary) or low_val in {
        "short answers",
        "concise answers",
        "brief answers",
        "detailed answers",
        "short",
        "concise",
        "brief",
        "detailed",
    }:
        return "preference:response_style", clean_summary, clean_value

    m_kv = _KV_RE.match(clean_summary)
    if m_kv:
        subj = _slug(m_kv.group("subj"))
        val = m_kv.group("val").strip(" .!")
        prefix = (
            "preference" if category == MemoryCategory.PREFERENCE else category.value
        )
        return f"{prefix}:{subj}", clean_summary, clean_value or val

    m_pref = _PREFER_VAL_RE.match(clean_summary)
    if m_pref and m_pref.group("subj"):
        subj = _slug(m_pref.group("subj"))
        return f"preference:{subj}", clean_summary, clean_value

    return f"{category.value}:{_slug(clean_summary[:48])}", clean_summary, clean_value


def _norm_compare(text: str) -> str:
    return re.sub(r"[^a-z0-9+.#:/_-]+", " ", text.strip().lower()).strip()


def analyze_conflict_or_duplicate(
    *,
    key: str,
    summary: str,
    value: str,
    records: list[MemoryRecord],
    exclude_memory_id: str | None = None,
) -> ConflictAnalysis:
    """Detect exact duplicates and single-slot contradictory values among active records."""
    norm_key = key.strip().lower()
    norm_val = _norm_compare(value)
    norm_sum = _norm_compare(summary)

    active = [
        r
        for r in records
        if r.active
        and r.status == MemoryStatus.ACTIVE
        and r.memory_id != exclude_memory_id
    ]

    for rec in active:
        if rec.key.strip().lower() == norm_key:
            rec_val = _norm_compare(rec.value)
            rec_sum = _norm_compare(rec.summary)
            if rec_val == norm_val or rec_sum == norm_sum:
                return ConflictAnalysis(
                    duplicate_of_id=rec.memory_id,
                    reason=f"A matching active memory already exists ('{rec.summary}').",
                )
            return ConflictAnalysis(
                conflict_detected=True,
                conflicting_record=rec,
                reason=(
                    f"Existing memory '{rec.summary}' conflicts with '{summary}'. "
                    "Confirm whether to update the existing preference."
                ),
            )

    for rec in active:
        if _norm_compare(rec.summary) == norm_sum:
            return ConflictAnalysis(
                duplicate_of_id=rec.memory_id,
                reason=f"Duplicate memory '{rec.summary}' already saved.",
            )

    return ConflictAnalysis()


def match_records_for_topic(
    topic_query: str,
    records: list[MemoryRecord],
) -> list[MemoryRecord]:
    """Find active memories matching a partial topic phrase (for Update / Forget disambiguation)."""
    q = _norm_compare(topic_query)
    if not q:
        return []
    _stop = {
        "my",
        "the",
        "an",
        "to",
        "for",
        "of",
        "in",
        "that",
        "this",
        "saved",
        "current",
    }
    q_tokens = {tok for tok in q.split() if len(tok) >= 2 and tok not in _stop}
    if not q_tokens:
        q_tokens = {tok for tok in q.split() if len(tok) >= 2}
    active = [r for r in records if r.active and r.status == MemoryStatus.ACTIVE]
    matches: list[tuple[int, MemoryRecord]] = []
    for rec in active:
        hay = (
            f"{rec.category.value} "
            f"{_norm_compare(rec.key.replace(':', ' ').replace('_', ' '))} "
            f"{_norm_compare(rec.summary)} "
            f"{_norm_compare(rec.value)}"
        )
        if q in hay:
            matches.append((10, rec))
            continue
        if q_tokens:
            overlap = sum(1 for tok in q_tokens if tok in hay)
            if overlap >= max(1, (len(q_tokens) + 1) // 2):
                matches.append((overlap, rec))
    matches.sort(key=lambda item: (-item[0], item[1].updated_at), reverse=False)
    # Sort descending by score, then descending by updated_at
    matches.sort(key=lambda item: item[1].updated_at, reverse=True)
    matches.sort(key=lambda item: item[0], reverse=True)
    return [m[1] for m in matches]
