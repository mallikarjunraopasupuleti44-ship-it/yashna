"""Lightweight in-memory deterministic memory retrieval with extension hook for future embeddings."""

from __future__ import annotations

import math
import re
import time
from datetime import UTC, datetime
from typing import Protocol

from .models import (
    MemoryCategory,
    MemoryConsent,
    MemoryQuery,
    MemoryRecord,
    MemoryRetrievalItem,
    MemoryRetrievalResult,
    MemoryStatus,
)
from .privacy import neutralise_prompt_context_text

_TOKEN_RE = re.compile(r"[a-z0-9+.#/_-]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "to",
        "of",
        "in",
        "on",
        "for",
        "at",
        "by",
        "my",
        "me",
        "i",
        "you",
        "your",
        "do",
        "that",
        "this",
        "what",
        "about",
        "please",
        "can",
        "could",
        "would",
        "should",
        "remember",
        "open",
        "go",
        "show",
    }
)


def _tokenize(text: str) -> set[str]:
    out: set[str] = set()
    for m in _TOKEN_RE.finditer(text.lower()):
        tok = m.group(0).strip("._/-")
        if (len(tok) >= 2 or tok in {"c", "r"}) and tok not in _STOPWORDS:
            out.add(tok)
    return out


def _is_expired(expires_at: str | None, now_ts: float) -> bool:
    if not expires_at:
        return False
    try:
        dt = datetime.fromisoformat(expires_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp() <= now_ts
    except ValueError:
        return True


def _parse_ts(iso_str: str) -> float:
    try:
        dt = datetime.fromisoformat(iso_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.timestamp()
    except ValueError:
        return 0.0


class SemanticRetrieverProtocol(Protocol):
    """Future local semantic search interface (Milestone 3); keeps plaintext indexes off disk."""

    def rebuild(self, records: list[MemoryRecord]) -> None: ...

    def search(
        self,
        query: MemoryQuery,
        *,
        consent: MemoryConsent,
        execution_scope: str,
        now_ts: float | None = None,
    ) -> MemoryRetrievalResult: ...


class DeterministicMemoryRetriever:
    """Fast normalized keyword/slot retriever built over an ephemeral in-memory inverted index."""

    def __init__(self) -> None:
        self._records: dict[str, MemoryRecord] = {}
        self._record_tokens: dict[str, set[str]] = {}
        self._inverted: dict[str, set[str]] = {}
        self._category_index: dict[MemoryCategory, set[str]] = {}
        self._sorted_recent_ids: list[str] = []

    def clear(self) -> None:
        self._records.clear()
        self._record_tokens.clear()
        self._inverted.clear()
        self._category_index.clear()
        self._sorted_recent_ids.clear()

    @staticmethod
    def _record_token_set(rec: MemoryRecord) -> set[str]:
        hay = " ".join(
            [
                rec.key.replace(":", " ").replace("_", " "),
                rec.summary,
                rec.value,
                str(rec.metadata.get("site_url", "")),
            ]
        )
        return _tokenize(hay)

    def _index_one(self, rec: MemoryRecord) -> None:
        tokens = self._record_token_set(rec)
        self._records[rec.memory_id] = rec
        self._record_tokens[rec.memory_id] = tokens
        self._category_index.setdefault(rec.category, set()).add(rec.memory_id)
        for tok in tokens:
            self._inverted.setdefault(tok, set()).add(rec.memory_id)

    def remove(self, memory_id: str) -> None:
        prev = self._records.pop(memory_id, None)
        if prev is None:
            return
        for tok in self._record_tokens.pop(memory_id, ()):
            bucket = self._inverted.get(tok)
            if bucket is not None:
                bucket.discard(memory_id)
                if not bucket:
                    del self._inverted[tok]
        cat_bucket = self._category_index.get(prev.category)
        if cat_bucket is not None:
            cat_bucket.discard(memory_id)
            if not cat_bucket:
                del self._category_index[prev.category]
        try:
            self._sorted_recent_ids.remove(memory_id)
        except ValueError:
            pass

    def upsert(self, rec: MemoryRecord) -> None:
        self.remove(rec.memory_id)
        now_ts = time.time()
        if not rec.active or rec.status != MemoryStatus.ACTIVE:
            return
        if _is_expired(rec.expires_at, now_ts):
            return
        self._index_one(rec)
        self._sorted_recent_ids.insert(0, rec.memory_id)

    def rebuild(self, records: list[MemoryRecord]) -> None:
        self.clear()
        now_ts = time.time()
        active_pairs: list[tuple[float, MemoryRecord]] = []
        for rec in records:
            if not rec.active or rec.status != MemoryStatus.ACTIVE:
                continue
            if _is_expired(rec.expires_at, now_ts):
                continue
            self._index_one(rec)
            active_pairs.append((_parse_ts(rec.updated_at), rec))
        active_pairs.sort(key=lambda pair: pair[0], reverse=True)
        self._sorted_recent_ids = [p[1].memory_id for p in active_pairs]

    def search(
        self,
        query: MemoryQuery,
        *,
        consent: MemoryConsent,
        execution_scope: str,
        now_ts: float | None = None,
    ) -> MemoryRetrievalResult:
        t0 = time.perf_counter()
        if execution_scope != "normal":
            return MemoryRetrievalResult(
                allowed=False,
                reason="Memory retrieval is disabled outside normal browsing.",
                consent_generation=consent.consent_generation,
            )
        if not consent.explicit_memory_enabled:
            return MemoryRetrievalResult(
                allowed=False,
                reason="Personal memory is disabled.",
                consent_generation=consent.consent_generation,
            )
        if consent.paused:
            return MemoryRetrievalResult(
                allowed=False,
                reason="Personal memory is paused.",
                consent_generation=consent.consent_generation,
            )
        if (
            query.consent_generation is not None
            and query.consent_generation != consent.consent_generation
        ):
            return MemoryRetrievalResult(
                allowed=False,
                reason="Memory consent generation changed; retrieval cancelled.",
                consent_generation=consent.consent_generation,
            )

        ts_now = now_ts if now_ts is not None else time.time()
        clean_q = " ".join(query.query.strip().lower().split())
        q_tokens = _tokenize(clean_q)

        # Narrow candidate set using inverted token index when query has informative tokens
        if q_tokens:
            candidate_ids: set[str] = set()
            for tok in q_tokens:
                candidate_ids.update(self._inverted.get(tok, ()))
            if query.category is not None:
                candidate_ids &= self._category_index.get(query.category, set())
        else:
            candidate_ids = (
                set(self._category_index.get(query.category, set()))
                if query.category is not None
                else set(self._records.keys())
            )

        scored: list[tuple[float, float, MemoryRecord]] = []
        if not clean_q:
            # Ordered browse/listing path uses pre-sorted recency list cleanly
            for mid in self._sorted_recent_ids:
                if mid not in candidate_ids:
                    continue
                rec = self._records[mid]
                if query.confirmed_only and not rec.confirmed:
                    continue
                if _is_expired(rec.expires_at, ts_now):
                    continue
                ts = _parse_ts(rec.updated_at)
                scored.append((1.0 if rec.confirmed else 0.5, ts, rec))
        else:
            for mid in candidate_ids:
                rec = self._records[mid]
                if query.confirmed_only and not rec.confirmed:
                    continue
                if _is_expired(rec.expires_at, ts_now):
                    continue
                key_norm = rec.key.replace(":", " ").replace("_", " ").lower()
                sum_low = rec.summary.lower()
                val_low = rec.value.lower()
                score = 0.0
                if clean_q == key_norm or clean_q == val_low:
                    score += 6.0
                elif clean_q in sum_low or clean_q in val_low or clean_q in key_norm:
                    score += 4.5
                rec_tokens = _tokenize(f"{key_norm} {sum_low} {val_low}")
                overlap = len(q_tokens & rec_tokens) if q_tokens else 0
                if overlap:
                    score += overlap * 2.2
                if rec.confirmed:
                    score += 1.5
                else:
                    score -= 0.5
                ts = _parse_ts(rec.updated_at)
                age_days = max(0.0, (ts_now - ts) / 86400.0)
                score += 1.0 / (1.0 + math.log1p(age_days))
                score *= max(0.2, rec.confidence)
                if (
                    overlap > 0
                    or clean_q in sum_low
                    or clean_q in val_low
                    or clean_q in key_norm
                ):
                    scored.append((score, ts, rec))

        scored.sort(key=lambda item: (-item[0], -item[1]))
        total = len(scored)
        sliced = scored[query.offset : query.offset + query.limit]
        items = [
            MemoryRetrievalItem(
                memory_id=rec.memory_id,
                category=rec.category,
                key=rec.key,
                summary=neutralise_prompt_context_text(rec.summary, max_len=512),
                value=neutralise_prompt_context_text(rec.value, max_len=512),
                metadata=dict(rec.metadata),
                source=rec.source,
                confirmed=rec.confirmed,
                confidence=rec.confidence,
                provenance=rec.provenance,
                revision=rec.revision,
                score=round(sc, 4),
                updated_at=rec.updated_at,
                expires_at=rec.expires_at,
            )
            for sc, _ts, rec in sliced
        ]
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
        return MemoryRetrievalResult(
            allowed=True,
            consent_generation=consent.consent_generation,
            total_matches=total,
            truncated=total > (query.offset + len(items)),
            items=items,
            latency_ms=elapsed_ms,
        )
