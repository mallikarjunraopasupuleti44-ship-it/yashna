"""Central memory coordinator service bridging persistence, consent, conflicts, and retrieval."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from .conflict import (
    analyze_conflict_or_duplicate,
    extract_memory_slot,
    match_records_for_topic,
)
from .models import (
    MemoryCandidate,
    MemoryCategory,
    MemoryConsent,
    MemoryOperationResult,
    MemoryProposal,
    MemoryQuery,
    MemoryRecord,
    MemoryRetrievalItem,
    MemoryRetrievalResult,
    MemorySource,
    MemoryStatus,
)
from .privacy import protect_memory_content
from .retriever import DeterministicMemoryRetriever
from .store import (
    EncryptedSqliteMemoryRepository,
    MemoryRevisionConflictError,
    MemoryStorageError,
    utc_now_iso,
)


def compute_memory_proposal_digest(
    *,
    proposal_id: str,
    command_id: str,
    session_id: str,
    operation: str,
    memory_id: str,
    category: str,
    key: str,
    summary: str,
    value: str,
    expected_revision: int | None,
    consent_generation: int,
    expires_at: str,
) -> str:
    data: dict[str, Any] = {
        "proposal_id": proposal_id,
        "command_id": command_id,
        "session_id": session_id,
        "operation": operation,
        "memory_id": memory_id,
        "category": category,
        "key": key,
        "summary": summary,
        "value": value,
        "expected_revision": expected_revision,
        "consent_generation": consent_generation,
        "expires_at": expires_at,
    }
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_memory_proposal_digest(proposal: MemoryProposal) -> bool:
    expected = compute_memory_proposal_digest(
        proposal_id=proposal.proposal_id,
        command_id=proposal.command_id,
        session_id=proposal.session_id,
        operation=proposal.operation,
        memory_id=proposal.memory_id,
        category=proposal.category.value,
        key=proposal.key,
        summary=proposal.summary,
        value=proposal.value,
        expected_revision=proposal.expected_revision,
        consent_generation=proposal.consent_generation,
        expires_at=proposal.expires_at,
    )
    return hmac.compare_digest(expected, proposal.binding_digest)


class MemoryService:
    """Thread-safe personal memory manager integrating encrypted repository, sync cache, and retriever."""

    def __init__(
        self,
        repository: EncryptedSqliteMemoryRepository | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._repo = repository
        self._retriever = DeterministicMemoryRetriever()
        self._consent = MemoryConsent(updated_at=utc_now_iso())
        self._records: dict[str, MemoryRecord] = {}
        self._pending_candidates: dict[str, MemoryCandidate] = {}
        if self._repo is not None:
            self._reload_from_repo()

    def _reload_from_repo(self) -> None:
        if self._repo is None:
            return
        self._consent = self._repo.get_consent()
        self._records.clear()
        if self._consent.explicit_memory_enabled and not self._consent.paused:
            recs = self._repo.list_records()
            for r in recs:
                self._records[r.memory_id] = r
            self._retriever.rebuild(list(self._records.values()))
        else:
            # Disabled or paused consent keeps saved rows encrypted on disk and clears active RAM index
            self._retriever.clear()

    def _rebuild_index(self) -> None:
        if self._consent.explicit_memory_enabled and not self._consent.paused:
            self._retriever.rebuild(list(self._records.values()))
        else:
            self._retriever.clear()

    def get_consent(self) -> MemoryConsent:
        with self._lock:
            if self._repo is not None:
                self._consent = self._repo.get_consent()
            return self._consent

    def configure_consent(
        self,
        *,
        execution_scope: str = "normal",
        explicit_memory_enabled: bool | None = None,
        paused: bool | None = None,
        retention_days: int | None = None,
        behavioral_observation_enabled: bool | None = None,
        routine_learning_enabled: bool | None = None,
        proactive_suggestions_enabled: bool | None = None,
    ) -> MemoryConsent:
        with self._lock:
            if execution_scope != "normal":
                raise MemoryStorageError(
                    "PRIVATE_SCOPE_DENIED",
                    "Memory settings cannot be modified from Private windows.",
                )
            if (
                behavioral_observation_enabled is True
                or routine_learning_enabled is True
                or proactive_suggestions_enabled is True
            ):
                raise MemoryStorageError(
                    "CONSENT_SCOPE_UNAVAILABLE",
                    "Behavioral observation, routine learning, and proactive suggestions are disabled in Phase 6 Milestone 1.",
                )
            if self._repo is not None:
                self._consent = self._repo.configure_consent(
                    explicit_memory_enabled=explicit_memory_enabled,
                    paused=paused,
                    retention_days=retention_days,
                )
                self._reload_from_repo()
            else:
                cur = self._consent
                next_en = (
                    cur.explicit_memory_enabled
                    if explicit_memory_enabled is None
                    else bool(explicit_memory_enabled)
                )
                next_paused = cur.paused if paused is None else bool(paused)
                next_days = (
                    cur.retention_days
                    if retention_days is None
                    else max(1, min(3650, int(retention_days)))
                )
                revoked = (cur.explicit_memory_enabled and not next_en) or (
                    not cur.paused and next_paused
                )
                next_gen = (
                    cur.consent_generation + 1 if revoked else cur.consent_generation
                )
                self._consent = cur.model_copy(
                    update={
                        "explicit_memory_enabled": next_en,
                        "paused": next_paused,
                        "behavioral_observation_enabled": False,
                        "routine_learning_enabled": False,
                        "proactive_suggestions_enabled": False,
                        "retention_days": next_days,
                        "consent_generation": next_gen,
                        "updated_at": utc_now_iso(),
                    }
                )
                if revoked or not next_en or next_paused:
                    self._pending_candidates.clear()
                    if self._repo is None and not next_en:
                        # Keep existing records stored safely; hide from active index
                        pass
                self._rebuild_index()
            if not self._consent.explicit_memory_enabled or self._consent.paused:
                self._pending_candidates.clear()
            return self._consent

    def sync_snapshot(
        self,
        *,
        consent: MemoryConsent,
        records: list[MemoryRecord],
        execution_scope: str = "normal",
    ) -> MemoryConsent:
        """Synchronize decrypted working index from Electron's authoritative memory.sqlite."""
        with self._lock:
            if execution_scope != "normal":
                raise MemoryStorageError(
                    "PRIVATE_SCOPE_DENIED",
                    "Private scope cannot synchronize memory state.",
                )
            prev_gen = self._consent.consent_generation
            self._consent = consent.model_copy(
                update={
                    "behavioral_observation_enabled": False,
                    "routine_learning_enabled": False,
                    "proactive_suggestions_enabled": False,
                }
            )
            if self._consent.consent_generation != prev_gen:
                self._pending_candidates.clear()
            self._records.clear()
            if self._consent.explicit_memory_enabled and not self._consent.paused:
                for rec in records:
                    if rec.active and rec.status == MemoryStatus.ACTIVE:
                        self._records[rec.memory_id] = rec
            self._rebuild_index()
            return self._consent

    def list_records(
        self,
        *,
        execution_scope: str = "normal",
        category: MemoryCategory | None = None,
        limit: int = 50,
    ) -> MemoryOperationResult:
        with self._lock:
            consent = self.get_consent()
            if execution_scope != "normal":
                return MemoryOperationResult(
                    ok=False,
                    operation="list",
                    consent_generation=consent.consent_generation,
                    error_code="PRIVATE_SCOPE_DENIED",
                    error_message="Private windows have zero access to personal memory.",
                )
            if not consent.explicit_memory_enabled:
                return MemoryOperationResult(
                    ok=False,
                    operation="list",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_DISABLED",
                    error_message="Memory is currently disabled.",
                )
            if consent.paused:
                return MemoryOperationResult(
                    ok=False,
                    operation="list",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_PAUSED",
                    error_message="Memory is currently paused.",
                )
            res = self._retriever.search(
                MemoryQuery(
                    query="", category=category, limit=limit, confirmed_only=False
                ),
                consent=consent,
                execution_scope=execution_scope,
            )
            recs = [
                self._records[it.memory_id]
                for it in res.items
                if it.memory_id in self._records
            ]
            return MemoryOperationResult(
                ok=True,
                operation="list",
                records=recs,
                total_count=res.total_matches,
                affected_count=len(recs),
                consent_generation=consent.consent_generation,
            )

    def search(
        self,
        query_text: str,
        *,
        execution_scope: str = "normal",
        category: MemoryCategory | None = None,
        limit: int = 10,
        confirmed_only: bool = True,
        expected_generation: int | None = None,
    ) -> MemoryRetrievalResult:
        with self._lock:
            consent = self.get_consent()
            return self._retriever.search(
                MemoryQuery(
                    query=query_text,
                    category=category,
                    limit=limit,
                    confirmed_only=confirmed_only,
                    consent_generation=expected_generation,
                ),
                consent=consent,
                execution_scope=execution_scope,
            )

    def retrieve_for_command(
        self,
        instruction: str,
        *,
        execution_scope: str = "normal",
        max_items: int = 3,
    ) -> list[MemoryRetrievalItem]:
        """Bounded relevant confirmed-only memory slice for coordinator/Ollama personalization."""
        res = self.search(
            instruction,
            execution_scope=execution_scope,
            limit=max(1, min(5, max_items)),
            confirmed_only=True,
        )
        if not res.allowed:
            return []
        return res.items

    def resolve_site_alias(
        self,
        alias_query: str,
        *,
        execution_scope: str = "normal",
    ) -> MemoryRecord | None:
        with self._lock:
            consent = self.get_consent()
            if (
                execution_scope != "normal"
                or not consent.explicit_memory_enabled
                or consent.paused
            ):
                return None
            res = self._retriever.search(
                MemoryQuery(
                    query=alias_query,
                    category=MemoryCategory.SITE_ALIAS,
                    limit=3,
                    confirmed_only=True,
                ),
                consent=consent,
                execution_scope=execution_scope,
            )
            if not res.allowed or not res.items:
                return None
            top = res.items[0]
            return self._records.get(top.memory_id)

    def match_for_topic(
        self, topic_query: str, *, execution_scope: str = "normal"
    ) -> list[MemoryRecord]:
        with self._lock:
            consent = self.get_consent()
            if (
                execution_scope != "normal"
                or not consent.explicit_memory_enabled
                or consent.paused
            ):
                return []
            return match_records_for_topic(topic_query, list(self._records.values()))

    def propose(
        self,
        *,
        operation: str,
        summary: str = "",
        value: str = "",
        category: MemoryCategory = MemoryCategory.PREFERENCE,
        key: str = "",
        metadata: dict[str, Any] | None = None,
        source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND,
        memory_id: str | None = None,
        execution_scope: str = "normal",
        provenance: str = "Explicit user command",
    ) -> MemoryOperationResult:
        with self._lock:
            consent = self.get_consent()
            if execution_scope != "normal":
                return MemoryOperationResult(
                    ok=False,
                    operation="propose",
                    consent_generation=consent.consent_generation,
                    error_code="PRIVATE_SCOPE_DENIED",
                    error_message="Private browsing cannot create or modify personal memory.",
                )
            if not consent.explicit_memory_enabled:
                return MemoryOperationResult(
                    ok=False,
                    operation="propose",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_DISABLED",
                    error_message="Memory is currently disabled.",
                )
            if consent.paused:
                return MemoryOperationResult(
                    ok=False,
                    operation="propose",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_PAUSED",
                    error_message="Memory is currently paused.",
                )

            if operation == "clear":
                cand = MemoryCandidate(
                    candidate_id=str(uuid4()),
                    operation="clear",
                    summary=f"Clear all {len(self._records)} saved personal memories",
                    value="clear_all",
                    source=source,
                    provenance=provenance,
                    requires_confirmation=True,
                    confirmation_reason="Bulk deletion permanently removes all saved personal memories.",
                    consent_generation=consent.consent_generation,
                )
                self._pending_candidates[cand.candidate_id] = cand
                return MemoryOperationResult(
                    ok=True,
                    operation="propose",
                    candidate=cand,
                    total_count=len(self._records),
                    consent_generation=consent.consent_generation,
                )

            if operation == "delete":
                if not memory_id or memory_id not in self._records:
                    return MemoryOperationResult(
                        ok=False,
                        operation="propose",
                        consent_generation=consent.consent_generation,
                        error_code="MEMORY_NOT_FOUND",
                        error_message="Target memory record not found.",
                    )
                rec = self._records[memory_id]
                cand = MemoryCandidate(
                    candidate_id=str(uuid4()),
                    operation="delete",
                    memory_id=rec.memory_id,
                    category=rec.category,
                    key=rec.key,
                    summary=rec.summary,
                    value=rec.value,
                    expected_revision=rec.revision,
                    source=source,
                    provenance=provenance,
                    requires_confirmation=True,
                    confirmation_reason="Confirm removing this saved memory.",
                    consent_generation=consent.consent_generation,
                )
                self._pending_candidates[cand.candidate_id] = cand
                return MemoryOperationResult(
                    ok=True,
                    operation="propose",
                    memory_id=rec.memory_id,
                    record=rec,
                    candidate=cand,
                    consent_generation=consent.consent_generation,
                )

            slot_key, clean_sum, clean_val = extract_memory_slot(
                summary=summary, value=value, category=category, hint_key=key
            )
            try:
                pk, ps, pv, pm = protect_memory_content(
                    key=slot_key,
                    summary=clean_sum,
                    value=clean_val,
                    metadata=metadata,
                    category=category,
                )
            except MemoryStorageError as exc:
                return MemoryOperationResult(
                    ok=False,
                    operation="propose",
                    consent_generation=consent.consent_generation,
                    error_code=exc.code,
                    error_message=exc.message,
                )
            except (ValueError, TypeError) as exc:
                code = getattr(exc, "code", "SENSITIVE_MEMORY_REJECTED")
                return MemoryOperationResult(
                    ok=False,
                    operation="propose",
                    consent_generation=consent.consent_generation,
                    error_code=str(code),
                    error_message=str(exc),
                )

            analysis = analyze_conflict_or_duplicate(
                key=pk,
                summary=ps,
                value=pv,
                records=list(self._records.values()),
                exclude_memory_id=memory_id,
            )
            if operation == "create" and analysis.duplicate_of_id:
                existing_dup = self._records.get(analysis.duplicate_of_id)
                cand = MemoryCandidate(
                    candidate_id=str(uuid4()),
                    operation="create",
                    memory_id=analysis.duplicate_of_id,
                    category=category,
                    key=pk,
                    summary=ps,
                    value=pv,
                    metadata=pm,
                    source=source,
                    provenance=provenance,
                    duplicate_of_id=analysis.duplicate_of_id,
                    requires_confirmation=False,
                    confirmation_reason=analysis.reason,
                    consent_generation=consent.consent_generation,
                )
                return MemoryOperationResult(
                    ok=True,
                    operation="propose",
                    memory_id=analysis.duplicate_of_id,
                    record=existing_dup,
                    candidate=cand,
                    consent_generation=consent.consent_generation,
                )

            target_id = memory_id
            expected_rev: int | None = None
            eff_op: Any = operation
            conflict_rec = analysis.conflicting_record
            if conflict_rec is not None and operation == "create":
                eff_op = "update"
                target_id = conflict_rec.memory_id
                expected_rev = conflict_rec.revision
            elif operation == "update" and target_id and target_id in self._records:
                expected_rev = self._records[target_id].revision

            cand = MemoryCandidate(
                candidate_id=str(uuid4()),
                operation=eff_op,
                memory_id=target_id,
                category=category,
                key=pk,
                summary=ps,
                value=pv,
                metadata=pm,
                source=source,
                provenance=provenance,
                expected_revision=expected_rev,
                conflict_detected=analysis.conflict_detected,
                conflicting_memory_id=conflict_rec.memory_id if conflict_rec else None,
                conflicting_summary=conflict_rec.summary if conflict_rec else None,
                requires_confirmation=True,
                confirmation_reason=(
                    analysis.reason
                    if analysis.conflict_detected
                    else "Confirm saving this personal memory."
                ),
                consent_generation=consent.consent_generation,
            )
            self._pending_candidates[cand.candidate_id] = cand
            return MemoryOperationResult(
                ok=True,
                operation="propose",
                memory_id=target_id,
                candidate=cand,
                consent_generation=consent.consent_generation,
            )

    def build_proposal(
        self,
        *,
        command_id: str,
        session_id: str,
        candidate: MemoryCandidate,
        ttl_ms: int = 60000,
    ) -> MemoryProposal:
        created = datetime.now(UTC)
        expires = (
            (created + timedelta(milliseconds=max(5000, ttl_ms)))
            .isoformat()
            .replace("+00:00", "Z")
        )
        created_iso = created.isoformat().replace("+00:00", "Z")
        proposal_id = str(uuid4())
        digest = compute_memory_proposal_digest(
            proposal_id=proposal_id,
            command_id=command_id,
            session_id=session_id,
            operation=candidate.operation,
            memory_id=candidate.memory_id or "",
            category=candidate.category.value,
            key=candidate.key,
            summary=candidate.summary,
            value=candidate.value,
            expected_revision=candidate.expected_revision,
            consent_generation=candidate.consent_generation,
            expires_at=expires,
        )
        return MemoryProposal(
            proposal_id=proposal_id,
            command_id=command_id,
            session_id=session_id,
            operation=candidate.operation,
            memory_id=candidate.memory_id or "",
            category=candidate.category,
            key=candidate.key,
            summary=candidate.summary,
            value=candidate.value,
            metadata=dict(candidate.metadata),
            expected_revision=candidate.expected_revision,
            consent_generation=candidate.consent_generation,
            source=candidate.source,
            provenance=candidate.provenance,
            conflict_detected=candidate.conflict_detected,
            conflicting_summary=candidate.conflicting_summary,
            created_at=created_iso,
            expires_at=expires,
            binding_digest=digest,
        )

    def create(
        self,
        *,
        key: str,
        summary: str,
        value: str,
        category: MemoryCategory = MemoryCategory.PREFERENCE,
        metadata: dict[str, Any] | None = None,
        source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND,
        provenance: str = "Explicit user confirmation",
        confirmed: bool = True,
        retention_days: int | None = None,
        execution_scope: str = "normal",
        expected_consent_generation: int | None = None,
    ) -> MemoryOperationResult:
        with self._lock:
            consent = self.get_consent()
            if execution_scope != "normal":
                return MemoryOperationResult(
                    ok=False,
                    operation="create",
                    consent_generation=consent.consent_generation,
                    error_code="PRIVATE_SCOPE_DENIED",
                    error_message="Private windows cannot store memory.",
                )
            if not consent.explicit_memory_enabled:
                return MemoryOperationResult(
                    ok=False,
                    operation="create",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_DISABLED",
                    error_message="Memory is disabled.",
                )
            if consent.paused:
                return MemoryOperationResult(
                    ok=False,
                    operation="create",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_PAUSED",
                    error_message="Memory is paused.",
                )
            if (
                expected_consent_generation is not None
                and expected_consent_generation != consent.consent_generation
            ):
                return MemoryOperationResult(
                    ok=False,
                    operation="create",
                    consent_generation=consent.consent_generation,
                    error_code="CONSENT_REVOKED",
                    error_message="Memory consent changed before saving.",
                )
            try:
                if self._repo is not None:
                    rec = self._repo.create_record(
                        key=key,
                        summary=summary,
                        value=value,
                        category=category,
                        metadata=metadata,
                        source=source,
                        confirmed=confirmed,
                        provenance=provenance,
                        retention_days=retention_days,
                    )
                else:
                    ck, cs, cv, cm = protect_memory_content(
                        key=key,
                        summary=summary,
                        value=value,
                        metadata=metadata,
                        category=category,
                    )
                    now_iso = utc_now_iso()
                    ret = retention_days or consent.retention_days
                    exp = (
                        (datetime.now(UTC) + timedelta(days=ret))
                        .isoformat()
                        .replace("+00:00", "Z")
                    )
                    rec = MemoryRecord(
                        memory_id=str(uuid4()),
                        category=category,
                        key=ck,
                        summary=cs,
                        value=cv,
                        metadata=cm,
                        source=source,
                        confirmed=bool(confirmed),
                        confidence=1.0 if confirmed else 0.7,
                        provenance=provenance,
                        retention_days=ret,
                        revision=1,
                        active=True,
                        status=MemoryStatus.ACTIVE,
                        created_at=now_iso,
                        updated_at=now_iso,
                        expires_at=exp,
                    )
                self._records[rec.memory_id] = rec
                self._pending_candidates.clear()
                if self._consent.explicit_memory_enabled and not self._consent.paused:
                    self._retriever.upsert(rec)
                else:
                    self._retriever.clear()
                return MemoryOperationResult(
                    ok=True,
                    operation="create",
                    memory_id=rec.memory_id,
                    record=rec,
                    total_count=len(self._records),
                    affected_count=1,
                    consent_generation=consent.consent_generation,
                )
            except (MemoryStorageError, ValueError, TypeError) as exc:
                return MemoryOperationResult(
                    ok=False,
                    operation="create",
                    consent_generation=consent.consent_generation,
                    error_code=str(getattr(exc, "code", "MEMORY_CREATE_FAILED")),
                    error_message=str(exc),
                )

    def update(
        self,
        memory_id: str,
        *,
        summary: str | None = None,
        value: str | None = None,
        category: MemoryCategory | None = None,
        key: str | None = None,
        metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
        source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND,
        execution_scope: str = "normal",
        expected_consent_generation: int | None = None,
    ) -> MemoryOperationResult:
        with self._lock:
            consent = self.get_consent()
            if execution_scope != "normal":
                return MemoryOperationResult(
                    ok=False,
                    operation="update",
                    consent_generation=consent.consent_generation,
                    error_code="PRIVATE_SCOPE_DENIED",
                    error_message="Private windows cannot edit memory.",
                )
            if not consent.explicit_memory_enabled or consent.paused:
                return MemoryOperationResult(
                    ok=False,
                    operation="update",
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_DISABLED"
                    if not consent.explicit_memory_enabled
                    else "MEMORY_PAUSED",
                    error_message="Memory is disabled or paused.",
                )
            if (
                expected_consent_generation is not None
                and expected_consent_generation != consent.consent_generation
            ):
                return MemoryOperationResult(
                    ok=False,
                    operation="update",
                    consent_generation=consent.consent_generation,
                    error_code="CONSENT_REVOKED",
                    error_message="Memory consent changed before update.",
                )
            try:
                if self._repo is not None:
                    rec = self._repo.update_record(
                        memory_id,
                        summary=summary,
                        value=value,
                        category=category,
                        key=key,
                        metadata=metadata,
                        expected_revision=expected_revision,
                        source=source,
                    )
                else:
                    existing = self._records.get(memory_id)
                    if existing is None or not existing.active:
                        raise MemoryStorageError(
                            "MEMORY_NOT_FOUND", "Memory record does not exist."
                        )
                    if (
                        expected_revision is not None
                        and existing.revision != expected_revision
                    ):
                        raise MemoryRevisionConflictError()
                    next_cat = category or existing.category
                    ck, cs, cv, cm = protect_memory_content(
                        key=key or existing.key,
                        summary=summary or existing.summary,
                        value=value or existing.value,
                        metadata=metadata
                        if metadata is not None
                        else existing.metadata,
                        category=next_cat,
                    )
                    now_iso = utc_now_iso()
                    rec = existing.model_copy(
                        update={
                            "category": next_cat,
                            "key": ck,
                            "summary": cs,
                            "value": cv,
                            "metadata": cm,
                            "revision": existing.revision + 1,
                            "source": source,
                            "updated_at": now_iso,
                        }
                    )
                self._records[rec.memory_id] = rec
                self._pending_candidates.clear()
                if self._consent.explicit_memory_enabled and not self._consent.paused:
                    self._retriever.upsert(rec)
                else:
                    self._retriever.clear()
                return MemoryOperationResult(
                    ok=True,
                    operation="update",
                    memory_id=rec.memory_id,
                    record=rec,
                    total_count=len(self._records),
                    affected_count=1,
                    consent_generation=consent.consent_generation,
                )
            except (
                MemoryStorageError,
                MemoryRevisionConflictError,
                ValueError,
                TypeError,
            ) as exc:
                return MemoryOperationResult(
                    ok=False,
                    operation="update",
                    consent_generation=consent.consent_generation,
                    error_code=str(getattr(exc, "code", "MEMORY_UPDATE_FAILED")),
                    error_message=str(exc),
                )

    def delete(
        self,
        memory_id: str,
        *,
        execution_scope: str = "normal",
    ) -> MemoryOperationResult:
        with self._lock:
            consent = self.get_consent()
            if execution_scope != "normal":
                return MemoryOperationResult(
                    ok=False,
                    operation="delete",
                    consent_generation=consent.consent_generation,
                    error_code="PRIVATE_SCOPE_DENIED",
                    error_message="Private windows cannot delete memory.",
                )
            removed = False
            if self._repo is not None:
                removed = self._repo.delete_record(memory_id)
            if memory_id in self._records:
                del self._records[memory_id]
                removed = True
            self._pending_candidates.clear()
            self._retriever.remove(memory_id)
            if not removed:
                return MemoryOperationResult(
                    ok=False,
                    operation="delete",
                    memory_id=memory_id,
                    total_count=len(self._records),
                    consent_generation=consent.consent_generation,
                    error_code="MEMORY_NOT_FOUND",
                    error_message="Memory record not found.",
                )
            return MemoryOperationResult(
                ok=True,
                operation="delete",
                memory_id=memory_id,
                total_count=len(self._records),
                affected_count=1,
                consent_generation=consent.consent_generation,
            )

    def clear_all(self, *, execution_scope: str = "normal") -> MemoryOperationResult:
        with self._lock:
            consent = self.get_consent()
            if execution_scope != "normal":
                return MemoryOperationResult(
                    ok=False,
                    operation="clear",
                    consent_generation=consent.consent_generation,
                    error_code="PRIVATE_SCOPE_DENIED",
                    error_message="Private windows cannot clear memory.",
                )
            count = len(self._records)
            if self._repo is not None:
                self._consent = self._repo.clear_all()
            else:
                self._consent = consent.model_copy(
                    update={
                        "consent_generation": consent.consent_generation + 1,
                        "updated_at": utc_now_iso(),
                    }
                )
            self._records.clear()
            self._pending_candidates.clear()
            self._retriever.clear()
            return MemoryOperationResult(
                ok=True,
                operation="clear",
                total_count=0,
                affected_count=count,
                consent_generation=self._consent.consent_generation,
            )

    def apply_broker_mutation(self, data: dict[str, Any]) -> None:
        """Apply a record/clear result persisted in Electron's memory.sqlite into active RAM index."""
        with self._lock:
            op = str(data.get("operation") or "")
            if op == "clear":
                self._records.clear()
                self._pending_candidates.clear()
                if isinstance(data.get("consent_generation"), int):
                    self._consent = self._consent.model_copy(
                        update={"consent_generation": int(data["consent_generation"])}
                    )
                self._retriever.clear()
                return
            if op == "delete" and isinstance(data.get("memory_id"), str):
                self._records.pop(data["memory_id"], None)
                self._pending_candidates.clear()
                self._rebuild_index()
                return
            rec_raw = data.get("record")
            if isinstance(rec_raw, dict):
                rec = MemoryRecord.model_validate(rec_raw)
                if rec.active and rec.status == MemoryStatus.ACTIVE:
                    self._records[rec.memory_id] = rec
                else:
                    self._records.pop(rec.memory_id, None)
                self._pending_candidates.clear()
                self._rebuild_index()

    def export_records(
        self,
        memory_ids: list[str] | None = None,
        *,
        execution_scope: str = "normal",
    ) -> dict[str, Any]:
        with self._lock:
            if execution_scope != "normal":
                raise MemoryStorageError(
                    "PRIVATE_SCOPE_DENIED", "Private windows cannot export memory."
                )
            if self._repo is not None:
                return self._repo.export_records(memory_ids)
            recs = list(self._records.values())
            if memory_ids is not None:
                wanted = set(memory_ids)
                recs = [r for r in recs if r.memory_id in wanted]
            return {
                "exported_at": utc_now_iso(),
                "encrypted": False,
                "disclosure": (
                    "UNENCRYPTED EXPORT WARNING: Exported JSON is in plaintext outside memory.sqlite "
                    "encryption at rest."
                ),
                "count": len(recs),
                "records": [json.loads(r.model_dump_json()) for r in recs],
            }
