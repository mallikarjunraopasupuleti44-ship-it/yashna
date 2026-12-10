"""Central Python command coordinator for read-only plans and user-approved actions."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import ValidationError

from yashna.adapters import AdapterRegistry
from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider
from yashna.automation.resources import ResourceManager
from yashna.config import MemorySettings, WhatsAppSettings
from yashna.memory import (
    MemoryCategory,
    MemoryProposal,
    MemoryService,
    MemorySource,
    MemoryStorageError,
    compute_memory_proposal_digest,
    extract_memory_slot,
    neutralise_prompt_context_text,
    sanitize_memory_url,
    verify_memory_proposal_digest,
)

from .conversation import ConversationSession, ConversationStore, PendingClarification
from .intent import (
    IntentRecognizer,
    PendingPageActionSpec,
    PlanResolution,
)
from .models import (
    TERMINAL_TASK_STATES,
    ActionProposal,
    ActionVerificationReport,
    ApprovedActionStepSummary,
    BrokerActionRequest,
    BrokerActionResult,
    CommandError,
    CommandResult,
    CommandSubmission,
    ConversationActionOutput,
    ExecutionMetrics,
    ExecutionPlan,
    MessageDispatchStage,
    MessageProposal,
    MessagingIntent,
    PageStructureOutput,
    PlanStep,
    PlanStepResult,
    TabSummaryOutput,
    TaskState,
    TaskTransition,
    sanitize_http_url,
    utc_iso_now,
)
from .registry import _BLOCKED_ACTION_LABEL_RE, ToolDefinition, ToolRegistry
from .validator import (
    CommandValidationError,
    CommandValidator,
    compute_message_proposal_digest,
    compute_proposal_digest,
    verify_message_proposal_digest,
    verify_proposal_digest,
)


class CommandNotFoundError(Exception):
    """Raised when querying or cancelling an unknown command ID."""


class ActionNotFoundError(Exception):
    """Raised when submitting an action result for an unknown or expired action."""


class ActionDispatcher(Protocol):
    """Abstract execution bridge toward the Electron main action broker."""

    async def dispatch(
        self, action: BrokerActionRequest, timeout_seconds: float
    ) -> BrokerActionResult: ...

    async def cancel(self, command_id: str) -> None: ...


class HttpBrokerDispatcher:
    """In-memory pending action queue resolved via authenticated HTTP callbacks."""

    def __init__(self) -> None:
        self._pending: dict[str, BrokerActionRequest] = {}
        self._futures: dict[str, asyncio.Future[BrokerActionResult]] = {}

    def get_pending(self, command_id: str) -> BrokerActionRequest | None:
        return self._pending.get(command_id)

    async def dispatch(
        self, action: BrokerActionRequest, timeout_seconds: float
    ) -> BrokerActionResult:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[BrokerActionResult] = loop.create_future()
        self._pending[action.command_id] = action
        self._futures[action.action_id] = future
        try:
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        finally:
            self._pending.pop(action.command_id, None)
            self._futures.pop(action.action_id, None)

    def complete_action(self, command_id: str, result: BrokerActionResult) -> None:
        pending = self._pending.get(command_id)
        future = self._futures.get(result.action_id)
        if pending is None or future is None or pending.action_id != result.action_id:
            raise ActionNotFoundError("Action is no longer pending")
        if not future.done():
            future.set_result(result)

    async def cancel(self, command_id: str) -> None:
        pending = self._pending.pop(command_id, None)
        if pending is not None:
            future = self._futures.pop(pending.action_id, None)
            if future is not None and not future.done():
                future.cancel()


def _extractive_summary(
    tab_id: str, title: str, sanitized_url: str, visible_text: str
) -> TabSummaryOutput:
    sentences = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", visible_text) if s.strip()
    ]
    key_points = [s[:240] for s in sentences[:4]]
    if sentences:
        joined = " ".join(sentences[:3])
        summary_text = joined[:1200]
    elif title:
        summary_text = f"Page titled '{title}' has minimal visible body text."
    else:
        summary_text = "This page has no visible text content."
    return TabSummaryOutput(
        tab_id=tab_id,
        title=title,
        sanitized_url=sanitized_url,
        summary=summary_text,
        key_points=key_points,
        summary_source="deterministic",
        model_name=None,
    )


def _describe_proposal(
    step: PlanStep,
    *,
    tab_title: str,
    page_url: str,
    browser_context: Any = None,
) -> tuple[str, str, str | None, str]:
    cap = step.capability
    args = step.arguments
    if cap == "tab.navigate":
        dest = str(args["url"])
        return (
            "Navigate tab",
            dest,
            None,
            f"Navigate tab '{tab_title or step.authorized_tab_id}' to {dest}",
        )
    if cap == "tab.open_new":
        dest = str(args["url"])
        return (
            "Open website in new tab",
            dest,
            None,
            f"Create a new normal browser tab and load {dest}",
        )
    if cap == "tab.reload":
        dest = page_url or tab_title or "Current tab"
        return (
            "Reload tab",
            dest,
            None,
            f"Reload page in tab '{tab_title or page_url or step.authorized_tab_id}'",
        )
    if cap == "tab.go_back":
        dest = str(args.get("expected_url") or "Previous history entry")
        return (
            "Go back",
            dest,
            None,
            f"Navigate backward in history to {dest}",
        )
    if cap == "tab.go_forward":
        dest = str(args.get("expected_url") or "Forward history entry")
        return (
            "Go forward",
            dest,
            None,
            f"Navigate forward in history to {dest}",
        )
    if cap == "tab.switch":
        target_id = str(args["target_tab_id"])
        dest_label = target_id
        if browser_context and getattr(browser_context, "open_tabs", None):
            for t in browser_context.open_tabs:
                if t.tab_id == target_id:
                    dest_label = t.sanitized_url or t.title or target_id
                    break
        return (
            "Switch active tab",
            dest_label,
            target_id,
            f"Switch focus to normal tab '{dest_label}'",
        )
    if cap == "tab.activate_link":
        link_url = str(args["link_url"])
        link_text = str(args.get("link_text") or "")
        label = f"'{link_text}' -> {link_url}" if link_text else link_url
        return (
            "Open visible link",
            link_url,
            None,
            f"Navigate the active normal tab via visible link {label}",
        )
    origin = str(args.get("target_origin") or page_url or "authorized tab")
    el_name = str(args.get("expected_name") or args.get("element_id") or "control")
    if cap == "page.click":
        return (
            "Click webpage control",
            origin,
            None,
            f"Click visible control '{el_name}' on {origin}",
        )
    if cap == "page.focus":
        return (
            "Focus webpage control",
            origin,
            None,
            f"Focus visible control '{el_name}' on {origin}",
        )
    if cap == "page.type":
        preview = str(args.get("text") or "")[:40]
        return (
            "Enter text",
            origin,
            None,
            f"Type '{preview}' into non-sensitive field '{el_name}'",
        )
    if cap == "page.clear":
        return (
            "Clear input field",
            origin,
            None,
            f"Clear text in non-sensitive field '{el_name}'",
        )
    if cap == "page.select_option":
        opt = str(args.get("option_label") or args.get("option_value") or "")
        return (
            "Select dropdown option",
            origin,
            None,
            f"Select option '{opt}' in '{el_name}'",
        )
    if cap == "page.toggle_checkbox":
        tgt = args.get("target_checked")
        verb = "Check" if tgt is True else ("Uncheck" if tgt is False else "Toggle")
        return (f"{verb} control", origin, None, f"{verb} visible control '{el_name}'")
    if cap == "whatsapp.send_message":
        recipient = str(args.get("verified_recipient_name") or "contact")
        msg_preview = str(args.get("exact_message_text") or "")
        wa_origin = str(args.get("target_origin") or origin)
        env_tag = "" if wa_origin == "https://web.whatsapp.com" else " [TEST FIXTURE]"
        return (
            f"Send WhatsApp message to {recipient}{env_tag}",
            origin,
            None,
            f"Send WhatsApp message to individual chat '{recipient}'{env_tag}: \"{msg_preview}\"",
        )
    if cap == "memory.create":
        mem_sum = str(args.get("summary") or args.get("value") or "")
        return (
            "Save personal memory",
            "Personal memory store",
            None,
            f"Save personal memory ({args.get('category', 'preference')}): {mem_sum}",
        )
    if cap == "memory.update":
        mem_sum = str(args.get("summary") or args.get("value") or "")
        return (
            "Update personal memory",
            "Personal memory store",
            None,
            f"Update saved personal memory to: {mem_sum}",
        )
    if cap == "memory.delete":
        mem_sum = str(args.get("summary") or args.get("memory_id") or "")
        return (
            "Delete personal memory",
            "Personal memory store",
            None,
            f"Delete saved personal memory: {mem_sum}",
        )
    if cap == "memory.clear":
        cnt = args.get("expected_count", "")
        cnt_lbl = f" ({cnt} records)" if cnt != "" else ""
        return (
            "Clear all personal memories",
            "Personal memory store",
            None,
            f"Permanently erase all saved personal memories{cnt_lbl} from memory.sqlite",
        )
    direction = str(args.get("direction") or "down")
    return (
        "Scroll webpage",
        origin,
        None,
        f"Scroll webpage viewport {direction} on {origin}",
    )


@dataclass
class _ApprovalEntry:
    proposal: ActionProposal
    expires_mono: float
    session_id: str
    message_proposal: MessageProposal | None = None
    memory_proposal: MemoryProposal | None = None
    dedup_key: str | None = None
    consumed: bool = False
    decision_event: asyncio.Event = field(default_factory=asyncio.Event)
    decision: Literal["approve", "reject", "cancel"] | None = None


def _outcome_status_for_state(state: TaskState) -> str:
    if state == TaskState.COMPLETED:
        return "verified"
    if state == TaskState.INTERRUPTED:
        return "interrupted"
    if state == TaskState.UNCERTAIN:
        return "uncertain"
    if state == TaskState.FAILED:
        return "failed"
    if state == TaskState.REJECTED:
        return "rejected"
    if state == TaskState.CANCELLED:
        return "cancelled"
    if state == TaskState.TIMED_OUT:
        return "timed_out"
    return "pending"


@dataclass
class _CommandRecord:
    command_id: str
    conversation_id: str | None
    authorized_tab_id: str
    execution_scope: str
    started_at: str
    started_mono: float
    session_id: str = ""
    task_id: str | None = None
    execution_mode: Literal["foreground", "background"] = "foreground"
    priority: int = 5
    workflow_id: str | None = None
    workflow_version: str | None = None
    schedule_id: str | None = None
    task_owned_tab_id: str | None = None
    emergency_generation: int = 0
    state: TaskState = TaskState.PENDING
    capability: str | None = None
    intent_source: str | None = None
    interpretation: str | None = None
    model_name: str | None = None
    model_latency_ms: int | None = None
    plan: ExecutionPlan | None = None
    steps: list[PlanStepResult] = field(default_factory=list)
    proposal: ActionProposal | None = None
    message_proposal: MessageProposal | None = None
    memory_proposal: MemoryProposal | None = None
    memory_context_used: list[dict[str, Any]] = field(default_factory=list)
    dispatch_stage: MessageDispatchStage | None = None
    messaging_intent: MessagingIntent | None = None
    output: dict[str, Any] | None = None
    error: CommandError | None = None
    clarification: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    inspect_ms: int = 0
    resolution_ms: int = 0
    planning_ms: int = 0
    exec_ms: int = 0
    verify_ms: int = 0
    dispatched_side_effect: bool = False
    paused_at_step_id: str | None = None
    pause_requested: bool = False
    recoverable: bool = False
    target_origin: str = ""
    target_url: str = ""
    target_title: str = ""
    history: list[TaskTransition] = field(default_factory=list)
    pending_action: BrokerActionRequest | None = None
    task: asyncio.Task[None] | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    resume_event: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: list[asyncio.Queue[CommandResult | None]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.resume_event.set()

    def snapshot(self) -> CommandResult:
        metrics = (
            ExecutionMetrics(
                inspect_latency_ms=self.inspect_ms,
                resolution_latency_ms=self.resolution_ms,
                planning_latency_ms=self.planning_ms,
                execution_latency_ms=self.exec_ms,
                verification_latency_ms=self.verify_ms,
                total_latency_ms=self.duration_ms
                if self.duration_ms is not None
                else max(0, int((time.monotonic() - self.started_mono) * 1000)),
            )
            if any(
                (
                    self.inspect_ms,
                    self.resolution_ms,
                    self.planning_ms,
                    self.exec_ms,
                    self.verify_ms,
                    self.duration_ms is not None,
                )
            )
            else None
        )
        completed_step_ids = [
            step.step_id for step in self.steps if step.state == TaskState.COMPLETED
        ]
        return CommandResult(
            command_id=self.command_id,
            task_id=self.task_id or self.command_id,
            conversation_id=self.conversation_id,
            state=self.state,
            outcome_status=_outcome_status_for_state(self.state),  # type: ignore[arg-type]
            capability=self.capability,
            intent_source=self.intent_source,  # type: ignore[arg-type]
            interpretation=self.interpretation,
            model_name=self.model_name,
            model_latency_ms=self.model_latency_ms,
            authorized_tab_id=self.authorized_tab_id,
            execution_scope=self.execution_scope,
            execution_mode=self.execution_mode,
            priority=self.priority,
            workflow_id=self.workflow_id,
            workflow_version=self.workflow_version,
            schedule_id=self.schedule_id,
            task_owned_tab_id=self.task_owned_tab_id,
            emergency_generation=self.emergency_generation,
            paused_at_step_id=self.paused_at_step_id,
            completed_step_ids=completed_step_ids,
            dispatched_side_effect=self.dispatched_side_effect,
            recoverable=self.recoverable,
            target_origin=self.target_origin,
            target_url=self.target_url,
            target_title=self.target_title,
            plan=self.plan,
            steps=list(self.steps),
            proposal=self.proposal,
            message_proposal=self.message_proposal,
            memory_proposal=self.memory_proposal,
            memory_context_used=list(self.memory_context_used),
            dispatch_stage=self.dispatch_stage,
            messaging_intent=self.messaging_intent,
            output=self.output,
            error=self.error,
            clarification=self.clarification,
            metrics=metrics,
            started_at=self.started_at,
            finished_at=self.finished_at,
            duration_ms=self.duration_ms,
            history=list(self.history),
            pending_action=self.pending_action,
        )


class CommandCoordinator:
    """Central Python command orchestrator for plans, approvals, verification, and context."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        recognizer: IntentRecognizer | None = None,
        validator: CommandValidator | None = None,
        dispatcher: ActionDispatcher | None = None,
        local_model: LocalModelProvider | None = None,
        conversations: ConversationStore | None = None,
        adapters: AdapterRegistry | None = None,
        resource_manager: ResourceManager | None = None,
        whatsapp_settings: WhatsAppSettings | None = None,
        memory_service: MemoryService | None = None,
        memory_settings: MemorySettings | None = None,
        max_retained_commands: int = 200,
    ) -> None:
        self.registry = registry or ToolRegistry()
        self.local_model = local_model or DisabledLocalModelProvider()
        self.whatsapp_settings = whatsapp_settings or WhatsAppSettings.from_env()
        self.memory_settings = memory_settings or MemorySettings.from_env()
        if memory_service is not None:
            self.memory_service = memory_service
        else:
            self.memory_service = MemoryService()
            if self.memory_settings.enabled:
                self.memory_service.configure_consent(
                    explicit_memory_enabled=True,
                    retention_days=self.memory_settings.retention_days,
                )
        self.recognizer = recognizer or IntentRecognizer(
            self.registry,
            local_model=self.local_model,
            whatsapp_enabled=self.whatsapp_settings.enabled,
            memory_service=self.memory_service,
        )
        self.recognizer.set_memory_service(self.memory_service)
        self.validator = validator or CommandValidator(self.registry)
        self.dispatcher: ActionDispatcher = dispatcher or HttpBrokerDispatcher()
        self.conversations = conversations or ConversationStore()
        self.adapters = adapters or AdapterRegistry(
            whatsapp_enabled=self.whatsapp_settings.enabled,
            allow_whatsapp_fixture=self.whatsapp_settings.allow_local_fixture,
        )
        self.adapters.whatsapp.set_enabled(self.whatsapp_settings.enabled)
        self.recognizer.set_whatsapp_enabled(self.whatsapp_settings.enabled)
        self.resource_manager = resource_manager or ResourceManager()
        self._records: dict[str, _CommandRecord] = {}
        self._approvals: dict[str, _ApprovalEntry] = {}
        self._in_flight_message_keys: set[str] = set()
        self._recent_message_keys: dict[str, float] = {}
        self._max_retained = max(10, max_retained_commands)
        self._emergency_generation = 0
        self._record_observer: Callable[[CommandResult], None] | None = None
        self._task_controller: Any | None = None

    @staticmethod
    def _message_dedup_key(
        session_id: str, verified_chat_id: str, exact_message_text: str
    ) -> str:
        raw = f"{session_id}|{verified_chat_id}|{exact_message_text}".encode()
        return hashlib.sha256(raw).hexdigest()

    @property
    def whatsapp_enabled(self) -> bool:
        return self.adapters.whatsapp.enabled

    def get_whatsapp_settings(self) -> dict[str, Any]:
        return {
            "enabled": self.whatsapp_enabled,
            "allow_local_fixture": self.whatsapp_settings.allow_local_fixture,
            "max_message_chars": self.whatsapp_settings.max_message_chars,
            "approval_ttl_ms": self.whatsapp_settings.approval_ttl_ms,
            "send_verify_timeout_ms": self.whatsapp_settings.send_verify_timeout_ms,
            "default_background": self.whatsapp_settings.default_background,
            "adapter_version": self.adapters.whatsapp.adapter_version,
            "supported_origins": list(self.adapters.whatsapp.supported_origins),
        }

    async def configure_whatsapp(self, *, enabled: bool) -> dict[str, Any]:
        want = bool(enabled)
        self.adapters.whatsapp.set_enabled(want)
        self.recognizer.set_whatsapp_enabled(want)
        if not want:
            for cid, rec in list(self._records.items()):
                if rec.state not in TERMINAL_TASK_STATES and (
                    rec.message_proposal is not None
                    or rec.messaging_intent is not None
                    or (rec.capability or "").startswith("whatsapp.")
                ):
                    await self.cancel(cid)
            for entry in self._approvals.values():
                if not entry.consumed and (
                    entry.message_proposal is not None
                    or entry.proposal.capability.startswith("whatsapp.")
                ):
                    entry.consumed = True
                    entry.decision = "cancel"
                    entry.proposal = entry.proposal.model_copy(
                        update={"status": "rejected"}
                    )
                    if entry.message_proposal is not None:
                        entry.message_proposal = entry.message_proposal.model_copy(
                            update={"status": "rejected"}
                        )
                    entry.decision_event.set()
            for conv in self.conversations._sessions.values():
                if conv.pending_clarification is not None and (
                    conv.pending_clarification.pending_messaging
                    or conv.pending_clarification.clarification_kind
                    in {
                        "ambiguous_contact",
                        "missing_message_text",
                        "missing_recipient",
                        "missing_messaging_app",
                        "confirm_replace_draft",
                        "whatsapp_not_logged_in",
                    }
                ):
                    conv.pending_clarification = None
            self._in_flight_message_keys.clear()
        return self.get_whatsapp_settings()

    def get_memory_consent(self) -> dict[str, Any]:
        return self.memory_service.get_consent().model_dump()

    async def _revoke_pending_memory_work(self) -> None:
        for cid, rec in list(self._records.items()):
            if rec.state not in TERMINAL_TASK_STATES and (
                rec.memory_proposal is not None
                or (rec.capability or "").startswith("memory.")
            ):
                await self.cancel(cid)
        for entry in self._approvals.values():
            if not entry.consumed and (
                entry.memory_proposal is not None
                or entry.proposal.capability.startswith("memory.")
            ):
                entry.consumed = True
                entry.decision = "cancel"
                entry.proposal = entry.proposal.model_copy(
                    update={"status": "rejected"}
                )
                if entry.memory_proposal is not None:
                    entry.memory_proposal = entry.memory_proposal.model_copy(
                        update={"status": "rejected"}
                    )
                entry.decision_event.set()
        for conv in self.conversations._sessions.values():
            if conv.pending_clarification is not None and (
                conv.pending_clarification.pending_memory
                or conv.pending_clarification.clarification_kind
                in {
                    "memory_disabled",
                    "memory_ambiguous_match",
                    "memory_conflict_confirm",
                    "memory_missing_detail",
                }
            ):
                conv.pending_clarification = None

    async def configure_memory(
        self,
        *,
        execution_scope: str = "normal",
        explicit_memory_enabled: bool | None = None,
        paused: bool | None = None,
        retention_days: int | None = None,
        behavioral_observation_enabled: bool | None = None,
        routine_learning_enabled: bool | None = None,
        proactive_suggestions_enabled: bool | None = None,
    ) -> dict[str, Any]:
        consent = self.memory_service.configure_consent(
            execution_scope=execution_scope,
            explicit_memory_enabled=explicit_memory_enabled,
            paused=paused,
            retention_days=retention_days,
            behavioral_observation_enabled=behavioral_observation_enabled,
            routine_learning_enabled=routine_learning_enabled,
            proactive_suggestions_enabled=proactive_suggestions_enabled,
        )
        if not consent.explicit_memory_enabled or consent.paused:
            await self._revoke_pending_memory_work()
        return consent.model_dump()

    async def sync_memory_snapshot(
        self,
        *,
        consent: Any,
        records: list[Any],
        execution_scope: str = "normal",
    ) -> dict[str, Any]:
        prev_gen = self.memory_service.get_consent().consent_generation
        updated = self.memory_service.sync_snapshot(
            consent=consent,
            records=records,
            execution_scope=execution_scope,
        )
        if (
            not updated.explicit_memory_enabled
            or updated.paused
            or updated.consent_generation != prev_gen
        ):
            await self._revoke_pending_memory_work()
        return updated.model_dump()

    @property
    def emergency_generation(self) -> int:
        return self._emergency_generation

    def set_record_observer(
        self, observer: Callable[[CommandResult], None] | None
    ) -> None:
        self._record_observer = observer

    def attach_scheduler(self, scheduler: Any) -> None:
        self._task_controller = scheduler

    def list_records(self, session_id: str | None = None) -> list[CommandResult]:
        out: list[CommandResult] = []
        for rec in self._records.values():
            if session_id and rec.session_id and rec.session_id != session_id:
                continue
            out.append(rec.snapshot())
        return out

    def delete_record(self, command_id: str) -> bool:
        rec = self._records.get(command_id)
        if rec is None or rec.state not in TERMINAL_TASK_STATES:
            return False
        self._records.pop(command_id, None)
        return True

    def _emit(self, record: _CommandRecord) -> None:
        snap = record.snapshot()
        for q in list(record.subscribers):
            q.put_nowait(snap)
        if self._record_observer is not None:
            try:
                self._record_observer(snap)
            except (RuntimeError, ValueError, TypeError):
                # Never allow an observer hook error to abort state transitions.
                pass
        if record.state in TERMINAL_TASK_STATES:
            record.done_event.set()
            record.resume_event.set()
            for q in list(record.subscribers):
                q.put_nowait(None)

    def _transition(
        self,
        record: _CommandRecord,
        state: TaskState,
        detail: str = "",
        *,
        error: CommandError | None = None,
        output: dict[str, Any] | None = None,
        clarification: str | None = None,
        proposal: ActionProposal | None = None,
        pending_action: BrokerActionRequest | None = None,
    ) -> None:
        record.state = state
        record.pending_action = pending_action
        if proposal is not None:
            record.proposal = proposal
        if error is not None:
            record.error = error
        if output is not None:
            record.output = output
        if clarification is not None:
            record.clarification = clarification
        now = utc_iso_now()
        record.history.append(TaskTransition(state=state, at=now, detail=detail))
        if state in TERMINAL_TASK_STATES:
            record.finished_at = now
            record.duration_ms = max(
                0, int((time.monotonic() - record.started_mono) * 1000)
            )
            record.pending_action = None
        self._emit(record)

    def _update_step(
        self,
        record: _CommandRecord,
        index: int,
        state: TaskState,
        *,
        duration_ms: int | None = None,
        output: dict[str, Any] | None = None,
        error: CommandError | None = None,
        outcome_status: Literal["pending", "verified", "failed", "uncertain"]
        | None = None,
        verification: ActionVerificationReport | None = None,
        pending_action: BrokerActionRequest | None = None,
        emit: bool = True,
    ) -> None:
        current = record.steps[index]
        record.steps[index] = current.model_copy(
            update={
                "state": state,
                "duration_ms": duration_ms
                if duration_ms is not None
                else current.duration_ms,
                "output": output if output is not None else current.output,
                "error": error if error is not None else current.error,
                "outcome_status": outcome_status
                if outcome_status is not None
                else current.outcome_status,
                "verification": verification
                if verification is not None
                else current.verification,
            }
        )
        record.pending_action = pending_action
        if emit:
            self._emit(record)

    def _prune_old_records(self) -> None:
        if len(self._records) <= self._max_retained:
            return
        for key in list(self._records.keys()):
            if len(self._records) <= self._max_retained:
                break
            if self._records[key].state in TERMINAL_TASK_STATES:
                del self._records[key]
        while len(self._approvals) > self._max_retained * 2:
            oldest = next(iter(self._approvals))
            del self._approvals[oldest]

    def submit(
        self,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
    ) -> CommandResult:
        """Create and schedule a command task, returning the initial snapshot."""
        command_id = submission.command_id or str(uuid4())
        if command_id in self._records:
            raise CommandValidationError(
                "DUPLICATE_COMMAND_ID", "Command ID already exists."
            )
        normalized_sub = submission.model_copy(update={"command_id": command_id})
        conv = (
            self.conversations.get_or_create(session_id, normalized_sub.conversation_id)
            if session_id and session_id == expected_session_id
            else None
        )
        record = _CommandRecord(
            command_id=command_id,
            task_id=normalized_sub.task_id or command_id,
            conversation_id=conv.conversation_id
            if conv
            else normalized_sub.conversation_id,
            authorized_tab_id=normalized_sub.authorized_tab_id,
            execution_scope=normalized_sub.execution_scope,
            execution_mode=normalized_sub.execution_mode,
            priority=normalized_sub.priority,
            workflow_id=normalized_sub.workflow_id,
            workflow_version=normalized_sub.workflow_version,
            schedule_id=normalized_sub.schedule_id,
            task_owned_tab_id=normalized_sub.task_owned_tab_id,
            emergency_generation=self._emergency_generation,
            started_at=utc_iso_now(),
            started_mono=time.monotonic(),
            session_id=session_id,
        )
        self._records[command_id] = record
        self._prune_old_records()
        self._transition(record, TaskState.PENDING, "Command accepted")
        record.task = asyncio.create_task(
            self._run_command(record, normalized_sub, session_id, expected_session_id)
        )
        return record.snapshot()

    async def execute_managed_command(
        self,
        *,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
        pre_resolution: PlanResolution | None = None,
        allowed_origins: list[str] | None = None,
    ) -> CommandResult:
        """Execute a scheduler-managed task bound cleanly to coordinator tracking."""
        command_id = submission.command_id or submission.task_id or str(uuid4())
        if command_id in self._records:
            raise CommandValidationError(
                "DUPLICATE_COMMAND_ID", "Command ID already exists."
            )
        normalized_sub = submission.model_copy(update={"command_id": command_id})
        conv = (
            self.conversations.get_or_create(session_id, normalized_sub.conversation_id)
            if session_id and session_id == expected_session_id
            else None
        )
        record = _CommandRecord(
            command_id=command_id,
            task_id=normalized_sub.task_id or command_id,
            conversation_id=conv.conversation_id
            if conv
            else normalized_sub.conversation_id,
            authorized_tab_id=normalized_sub.authorized_tab_id,
            execution_scope=normalized_sub.execution_scope,
            execution_mode=normalized_sub.execution_mode,
            priority=normalized_sub.priority,
            workflow_id=normalized_sub.workflow_id,
            workflow_version=normalized_sub.workflow_version,
            schedule_id=normalized_sub.schedule_id,
            task_owned_tab_id=normalized_sub.task_owned_tab_id,
            emergency_generation=self._emergency_generation,
            started_at=utc_iso_now(),
            started_mono=time.monotonic(),
            session_id=session_id,
        )
        self._records[command_id] = record
        self._prune_old_records()
        self._transition(record, TaskState.PLANNING, "Scheduled task started")
        await self._run_command(
            record,
            normalized_sub,
            session_id,
            expected_session_id,
            pre_resolution=pre_resolution,
            allowed_origins=allowed_origins,
        )
        return record.snapshot()

    async def pause(self, command_id: str) -> CommandResult:
        """Request cooperative pause at the next safe step boundary."""
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        if record.state in TERMINAL_TASK_STATES or record.state == TaskState.PAUSED:
            return record.snapshot()
        record.pause_requested = True
        record.resume_event.clear()
        if record.state in {
            TaskState.PENDING,
            TaskState.QUEUED,
            TaskState.ROUTING,
            TaskState.PLANNING,
        }:
            self._transition(
                record,
                TaskState.PAUSED,
                "Paused safely before action execution",
            )
        else:
            # Running interactive step completes & verifies before yielding at boundary
            self._emit(record)
        return record.snapshot()

    async def resume(self, command_id: str) -> CommandResult:
        """Resume a safely paused command if emergency generation matches."""
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        if record.emergency_generation != self._emergency_generation:
            raise CommandValidationError(
                "EMERGENCY_STOPPED",
                "Emergency stop revoked this task; create a fresh request.",
            )
        if record.state in TERMINAL_TASK_STATES:
            raise CommandValidationError(
                "TASK_TERMINAL", "Completed or stopped tasks cannot be resumed."
            )
        record.pause_requested = False
        if record.state == TaskState.PAUSED:
            self._transition(record, TaskState.RUNNING, "Resumed from checkpoint")
        record.resume_event.set()
        return record.snapshot()

    async def execute(
        self,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
    ) -> CommandResult:
        """Submit a command and await its terminal result."""
        initial = self.submit(submission, session_id, expected_session_id)
        return await self.wait(initial.command_id)

    async def wait(self, command_id: str) -> CommandResult:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        await record.done_event.wait()
        return record.snapshot()

    def get(self, command_id: str) -> CommandResult:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        return record.snapshot()

    async def wait_for_proposal(
        self, command_id: str, timeout_seconds: float = 5.0
    ) -> CommandResult:
        """Await AWAITING_APPROVAL or terminal completion for interactive callers/tests."""
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            snap = self.get(command_id)
            if (
                snap.state == TaskState.AWAITING_APPROVAL
                or snap.state in TERMINAL_TASK_STATES
            ):
                return snap
            await asyncio.sleep(0.01)
        return self.get(command_id)

    async def approve_proposal(
        self,
        command_id: str,
        proposal_id: str,
        *,
        session_id: str,
        expected_session_id: str,
        binding_digest: str | None = None,
    ) -> CommandResult:
        if (
            not session_id
            or not expected_session_id
            or session_id != expected_session_id
        ):
            raise CommandValidationError(
                "UNAUTHORIZED_SESSION",
                "Browser session identity could not be verified.",
            )
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        entry = self._approvals.get(proposal_id)
        if entry is None or entry.proposal.command_id != command_id:
            raise CommandValidationError(
                "APPROVAL_NOT_FOUND", "Action proposal does not exist for this command."
            )
        if entry.session_id != session_id:
            raise CommandValidationError(
                "UNAUTHORIZED_SESSION", "Proposal session mismatch."
            )
        if entry.consumed or entry.proposal.status != "pending":
            raise CommandValidationError(
                "APPROVAL_REPLAYED",
                "Action proposal has already been consumed or resolved.",
            )
        if time.monotonic() > entry.expires_mono:
            entry.consumed = True
            entry.proposal = entry.proposal.model_copy(update={"status": "expired"})
            entry.decision = "reject"
            entry.decision_event.set()
            raise CommandValidationError(
                "APPROVAL_EXPIRED", "Action proposal expired before confirmation."
            )
        if not verify_proposal_digest(entry.proposal):
            entry.consumed = True
            entry.decision = "reject"
            entry.decision_event.set()
            raise CommandValidationError(
                "APPROVAL_INVALIDATED", "Action proposal integrity check failed."
            )
        if binding_digest is not None and not hmac.compare_digest(
            binding_digest, entry.proposal.binding_digest
        ):
            raise CommandValidationError(
                "APPROVAL_INVALIDATED",
                "Submitted approval digest does not match proposed action.",
            )
        if record.state != TaskState.AWAITING_APPROVAL:
            raise CommandValidationError(
                "APPROVAL_NOT_PENDING", "Command is no longer awaiting approval."
            )

        if entry.message_proposal is not None:
            if not self.whatsapp_enabled:
                raise CommandValidationError(
                    "CAPABILITY_NOT_ALLOWED",
                    "WhatsApp Web integration is disabled.",
                )
            mp = entry.message_proposal
            if mp.emergency_generation != self._emergency_generation:
                entry.consumed = True
                entry.decision = "cancel"
                entry.decision_event.set()
                raise CommandValidationError(
                    "EMERGENCY_STOPPED",
                    "Message proposal was invalidated by Emergency Stop.",
                )
            if not verify_message_proposal_digest(mp):
                entry.consumed = True
                entry.decision = "reject"
                entry.decision_event.set()
                raise CommandValidationError(
                    "APPROVAL_INVALIDATED",
                    "Message proposal integrity check failed.",
                )
            if entry.dedup_key:
                now_m = time.monotonic()
                if entry.dedup_key in self._in_flight_message_keys or (
                    now_m - self._recent_message_keys.get(entry.dedup_key, -999.0) < 4.0
                ):
                    raise CommandValidationError(
                        "DUPLICATE_MESSAGE_PREVENTED",
                        "Duplicate message dispatch prevented for active or just-sent identical request.",
                    )
                self._in_flight_message_keys.add(entry.dedup_key)

        if entry.memory_proposal is not None:
            m_prop = entry.memory_proposal
            cur_consent = self.memory_service.get_consent()
            if not cur_consent.explicit_memory_enabled or cur_consent.paused:
                entry.consumed = True
                entry.decision = "reject"
                entry.decision_event.set()
                raise CommandValidationError(
                    "MEMORY_DISABLED"
                    if not cur_consent.explicit_memory_enabled
                    else "MEMORY_PAUSED",
                    "Personal memory was disabled or paused before confirmation.",
                )
            if m_prop.consent_generation != cur_consent.consent_generation:
                entry.consumed = True
                entry.decision = "cancel"
                entry.decision_event.set()
                raise CommandValidationError(
                    "CONSENT_REVOKED",
                    "Memory consent changed before confirmation; create a fresh request.",
                )
            if not verify_memory_proposal_digest(m_prop):
                entry.consumed = True
                entry.decision = "reject"
                entry.decision_event.set()
                raise CommandValidationError(
                    "APPROVAL_INVALIDATED",
                    "Memory proposal integrity check failed.",
                )

        entry.consumed = True
        entry.decision = "approve"
        entry.proposal = entry.proposal.model_copy(update={"status": "approved"})
        record.proposal = entry.proposal
        if entry.message_proposal is not None:
            entry.message_proposal = entry.message_proposal.model_copy(
                update={"status": "approved"}
            )
            record.message_proposal = entry.message_proposal
            record.dispatch_stage = "AUTHORIZED"
        if entry.memory_proposal is not None:
            entry.memory_proposal = entry.memory_proposal.model_copy(
                update={"status": "approved"}
            )
            record.memory_proposal = entry.memory_proposal
        entry.decision_event.set()
        await asyncio.sleep(0)
        return record.snapshot()

    async def reject_proposal(
        self,
        command_id: str,
        proposal_id: str,
        *,
        session_id: str,
        expected_session_id: str,
    ) -> CommandResult:
        if (
            not session_id
            or not expected_session_id
            or session_id != expected_session_id
        ):
            raise CommandValidationError(
                "UNAUTHORIZED_SESSION",
                "Browser session identity could not be verified.",
            )
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        entry = self._approvals.get(proposal_id)
        if entry is None or entry.proposal.command_id != command_id:
            raise CommandValidationError(
                "APPROVAL_NOT_FOUND", "Action proposal does not exist for this command."
            )
        if entry.consumed or entry.proposal.status != "pending":
            raise CommandValidationError(
                "APPROVAL_REPLAYED",
                "Action proposal has already been consumed or resolved.",
            )
        if record.state != TaskState.AWAITING_APPROVAL:
            raise CommandValidationError(
                "APPROVAL_NOT_PENDING", "Command is no longer awaiting approval."
            )

        entry.consumed = True
        entry.decision = "reject"
        entry.proposal = entry.proposal.model_copy(update={"status": "rejected"})
        record.proposal = entry.proposal
        if entry.message_proposal is not None:
            entry.message_proposal = entry.message_proposal.model_copy(
                update={"status": "rejected"}
            )
            record.message_proposal = entry.message_proposal
            record.dispatch_stage = "REJECTED"
        if entry.memory_proposal is not None:
            entry.memory_proposal = entry.memory_proposal.model_copy(
                update={"status": "rejected"}
            )
            record.memory_proposal = entry.memory_proposal
        entry.decision_event.set()
        await asyncio.sleep(0)
        return record.snapshot()

    def get_conversation_summary(
        self, session_id: str, conversation_id: str | None = None
    ) -> dict[str, object]:
        conv = self.conversations.get_or_create(session_id, conversation_id)
        return conv.summary()

    def reset_conversation(
        self, session_id: str, conversation_id: str | None = None
    ) -> dict[str, object]:
        conv = self.conversations.reset(session_id, conversation_id)
        return conv.summary()

    async def emergency_stop(self, session_id: str | None = None) -> dict[str, Any]:
        """Immediately halt all queued/running commands, advance stop generation, and revoke approvals."""
        self._emergency_generation += 1
        stopped_ids: list[str] = []
        uncertain_ids: list[str] = []
        for cid, rec in list(self._records.items()):
            if session_id and rec.session_id and rec.session_id != session_id:
                continue
            rec.pause_requested = False
            rec.resume_event.set()
            if rec.state not in TERMINAL_TASK_STATES:
                res = await self.cancel(cid)
                stopped_ids.append(cid)
                if (
                    res.state == TaskState.UNCERTAIN
                    or res.outcome_status == "uncertain"
                ):
                    uncertain_ids.append(cid)
        for entry in self._approvals.values():
            if (
                not session_id or entry.session_id == session_id
            ) and not entry.consumed:
                entry.consumed = True
                entry.decision = "cancel"
                entry.proposal = entry.proposal.model_copy(
                    update={"status": "rejected"}
                )
                if entry.message_proposal is not None:
                    entry.message_proposal = entry.message_proposal.model_copy(
                        update={"status": "rejected"}
                    )
                if entry.memory_proposal is not None:
                    entry.memory_proposal = entry.memory_proposal.model_copy(
                        update={"status": "rejected"}
                    )
                entry.decision_event.set()
        self._in_flight_message_keys.clear()
        if session_id:
            conv = self.conversations.get_or_create(session_id)
            conv.pending_clarification = None
        return {
            "stopped_command_ids": stopped_ids,
            "uncertain_command_ids": uncertain_ids,
            "emergency_generation": self._emergency_generation,
        }

    async def cancel(self, command_id: str) -> CommandResult:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        if record.state in TERMINAL_TASK_STATES:
            return record.snapshot()

        record.pause_requested = False
        record.resume_event.set()

        if record.task is not None and not record.task.done():
            if record.proposal is not None:
                entry = self._approvals.get(record.proposal.proposal_id)
                if entry is not None and not entry.consumed:
                    entry.consumed = True
                    entry.decision = "cancel"
                    entry.proposal = entry.proposal.model_copy(
                        update={"status": "rejected"}
                    )
                    record.proposal = entry.proposal
                    entry.decision_event.set()
            record.task.cancel()
            try:
                await record.task
            except asyncio.CancelledError:
                pass
        else:
            cancel_err = CommandError(
                code="CANCELLED", message="Command was cancelled."
            )
            self._mark_incomplete_steps(
                record,
                TaskState.CANCELLED,
                cancel_err,
            )
            self._transition(
                record,
                TaskState.CANCELLED,
                "Command cancelled",
                error=cancel_err,
            )
            if record.proposal is not None:
                entry = self._approvals.get(record.proposal.proposal_id)
                if entry is not None and not entry.consumed:
                    entry.consumed = True
                    entry.decision = "cancel"
                    entry.proposal = entry.proposal.model_copy(
                        update={"status": "rejected"}
                    )
                    record.proposal = entry.proposal
                    entry.decision_event.set()
            await self.dispatcher.cancel(command_id)
        return record.snapshot()

    def _mark_incomplete_steps(
        self, record: _CommandRecord, state: TaskState, error: CommandError
    ) -> None:
        for idx, step in enumerate(record.steps):
            if step.state not in TERMINAL_TASK_STATES:
                record.steps[idx] = step.model_copy(
                    update={"state": state, "error": error}
                )

    async def subscribe(self, command_id: str) -> AsyncIterator[CommandResult]:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")

        queue: asyncio.Queue[CommandResult | None] = asyncio.Queue()
        record.subscribers.append(queue)
        yield record.snapshot()
        if record.state in TERMINAL_TASK_STATES:
            record.subscribers.remove(queue)
            return

        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
                if item.state in TERMINAL_TASK_STATES:
                    break
        finally:
            if queue in record.subscribers:
                record.subscribers.remove(queue)

    def submit_action_result(
        self, command_id: str, result: BrokerActionResult
    ) -> CommandResult:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        if not isinstance(self.dispatcher, HttpBrokerDispatcher):
            raise ActionNotFoundError("HTTP broker callback is not active")
        self.dispatcher.complete_action(command_id, result)
        return record.snapshot()

    async def shutdown(self) -> None:
        for command_id, record in list(self._records.items()):
            if record.state not in TERMINAL_TASK_STATES:
                await self.cancel(command_id)

    async def _run_command(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
        *,
        pre_resolution: PlanResolution | None = None,
        allowed_origins: list[str] | None = None,
    ) -> None:
        deadline_seconds = max(0.1, submission.deadline_ms / 1000.0)
        try:
            await asyncio.wait_for(
                self._execute_pipeline(
                    record,
                    submission,
                    session_id,
                    expected_session_id,
                    pre_resolution=pre_resolution,
                    allowed_origins=allowed_origins,
                ),
                timeout=deadline_seconds,
            )
        except asyncio.CancelledError:
            await self.dispatcher.cancel(record.command_id)
            if record.state not in TERMINAL_TASK_STATES:
                msg = (
                    "Command cancelled after side-effecting action was dispatched; verify webpage state."
                    if record.dispatched_side_effect
                    else "Command was cancelled."
                )
                err = CommandError(code="CANCELLED", message=msg)
                self._mark_incomplete_steps(record, TaskState.CANCELLED, err)
                self._transition(
                    record, TaskState.CANCELLED, "Command cancelled", error=err
                )
        except TimeoutError:
            await self.dispatcher.cancel(record.command_id)
            if record.proposal is not None:
                entry = self._approvals.get(record.proposal.proposal_id)
                if entry is not None and not entry.consumed:
                    entry.consumed = True
                    entry.proposal = entry.proposal.model_copy(
                        update={"status": "expired"}
                    )
                    record.proposal = entry.proposal
            if record.state not in TERMINAL_TASK_STATES:
                if record.dispatched_side_effect:
                    err = CommandError(
                        code="UNCERTAIN_OUTCOME",
                        message="Action timed out after dispatch; outcome is uncertain and was not retried.",
                    )
                    self._mark_incomplete_steps(record, TaskState.UNCERTAIN, err)
                    self._transition(
                        record,
                        TaskState.UNCERTAIN,
                        "Dispatched action timed out; uncertain outcome",
                        error=err,
                    )
                else:
                    err = CommandError(
                        code="TIMED_OUT",
                        message="Command timed out before completing.",
                    )
                    self._mark_incomplete_steps(record, TaskState.TIMED_OUT, err)
                    self._transition(
                        record,
                        TaskState.TIMED_OUT,
                        "Command exceeded deadline",
                        error=err,
                    )
        except (
            CommandValidationError,
            ValidationError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
            OSError,
        ):
            if record.state not in TERMINAL_TASK_STATES:
                err = CommandError(
                    code="INTERNAL_ERROR",
                    message="Command failed due to an internal error.",
                )
                self._mark_incomplete_steps(record, TaskState.FAILED, err)
                self._transition(
                    record, TaskState.FAILED, "Execution failed", error=err
                )

    async def _dispatch_read_preflight(
        self,
        record: _CommandRecord,
        capability: str,
        tab_id: str,
        session_id: str,
        timeout_ms: int,
        arguments: dict[str, Any] | None = None,
    ) -> BrokerActionResult:
        req = BrokerActionRequest(
            action_id=str(uuid4()),
            command_id=record.command_id,
            step_id="preflight",
            capability=capability,
            tab_id=tab_id,
            authorized_tab_id=tab_id,
            execution_scope="normal",
            session_id=session_id,
            deadline_ms=max(100, min(timeout_ms, 8000)),
            arguments=dict(arguments or {}),
        )
        record.pending_action = req
        self._emit(record)
        try:
            return await self.dispatcher.dispatch(
                req, timeout_seconds=max(0.1, min(timeout_ms, 8000) / 1000.0)
            )
        finally:
            record.pending_action = None

    async def _resolve_link_lookup(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        resolution: PlanResolution,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
    ) -> PlanResolution:
        lookup = resolution.link_lookup
        assert lookup is not None
        links_res = await self._dispatch_read_preflight(
            record,
            "tab.read_headings_links",
            submission.authorized_tab_id,
            session_id,
            remaining_ms,
        )
        if not links_res.ok:
            return PlanResolution(
                status="unsupported",
                reason=links_res.error_message or "Could not inspect page links.",
            )
        raw_links = (links_res.data or {}).get("links") or []
        links: list[dict[str, str]] = [
            {
                "text": str(item.get("text", "")),
                "sanitized_url": str(item.get("sanitized_url", "")),
            }
            for item in raw_links
            if isinstance(item, dict) and item.get("sanitized_url")
        ]
        conv.last_links = links

        meta_res = await self._dispatch_read_preflight(
            record,
            "tab.read_metadata",
            submission.authorized_tab_id,
            session_id,
            remaining_ms,
        )
        doc_rev = (
            int((meta_res.data or {}).get("doc_revision", 0)) if meta_res.ok else 0
        )
        page_url = (
            str((meta_res.data or {}).get("sanitized_url", "")) if meta_res.ok else ""
        )

        if not links:
            return PlanResolution(
                status="ambiguous",
                reason="No visible HTTP(S) links were found on this page.",
                clarification="Navigate directly using an https:// URL, or open a page that has visible links.",
                clarification_kind="missing_destination_url",
                intended_capability="tab.navigate",
            )

        selected: dict[str, str] | None = None
        if lookup.link_index is not None:
            if 0 <= lookup.link_index < len(links):
                selected = links[lookup.link_index]
            else:
                candidates = [
                    {
                        "kind": "link",
                        "label": lk["text"] or lk["sanitized_url"],
                        "url": lk["sanitized_url"],
                    }
                    for lk in links[:8]
                ]
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Visible link #{lookup.link_index + 1} was not found on this page.",
                    clarification="Choose a link number: "
                    + ", ".join(
                        f"{i}. {c['label']} ({c['url']})"
                        for i, c in enumerate(candidates, start=1)
                    ),
                    clarification_kind="ambiguous_link",
                    intended_capability="tab.activate_link",
                    candidates=candidates,
                )
        else:
            q = lookup.link_query.lower()
            matches = [
                lk
                for lk in links
                if q and (q in lk["text"].lower() or q in lk["sanitized_url"].lower())
            ]
            if not matches:
                candidates = [
                    {
                        "kind": "link",
                        "label": lk["text"] or lk["sanitized_url"],
                        "url": lk["sanitized_url"],
                    }
                    for lk in links[:8]
                ]
                return PlanResolution(
                    status="ambiguous",
                    reason=f"No visible link matched '{lookup.link_query}'.",
                    clarification="Choose a visible link number: "
                    + ", ".join(
                        f"{i}. {c['label']} ({c['url']})"
                        for i, c in enumerate(candidates, start=1)
                    ),
                    clarification_kind="ambiguous_link",
                    intended_capability="tab.activate_link",
                    candidates=candidates,
                )
            if len(matches) > 1:
                candidates = [
                    {
                        "kind": "link",
                        "label": lk["text"] or lk["sanitized_url"],
                        "url": lk["sanitized_url"],
                    }
                    for lk in matches[:8]
                ]
                return PlanResolution(
                    status="ambiguous",
                    reason=f"Multiple visible links matched '{lookup.link_query}'.",
                    clarification="Multiple links match. Choose one: "
                    + ", ".join(
                        f"{i}. {c['label']} ({c['url']})"
                        for i, c in enumerate(candidates, start=1)
                    ),
                    clarification_kind="ambiguous_link",
                    intended_capability="tab.activate_link",
                    candidates=candidates,
                )
            selected = matches[0]

        tool = self.registry.get("tab.activate_link")
        step = PlanStep(
            step_id="s1",
            capability="tab.activate_link",
            depends_on=[],
            authorized_tab_id=submission.authorized_tab_id,
            execution_scope="normal",
            expected_output=tool.output_model.__name__,
            requires_approval=True,
            arguments={
                "link_url": selected["sanitized_url"],
                "link_text": selected["text"],
                "document_revision": doc_rev,
                "source_url": page_url,
            },
        )
        return PlanResolution(
            status="matched",
            plan=ExecutionPlan(
                command_id=record.command_id,
                authorized_tab_id=submission.authorized_tab_id,
                execution_scope="normal",
                interpretation=f"Propose opening visible link '{selected['text'] or selected['sanitized_url']}'",
                source="deterministic",
                requires_approval=True,
                steps=[step],
            ),
            source="deterministic",
        )

    async def _resolve_page_inspection(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        resolution: PlanResolution,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
    ) -> PlanResolution:
        lookup = resolution.page_lookup
        assert lookup is not None
        actions: list[PendingPageActionSpec] = list(lookup.actions)
        if not actions:
            return PlanResolution(
                status="unsupported", reason="No webpage actions requested."
            )

        pre_steps: list[PlanStep] = []
        # If workflow explicitly opens with "Wait for X" followed by interactions, run read-only wait first.
        if len(actions) > 1 and actions[0].capability == "page.wait_for":
            wait_spec = actions.pop(0)
            wait_req = BrokerActionRequest(
                action_id=str(uuid4()),
                command_id=record.command_id,
                step_id="pre_wait",
                capability="page.wait_for",
                tab_id=submission.authorized_tab_id,
                authorized_tab_id=submission.authorized_tab_id,
                execution_scope="normal",
                session_id=session_id,
                deadline_ms=max(
                    200, min(remaining_ms, wait_spec.wait_timeout_ms + 1000)
                ),
                arguments={
                    "query": wait_spec.target_query,
                    "timeout_ms": wait_spec.wait_timeout_ms,
                },
            )
            record.pending_action = wait_req
            self._emit(record)
            try:
                wait_res = await self.dispatcher.dispatch(
                    wait_req, timeout_seconds=wait_req.deadline_ms / 1000.0
                )
            finally:
                record.pending_action = None
            if not wait_res.ok:
                return PlanResolution(
                    status="unsupported",
                    reason=wait_res.error_message
                    or f"Timed out waiting for '{wait_spec.target_query}'.",
                )

        t_insp = time.perf_counter()
        insp_res = await self._dispatch_read_preflight(
            record,
            "page.inspect",
            submission.authorized_tab_id,
            session_id,
            remaining_ms,
        )
        record.inspect_ms += max(0, int((time.perf_counter() - t_insp) * 1000))
        if not insp_res.ok:
            return PlanResolution(
                status="unsupported",
                reason=insp_res.error_message
                or "Could not inspect authorized webpage structure.",
            )

        try:
            snapshot = PageStructureOutput.model_validate(insp_res.data or {})
        except ValidationError:
            return PlanResolution(
                status="unsupported",
                reason="Inspected webpage structure failed schema validation.",
            )

        conv.last_url = snapshot.sanitized_url or conv.last_url
        conv.last_title = snapshot.title or conv.last_title
        record.target_origin = snapshot.origin or record.target_origin
        record.target_url = snapshot.sanitized_url or record.target_url
        record.target_title = snapshot.title or record.target_title
        adapter = self.adapters.resolve(snapshot.origin, snapshot.title)
        ident = adapter.detect_page_state(snapshot)
        if ident.login_state in {"expired", "challenge_required"}:
            return PlanResolution(
                status="disallowed",
                reason=ident.blocked_reason
                or "Webpage requires manual sign-in or challenge verification.",
            )

        t_res = time.perf_counter()
        resolved_steps: list[PlanStep] = list(pre_steps)
        last_step_id: str | None = None

        for a_idx, spec in enumerate(actions):
            step_id = f"s{len(resolved_steps) + 1}"
            deps = [last_step_id] if last_step_id else []
            if spec.capability == "page.inspect":
                step = self.recognizer._step(
                    step_id,
                    "page.inspect",
                    submission.authorized_tab_id,
                    depends_on=deps,
                    target_origin=snapshot.origin,
                    expected_doc_revision=snapshot.document_revision,
                    preconditions=["normal_scope", f"origin:{snapshot.origin}"],
                    expected_postconditions=["elements_extracted"],
                    verification_method="dom_snapshot_schema",
                )
                resolved_steps.append(step)
                last_step_id = step_id
                continue

            if spec.capability in {
                "tab.read_title",
                "tab.read_url",
                "tab.read_text",
                "tab.read_headings_links",
                "tab.read_metadata",
            }:
                step = self.recognizer._step(
                    step_id,
                    spec.capability,
                    submission.authorized_tab_id,
                    depends_on=deps,
                    target_origin=snapshot.origin,
                    expected_doc_revision=snapshot.document_revision,
                    preconditions=["normal_scope", f"origin:{snapshot.origin}"],
                    expected_postconditions=["read_completed"],
                    verification_method="schema_and_metadata_recheck",
                )
                resolved_steps.append(step)
                last_step_id = step_id
                continue

            if spec.capability not in adapter.supported_capabilities:
                record.resolution_ms += max(
                    0, int((time.perf_counter() - t_res) * 1000)
                )
                return PlanResolution(
                    status="disallowed",
                    reason=(
                        f"Adapter '{adapter.adapter_id}' v{adapter.adapter_version} does not permit "
                        f"'{spec.capability}' on {snapshot.origin or 'this site'}."
                    ),
                )

            if spec.capability == "page.scroll":
                step = self.recognizer._step(
                    step_id,
                    "page.scroll",
                    submission.authorized_tab_id,
                    depends_on=deps,
                    arguments={
                        "direction": spec.scroll_direction,
                        "amount_px": spec.scroll_amount_px,
                        "target_origin": snapshot.origin,
                        "document_revision": snapshot.document_revision,
                    },
                    target_origin=snapshot.origin,
                    expected_doc_revision=snapshot.document_revision,
                    preconditions=[f"origin:{snapshot.origin}"],
                    expected_postconditions=[f"scroll:{spec.scroll_direction}"],
                    verification_method="scroll_position_recheck",
                )
                resolved_steps.append(step)
                last_step_id = step_id
                continue

            if spec.capability == "page.wait_for":
                step = self.recognizer._step(
                    step_id,
                    "page.wait_for",
                    submission.authorized_tab_id,
                    depends_on=deps,
                    arguments={
                        "query": spec.target_query,
                        "timeout_ms": spec.wait_timeout_ms,
                        "target_origin": snapshot.origin,
                    },
                    target_origin=snapshot.origin,
                    expected_doc_revision=snapshot.document_revision,
                    preconditions=[f"origin:{snapshot.origin}"],
                    expected_postconditions=[f"visible_match:{spec.target_query}"],
                    deadline_ms=spec.wait_timeout_ms + 2000,
                    verification_method="element_visibility_poll",
                )
                resolved_steps.append(step)
                last_step_id = step_id
                continue

            el = None
            if spec.explicit_element_id:
                el = next(
                    (
                        item
                        for item in snapshot.elements
                        if item.element_id == spec.explicit_element_id
                    ),
                    None,
                )
                if el is None:
                    record.resolution_ms += max(
                        0, int((time.perf_counter() - t_res) * 1000)
                    )
                    return PlanResolution(
                        status="unsupported",
                        reason="Previously selected webpage control is no longer visible; please inspect again.",
                    )
            else:
                match = adapter.resolve_element(
                    snapshot,
                    query=spec.target_query,
                    preferred_roles=spec.target_roles,
                    index=spec.target_index,
                )
                if match.status == "ambiguous":
                    record.resolution_ms += max(
                        0, int((time.perf_counter() - t_res) * 1000)
                    )
                    opts = ", ".join(
                        f"{i}. {c['label']} ({c['role']})"
                        for i, c in enumerate(match.candidates[:8], start=1)
                    )
                    return PlanResolution(
                        status="ambiguous",
                        reason=match.reason or "Multiple matching elements found.",
                        clarification=f"{match.reason} Choose an option: {opts}",
                        clarification_kind="ambiguous_element",
                        intended_capability=spec.capability,
                        candidates=match.candidates,
                        raw_steps=[a.to_dict() for a in actions]
                        + [{"__ambiguous_idx": a_idx}],
                    )
                if match.status == "sensitive":
                    record.resolution_ms += max(
                        0, int((time.perf_counter() - t_res) * 1000)
                    )
                    return PlanResolution(
                        status="disallowed",
                        reason=match.reason
                        or "Sensitive credential, OTP, or payment inputs cannot be automated.",
                    )
                if match.status in {"disabled", "missing", "layout_changed"}:
                    record.resolution_ms += max(
                        0, int((time.perf_counter() - t_res) * 1000)
                    )
                    return PlanResolution(
                        status="unsupported",
                        reason=match.reason
                        or f"Control '{spec.target_query}' is unavailable.",
                    )
                el = match.element

            assert el is not None
            if el.sensitive:
                record.resolution_ms += max(
                    0, int((time.perf_counter() - t_res) * 1000)
                )
                return PlanResolution(
                    status="disallowed",
                    reason=f"Blocked interaction with sensitive '{el.accessible_name or el.role}' field.",
                )
            if not el.enabled:
                record.resolution_ms += max(
                    0, int((time.perf_counter() - t_res) * 1000)
                )
                return PlanResolution(
                    status="unsupported",
                    reason=f"Control '{el.accessible_name or el.role}' is currently disabled.",
                )
            if spec.capability == "page.click" and _BLOCKED_ACTION_LABEL_RE.search(
                el.accessible_name
            ):
                record.resolution_ms += max(
                    0, int((time.perf_counter() - t_res) * 1000)
                )
                return PlanResolution(
                    status="disallowed",
                    reason=(
                        f"Control '{el.accessible_name}' is a blocked submit/payment/messaging/destructive action."
                    ),
                )

            base_args: dict[str, Any] = {
                "element_id": el.element_id,
                "expected_role": el.role,
                "expected_name": el.accessible_name,
                "target_origin": snapshot.origin,
                "document_revision": snapshot.document_revision,
            }
            pre = [
                f"origin:{snapshot.origin}",
                f"doc_revision:{snapshot.document_revision}",
                f"element_visible:{el.element_id}",
                f"element_enabled:{el.element_id}",
                "non_sensitive:true",
            ]
            if spec.capability == "page.type":
                args = {
                    **base_args,
                    "text": spec.text_value,
                    "clear_first": spec.clear_first,
                }
                post = [f"value_equals:{spec.text_value[:60]}"]
                v_method = "dom_value_recheck"
            elif spec.capability == "page.clear":
                args = base_args
                post = ["value_equals:"]
                v_method = "dom_value_empty_recheck"
            elif spec.capability == "page.focus":
                args = base_args
                post = [f"active_element:{el.element_id}"]
                v_method = "active_element_recheck"
            elif spec.capability == "page.select_option":
                q_opt = spec.option_query.strip().lower()
                opt_match = next(
                    (
                        o
                        for o in el.options
                        if not o.disabled
                        and (o.label.lower() == q_opt or o.value.lower() == q_opt)
                    ),
                    None,
                )
                if opt_match is None:
                    matches = [
                        o
                        for o in el.options
                        if not o.disabled
                        and (q_opt in o.label.lower() or q_opt in o.value.lower())
                    ]
                    if len(matches) == 1:
                        opt_match = matches[0]
                if opt_match is None:
                    record.resolution_ms += max(
                        0, int((time.perf_counter() - t_res) * 1000)
                    )
                    avail = ", ".join(o.label or o.value for o in el.options[:8])
                    return PlanResolution(
                        status="unsupported",
                        reason=(
                            f"Option '{spec.option_query}' was not found in '{el.accessible_name}'. "
                            + (f"Available: {avail}" if avail else "")
                        ),
                    )
                args = {
                    **base_args,
                    "option_value": opt_match.value,
                    "option_label": opt_match.label,
                }
                post = [f"selected_option:{opt_match.value or opt_match.label}"]
                v_method = "selected_option_recheck"
            elif spec.capability == "page.toggle_checkbox":
                expected_state = (
                    (not bool(el.checked))
                    if spec.target_checked is None
                    else bool(spec.target_checked)
                )
                args = {**base_args, "target_checked": expected_state}
                post = [f"checked:{str(expected_state).lower()}"]
                v_method = "checked_state_recheck"
            else:
                args = base_args
                post = ["dom_effect_or_navigation"]
                v_method = "post_click_effect_check"

            step = self.recognizer._step(
                step_id,
                spec.capability,
                submission.authorized_tab_id,
                depends_on=deps,
                arguments=args,
                target_element_id=el.element_id,
                target_origin=snapshot.origin,
                expected_doc_revision=snapshot.document_revision,
                preconditions=pre,
                expected_postconditions=post,
                verification_method=v_method,
            )
            resolved_steps.append(step)
            last_step_id = step_id

        record.resolution_ms += max(0, int((time.perf_counter() - t_res) * 1000))
        return PlanResolution(
            status="matched",
            plan=ExecutionPlan(
                command_id=record.command_id,
                authorized_tab_id=submission.authorized_tab_id,
                execution_scope="normal",
                interpretation=lookup.interpretation
                or f"Execute {len(resolved_steps)} verified webpage step(s)",
                source="deterministic",
                requires_approval=any(s.requires_approval for s in resolved_steps),
                steps=resolved_steps,
            ),
            source="deterministic",
        )

    async def _resolve_whatsapp_workflow(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        resolution: PlanResolution,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
    ) -> tuple[PlanResolution, CommandSubmission]:
        wa_act = resolution.whatsapp_action
        if wa_act is None:
            return (
                PlanResolution(
                    status="unsupported",
                    reason="Missing WhatsApp workflow action details.",
                ),
                submission,
            )
        if not self.whatsapp_enabled:
            return (
                PlanResolution(
                    status="disallowed",
                    error_code="CAPABILITY_NOT_ALLOWED",
                    reason="WhatsApp Web integration is disabled. Enable it in Assistant WhatsApp settings to proceed.",
                ),
                submission,
            )
        if submission.execution_scope != "normal":
            return (
                PlanResolution(
                    status="disallowed",
                    error_code="PRIVATE_WINDOW_REJECTED",
                    reason="WhatsApp Web integration is disabled in private browsing windows.",
                ),
                submission,
            )

        target_tab_id = submission.authorized_tab_id
        bctx = submission.browser_context
        if bctx and bctx.open_tabs:
            active_match = next(
                (
                    t
                    for t in bctx.open_tabs
                    if t.tab_id == target_tab_id
                    and not t.is_blank
                    and self.adapters.whatsapp.matches_origin(
                        "/".join(t.sanitized_url.split("/")[:3]), t.title
                    )
                ),
                None,
            )
            if active_match is None:
                wa_tab = next(
                    (
                        t
                        for t in bctx.open_tabs
                        if not t.is_blank
                        and self.adapters.whatsapp.matches_origin(
                            "/".join(t.sanitized_url.split("/")[:3]), t.title
                        )
                    ),
                    None,
                )
                if wa_tab is not None:
                    target_tab_id = wa_tab.tab_id
                elif wa_act.kind == "send_message":
                    return (
                        PlanResolution(
                            status="ambiguous",
                            reason="WhatsApp Web is not open in an authorized normal tab.",
                            error_code="WHATSAPP_NOT_OPEN",
                            clarification="WhatsApp is not open. Open WhatsApp Web, sign in, and say 'continue'.",
                            clarification_kind="whatsapp_not_logged_in",
                            clarification_subject="whatsapp",
                            pending_messaging={
                                "recipient_query": wa_act.recipient_query,
                                "exact_message_text": wa_act.exact_message_text,
                                "selected_chat_id": wa_act.selected_chat_id,
                                "replace_draft": wa_act.replace_draft,
                            },
                        ),
                        submission,
                    )

        exec_mode = submission.execution_mode
        if (
            wa_act.kind == "send_message"
            and target_tab_id != submission.authorized_tab_id
            and self.whatsapp_settings.default_background
        ):
            exec_mode = "background"

        if (
            target_tab_id != submission.authorized_tab_id
            or exec_mode != submission.execution_mode
        ):
            submission = submission.model_copy(
                update={
                    "authorized_tab_id": target_tab_id,
                    "execution_mode": exec_mode,
                }
            )
            record.authorized_tab_id = target_tab_id
            record.execution_mode = exec_mode

        t_sess = time.perf_counter()
        sess_res = await self._dispatch_read_preflight(
            record,
            "whatsapp.session_status",
            target_tab_id,
            session_id,
            max(100, remaining_ms),
        )
        record.inspect_ms += max(0, int((time.perf_counter() - t_sess) * 1000))
        if not sess_res.ok:
            return (
                PlanResolution(
                    status="failed",
                    error_code=sess_res.error_code or "WHATSAPP_SESSION_UNAVAILABLE",
                    reason=sess_res.error_message
                    or "Could not inspect WhatsApp Web session in authorized tab.",
                ),
                submission,
            )
        s_data = dict(sess_res.data or {})
        origin = str(s_data.get("origin") or "")
        if not origin and str(s_data.get("sanitized_url", "")).startswith("http"):
            origin = "/".join(str(s_data["sanitized_url"]).split("/")[:3])
        title = str(
            s_data.get("title")
            or (
                "WhatsApp"
                if origin == "https://web.whatsapp.com"
                else "WhatsApp Acceptance Fixture"
            )
        )
        doc_rev = int(s_data.get("document_revision", s_data.get("doc_revision", 0)))
        page_state = str(s_data.get("page_state") or "not_whatsapp")
        login_state = str(s_data.get("login_state") or "unknown")
        if s_data.get("sanitized_url"):
            record.target_url = str(s_data["sanitized_url"])
        if origin:
            record.target_origin = origin
        if title:
            record.target_title = title

        if (
            not self.adapters.whatsapp.matches_origin(origin, title)
            or page_state == "not_whatsapp"
        ):
            return (
                PlanResolution(
                    status="failed",
                    error_code="ORIGIN_MISMATCH",
                    reason="Active target tab is not an authorized WhatsApp Web session.",
                ),
                submission,
            )

        if wa_act.kind == "session_status":
            step = PlanStep(
                step_id="s1",
                action_id=f"{record.command_id}-s1",
                capability="whatsapp.session_status",
                authorized_tab_id=target_tab_id,
                execution_scope="normal",
                expected_output="WhatsAppSessionOutput",
                arguments={},
                target_origin=origin,
                expected_doc_revision=doc_rev,
                verification_method="whatsapp_session_state",
            )
            return (
                PlanResolution(
                    status="matched",
                    plan=ExecutionPlan(
                        command_id=record.command_id,
                        authorized_tab_id=target_tab_id,
                        execution_scope="normal",
                        interpretation="Check WhatsApp Web session readiness",
                        source=resolution.source,
                        model_name=resolution.model_name,
                        requires_approval=False,
                        steps=[step],
                    ),
                    source=resolution.source,
                    model_name=resolution.model_name,
                    model_latency_ms=resolution.model_latency_ms,
                ),
                submission,
            )

        record.messaging_intent = wa_act.messaging_intent
        record.dispatch_stage = "PREPARED"

        if len(wa_act.exact_message_text) > self.whatsapp_settings.max_message_chars:
            return (
                PlanResolution(
                    status="disallowed",
                    error_code="MESSAGE_TOO_LONG",
                    reason=(
                        f"Message exceeds maximum allowed length of "
                        f"{self.whatsapp_settings.max_message_chars} characters."
                    ),
                ),
                submission,
            )

        if page_state == "qr_login_required" or login_state == "logged_out":
            return (
                PlanResolution(
                    status="ambiguous",
                    error_code="WHATSAPP_NOT_LOGGED_IN",
                    reason="WhatsApp is not logged in. Please sign in.",
                    clarification="WhatsApp is not logged in. Please sign in.",
                    clarification_kind="whatsapp_not_logged_in",
                    clarification_subject="whatsapp",
                    pending_messaging={
                        "recipient_query": wa_act.recipient_query,
                        "exact_message_text": wa_act.exact_message_text,
                        "selected_chat_id": wa_act.selected_chat_id,
                        "replace_draft": wa_act.replace_draft,
                    },
                ),
                submission,
            )
        if page_state == "expired" or login_state == "expired":
            return (
                PlanResolution(
                    status="failed",
                    error_code="WHATSAPP_SESSION_EXPIRED",
                    reason="WhatsApp session expired. Please reconnect WhatsApp Web manually before sending.",
                ),
                submission,
            )
        if page_state == "layout_changed":
            return (
                PlanResolution(
                    status="failed",
                    error_code="WHATSAPP_LAYOUT_CHANGED",
                    reason="WhatsApp Web layout changed and expected controls could not be verified.",
                ),
                submission,
            )

        t_res = time.perf_counter()
        res_rec = await self._dispatch_read_preflight(
            record,
            "whatsapp.resolve_recipient",
            target_tab_id,
            session_id,
            max(100, remaining_ms),
            arguments={
                "recipient_query": wa_act.recipient_query,
                "selected_chat_id": wa_act.selected_chat_id or None,
            },
        )
        record.resolution_ms += max(0, int((time.perf_counter() - t_res) * 1000))
        if not res_rec.ok:
            return (
                PlanResolution(
                    status="failed",
                    error_code=res_rec.error_code or "WHATSAPP_RESOLVE_FAILED",
                    reason=res_rec.error_message
                    or f"Failed to resolve WhatsApp recipient '{wa_act.recipient_query}'.",
                ),
                submission,
            )
        rdata = dict(res_rec.data or {})
        r_page_state = str(rdata.get("page_state") or page_state)
        if r_page_state == "expired":
            return (
                PlanResolution(
                    status="failed",
                    error_code="WHATSAPP_SESSION_EXPIRED",
                    reason="WhatsApp session expired during contact lookup.",
                ),
                submission,
            )
        if r_page_state == "qr_login_required":
            return (
                PlanResolution(
                    status="ambiguous",
                    error_code="WHATSAPP_NOT_LOGGED_IN",
                    reason="WhatsApp is not logged in. Please sign in.",
                    clarification="WhatsApp is not logged in. Please sign in.",
                    clarification_kind="whatsapp_not_logged_in",
                    clarification_subject="whatsapp",
                    pending_messaging={
                        "recipient_query": wa_act.recipient_query,
                        "exact_message_text": wa_act.exact_message_text,
                        "selected_chat_id": wa_act.selected_chat_id,
                        "replace_draft": wa_act.replace_draft,
                    },
                ),
                submission,
            )
        if r_page_state == "layout_changed":
            return (
                PlanResolution(
                    status="failed",
                    error_code="WHATSAPP_LAYOUT_CHANGED",
                    reason="WhatsApp Web layout changed unexpectedly; message preparation halted.",
                ),
                submission,
            )

        dis = self.adapters.whatsapp.disambiguate_candidates(
            wa_act.recipient_query,
            list(rdata.get("candidates") or []),
            selected_chat_id=wa_act.selected_chat_id or None,
        )
        dis_status = dis["status"]
        if dis_status == "group_only":
            return (
                PlanResolution(
                    status="disallowed",
                    error_code="WHATSAPP_GROUP_REJECTED",
                    reason=str(
                        dis.get("reason")
                        or "Group and broadcast chats are disabled; select an individual conversation."
                    ),
                ),
                submission,
            )
        if dis_status == "not_found":
            return (
                PlanResolution(
                    status="failed",
                    error_code="WHATSAPP_CONTACT_NOT_FOUND",
                    reason=str(
                        dis.get("reason")
                        or f"No WhatsApp contact matched '{wa_act.recipient_query}'."
                    ),
                ),
                submission,
            )
        if dis_status == "ambiguous":
            cands = [
                {
                    "label": str(c["display_name"]),
                    "chat_id": str(c["chat_id"]),
                    "kind": str(c.get("recipient_kind", "individual")),
                    "match_type": str(c.get("match_type", "partial")),
                }
                for c in (dis.get("candidates") or [])
            ]
            names = ", ".join(
                f"{idx}. {c['label']}" for idx, c in enumerate(cands, start=1)
            )
            base_reason = str(
                dis.get("reason")
                or f"Multiple contacts match '{wa_act.recipient_query}'."
            )
            return (
                PlanResolution(
                    status="ambiguous",
                    reason=(
                        f"{base_reason} Options: {names}."
                        if names and names not in base_reason
                        else base_reason
                    ),
                    clarification=f"Which {wa_act.recipient_query} do you mean?",
                    clarification_kind="ambiguous_contact",
                    clarification_subject=wa_act.recipient_query,
                    candidates=cands,
                    pending_messaging={
                        "recipient_query": wa_act.recipient_query,
                        "exact_message_text": wa_act.exact_message_text,
                        "selected_chat_id": "",
                        "replace_draft": wa_act.replace_draft,
                    },
                ),
                submission,
            )

        selected = dis["selected"]
        verified_chat_id = str(selected["chat_id"])
        verified_name = str(selected["display_name"])
        active_chat_id = str(rdata.get("active_chat_id") or "")
        active_kind = str(
            rdata.get("active_recipient_kind")
            or selected.get("recipient_kind")
            or "individual"
        )
        if active_chat_id and active_chat_id != verified_chat_id:
            return (
                PlanResolution(
                    status="failed",
                    error_code="WRONG_RECIPIENT_PREVENTED",
                    reason=(
                        f"Active conversation '{active_chat_id}' did not match intended "
                        f"recipient '{verified_name}'."
                    ),
                ),
                submission,
            )
        if active_kind != "individual":
            return (
                PlanResolution(
                    status="disallowed",
                    error_code="WHATSAPP_GROUP_REJECTED",
                    reason="Group and broadcast chats are disabled; individual contact required.",
                ),
                submission,
            )

        has_draft = bool(rdata.get("has_unsent_draft"))
        if has_draft and not wa_act.replace_draft:
            draft_chars = int(rdata.get("draft_char_count", 0))
            return (
                PlanResolution(
                    status="ambiguous",
                    reason="Target WhatsApp conversation already contains an unsent draft.",
                    clarification=(
                        f"There is already an unsent draft ({draft_chars} chars) in "
                        f"{verified_name}'s chat. Should I replace it?"
                    ),
                    clarification_kind="confirm_replace_draft",
                    clarification_subject=verified_name,
                    pending_messaging={
                        "recipient_query": verified_name,
                        "exact_message_text": wa_act.exact_message_text,
                        "selected_chat_id": verified_chat_id,
                        "replace_draft": True,
                    },
                ),
                submission,
            )

        resolved_doc_rev = int(rdata.get("doc_revision", doc_rev))
        conv_rev = str(
            rdata.get("conversation_revision")
            or f"doc-{resolved_doc_rev}-chat-{verified_chat_id}"
        )
        pre_out_count = int(rdata.get("pre_dispatch_out_count", 0))
        last_out_sig = str(rdata.get("last_outgoing_signature") or "")
        resolved_origin = str(rdata.get("origin") or origin)

        step = PlanStep(
            step_id="s1",
            action_id=f"{record.command_id}-s1",
            capability="whatsapp.send_message",
            authorized_tab_id=target_tab_id,
            execution_scope="normal",
            expected_output="WhatsAppMessageSendOutput",
            requires_approval=True,
            arguments={
                "verified_chat_id": verified_chat_id,
                "verified_recipient_name": verified_name,
                "recipient_kind": "individual",
                "exact_message_text": wa_act.exact_message_text,
                "replace_draft": wa_act.replace_draft,
                "target_origin": resolved_origin,
                "document_revision": resolved_doc_rev,
                "conversation_revision": conv_rev,
                "pre_dispatch_out_count": pre_out_count,
                "expected_last_signature": last_out_sig,
            },
            target_origin=resolved_origin,
            expected_doc_revision=resolved_doc_rev,
            preconditions=[
                f"origin:{resolved_origin}",
                f"doc_revision:{resolved_doc_rev}",
                f"verified_chat:{verified_chat_id}",
                f"conversation_revision:{conv_rev}",
                "recipient_kind:individual",
                "single_use_message_proposal:true",
            ],
            expected_postconditions=[
                f"outgoing_message_observed:{verified_chat_id}",
                "non_retry_on_uncertain:true",
            ],
            verification_method="whatsapp_outgoing_dom",
        )
        return (
            PlanResolution(
                status="matched",
                plan=ExecutionPlan(
                    command_id=record.command_id,
                    authorized_tab_id=target_tab_id,
                    execution_scope="normal",
                    interpretation=f"Send WhatsApp message to {verified_name}",
                    source=resolution.source,
                    model_name=resolution.model_name,
                    requires_approval=True,
                    steps=[step],
                ),
                source=resolution.source,
                model_name=resolution.model_name,
                model_latency_ms=resolution.model_latency_ms,
            ),
            submission,
        )

    async def _handle_task_control_resolution(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        conv: ConversationSession,
        resolution: PlanResolution,
        session_id: str,
        expected_session_id: str,
    ) -> None:
        if resolution.status == "list_tasks":
            tasks = (
                self._task_controller.list_tasks(session_id=session_id)
                if self._task_controller is not None
                else [
                    r.model_dump()
                    for r in self.list_records(session_id=session_id)
                    if r.command_id != record.command_id
                ]
            )
            visible = [t for t in tasks if t.get("command_id") != record.command_id]
            active_cnt = sum(
                1
                for t in visible
                if t.get("state") not in {s.value for s in TERMINAL_TASK_STATES}
            )
            msg = (
                f"{active_cnt} active task(s), {len(visible)} total recorded."
                if visible
                else "No tasks are currently running or queued."
            )
            conv.add_turn(
                "assistant",
                msg,
                command_id=record.command_id,
                tab_id=submission.authorized_tab_id,
                state=TaskState.COMPLETED.value,
            )
            out = ConversationActionOutput(
                action="list_tasks",
                conversation_id=conv.conversation_id,
                message=msg,
                tasks=visible[:20],
            ).model_dump()
            self._transition(record, TaskState.COMPLETED, "Listed tasks", output=out)
            return

        if resolution.status == "pause_task":
            target_id = str(resolution.clarification_subject or "").strip()
            affected: list[str] = []
            if target_id:
                try:
                    if self._task_controller is not None:
                        await self._task_controller.pause_task(target_id)
                    else:
                        await self.pause(target_id)
                    affected.append(target_id)
                except (
                    CommandNotFoundError,
                    CommandValidationError,
                    RuntimeError,
                    ValueError,
                ) as exc:
                    err = CommandError(code="TASK_PAUSE_FAILED", message=str(exc))
                    self._transition(
                        record, TaskState.FAILED, "Pause failed", error=err
                    )
                    return
            else:
                candidates = (
                    self._task_controller.list_tasks(session_id=session_id)
                    if self._task_controller is not None
                    else [
                        r.model_dump() for r in self.list_records(session_id=session_id)
                    ]
                )
                for item in reversed(candidates):
                    tid = str(item.get("task_id") or item.get("command_id") or "")
                    st = str(item.get("state") or "")
                    if (
                        tid
                        and tid != record.command_id
                        and st not in {s.value for s in TERMINAL_TASK_STATES}
                        and st != TaskState.PAUSED.value
                    ):
                        if self._task_controller is not None:
                            await self._task_controller.pause_task(tid)
                        else:
                            await self.pause(tid)
                        affected.append(tid)
                        break
            msg = (
                f"Paused task {affected[0]}."
                if affected
                else "No running task available to pause."
            )
            out = ConversationActionOutput(
                action="pause",
                conversation_id=conv.conversation_id,
                message=msg,
                affected_task_ids=affected,
            ).model_dump()
            self._transition(record, TaskState.COMPLETED, "Paused task", output=out)
            return

        if resolution.status == "resume_task":
            target_id = str(resolution.clarification_subject or "").strip()
            affected = []
            if not target_id:
                candidates = (
                    self._task_controller.list_tasks(session_id=session_id)
                    if self._task_controller is not None
                    else [
                        r.model_dump() for r in self.list_records(session_id=session_id)
                    ]
                )
                for item in reversed(candidates):
                    tid = str(item.get("task_id") or item.get("command_id") or "")
                    st = str(item.get("state") or "")
                    if tid and st in {
                        TaskState.PAUSED.value,
                        TaskState.INTERRUPTED.value,
                    }:
                        target_id = tid
                        break
            if target_id:
                try:
                    if self._task_controller is not None:
                        await self._task_controller.resume_task(target_id)
                    else:
                        await self.resume(target_id)
                    affected.append(target_id)
                except (
                    CommandNotFoundError,
                    CommandValidationError,
                    RuntimeError,
                    ValueError,
                ) as exc:
                    err = CommandError(code="TASK_RESUME_FAILED", message=str(exc))
                    self._transition(
                        record, TaskState.FAILED, "Resume failed", error=err
                    )
                    return
            msg = (
                f"Resumed task {affected[0]}."
                if affected
                else "No paused task found to resume."
            )
            out = ConversationActionOutput(
                action="resume",
                conversation_id=conv.conversation_id,
                message=msg,
                affected_task_ids=affected,
            ).model_dump()
            self._transition(record, TaskState.COMPLETED, "Resumed task", output=out)
            return

        if resolution.status == "background_enqueue":
            inner_instruction = str(resolution.reason or "").strip()
            if self._task_controller is None:
                err = CommandError(
                    code="SCHEDULER_UNAVAILABLE",
                    message="Background task scheduler is not active.",
                )
                self._transition(
                    record, TaskState.FAILED, "Scheduler unavailable", error=err
                )
                return
            from yashna.automation.scheduler import TaskSubmissionRequest

            bg_snap = self._task_controller.submit_task(
                TaskSubmissionRequest(
                    instruction=inner_instruction,
                    authorized_tab_id=submission.authorized_tab_id,
                    execution_scope="normal",
                    execution_mode="background",
                    priority=5,
                    deadline_ms=submission.deadline_ms,
                    browser_context=submission.browser_context,
                    conversation_id=conv.conversation_id,
                ),
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
            msg = f"Queued background task {bg_snap['task_id']} for '{inner_instruction}'."
            out = ConversationActionOutput(
                action="list_tasks",
                conversation_id=conv.conversation_id,
                message=msg,
                affected_task_ids=[str(bg_snap["task_id"])],
                tasks=[bg_snap],
            ).model_dump()
            self._transition(
                record, TaskState.COMPLETED, "Queued background task", output=out
            )
            return

    @staticmethod
    def _parse_memory_statement(statement: str) -> tuple[MemoryCategory, str, str]:
        stmt = " ".join(statement.split()).strip()
        low = stmt.lower()
        category = MemoryCategory.FACT
        if re.search(
            r"\b(?:prefer|preferred|favorite|favourite|like|response\s+style|short\s+answers|concise\s+answers|detailed\s+answers|programming\s+language)\b",
            low,
        ):
            category = MemoryCategory.PREFERENCE
        elif re.match(r"^(?:always|never|when\s+i|please\s+)\b", low):
            category = MemoryCategory.INSTRUCTION
        val = stmt
        m_pref = re.match(
            r"^(?:that\s+)?(?:i\s+)?(?:prefer|use|like)\s+(.+?)(?:\s+as\s+my\s+.+)?$",
            stmt,
            re.IGNORECASE,
        )
        m_kv = re.match(
            r"^(?:that\s+)?(?:my\s+)?[a-z][a-z0-9\s_-]{2,48}?\s+(?:is(?:\s+at)?|are)\s+(.+)$",
            stmt,
            re.IGNORECASE,
        )
        if m_kv:
            val = m_kv.group(1).strip(" .!")
        elif m_pref:
            val = m_pref.group(1).strip(" .!")
        return category, stmt, val or stmt

    async def _handle_memory_consent_control(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        conv: ConversationSession,
        resolution: PlanResolution,
        session_id: str,
    ) -> None:
        if submission.execution_scope != "normal":
            err = CommandError(
                code="PRIVATE_SCOPE_DENIED",
                message="Personal memory controls are disabled in Private browsing.",
            )
            self._transition(
                record, TaskState.REJECTED, "Private window denied", error=err
            )
            return
        action = resolution.clarification_subject or "disable"
        if action == "disable":
            consent_dict = await self.configure_memory(
                execution_scope="normal", explicit_memory_enabled=False
            )
            msg = (
                "Personal memory disabled. Future capture and retrieval stopped; "
                "existing encrypted memories remain stored until you clear them in Memory Center."
            )
        elif action == "pause":
            cur = self.memory_service.get_consent()
            if not cur.explicit_memory_enabled:
                msg = "Personal memory is currently disabled."
                consent_dict = cur.model_dump()
            else:
                consent_dict = await self.configure_memory(
                    execution_scope="normal", paused=True
                )
                msg = "Personal memory paused. Saved records stay encrypted until resumed or cleared."
        else:
            cur = self.memory_service.get_consent()
            if not cur.explicit_memory_enabled:
                err = CommandError(
                    code="MEMORY_DISABLED",
                    message="Personal memory is disabled. Enable it in Memory Center first.",
                )
                conv.pending_clarification = PendingClarification(
                    command_id=record.command_id,
                    original_instruction=submission.instruction,
                    clarification_kind="memory_disabled",
                    question=err.message,
                    authorized_tab_id=submission.authorized_tab_id,
                )
                self._transition(
                    record,
                    TaskState.REJECTED,
                    "Memory disabled",
                    error=err,
                    clarification=err.message,
                )
                return
            consent_dict = await self.configure_memory(
                execution_scope="normal", paused=False
            )
            msg = "Personal memory resumed."
        conv.add_turn(
            "assistant",
            msg,
            command_id=record.command_id,
            tab_id=submission.authorized_tab_id,
            state=TaskState.COMPLETED.value,
        )
        out = ConversationActionOutput(
            action="memory_consent",
            conversation_id=conv.conversation_id,
            message=msg,
        ).model_dump()
        out["consent"] = consent_dict
        self._transition(
            record, TaskState.COMPLETED, f"Memory consent: {action}", output=out
        )

    async def _resolve_memory_workflow(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        resolution: PlanResolution,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
    ) -> PlanResolution:
        if submission.execution_scope != "normal":
            return PlanResolution(
                status="disallowed",
                error_code="PRIVATE_SCOPE_DENIED",
                reason="Private windows cannot create, read, or modify personal memory.",
            )
        consent = self.memory_service.get_consent()
        if not consent.explicit_memory_enabled:
            return PlanResolution(
                status="ambiguous",
                error_code="MEMORY_DISABLED",
                reason="Memory is currently disabled.",
                clarification=(
                    "Personal memory is disabled by default. Enable explicit personal memory "
                    "in Memory Center before saving or querying memories."
                ),
                clarification_kind="memory_disabled",
            )
        if consent.paused:
            return PlanResolution(
                status="ambiguous",
                error_code="MEMORY_PAUSED",
                reason="Memory is currently paused.",
                clarification=(
                    "Personal memory is currently paused. Say 'Resume memory' or unpause it "
                    "in Memory Center first."
                ),
                clarification_kind="memory_disabled",
            )

        pm = dict(resolution.pending_memory or {})
        action = str(pm.get("action") or "")
        tab_id = submission.authorized_tab_id
        cid = record.command_id
        src = (
            MemorySource.VOICE_COMMAND
            if submission.task_id and str(submission.task_id).startswith("voice")
            else MemorySource.EXPLICIT_USER_COMMAND
        )
        provenance = (
            "Explicit voice command"
            if src == MemorySource.VOICE_COMMAND
            else "Explicit user command"
        )

        if action == "list":
            step = PlanStep(
                step_id="s1",
                capability="memory.list",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                arguments={"limit": 25},
                expected_output="MemoryListOutput",
                requires_approval=False,
                verification_method="memory_consent_and_index",
            )
            plan = ExecutionPlan(
                command_id=cid,
                authorized_tab_id=tab_id,
                execution_scope="normal",
                interpretation="List saved active personal memories",
                source=resolution.source,
                requires_approval=False,
                steps=[step],
            )
            return PlanResolution(status="matched", plan=plan, source=resolution.source)

        if action == "search":
            query_text = str(pm.get("query") or "").strip()
            step = PlanStep(
                step_id="s1",
                capability="memory.search",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                arguments={"query": query_text, "limit": 10},
                expected_output="MemorySearchOutput",
                requires_approval=False,
                verification_method="memory_consent_and_index",
            )
            plan = ExecutionPlan(
                command_id=cid,
                authorized_tab_id=tab_id,
                execution_scope="normal",
                interpretation=f"Search saved personal memory for '{query_text}'",
                source=resolution.source,
                requires_approval=False,
                steps=[step],
            )
            return PlanResolution(status="matched", plan=plan, source=resolution.source)

        if action == "clear":
            listed = self.memory_service.list_records(
                execution_scope="normal", limit=100
            )
            step = PlanStep(
                step_id="s1",
                action_id=f"{cid}:s1",
                capability="memory.clear",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                arguments={
                    "confirm_clear_all": True,
                    "expected_count": listed.total_count,
                    "consent_generation": consent.consent_generation,
                },
                preconditions=[
                    "normal_scope",
                    "explicit_memory_enabled",
                    "explicit_bulk_confirmation",
                ],
                expected_postconditions=["all_records_cleared"],
                verification_method="memory_sqlite_count_zero",
                expected_output="MemoryOperationOutput",
                requires_approval=True,
            )
            plan = ExecutionPlan(
                command_id=cid,
                authorized_tab_id=tab_id,
                execution_scope="normal",
                interpretation="Propose clearing all saved personal memories",
                source=resolution.source,
                requires_approval=True,
                steps=[step],
            )
            return PlanResolution(status="matched", plan=plan, source=resolution.source)

        if action in {"create", "create_site_alias"}:
            site_url = ""
            alias = ""
            if action == "create_site_alias":
                alias = str(pm.get("alias") or "").strip()
                raw_url = str(pm.get("site_url") or "").strip()
                if not raw_url and pm.get("from_active_tab"):
                    meta_res = await self._dispatch_read_preflight(
                        record, "tab.read_metadata", tab_id, session_id, remaining_ms
                    )
                    if meta_res.ok and meta_res.data:
                        raw_url = str(meta_res.data.get("sanitized_url") or "")
                    if not raw_url and submission.browser_context:
                        for t in submission.browser_context.open_tabs:
                            if t.tab_id == tab_id and t.sanitized_url:
                                raw_url = t.sanitized_url
                                break
                if not raw_url or raw_url == "about:blank":
                    return PlanResolution(
                        status="failed",
                        error_code="SITE_ALIAS_URL_REQUIRED",
                        reason="Open an HTTP(S) webpage first or provide the full destination URL to save as a site alias.",
                    )
                try:
                    site_url = sanitize_memory_url(raw_url)
                except (MemoryStorageError, ValueError, TypeError) as exc:
                    return PlanResolution(
                        status="failed",
                        error_code="INVALID_URL",
                        reason=str(exc),
                    )
                cat = MemoryCategory.SITE_ALIAS
                stmt = f"My {alias} is at {site_url}"
                val = site_url
                hint_key = f"site_alias:{alias.lower()}"
                meta = {"alias": alias, "site_url": site_url}
            else:
                stmt = str(pm.get("statement") or "").strip()
                cat, stmt, val = self._parse_memory_statement(stmt)
                hint_key = ""
                meta = {}

            prop_res = self.memory_service.propose(
                operation="create",
                summary=stmt,
                value=val,
                category=cat,
                key=hint_key,
                metadata=meta,
                source=src,
                provenance=provenance,
                execution_scope="normal",
            )
            if not prop_res.ok or prop_res.candidate is None:
                return PlanResolution(
                    status="failed",
                    error_code=prop_res.error_code or "SENSITIVE_MEMORY_REJECTED",
                    reason=prop_res.error_message
                    or "Personal memory proposal was rejected by safety policy.",
                )
            cand = prop_res.candidate
            if cand.duplicate_of_id:
                step = PlanStep(
                    step_id="s1",
                    capability="memory.propose",
                    authorized_tab_id=tab_id,
                    execution_scope="normal",
                    arguments={
                        "operation": "create",
                        "memory_id": cand.duplicate_of_id,
                        "category": cand.category.value,
                        "key": cand.key,
                        "summary": cand.summary,
                        "value": cand.value,
                        "site_url": str(cand.metadata.get("site_url", "")),
                    },
                    expected_output="MemoryOperationOutput",
                    requires_approval=False,
                    verification_method="memory_duplicate_check",
                )
                plan = ExecutionPlan(
                    command_id=cid,
                    authorized_tab_id=tab_id,
                    execution_scope="normal",
                    interpretation=f"Check duplicate memory: '{cand.summary}'",
                    source=resolution.source,
                    requires_approval=False,
                    steps=[step],
                )
                return PlanResolution(
                    status="matched", plan=plan, source=resolution.source
                )

            if cand.conflict_detected and not pm.get("confirmed_conflict"):
                return PlanResolution(
                    status="ambiguous",
                    clarification_kind="memory_conflict_confirm",
                    reason=cand.confirmation_reason
                    or f"Conflicting saved memory exists: '{cand.conflicting_summary}'.",
                    clarification=(
                        f"You already saved '{cand.conflicting_summary}'. "
                        f"Should I update it to '{cand.summary}'?"
                    ),
                    candidates=[
                        {
                            "kind": "memory",
                            "memory_id": cand.conflicting_memory_id or "",
                            "label": cand.conflicting_summary or "",
                        }
                    ],
                    pending_memory={
                        **pm,
                        "action": "create",
                        "statement": stmt,
                        "confirmed_conflict": False,
                    },
                )

            if cand.operation == "update" and cand.memory_id and cand.expected_revision:
                step = PlanStep(
                    step_id="s1",
                    action_id=f"{cid}:s1",
                    capability="memory.update",
                    authorized_tab_id=tab_id,
                    execution_scope="normal",
                    arguments={
                        "memory_id": cand.memory_id,
                        "expected_revision": cand.expected_revision,
                        "category": cand.category.value,
                        "key": cand.key,
                        "summary": cand.summary,
                        "value": cand.value,
                        "site_url": str(cand.metadata.get("site_url", "")),
                        "source": src.value,
                        "consent_generation": cand.consent_generation,
                    },
                    preconditions=[
                        "normal_scope",
                        "explicit_memory_enabled",
                        f"revision:{cand.expected_revision}",
                    ],
                    expected_postconditions=[f"memory_updated:{cand.memory_id}"],
                    verification_method="memory_sqlite_revision",
                    expected_output="MemoryOperationOutput",
                    requires_approval=True,
                )
                plan = ExecutionPlan(
                    command_id=cid,
                    authorized_tab_id=tab_id,
                    execution_scope="normal",
                    interpretation=f"Propose updating saved memory to '{cand.summary}'",
                    source=resolution.source,
                    requires_approval=True,
                    steps=[step],
                )
                return PlanResolution(
                    status="matched", plan=plan, source=resolution.source
                )

            step = PlanStep(
                step_id="s1",
                action_id=f"{cid}:s1",
                capability="memory.create",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                arguments={
                    "key": cand.key,
                    "summary": cand.summary,
                    "value": cand.value,
                    "category": cand.category.value,
                    "site_url": str(cand.metadata.get("site_url", "")),
                    "source": src.value,
                    "provenance": provenance,
                    "retention_days": consent.retention_days,
                    "consent_generation": cand.consent_generation,
                },
                preconditions=["normal_scope", "explicit_memory_enabled"],
                expected_postconditions=["memory_persisted"],
                verification_method="memory_sqlite_persist",
                expected_output="MemoryOperationOutput",
                requires_approval=True,
            )
            plan = ExecutionPlan(
                command_id=cid,
                authorized_tab_id=tab_id,
                execution_scope="normal",
                interpretation=f"Propose saving personal memory: '{cand.summary}'",
                source=resolution.source,
                requires_approval=True,
                steps=[step],
            )
            return PlanResolution(status="matched", plan=plan, source=resolution.source)

        if action == "update":
            topic = str(pm.get("topic") or "").strip()
            new_val = str(pm.get("new_value") or "").strip()
            selected_id = str(pm.get("selected_memory_id") or "").strip()
            all_active = self.memory_service.list_records(
                execution_scope="normal", limit=100
            ).records
            target_rec = None
            if selected_id:
                target_rec = next(
                    (r for r in all_active if r.memory_id == selected_id), None
                )
                if target_rec is None:
                    return PlanResolution(
                        status="failed",
                        error_code="MEMORY_NOT_FOUND",
                        reason="Selected memory item no longer exists.",
                    )
                matches = [target_rec]
            else:
                matches = self.memory_service.match_for_topic(
                    topic, execution_scope="normal"
                )
                if len(matches) > 1:
                    val_slot, _, _ = extract_memory_slot(summary=new_val, value=new_val)
                    slot_matches = [m for m in matches if m.key == val_slot]
                    if len(slot_matches) == 1:
                        matches = slot_matches
                if not matches:
                    val_slot, _, _ = extract_memory_slot(summary=new_val, value=new_val)
                    slot_matches = [m for m in all_active if m.key == val_slot]
                    if slot_matches:
                        matches = slot_matches
            if not matches:
                return PlanResolution(
                    status="failed",
                    error_code="MEMORY_NOT_FOUND",
                    reason=f"No active saved memory matched '{topic}'.",
                )
            if len(matches) > 1:
                opts = ", ".join(
                    f"{i}. {m.summary}" for i, m in enumerate(matches[:6], start=1)
                )
                return PlanResolution(
                    status="ambiguous",
                    clarification_kind="memory_ambiguous_match",
                    reason=f"Found {len(matches)} matching memories.",
                    clarification=f"I found {len(matches)} matching memories. Which one should I update? {opts}",
                    candidates=[
                        {
                            "kind": "memory",
                            "memory_id": m.memory_id,
                            "label": m.summary,
                        }
                        for m in matches[:6]
                    ],
                    pending_memory=pm,
                )
            rec = matches[0]
            upd_meta: dict[str, Any] = dict(rec.metadata)
            upd_site_url = ""
            if rec.category == MemoryCategory.SITE_ALIAS:
                try:
                    upd_site_url = sanitize_memory_url(new_val)
                except (MemoryStorageError, ValueError, TypeError) as exc:
                    return PlanResolution(
                        status="failed", error_code="INVALID_URL", reason=str(exc)
                    )
                alias_lbl = str(upd_meta.get("alias") or rec.key.split(":", 1)[-1])
                upd_meta["site_url"] = upd_site_url
                new_summary = f"My {alias_lbl} is at {upd_site_url}"
                clean_new_val = upd_site_url
            elif rec.key == "preference:programming_language":
                new_summary = f"I prefer {new_val} as my programming language"
                clean_new_val = new_val
            elif rec.key == "preference:response_style":
                new_summary = f"I prefer {new_val}"
                clean_new_val = new_val
            elif ":" in rec.key:
                lbl = rec.key.split(":", 1)[1].replace("_", " ")
                new_summary = f"My {lbl} is {new_val}"
                clean_new_val = new_val
            else:
                new_summary = new_val
                clean_new_val = new_val

            prop_res = self.memory_service.propose(
                operation="update",
                memory_id=rec.memory_id,
                category=rec.category,
                key=rec.key,
                summary=new_summary,
                value=clean_new_val,
                metadata=upd_meta,
                source=src,
                provenance=provenance,
                execution_scope="normal",
            )
            if not prop_res.ok or prop_res.candidate is None:
                return PlanResolution(
                    status="failed",
                    error_code=prop_res.error_code or "SENSITIVE_MEMORY_REJECTED",
                    reason=prop_res.error_message
                    or "Updated memory rejected by safety policy.",
                )
            cand = prop_res.candidate
            step = PlanStep(
                step_id="s1",
                action_id=f"{cid}:s1",
                capability="memory.update",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                arguments={
                    "memory_id": rec.memory_id,
                    "expected_revision": rec.revision,
                    "category": cand.category.value,
                    "key": cand.key,
                    "summary": cand.summary,
                    "value": cand.value,
                    "site_url": upd_site_url,
                    "source": src.value,
                    "consent_generation": cand.consent_generation,
                },
                preconditions=[
                    "normal_scope",
                    "explicit_memory_enabled",
                    f"revision:{rec.revision}",
                ],
                expected_postconditions=[f"memory_updated:{rec.memory_id}"],
                verification_method="memory_sqlite_revision",
                expected_output="MemoryOperationOutput",
                requires_approval=True,
            )
            plan = ExecutionPlan(
                command_id=cid,
                authorized_tab_id=tab_id,
                execution_scope="normal",
                interpretation=f"Propose updating saved memory to '{cand.summary}'",
                source=resolution.source,
                requires_approval=True,
                steps=[step],
            )
            return PlanResolution(status="matched", plan=plan, source=resolution.source)

        if action == "delete":
            topic = str(pm.get("topic") or "").strip()
            selected_id = str(pm.get("selected_memory_id") or "").strip()
            all_active = self.memory_service.list_records(
                execution_scope="normal", limit=100
            ).records
            if selected_id:
                matches = [r for r in all_active if r.memory_id == selected_id]
            else:
                matches = self.memory_service.match_for_topic(
                    topic, execution_scope="normal"
                )
            if not matches:
                return PlanResolution(
                    status="failed",
                    error_code="MEMORY_NOT_FOUND",
                    reason=f"No active saved memory matched '{topic}'.",
                )
            if len(matches) > 1:
                opts = ", ".join(
                    f"{i}. {m.summary}" for i, m in enumerate(matches[:6], start=1)
                )
                return PlanResolution(
                    status="ambiguous",
                    clarification_kind="memory_ambiguous_match",
                    reason=f"Found {len(matches)} matching memories.",
                    clarification=f"I found {len(matches)} matching memories. Which one should I remove? {opts}",
                    candidates=[
                        {
                            "kind": "memory",
                            "memory_id": m.memory_id,
                            "label": m.summary,
                        }
                        for m in matches[:6]
                    ],
                    pending_memory=pm,
                )
            rec = matches[0]
            step = PlanStep(
                step_id="s1",
                action_id=f"{cid}:s1",
                capability="memory.delete",
                authorized_tab_id=tab_id,
                execution_scope="normal",
                arguments={
                    "memory_id": rec.memory_id,
                    "expected_revision": rec.revision,
                    "consent_generation": consent.consent_generation,
                },
                preconditions=[
                    "normal_scope",
                    "explicit_memory_enabled",
                    f"revision:{rec.revision}",
                ],
                expected_postconditions=[f"memory_deleted:{rec.memory_id}"],
                verification_method="memory_sqlite_delete",
                expected_output="MemoryOperationOutput",
                requires_approval=True,
            )
            plan = ExecutionPlan(
                command_id=cid,
                authorized_tab_id=tab_id,
                execution_scope="normal",
                interpretation=f"Propose deleting saved memory '{rec.summary}'",
                source=resolution.source,
                requires_approval=True,
                steps=[step],
            )
            return PlanResolution(status="matched", plan=plan, source=resolution.source)

        return PlanResolution(
            status="unsupported",
            reason="Unsupported personal memory operation.",
        )

    async def _run_memory_local_step(
        self,
        record: _CommandRecord,
        step: PlanStep,
        tool: ToolDefinition,
        submission: CommandSubmission,
    ) -> dict[str, Any]:
        if submission.execution_scope != "normal":
            raise CommandValidationError(
                "PRIVATE_SCOPE_DENIED",
                "Private windows cannot access personal memory.",
            )
        consent = self.memory_service.get_consent()
        if step.capability == "memory.list":
            res = self.memory_service.list_records(
                execution_scope="normal",
                category=MemoryCategory(step.arguments["category"])
                if step.arguments.get("category")
                else None,
                limit=int(step.arguments.get("limit", 25)),
            )
            if not res.ok:
                raise CommandValidationError(
                    res.error_code or "MEMORY_DISABLED",
                    res.error_message or "Memory is unavailable.",
                )
            items = [
                {
                    "memory_id": r.memory_id,
                    "category": r.category.value,
                    "key": r.key,
                    "summary": r.summary,
                    "value": r.value,
                    "source": r.source.value,
                    "confirmed": r.confirmed,
                    "revision": r.revision,
                    "updated_at": r.updated_at,
                }
                for r in res.records
            ]
            if not items:
                sum_txt = "No personal memories are currently saved."
            else:
                listed_str = "; ".join(it["summary"] for it in items[:8])
                sum_txt = (
                    f"You asked me to remember {len(items)} item(s): {listed_str}."
                )
            return tool.output_model.model_validate(
                {
                    "allowed": True,
                    "consent_generation": res.consent_generation,
                    "total_count": res.total_count,
                    "records": items,
                    "summary": sum_txt,
                }
            ).model_dump()

        if step.capability == "memory.search":
            q = str(step.arguments.get("query") or "")
            sres = self.memory_service.search(
                q,
                execution_scope="normal",
                category=MemoryCategory(step.arguments["category"])
                if step.arguments.get("category")
                else None,
                limit=int(step.arguments.get("limit", 10)),
                confirmed_only=True,
            )
            if not sres.allowed:
                raise CommandValidationError(
                    sres.blocked_reason or "MEMORY_DISABLED",
                    "Memory search is blocked while memory is disabled or paused.",
                )
            items = [it.model_dump() for it in sres.items]
            if not items:
                sum_txt = f"No saved personal memories matched '{q}'."
            else:
                matched_str = "; ".join(it.summary for it in sres.items[:5])
                sum_txt = f"Saved memories matching '{q}': {matched_str}."
            return tool.output_model.model_validate(
                {
                    "allowed": True,
                    "consent_generation": sres.consent_generation,
                    "query": q,
                    "total_matches": sres.total_matches,
                    "items": items,
                    "summary": sum_txt,
                }
            ).model_dump()

        # memory.propose (used when duplicate was detected cleanly)
        dup_id = str(step.arguments.get("memory_id") or "")
        listed = self.memory_service.list_records(execution_scope="normal", limit=100)
        dup_rec = next((r for r in listed.records if r.memory_id == dup_id), None)
        sum_txt = (
            f"That memory is already saved: {dup_rec.summary}"
            if dup_rec
            else f"Duplicate personal memory already exists ({step.arguments.get('summary', '')})."
        )
        return tool.output_model.model_validate(
            {
                "ok": True,
                "operation": "duplicate",
                "memory_id": dup_id or None,
                "revision": dup_rec.revision if dup_rec else None,
                "consent_generation": consent.consent_generation,
                "affected_count": 0,
                "summary": sum_txt,
                "record": dup_rec.model_dump() if dup_rec else None,
                "persisted_in_electron": False,
            }
        ).model_dump()

    async def _wait_if_paused_at_boundary(
        self, record: _CommandRecord, step: PlanStep
    ) -> CommandError | None:
        if record.emergency_generation != self._emergency_generation:
            return CommandError(
                code="EMERGENCY_STOPPED",
                message="Task halted by Emergency Stop.",
            )
        if record.pause_requested:
            record.resume_event.clear()
            record.paused_at_step_id = step.step_id
            self._transition(
                record,
                TaskState.PAUSED,
                f"Paused safely before step {step.step_id}",
            )
            await record.resume_event.wait()
            if record.emergency_generation != self._emergency_generation:
                return CommandError(
                    code="EMERGENCY_STOPPED",
                    message="Paused task invalidated by Emergency Stop.",
                )
            record.paused_at_step_id = None
            self._transition(
                record, TaskState.RUNNING, f"Resumed at step {step.step_id}"
            )
        return None

    async def _execute_pipeline(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
        *,
        pre_resolution: PlanResolution | None = None,
        allowed_origins: list[str] | None = None,
    ) -> None:
        # 1. Fail-closed policy/session/scope check before routing or local models.
        try:
            self.validator.validate_session_and_scope(
                submission, session_id, expected_session_id
            )
        except CommandValidationError as exc:
            self._transition(
                record,
                TaskState.REJECTED,
                "Policy rejected submission",
                error=CommandError(code=exc.code, message=exc.message),
            )
            return

        if record.emergency_generation != self._emergency_generation:
            err = CommandError(
                code="EMERGENCY_STOPPED",
                message="Task invalidated by Emergency Stop.",
            )
            self._transition(
                record, TaskState.CANCELLED, "Emergency stop active", error=err
            )
            return

        conv = self.conversations.get_or_create(session_id, submission.conversation_id)
        record.conversation_id = conv.conversation_id
        conv.add_turn(
            "user",
            submission.instruction,
            command_id=record.command_id,
            tab_id=submission.authorized_tab_id,
        )

        # 2. Intent recognition & multi-step plan construction.
        self._transition(record, TaskState.ROUTING, "Resolving intent and plan")
        t_plan = time.perf_counter()
        remaining_ms = max(
            100,
            submission.deadline_ms
            - int((time.monotonic() - record.started_mono) * 1000),
        )
        if pre_resolution is not None:
            resolution = pre_resolution
        else:
            async with self.resource_manager.ollama_slot():
                resolution = await self.recognizer.plan(
                    command_id=record.command_id,
                    instruction=submission.instruction,
                    authorized_tab_id=submission.authorized_tab_id,
                    requested_capability=submission.requested_capability,
                    deadline_ms=remaining_ms,
                    conversation=conv,
                    browser_context=submission.browser_context,
                )

        if resolution.status == "needs_link_lookup":
            resolution = await self._resolve_link_lookup(
                record, submission, resolution, conv, session_id, remaining_ms
            )
        elif resolution.status == "needs_page_inspection":
            resolution = await self._resolve_page_inspection(
                record, submission, resolution, conv, session_id, remaining_ms
            )
        elif resolution.status == "needs_whatsapp_workflow":
            resolution, submission = await self._resolve_whatsapp_workflow(
                record, submission, resolution, conv, session_id, remaining_ms
            )
        elif resolution.status == "needs_memory_workflow":
            resolution = await self._resolve_memory_workflow(
                record, submission, resolution, conv, session_id, remaining_ms
            )
        record.planning_ms = max(0, int((time.perf_counter() - t_plan) * 1000))

        record.intent_source = resolution.source
        record.model_name = resolution.model_name
        record.model_latency_ms = resolution.model_latency_ms
        if resolution.memory_context_used:
            record.memory_context_used = list(resolution.memory_context_used)

        if resolution.status == "memory_consent_control":
            await self._handle_memory_consent_control(
                record, submission, conv, resolution, session_id
            )
            return

        if resolution.status in {
            "list_tasks",
            "pause_task",
            "resume_task",
            "background_enqueue",
        }:
            await self._handle_task_control_resolution(
                record, submission, conv, resolution, session_id, expected_session_id
            )
            return

        if allowed_origins and record.target_origin:
            norm_o = record.target_origin.rstrip("/").lower()
            if not any(
                norm_o == p.rstrip("/").rstrip("*").rstrip(":").lower()
                or norm_o.startswith(p.rstrip("*").lower())
                for p in allowed_origins
            ):
                err = CommandError(
                    code="ORIGIN_MISMATCH",
                    message=f"Active page origin '{record.target_origin}' does not match workflow origin allowlist.",
                )
                self._transition(
                    record, TaskState.REJECTED, "Workflow origin mismatch", error=err
                )
                return

        if resolution.status == "conversation_reset":
            fresh = self.conversations.reset(session_id, conv.conversation_id)
            record.conversation_id = fresh.conversation_id
            out = ConversationActionOutput(
                conversation_id=fresh.conversation_id,
                message=resolution.reason or "Conversational context cleared.",
            ).model_dump()
            self._transition(
                record,
                TaskState.COMPLETED,
                "Conversation reset",
                output=out,
            )
            return

        if resolution.status == "cancel_active":
            conv.pending_clarification = None
            cancelled_ids: list[str] = []
            for other_id, other in list(self._records.items()):
                if (
                    other_id != record.command_id
                    and other.session_id == record.session_id
                    and other.state not in TERMINAL_TASK_STATES
                ):
                    await self.cancel(other_id)
                    cancelled_ids.append(other_id)
            msg = (
                f"Cancelled {len(cancelled_ids)} active task(s)."
                if cancelled_ids
                else "No active task was running; pending clarification cleared."
            )
            conv.add_turn(
                "assistant",
                msg,
                command_id=record.command_id,
                tab_id=submission.authorized_tab_id,
                state=TaskState.COMPLETED.value,
            )
            out = ConversationActionOutput(
                action="cancel",
                conversation_id=conv.conversation_id,
                message=msg,
                cancelled_command_ids=cancelled_ids,
            ).model_dump()
            self._transition(
                record,
                TaskState.COMPLETED,
                "Active task cancelled",
                output=out,
            )
            return

        if resolution.status != "matched" or resolution.plan is None:
            if resolution.status == "failed":
                err = CommandError(
                    code=resolution.error_code or "COMMAND_FAILED",
                    message=resolution.reason or "Command could not be completed.",
                )
                conv.add_turn(
                    "assistant",
                    err.message,
                    command_id=record.command_id,
                    tab_id=submission.authorized_tab_id,
                    state=TaskState.FAILED.value,
                )
                self._transition(
                    record,
                    TaskState.FAILED,
                    "Workflow failed closed",
                    error=err,
                    clarification=resolution.clarification,
                )
                return
            code = (
                resolution.error_code
                or {
                    "disallowed": "CAPABILITY_NOT_ALLOWED",
                    "ambiguous": "AMBIGUOUS_INTENT",
                    "unsupported": "UNSUPPORTED_INTENT",
                }[resolution.status]
            )
            if resolution.status == "ambiguous":
                pending_actions_raw = [
                    item
                    for item in resolution.raw_steps
                    if isinstance(item, dict) and "__ambiguous_idx" not in item
                ]
                ambiguous_idx = next(
                    (
                        int(item["__ambiguous_idx"])
                        for item in resolution.raw_steps
                        if isinstance(item, dict) and "__ambiguous_idx" in item
                    ),
                    0,
                )
                conv.pending_clarification = PendingClarification(
                    command_id=record.command_id,
                    original_instruction=submission.instruction,
                    clarification_kind=resolution.clarification_kind,
                    question=resolution.clarification or resolution.reason,
                    authorized_tab_id=submission.authorized_tab_id,
                    intended_capability=resolution.intended_capability,
                    open_in_new_tab=resolution.open_in_new_tab,
                    subject=resolution.clarification_subject,
                    candidates=list(resolution.candidates),
                    document_revision=(
                        submission.browser_context.doc_revision
                        if submission.browser_context
                        else 0
                    ),
                    page_url=conv.last_url,
                    pending_page_actions=pending_actions_raw,
                    ambiguous_action_index=ambiguous_idx,
                    pending_messaging=dict(resolution.pending_messaging),
                    pending_memory=dict(resolution.pending_memory),
                )
            elif resolution.status == "disallowed":
                conv.pending_clarification = None

            conv.add_turn(
                "assistant",
                resolution.clarification or resolution.reason,
                command_id=record.command_id,
                tab_id=submission.authorized_tab_id,
                state=TaskState.REJECTED.value,
            )
            self._transition(
                record,
                TaskState.REJECTED,
                "Intent rejected",
                error=CommandError(
                    code=code,
                    message=resolution.reason or "Command could not be routed.",
                ),
                clarification=resolution.clarification,
            )
            return

        conv.pending_clarification = None
        plan = resolution.plan

        # Preflight target/revision checks for user-action steps before plan validation.
        preflight_meta: dict[str, Any] | None = None
        if any(s.requires_approval for s in plan.steps):
            preflight_err, plan, preflight_meta = await self._preflight_action_plan(
                record, submission, plan, conv, session_id, remaining_ms
            )
            if preflight_err is not None:
                conv.add_turn(
                    "assistant",
                    preflight_err.message,
                    command_id=record.command_id,
                    tab_id=submission.authorized_tab_id,
                    state=TaskState.FAILED.value,
                )
                self._transition(
                    record,
                    TaskState.FAILED,
                    "Action preflight failed",
                    error=preflight_err,
                )
                return

        record.interpretation = plan.interpretation
        record.plan = plan
        record.steps = [
            PlanStepResult(
                step_id=s.step_id,
                action_id=s.action_id,
                capability=s.capability,
                depends_on=list(s.depends_on),
                target_element_id=s.target_element_id,
                target_origin=s.target_origin,
                expected_doc_revision=s.expected_doc_revision,
                preconditions=list(s.preconditions),
                expected_postconditions=list(s.expected_postconditions),
                verification_method=s.verification_method,
                expected_output=s.expected_output,
                requires_approval=s.requires_approval,
                state=TaskState.PENDING,
                outcome_status="pending",
            )
            for s in plan.steps
        ]
        record.capability = (
            plan.steps[0].capability
            if len(plan.steps) == 1
            else plan.steps[-1].capability
        )

        # 3. Validate complete execution plan BEFORE executing any step.
        self._transition(record, TaskState.VALIDATING, "Validating multi-step plan")
        try:
            tools = self.validator.validate_plan(
                submission=submission,
                plan=plan,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
        except CommandValidationError as exc:
            err = CommandError(code=exc.code, message=exc.message)
            self._mark_incomplete_steps(record, TaskState.REJECTED, err)
            self._transition(
                record,
                TaskState.REJECTED,
                "Plan validation rejected command",
                error=err,
            )
            return

        # 4. Execute validated steps sequentially, gating user-action steps on single-use approval.
        self._transition(record, TaskState.EXECUTING, "Executing validated plan")
        step_outputs: dict[str, dict[str, Any]] = {}
        approval_steps = [s for s in plan.steps if s.requires_approval]
        shared_approval_token: dict[str, Any] | None = None
        final_approval_step_id = approval_steps[-1].step_id if approval_steps else None
        active_origin = next(
            (s.target_origin for s in plan.steps if s.target_origin), ""
        )
        active_adapter = self.adapters.resolve(active_origin, conv.last_title)

        for idx, (step, tool) in enumerate(zip(plan.steps, tools, strict=True)):
            pause_err = await self._wait_if_paused_at_boundary(record, step)
            if pause_err is not None:
                term_st = (
                    TaskState.CANCELLED
                    if pause_err.code == "EMERGENCY_STOPPED"
                    else TaskState.FAILED
                )
                self._mark_incomplete_steps(record, term_st, pause_err)
                self._transition(
                    record, term_st, "Task halted at step boundary", error=pause_err
                )
                return

            try:
                self.validator.validate_session_and_scope(
                    submission, session_id, expected_session_id
                )
            except CommandValidationError as exc:
                err = CommandError(code=exc.code, message=exc.message)
                self._mark_incomplete_steps(record, TaskState.REJECTED, err)
                self._transition(
                    record, TaskState.REJECTED, "Revalidation failed", error=err
                )
                return

            if step.authorized_tab_id != submission.authorized_tab_id:
                err = CommandError(
                    code="UNAUTHORIZED_TAB",
                    message="Step tab target mismatch.",
                )
                self._mark_incomplete_steps(record, TaskState.REJECTED, err)
                self._transition(record, TaskState.REJECTED, "Tab mismatch", error=err)
                return

            remaining_ms = submission.deadline_ms - int(
                (time.monotonic() - record.started_mono) * 1000
            )
            if remaining_ms < 50:
                raise TimeoutError

            step_approval_token: dict[str, Any] | None = None
            if tool.requires_approval:
                if shared_approval_token is None:
                    (
                        gate_err,
                        shared_approval_token,
                    ) = await self._request_and_revalidate_approval(
                        record=record,
                        idx=idx,
                        step=step,
                        all_approval_steps=approval_steps,
                        submission=submission,
                        conv=conv,
                        session_id=session_id,
                        remaining_ms=remaining_ms,
                        initial_meta=preflight_meta,
                    )
                    if gate_err is not None:
                        if (
                            gate_err.code == "CANCELLED"
                            or record.state == TaskState.CANCELLED
                        ):
                            self._mark_incomplete_steps(
                                record, TaskState.CANCELLED, gate_err
                            )
                            if record.state != TaskState.CANCELLED:
                                self._transition(
                                    record,
                                    TaskState.CANCELLED,
                                    "Command cancelled",
                                    error=gate_err,
                                )
                            return
                        term_state = (
                            TaskState.TIMED_OUT
                            if gate_err.code == "APPROVAL_EXPIRED"
                            else TaskState.REJECTED
                        )
                        step_state = term_state
                        self._update_step(
                            record,
                            idx,
                            step_state,
                            error=gate_err,
                            outcome_status="failed",
                            emit=False,
                        )
                        self._mark_incomplete_steps(record, step_state, gate_err)
                        conv.add_turn(
                            "assistant",
                            gate_err.message,
                            command_id=record.command_id,
                            capability=step.capability,
                            tab_id=submission.authorized_tab_id,
                            state=term_state.value,
                        )
                        self._transition(
                            record,
                            term_state,
                            "Approval gate closed action",
                            error=gate_err,
                        )
                        return
                step_approval_token = {
                    **shared_approval_token,
                    "step_id": step.step_id,
                    "action_id": step.action_id,
                    "target_element_id": step.target_element_id,
                    "target_origin": step.target_origin,
                    "expected_doc_revision": step.expected_doc_revision,
                }

            remaining_ms = submission.deadline_ms - int(
                (time.monotonic() - record.started_mono) * 1000
            )
            if remaining_ms < 50:
                raise TimeoutError

            step_start = time.monotonic()
            step_verif: ActionVerificationReport | None = None
            if tool.requires_broker:
                action = self._build_action(
                    command_id=plan.command_id,
                    step=step,
                    session_id=session_id,
                    remaining_ms=remaining_ms,
                    approval_token=step_approval_token,
                )
                async with self.resource_manager.tab_guard(
                    step.authorized_tab_id, exclusive=tool.requires_approval
                ):
                    if not tool.requires_approval:
                        async with self.resource_manager.readonly_slot():
                            self._update_step(
                                record, idx, TaskState.EXECUTING, pending_action=action
                            )
                            broker_result = await self.dispatcher.dispatch(
                                action, timeout_seconds=remaining_ms / 1000.0
                            )
                    elif step.capability == "whatsapp.send_message":
                        chat_id = str(step.arguments.get("verified_chat_id", ""))
                        msg_text = str(step.arguments.get("exact_message_text", ""))
                        dedup_key = self._message_dedup_key(
                            session_id, chat_id, msg_text
                        )
                        async with self.resource_manager.tab_guard(
                            f"wa_chat:{chat_id}", exclusive=True
                        ):
                            record.dispatched_side_effect = True
                            record.dispatch_stage = "DISPATCHING"
                            self._update_step(
                                record, idx, TaskState.EXECUTING, pending_action=action
                            )
                            try:
                                broker_result = await self.dispatcher.dispatch(
                                    action, timeout_seconds=remaining_ms / 1000.0
                                )
                            finally:
                                self._in_flight_message_keys.discard(dedup_key)
                                self._recent_message_keys[dedup_key] = time.monotonic()
                            record.dispatch_stage = "VERIFYING"
                            self._emit(record)
                    else:
                        record.dispatched_side_effect = True
                        self._update_step(
                            record, idx, TaskState.EXECUTING, pending_action=action
                        )
                        broker_result = await self.dispatcher.dispatch(
                            action, timeout_seconds=remaining_ms / 1000.0
                        )
                        record.dispatched_side_effect = False
                step_dur = max(0, int((time.monotonic() - step_start) * 1000))
                record.exec_ms += step_dur
                if not broker_result.ok:
                    is_uncertain = broker_result.error_code in {
                        "UNCERTAIN_OUTCOME",
                        "UNCERTAIN_SEND_OUTCOME",
                    }
                    term_st = TaskState.UNCERTAIN if is_uncertain else TaskState.FAILED
                    if step.capability == "whatsapp.send_message":
                        record.dispatch_stage = (
                            "UNCERTAIN" if is_uncertain else "FAILED"
                        )
                        record.recoverable = False
                    else:
                        record.dispatched_side_effect = is_uncertain
                    err = CommandError(
                        code=broker_result.error_code or "BROKER_ERROR",
                        message=broker_result.error_message
                        or "Browser tab action could not be completed.",
                    )
                    step_verif = ActionVerificationReport(
                        method=step.verification_method,
                        preconditions_met=not is_uncertain,
                        postconditions_met=False,
                        verified=False,
                        uncertain=is_uncertain,
                        detail=err.message,
                        verify_latency_ms=0,
                    )
                    self._update_step(
                        record,
                        idx,
                        term_st,
                        duration_ms=step_dur,
                        error=err,
                        outcome_status="uncertain" if is_uncertain else "failed",
                        verification=step_verif,
                    )
                    self._mark_incomplete_steps(record, term_st, err)
                    conv.add_turn(
                        "assistant",
                        err.message,
                        command_id=record.command_id,
                        capability=step.capability,
                        tab_id=submission.authorized_tab_id,
                        state=term_st.value,
                    )
                    self._transition(
                        record,
                        term_st,
                        f"Step {step.step_id} {'uncertain' if is_uncertain else 'failed'}",
                        error=err,
                    )
                    return

                try:
                    validated = tool.output_model.model_validate(
                        broker_result.data or {}
                    ).model_dump()
                except ValidationError:
                    err = CommandError(
                        code="INVALID_BROKER_OUTPUT",
                        message="Tab action output failed schema validation.",
                    )
                    self._update_step(
                        record,
                        idx,
                        TaskState.FAILED,
                        duration_ms=step_dur,
                        error=err,
                        outcome_status="failed",
                    )
                    self._mark_incomplete_steps(record, TaskState.FAILED, err)
                    self._transition(
                        record, TaskState.FAILED, "Output validation failed", error=err
                    )
                    return

                t_ver = time.perf_counter()
                if step.capability.startswith("memory."):
                    m_op = step.capability.split(".", 1)[1]
                    if not validated.get("persisted_in_electron"):
                        if m_op == "create":
                            op_res = self.memory_service.create(
                                key=str(step.arguments.get("key") or ""),
                                summary=str(step.arguments.get("summary") or ""),
                                value=str(step.arguments.get("value") or ""),
                                category=MemoryCategory(
                                    str(step.arguments.get("category") or "preference")
                                ),
                                metadata=(
                                    {"site_url": str(step.arguments.get("site_url"))}
                                    if step.arguments.get("site_url")
                                    else None
                                ),
                                source=MemorySource(
                                    str(
                                        step.arguments.get("source")
                                        or "explicit_user_command"
                                    )
                                ),
                                provenance=str(
                                    step.arguments.get("provenance")
                                    or "Explicit user confirmation"
                                ),
                                retention_days=int(
                                    step.arguments.get("retention_days") or 90
                                ),
                                execution_scope="normal",
                                expected_consent_generation=step.arguments.get(
                                    "consent_generation"
                                ),
                            )
                            sum_txt = (
                                f"I've saved your preference: {op_res.record.summary}"
                                if op_res.record
                                else "Saved personal memory."
                            )
                        elif m_op == "update":
                            op_res = self.memory_service.update(
                                str(step.arguments.get("memory_id") or ""),
                                summary=str(step.arguments.get("summary") or ""),
                                value=str(step.arguments.get("value") or ""),
                                category=(
                                    MemoryCategory(str(step.arguments["category"]))
                                    if step.arguments.get("category")
                                    else None
                                ),
                                key=str(step.arguments.get("key") or "") or None,
                                metadata=(
                                    {"site_url": str(step.arguments.get("site_url"))}
                                    if step.arguments.get("site_url")
                                    else None
                                ),
                                expected_revision=int(
                                    step.arguments.get("expected_revision") or 1
                                ),
                                source=MemorySource(
                                    str(
                                        step.arguments.get("source")
                                        or "explicit_user_command"
                                    )
                                ),
                                execution_scope="normal",
                                expected_consent_generation=step.arguments.get(
                                    "consent_generation"
                                ),
                            )
                            sum_txt = (
                                f"Updated saved memory to: {op_res.record.summary}"
                                if op_res.record
                                else "Updated personal memory."
                            )
                        elif m_op == "delete":
                            del_id = str(step.arguments.get("memory_id") or "")
                            listed_prev = self.memory_service.list_records(
                                execution_scope="normal", limit=200
                            ).records
                            prev_rec = next(
                                (r for r in listed_prev if r.memory_id == del_id), None
                            )
                            exp_rev = step.arguments.get("expected_revision")
                            if (
                                prev_rec is not None
                                and exp_rev is not None
                                and prev_rec.revision != int(exp_rev)
                            ):
                                op_res = self.memory_service.update(
                                    del_id,
                                    expected_revision=int(exp_rev),
                                    execution_scope="normal",
                                )
                            else:
                                op_res = self.memory_service.delete(
                                    del_id, execution_scope="normal"
                                )
                            sum_txt = "Deleted the selected saved memory."
                        else:
                            op_res = self.memory_service.clear_all(
                                execution_scope="normal"
                            )
                            sum_txt = f"Cleared {op_res.affected_count} saved personal memory item(s)."
                        if not op_res.ok:
                            step_dur = max(
                                0, int((time.monotonic() - step_start) * 1000)
                            )
                            err = CommandError(
                                code=op_res.error_code or "MEMORY_OPERATION_FAILED",
                                message=op_res.error_message
                                or "Personal memory operation failed.",
                            )
                            self._update_step(
                                record,
                                idx,
                                TaskState.FAILED,
                                duration_ms=step_dur,
                                error=err,
                                outcome_status="failed",
                            )
                            self._mark_incomplete_steps(record, TaskState.FAILED, err)
                            self._transition(
                                record,
                                TaskState.FAILED,
                                "Memory operation failed",
                                error=err,
                            )
                            return
                        validated = tool.output_model.model_validate(
                            {
                                "ok": True,
                                "operation": m_op,
                                "memory_id": op_res.memory_id,
                                "revision": op_res.record.revision
                                if op_res.record
                                else None,
                                "consent_generation": op_res.consent_generation,
                                "affected_count": op_res.affected_count,
                                "summary": sum_txt,
                                "record": op_res.record.model_dump()
                                if op_res.record
                                else None,
                                "persisted_in_electron": False,
                            }
                        ).model_dump()
                    else:
                        self.memory_service.apply_broker_mutation(validated)

                    active_after = self.memory_service.list_records(
                        execution_scope="normal", limit=200
                    ).records
                    rec_id = str(validated.get("memory_id") or "")
                    if m_op in {"create", "update"}:
                        found = next(
                            (r for r in active_after if r.memory_id == rec_id), None
                        )
                        v_ok = bool(validated.get("ok")) and found is not None
                        v_det = (
                            f"Verified encrypted persistence ({found.summary})."
                            if found is not None
                            else "Persisted memory record could not be verified."
                        )
                    elif m_op == "delete":
                        still_there = any(r.memory_id == rec_id for r in active_after)
                        v_ok = bool(validated.get("ok")) and not still_there
                        v_det = (
                            "Verified record deletion across storage and retrieval index."
                            if v_ok
                            else "Deleted record remained active in index."
                        )
                    else:
                        v_ok = bool(validated.get("ok")) and len(active_after) == 0
                        v_det = (
                            "Verified all saved personal memories cleared."
                            if v_ok
                            else "Saved memories remained active after clear."
                        )
                    from yashna.adapters.base import AdapterVerificationResult

                    v_res = AdapterVerificationResult(
                        status="verified" if v_ok else "failed",
                        verified=v_ok,
                        uncertain=False,
                        observed_detail=v_det,
                    )
                elif step.capability == "whatsapp.send_message":
                    v_res = self.adapters.whatsapp.verify_message_send(
                        broker_data=validated,
                        expected_chat_id=str(
                            step.arguments.get("verified_chat_id", "")
                        ),
                        expected_recipient_name=str(
                            step.arguments.get("verified_recipient_name", "")
                        ),
                        expected_message_text=str(
                            step.arguments.get("exact_message_text", "")
                        ),
                        pre_doc_revision=int(
                            step.arguments.get("document_revision", 0)
                        ),
                        pre_conv_revision=str(
                            step.arguments.get("conversation_revision", "")
                        ),
                    )
                else:
                    v_res = active_adapter.verify_action(
                        step.capability,
                        broker_data=validated,
                        before_doc_revision=step.expected_doc_revision,
                    )
                ver_ms = max(0, int((time.perf_counter() - t_ver) * 1000))
                record.verify_ms += ver_ms
                step_verif = ActionVerificationReport(
                    method=step.verification_method,
                    preconditions_met=True,
                    postconditions_met=v_res.verified,
                    verified=v_res.verified,
                    uncertain=v_res.uncertain,
                    detail=v_res.observed_detail[:256],
                    verify_latency_ms=ver_ms,
                )
                if v_res.uncertain or not v_res.verified:
                    term_st = (
                        TaskState.UNCERTAIN if v_res.uncertain else TaskState.FAILED
                    )
                    if step.capability == "whatsapp.send_message":
                        record.dispatch_stage = (
                            "UNCERTAIN" if v_res.uncertain else "FAILED"
                        )
                        record.recoverable = False
                    err = CommandError(
                        code="UNCERTAIN_OUTCOME"
                        if v_res.uncertain
                        else "POSTCONDITION_FAILED",
                        message=v_res.observed_detail
                        or "Expected webpage outcome could not be verified.",
                    )
                    self._update_step(
                        record,
                        idx,
                        term_st,
                        duration_ms=step_dur,
                        output=validated,
                        error=err,
                        outcome_status="uncertain" if v_res.uncertain else "failed",
                        verification=step_verif,
                    )
                    self._mark_incomplete_steps(record, term_st, err)
                    conv.add_turn(
                        "assistant",
                        err.message,
                        command_id=record.command_id,
                        capability=step.capability,
                        tab_id=submission.authorized_tab_id,
                        state=term_st.value,
                    )
                    self._transition(
                        record,
                        term_st,
                        f"Verification stopped step {step.step_id}",
                        error=err,
                        output=validated,
                    )
                    return

                if (
                    record.proposal is not None
                    and tool.requires_approval
                    and step.step_id == final_approval_step_id
                ):
                    entry = self._approvals.get(record.proposal.proposal_id)
                    if entry is not None:
                        entry.proposal = entry.proposal.model_copy(
                            update={"status": "consumed"}
                        )
                        record.proposal = entry.proposal
                        if entry.message_proposal is not None:
                            entry.message_proposal = entry.message_proposal.model_copy(
                                update={"status": "consumed"}
                            )
                            record.message_proposal = entry.message_proposal
                            record.dispatch_stage = "SENT"
                        if entry.memory_proposal is not None:
                            entry.memory_proposal = entry.memory_proposal.model_copy(
                                update={"status": "consumed"}
                            )
                            record.memory_proposal = entry.memory_proposal
            else:
                if step.capability in {
                    "memory.list",
                    "memory.search",
                    "memory.propose",
                }:
                    self._update_step(record, idx, TaskState.EXECUTING)
                    try:
                        validated = await self._run_memory_local_step(
                            record, step, tool, submission
                        )
                    except CommandValidationError as exc:
                        step_dur = max(0, int((time.monotonic() - step_start) * 1000))
                        err = CommandError(code=exc.code, message=exc.message)
                        self._update_step(
                            record,
                            idx,
                            TaskState.FAILED,
                            duration_ms=step_dur,
                            error=err,
                            outcome_status="failed",
                        )
                        self._mark_incomplete_steps(record, TaskState.FAILED, err)
                        self._transition(
                            record,
                            TaskState.FAILED,
                            "Memory read failed",
                            error=err,
                        )
                        return
                    step_dur = max(0, int((time.monotonic() - step_start) * 1000))
                else:
                    recheck_res = await self._dispatch_read_preflight(
                        record,
                        "tab.read_metadata",
                        step.authorized_tab_id,
                        session_id,
                        remaining_ms,
                    )
                    if not recheck_res.ok:
                        step_dur = max(0, int((time.monotonic() - step_start) * 1000))
                        err = CommandError(
                            code=recheck_res.error_code or "TAB_UNAVAILABLE",
                            message=recheck_res.error_message
                            or "Authorized tab is no longer available.",
                        )
                        self._update_step(
                            record,
                            idx,
                            TaskState.FAILED,
                            duration_ms=step_dur,
                            error=err,
                        )
                        self._mark_incomplete_steps(record, TaskState.FAILED, err)
                        self._transition(
                            record,
                            TaskState.FAILED,
                            "Tab revalidation failed",
                            error=err,
                        )
                        return

                    validated = await self._run_summarize_step(
                        record, step, tool, step_outputs, remaining_ms
                    )
                    step_dur = max(0, int((time.monotonic() - step_start) * 1000))

            self._update_conversation_after_step(conv, step.capability, validated)
            if (
                isinstance(validated.get("sanitized_url"), str)
                and validated["sanitized_url"]
            ):
                record.target_url = str(validated["sanitized_url"])
                record.target_origin = "/".join(record.target_url.split("/")[:3])
            elif (
                isinstance(validated.get("sanitized_final_url"), str)
                and validated["sanitized_final_url"]
            ):
                record.target_url = str(validated["sanitized_final_url"])
                record.target_origin = "/".join(record.target_url.split("/")[:3])
            if isinstance(validated.get("title"), str) and validated["title"]:
                record.target_title = str(validated["title"])
            step_outputs[step.step_id] = validated
            self._update_step(
                record,
                idx,
                TaskState.COMPLETED,
                duration_ms=step_dur,
                output=validated,
                outcome_status="verified",
                verification=step_verif
                or ActionVerificationReport(
                    method=step.verification_method,
                    preconditions_met=True,
                    postconditions_met=True,
                    verified=True,
                    uncertain=False,
                    detail=f"Completed {step.capability}.",
                    verify_latency_ms=0,
                ),
                pending_action=None,
            )

        final_output: dict[str, Any]
        if len(plan.steps) == 1:
            final_output = step_outputs[plan.steps[0].step_id]
        else:
            last_step = plan.steps[-1]
            final_output = {
                **step_outputs[last_step.step_id],
                "step_outputs": step_outputs,
            }

        self._transition(
            record,
            TaskState.COMPLETED,
            "Command completed",
            output=final_output,
        )

    async def _preflight_action_plan(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        plan: ExecutionPlan,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
    ) -> tuple[CommandError | None, ExecutionPlan, dict[str, Any] | None]:
        memory_only = all(
            s.capability.startswith("memory.")
            for s in plan.steps
            if s.requires_approval
        )
        if memory_only:
            meta: dict[str, Any] = {
                "doc_revision": 0,
                "sanitized_url": conv.last_url or "",
                "title": "Personal Memory",
            }
        else:
            meta_res = await self._dispatch_read_preflight(
                record,
                "tab.read_metadata",
                submission.authorized_tab_id,
                session_id,
                remaining_ms,
            )
            if not meta_res.ok:
                return (
                    CommandError(
                        code=meta_res.error_code or "TAB_UNAVAILABLE",
                        message=meta_res.error_message
                        or "Authorized tab is unavailable.",
                    ),
                    plan,
                    None,
                )
            meta = meta_res.data or {}
        doc_rev = int(meta.get("doc_revision", 0))
        page_url = str(meta.get("sanitized_url", ""))
        updated_steps: list[PlanStep] = []

        for step in plan.steps:
            if not step.requires_approval:
                updated_steps.append(step)
                continue
            args = dict(step.arguments)
            if step.capability == "tab.go_back":
                if not meta.get("can_go_back") or not meta.get("back_url"):
                    return (
                        CommandError(
                            code="NAVIGATION_UNAVAILABLE",
                            message="Cannot go back: no verified HTTP(S) previous page exists in this tab's history.",
                        ),
                        plan,
                        None,
                    )
                args = {
                    "expected_url": str(meta["back_url"]),
                    "document_revision": doc_rev,
                }
            elif step.capability == "tab.go_forward":
                if not meta.get("can_go_forward") or not meta.get("forward_url"):
                    return (
                        CommandError(
                            code="NAVIGATION_UNAVAILABLE",
                            message="Cannot go forward: no verified HTTP(S) forward page exists in this tab's history.",
                        ),
                        plan,
                        None,
                    )
                args = {
                    "expected_url": str(meta["forward_url"]),
                    "document_revision": doc_rev,
                }
            elif step.capability == "tab.activate_link":
                link_url = str(args.get("link_url", ""))
                links_res = await self._dispatch_read_preflight(
                    record,
                    "tab.read_headings_links",
                    submission.authorized_tab_id,
                    session_id,
                    remaining_ms,
                )
                if not links_res.ok:
                    return (
                        CommandError(
                            code=links_res.error_code or "TAB_UNAVAILABLE",
                            message="Could not verify visible links on this page.",
                        ),
                        plan,
                        None,
                    )
                raw_links = (links_res.data or {}).get("links") or []
                visible_urls = {
                    str(item.get("sanitized_url", ""))
                    for item in raw_links
                    if isinstance(item, dict)
                }
                try:
                    sanitized_target = sanitize_http_url(link_url, allow_blank=False)
                except (ValueError, TypeError):
                    sanitized_target = ""
                if not sanitized_target or sanitized_target not in visible_urls:
                    return (
                        CommandError(
                            code="LINK_NOT_VISIBLE",
                            message="Proposed link destination is not currently visible on the authorized page.",
                        ),
                        plan,
                        None,
                    )
                conv.last_links = [
                    {
                        "text": str(item.get("text", "")),
                        "sanitized_url": str(item.get("sanitized_url", "")),
                    }
                    for item in raw_links
                    if isinstance(item, dict) and item.get("sanitized_url")
                ]
                args["document_revision"] = doc_rev
                args["source_url"] = page_url
            updated_steps.append(step.model_copy(update={"arguments": args}))

        return (None, plan.model_copy(update={"steps": updated_steps}), meta)

    async def _request_and_revalidate_approval(
        self,
        *,
        record: _CommandRecord,
        idx: int,
        step: PlanStep,
        all_approval_steps: list[PlanStep] | None = None,
        submission: CommandSubmission,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
        initial_meta: dict[str, Any] | None = None,
    ) -> tuple[CommandError | None, dict[str, Any] | None]:
        if initial_meta is not None:
            meta = initial_meta
        elif step.capability.startswith("memory."):
            meta = {
                "doc_revision": 0,
                "sanitized_url": conv.last_url or "",
                "title": "Personal Memory",
            }
        else:
            meta_res = await self._dispatch_read_preflight(
                record,
                "tab.read_metadata",
                step.authorized_tab_id,
                session_id,
                remaining_ms,
            )
            if not meta_res.ok:
                return (
                    CommandError(
                        code=meta_res.error_code or "TAB_UNAVAILABLE",
                        message=meta_res.error_message
                        or "Authorized tab is unavailable.",
                    ),
                    None,
                )
            meta = meta_res.data or {}
        doc_rev = int(meta.get("doc_revision", 0))
        page_url = str(meta.get("sanitized_url", ""))
        tab_title = str(meta.get("title", ""))

        action_steps = all_approval_steps if all_approval_steps else [step]
        action_label, destination, dest_tab_id, expected_effect = _describe_proposal(
            step,
            tab_title=tab_title,
            page_url=page_url,
            browser_context=submission.browser_context,
        )
        approved_steps_list: list[ApprovedActionStepSummary] = []
        if len(action_steps) > 1 or any(
            s.capability.startswith("page.") for s in action_steps
        ):
            step_descriptions: list[str] = []
            for s in action_steps:
                s_lbl, _, _, s_eff = _describe_proposal(
                    s,
                    tab_title=tab_title,
                    page_url=page_url,
                    browser_context=submission.browser_context,
                )
                approved_steps_list.append(
                    ApprovedActionStepSummary(
                        step_id=s.step_id,
                        action_id=s.action_id,
                        capability=s.capability,
                        action_label=s_lbl,
                        target_element_id=s.target_element_id,
                        target_origin=s.target_origin,
                        expected_doc_revision=s.expected_doc_revision,
                        parameters=dict(s.arguments),
                        expected_effect=s_eff,
                        verification_method=s.verification_method,
                    )
                )
                step_descriptions.append(s_eff)
            if len(approved_steps_list) > 1:
                action_label = (
                    f"Execute {len(approved_steps_list)} verified webpage actions"
                )
                expected_effect = " -> ".join(step_descriptions)[:250]

        proposal_id = str(uuid4())
        ttl_ms = max(100, min(remaining_ms, submission.approval_ttl_ms))
        created_at = utc_iso_now()
        expires_at = (datetime.now(UTC) + timedelta(milliseconds=ttl_ms)).isoformat()
        digest = compute_proposal_digest(
            proposal_id=proposal_id,
            command_id=record.command_id,
            step_id=step.step_id,
            capability=step.capability,
            target_tab_id=step.authorized_tab_id,
            destination_tab_id=dest_tab_id,
            destination=destination,
            parameters=step.arguments,
            document_revision=doc_rev,
            page_url=page_url,
            session_id=session_id,
            expires_at=expires_at,
            approved_steps=(
                [s.model_dump() for s in approved_steps_list]
                if approved_steps_list
                else None
            ),
        )
        if step.capability == "whatsapp.send_message":
            ttl_ms = max(100, min(remaining_ms, self.whatsapp_settings.approval_ttl_ms))
            expires_at = (
                datetime.now(UTC) + timedelta(milliseconds=ttl_ms)
            ).isoformat()
            digest = compute_proposal_digest(
                proposal_id=proposal_id,
                command_id=record.command_id,
                step_id=step.step_id,
                capability=step.capability,
                target_tab_id=step.authorized_tab_id,
                destination_tab_id=dest_tab_id,
                destination=destination,
                parameters=step.arguments,
                document_revision=doc_rev,
                page_url=page_url,
                session_id=session_id,
                expires_at=expires_at,
                approved_steps=(
                    [s.model_dump() for s in approved_steps_list]
                    if approved_steps_list
                    else None
                ),
            )
            wa_origin = str(
                step.arguments.get("target_origin")
                or step.arguments.get("origin")
                or step.target_origin
                or (
                    "/".join(page_url.split("/")[:3])
                    if page_url.startswith("http")
                    else ""
                )
            )
            wa_env = self.adapters.whatsapp.classify_environment(wa_origin)
            wa_name = str(step.arguments.get("verified_recipient_name") or "")
            wa_chat_id = str(step.arguments.get("verified_chat_id") or "")
            wa_text = str(step.arguments.get("exact_message_text") or "")
            wa_replace_draft = bool(step.arguments.get("replace_draft", False))
            wa_conv_rev = str(
                step.arguments.get("conversation_revision")
                or f"doc-{doc_rev}-chat-{wa_chat_id}"
            )
            wa_digest = compute_message_proposal_digest(
                proposal_id=proposal_id,
                command_id=record.command_id,
                session_id=session_id,
                authorized_tab_id=step.authorized_tab_id,
                origin=wa_origin,
                environment_mode=wa_env,
                verified_recipient_name=wa_name,
                verified_chat_id=wa_chat_id,
                recipient_kind="individual",
                exact_message_text=wa_text,
                replace_draft=wa_replace_draft,
                document_revision=doc_rev,
                conversation_revision=wa_conv_rev,
                emergency_generation=record.emergency_generation,
                expires_at=expires_at,
            )
            msg_proposal: MessageProposal | None = MessageProposal(
                proposal_id=proposal_id,
                command_id=record.command_id,
                session_id=session_id,
                authorized_tab_id=step.authorized_tab_id,
                origin=wa_origin,
                environment_mode=(
                    "live_whatsapp"
                    if wa_env == "live_whatsapp"
                    else "local_acceptance_fixture"
                ),
                verified_recipient_name=wa_name,
                verified_chat_id=wa_chat_id,
                recipient_kind="individual",
                exact_message_text=wa_text,
                replace_draft=wa_replace_draft,
                document_revision=doc_rev,
                conversation_revision=wa_conv_rev,
                emergency_generation=record.emergency_generation,
                created_at=created_at,
                expires_at=expires_at,
                binding_digest=wa_digest,
            )
            dedup_key = self._message_dedup_key(session_id, wa_chat_id, wa_text)
            record.message_proposal = msg_proposal
            record.dispatch_stage = "AWAITING_APPROVAL"
        else:
            msg_proposal = None
            dedup_key = None

        mem_proposal: MemoryProposal | None = None
        if step.capability.startswith("memory."):
            m_op = step.capability.split(".", 1)[1]
            cur_consent = self.memory_service.get_consent()
            m_cat = MemoryCategory(str(step.arguments.get("category") or "preference"))
            m_id = str(step.arguments.get("memory_id") or "")
            m_key = str(step.arguments.get("key") or "")
            m_sum = str(step.arguments.get("summary") or "")
            m_val = str(step.arguments.get("value") or "")
            if m_op == "delete" and m_id:
                existing_rec = next(
                    (
                        r
                        for r in self.memory_service.list_records(
                            execution_scope="normal", limit=200
                        ).records
                        if r.memory_id == m_id
                    ),
                    None,
                )
                if existing_rec is not None:
                    m_cat = existing_rec.category
                    m_key = existing_rec.key
                    m_sum = existing_rec.summary
                    m_val = existing_rec.value
                    expected_effect = f"Delete saved personal memory: {m_sum}"
            elif m_op == "clear":
                m_sum = f"Clear all {step.arguments.get('expected_count', 0)} saved personal memories"
                m_val = "clear_all"
            m_rev = step.arguments.get("expected_revision")
            m_exp_rev = int(m_rev) if m_rev is not None else None
            m_cgen = int(
                step.arguments.get("consent_generation", cur_consent.consent_generation)
            )
            m_digest = compute_memory_proposal_digest(
                proposal_id=proposal_id,
                command_id=record.command_id,
                session_id=session_id,
                operation=m_op,
                memory_id=m_id,
                category=m_cat.value,
                key=m_key,
                summary=m_sum,
                value=m_val,
                expected_revision=m_exp_rev,
                consent_generation=m_cgen,
                expires_at=expires_at,
            )
            mem_proposal = MemoryProposal(
                proposal_id=proposal_id,
                command_id=record.command_id,
                session_id=session_id,
                operation=m_op,  # type: ignore[arg-type]
                memory_id=m_id,
                category=m_cat,
                key=m_key,
                summary=m_sum,
                value=m_val,
                metadata=(
                    {"site_url": str(step.arguments.get("site_url"))}
                    if step.arguments.get("site_url")
                    else {}
                ),
                expected_revision=m_exp_rev,
                consent_generation=m_cgen,
                source=MemorySource(
                    str(step.arguments.get("source") or "explicit_user_command")
                ),
                provenance=str(
                    step.arguments.get("provenance") or "Explicit user command"
                ),
                conflict_detected=bool(m_op == "update"),
                created_at=created_at,
                expires_at=expires_at,
                binding_digest=m_digest,
            )
            record.memory_proposal = mem_proposal

        proposal = ActionProposal(
            proposal_id=proposal_id,
            command_id=record.command_id,
            step_id=step.step_id,
            capability=step.capability,
            action_label=action_label,
            target_tab_id=step.authorized_tab_id,
            target_tab_title=tab_title,
            target_scope="normal",
            destination=destination,
            destination_tab_id=dest_tab_id,
            expected_effect=expected_effect,
            parameters=dict(step.arguments),
            approved_steps=approved_steps_list,
            document_revision=doc_rev,
            page_url=page_url,
            session_id=session_id,
            binding_digest=digest,
            created_at=created_at,
            expires_at=expires_at,
        )
        entry = _ApprovalEntry(
            proposal=proposal,
            expires_mono=time.monotonic() + (ttl_ms / 1000.0),
            session_id=session_id,
            message_proposal=msg_proposal,
            memory_proposal=mem_proposal,
            dedup_key=dedup_key,
        )
        self._approvals[proposal_id] = entry

        record.steps[idx] = record.steps[idx].model_copy(
            update={"state": TaskState.AWAITING_APPROVAL}
        )
        self._transition(
            record,
            TaskState.AWAITING_APPROVAL,
            f"Awaiting user confirmation for {step.capability}",
            proposal=proposal,
        )
        conv.add_turn(
            "assistant",
            expected_effect,
            command_id=record.command_id,
            capability=step.capability,
            tab_id=step.authorized_tab_id,
            url=destination if destination.startswith("http") else page_url,
            state=TaskState.AWAITING_APPROVAL.value,
        )

        try:
            await asyncio.wait_for(
                entry.decision_event.wait(),
                timeout=max(0.05, ttl_ms / 1000.0),
            )
        except TimeoutError:
            entry.consumed = True
            entry.proposal = entry.proposal.model_copy(update={"status": "expired"})
            record.proposal = entry.proposal
            if entry.message_proposal is not None:
                entry.message_proposal = entry.message_proposal.model_copy(
                    update={"status": "expired"}
                )
                record.message_proposal = entry.message_proposal
                record.dispatch_stage = "CANCELLED"
            if entry.memory_proposal is not None:
                entry.memory_proposal = entry.memory_proposal.model_copy(
                    update={"status": "expired"}
                )
                record.memory_proposal = entry.memory_proposal
            if entry.dedup_key:
                self._in_flight_message_keys.discard(entry.dedup_key)
            return (
                CommandError(
                    code="APPROVAL_EXPIRED",
                    message="Action proposal expired before user confirmation.",
                ),
                None,
            )

        if (
            entry.decision == "cancel"
            or record.state == TaskState.CANCELLED
            or record.emergency_generation != self._emergency_generation
        ):
            if entry.message_proposal is not None:
                entry.message_proposal = entry.message_proposal.model_copy(
                    update={"status": "rejected"}
                )
                record.message_proposal = entry.message_proposal
                record.dispatch_stage = "CANCELLED"
            if entry.memory_proposal is not None:
                entry.memory_proposal = entry.memory_proposal.model_copy(
                    update={"status": "rejected"}
                )
                record.memory_proposal = entry.memory_proposal
            if entry.dedup_key:
                self._in_flight_message_keys.discard(entry.dedup_key)
            return (
                CommandError(
                    code="CANCELLED",
                    message="Proposed browser action was halted by cancellation or emergency stop.",
                ),
                None,
            )

        if entry.decision != "approve":
            if entry.message_proposal is not None:
                entry.message_proposal = entry.message_proposal.model_copy(
                    update={"status": "rejected"}
                )
                record.message_proposal = entry.message_proposal
                record.dispatch_stage = "REJECTED"
            if entry.memory_proposal is not None:
                entry.memory_proposal = entry.memory_proposal.model_copy(
                    update={"status": "rejected"}
                )
                record.memory_proposal = entry.memory_proposal
            if entry.dedup_key:
                self._in_flight_message_keys.discard(entry.dedup_key)
            return (
                CommandError(
                    code="ACTION_REJECTED_BY_USER",
                    message="Proposed browser action was rejected by the user.",
                ),
                None,
            )

        # Immediately revalidate permissions, tab state, document revision, and destination before executing.
        self._transition(
            record,
            TaskState.VALIDATING,
            "Revalidating tab identity and document revision",
        )
        post_remaining_ms = submission.deadline_ms - int(
            (time.monotonic() - record.started_mono) * 1000
        )
        if post_remaining_ms < 50:
            raise TimeoutError

        if step.capability.startswith("memory.") and entry.memory_proposal is not None:
            mp_mem = entry.memory_proposal
            cur_consent = self.memory_service.get_consent()
            if not cur_consent.explicit_memory_enabled or cur_consent.paused:
                return (
                    CommandError(
                        code="MEMORY_DISABLED"
                        if not cur_consent.explicit_memory_enabled
                        else "MEMORY_PAUSED",
                        message="Personal memory was disabled or paused before execution.",
                    ),
                    None,
                )
            if mp_mem.consent_generation != cur_consent.consent_generation:
                return (
                    CommandError(
                        code="CONSENT_REVOKED",
                        message="Memory consent changed before execution; approval invalidated.",
                    ),
                    None,
                )
            if record.emergency_generation != self._emergency_generation:
                return (
                    CommandError(
                        code="EMERGENCY_STOPPED",
                        message="Memory proposal was revoked by Emergency Stop.",
                    ),
                    None,
                )
            if not verify_memory_proposal_digest(mp_mem):
                return (
                    CommandError(
                        code="APPROVAL_INVALIDATED",
                        message="Memory proposal digest verification failed.",
                    ),
                    None,
                )
            if mp_mem.operation in {"update", "delete"} and mp_mem.memory_id:
                cur_recs = self.memory_service.list_records(
                    execution_scope="normal", limit=200
                ).records
                cur_target = next(
                    (r for r in cur_recs if r.memory_id == mp_mem.memory_id), None
                )
                if cur_target is None:
                    return (
                        CommandError(
                            code="MEMORY_NOT_FOUND",
                            message="Target memory record no longer exists.",
                        ),
                        None,
                    )
                if (
                    mp_mem.expected_revision is not None
                    and cur_target.revision != mp_mem.expected_revision
                ):
                    return (
                        CommandError(
                            code="REVISION_CONFLICT",
                            message="Memory record was edited concurrently; approval invalidated.",
                        ),
                        None,
                    )
        else:
            recheck = await self._dispatch_read_preflight(
                record,
                "tab.read_metadata",
                step.authorized_tab_id,
                session_id,
                post_remaining_ms,
            )
            if not recheck.ok:
                return (
                    CommandError(
                        code=recheck.error_code or "TAB_UNAVAILABLE",
                        message=recheck.error_message
                        or "Authorized tab closed or became unavailable before execution.",
                    ),
                    None,
                )
            live = recheck.data or {}
            if (
                int(live.get("doc_revision", 0)) != proposal.document_revision
                or str(live.get("sanitized_url", "")) != proposal.page_url
            ):
                entry.proposal = entry.proposal.model_copy(update={"status": "expired"})
                record.proposal = entry.proposal
                return (
                    CommandError(
                        code="APPROVAL_INVALIDATED",
                        message="Tab document changed after proposal was created; approval invalidated.",
                    ),
                    None,
                )
            if step.capability == "tab.go_back" and (
                not live.get("can_go_back")
                or str(live.get("back_url", ""))
                != str(step.arguments.get("expected_url", ""))
            ):
                return (
                    CommandError(
                        code="APPROVAL_INVALIDATED",
                        message="Back navigation history target changed before execution; approval invalidated.",
                    ),
                    None,
                )
            if step.capability == "tab.go_forward" and (
                not live.get("can_go_forward")
                or str(live.get("forward_url", ""))
                != str(step.arguments.get("expected_url", ""))
            ):
                return (
                    CommandError(
                        code="APPROVAL_INVALIDATED",
                        message="Forward navigation history target changed before execution; approval invalidated.",
                    ),
                    None,
                )
        if (
            step.capability == "whatsapp.send_message"
            and entry.message_proposal is not None
        ):
            mp = entry.message_proposal
            if not self.whatsapp_enabled:
                record.dispatch_stage = "CANCELLED"
                if entry.dedup_key:
                    self._in_flight_message_keys.discard(entry.dedup_key)
                return (
                    CommandError(
                        code="CAPABILITY_NOT_ALLOWED",
                        message="WhatsApp Web integration was disabled before dispatch.",
                    ),
                    None,
                )
            if mp.emergency_generation != self._emergency_generation:
                record.dispatch_stage = "CANCELLED"
                if entry.dedup_key:
                    self._in_flight_message_keys.discard(entry.dedup_key)
                return (
                    CommandError(
                        code="EMERGENCY_STOPPED",
                        message="Message proposal was revoked by Emergency Stop.",
                    ),
                    None,
                )
            re_res = await self._dispatch_read_preflight(
                record,
                "whatsapp.resolve_recipient",
                step.authorized_tab_id,
                session_id,
                post_remaining_ms,
                arguments={
                    "recipient_query": mp.verified_recipient_name,
                    "selected_chat_id": mp.verified_chat_id,
                },
            )
            if not re_res.ok:
                record.dispatch_stage = "FAILED"
                if entry.dedup_key:
                    self._in_flight_message_keys.discard(entry.dedup_key)
                return (
                    CommandError(
                        code=re_res.error_code or "APPROVAL_INVALIDATED",
                        message=re_res.error_message
                        or "Could not revalidate WhatsApp conversation before sending.",
                    ),
                    None,
                )
            rd = dict(re_res.data or {})
            r_state = str(rd.get("page_state") or "ready")
            if r_state in {
                "qr_login_required",
                "expired",
                "layout_changed",
                "not_whatsapp",
            }:
                record.dispatch_stage = "FAILED"
                if entry.dedup_key:
                    self._in_flight_message_keys.discard(entry.dedup_key)
                return (
                    CommandError(
                        code="WHATSAPP_SESSION_EXPIRED"
                        if r_state == "expired"
                        else "APPROVAL_INVALIDATED",
                        message=f"WhatsApp Web session entered state '{r_state}' before dispatch.",
                    ),
                    None,
                )
            got_chat = str(rd.get("active_chat_id") or "")
            got_kind = str(rd.get("active_recipient_kind") or "individual")
            got_conv_rev = str(
                rd.get("conversation_revision") or mp.conversation_revision
            )
            if (
                got_chat != mp.verified_chat_id
                or got_kind != "individual"
                or got_conv_rev != mp.conversation_revision
            ):
                entry.proposal = entry.proposal.model_copy(update={"status": "expired"})
                entry.message_proposal = mp.model_copy(update={"status": "expired"})
                record.proposal = entry.proposal
                record.message_proposal = entry.message_proposal
                record.dispatch_stage = "CANCELLED"
                if entry.dedup_key:
                    self._in_flight_message_keys.discard(entry.dedup_key)
                return (
                    CommandError(
                        code="CONVERSATION_CHANGED",
                        message="Active WhatsApp conversation changed before dispatch; send halted without retry.",
                    ),
                    None,
                )

        self._transition(record, TaskState.EXECUTING, "User approved action; executing")
        token_payload: dict[str, Any] = {
            "proposal_id": proposal.proposal_id,
            "binding_digest": proposal.binding_digest,
            "document_revision": proposal.document_revision,
            "page_url": proposal.page_url,
            "expires_at": proposal.expires_at,
            "session_id": proposal.session_id,
        }
        if entry.message_proposal is not None:
            entry.message_proposal = entry.message_proposal.model_copy(
                update={"status": "consumed"}
            )
            record.message_proposal = entry.message_proposal
            token_payload.update(
                {
                    "message_proposal_id": entry.message_proposal.proposal_id,
                    "message_digest": entry.message_proposal.binding_digest,
                    "verified_chat_id": entry.message_proposal.verified_chat_id,
                    "verified_recipient_name": entry.message_proposal.verified_recipient_name,
                    "exact_message_text": entry.message_proposal.exact_message_text,
                    "replace_draft": entry.message_proposal.replace_draft,
                    "conversation_revision": entry.message_proposal.conversation_revision,
                    "environment_mode": entry.message_proposal.environment_mode,
                    "emergency_generation": entry.message_proposal.emergency_generation,
                }
            )
        if entry.memory_proposal is not None:
            entry.memory_proposal = entry.memory_proposal.model_copy(
                update={"status": "consumed"}
            )
            record.memory_proposal = entry.memory_proposal
            token_payload.update(
                {
                    "memory_proposal_id": entry.memory_proposal.proposal_id,
                    "memory_digest": entry.memory_proposal.binding_digest,
                    "memory_operation": entry.memory_proposal.operation,
                    "memory_id": entry.memory_proposal.memory_id,
                    "consent_generation": entry.memory_proposal.consent_generation,
                    "expected_revision": entry.memory_proposal.expected_revision,
                }
            )
        return (None, token_payload)

    @staticmethod
    def _update_conversation_after_step(
        conv: ConversationSession, capability: str, output: dict[str, Any]
    ) -> None:
        if capability == "tab.read_headings_links" and isinstance(
            output.get("links"), list
        ):
            conv.last_links = [
                {
                    "text": str(lk.get("text", "")),
                    "sanitized_url": str(lk.get("sanitized_url", "")),
                }
                for lk in output["links"]
                if isinstance(lk, dict) and lk.get("sanitized_url")
            ]
        elif capability in {
            "tab.navigate",
            "tab.open_new",
            "tab.reload",
            "tab.go_back",
            "tab.go_forward",
            "tab.activate_link",
        }:
            conv.last_links = []
            conv.add_turn(
                "assistant",
                f"Completed {capability}: {output.get('sanitized_final_url', '')}",
                capability=capability,
                tab_id=str(output.get("created_tab_id") or output.get("tab_id") or ""),
                url=str(output.get("sanitized_final_url", "")),
                title=str(output.get("title", "")),
                state=TaskState.COMPLETED.value,
            )
        elif capability == "tab.switch":
            conv.add_turn(
                "assistant",
                f"Switched to tab {output.get('target_title') or output.get('target_tab_id')}",
                capability=capability,
                tab_id=str(output.get("target_tab_id", "")),
                url=str(output.get("sanitized_url", "")),
                title=str(output.get("target_title", "")),
                state=TaskState.COMPLETED.value,
            )
        elif capability in {"tab.read_url", "tab.read_text", "tab.read_metadata"}:
            url = str(output.get("sanitized_url", ""))
            if url:
                conv.last_url = url
            if isinstance(output.get("title"), str) and output["title"]:
                conv.last_title = output["title"]

    async def _run_summarize_step(
        self,
        record: _CommandRecord,
        step: PlanStep,
        tool: ToolDefinition,
        step_outputs: dict[str, dict[str, Any]],
        remaining_ms: int,
    ) -> dict[str, Any]:
        dep_text_out: dict[str, Any] | None = None
        for dep in step.depends_on:
            candidate = step_outputs.get(dep)
            if candidate and "text" in candidate:
                dep_text_out = candidate
                break
        if dep_text_out is None:
            raise ValueError("Missing text dependency output")

        title = str(dep_text_out.get("title", ""))
        sanitized_url = str(dep_text_out.get("sanitized_url", ""))
        visible_text = str(dep_text_out.get("text", ""))

        prefer_concise = False
        if record.execution_scope == "normal":
            mem_prefs = self.memory_service.retrieve_for_command(
                "short concise brief detailed summary answer response style",
                execution_scope="normal",
                max_items=2,
            )
            for item in mem_prefs:
                if item.category in {
                    MemoryCategory.PREFERENCE,
                    MemoryCategory.INSTRUCTION,
                } and re.search(
                    r"\b(?:short|concise|brief|summary|answer|response|detailed)\b",
                    f"{item.key} {item.summary} {item.value}",
                    re.IGNORECASE,
                ):
                    ctx_entry = {
                        "memory_id": item.memory_id,
                        "category": item.category.value,
                        "provenance": item.provenance,
                        "summary": neutralise_prompt_context_text(
                            item.summary, max_len=160
                        ),
                    }
                    if not any(
                        m.get("memory_id") == item.memory_id
                        for m in record.memory_context_used
                    ):
                        record.memory_context_used.append(ctx_entry)
                    if re.search(
                        r"\b(?:short|concise|brief)\b",
                        f"{item.summary} {item.value}",
                        re.IGNORECASE,
                    ):
                        prefer_concise = True

        if (
            self.local_model.enabled
            and self.local_model.is_local
            and visible_text.strip()
            and remaining_ms >= 1000
        ):
            async with self.resource_manager.ollama_slot():
                proposal = await self.local_model.summarize_text(
                    title=title,
                    sanitized_url=sanitized_url,
                    visible_text=visible_text,
                    deadline_ms=remaining_ms,
                )
            if proposal is not None:
                if proposal.model_name:
                    record.model_name = proposal.model_name
                if proposal.latency_ms is not None:
                    record.model_latency_ms = proposal.latency_ms
                summary_text = proposal.summary
                key_points = list(proposal.key_points)
                if prefer_concise:
                    sents = [
                        s.strip()
                        for s in re.split(r"(?<=[.!?])\s+", summary_text)
                        if s.strip()
                    ]
                    if len(sents) > 2:
                        summary_text = " ".join(sents[:2])
                    key_points = key_points[:2]
                return tool.output_model.model_validate(
                    {
                        "tab_id": step.authorized_tab_id,
                        "title": title,
                        "sanitized_url": sanitized_url,
                        "summary": summary_text,
                        "key_points": key_points,
                        "summary_source": "local_model",
                        "model_name": proposal.model_name,
                        "untrusted": True,
                        "source": "normal_browser_tab",
                    }
                ).model_dump()

        ext = _extractive_summary(
            step.authorized_tab_id, title, sanitized_url, visible_text
        )
        if prefer_concise:
            sents = [
                s.strip() for s in re.split(r"(?<=[.!?])\s+", ext.summary) if s.strip()
            ]
            ext = ext.model_copy(
                update={
                    "summary": " ".join(sents[:2]) if len(sents) > 2 else ext.summary,
                    "key_points": list(ext.key_points)[:2],
                }
            )
        return ext.model_dump()

    @staticmethod
    def _build_action(
        command_id: str,
        step: PlanStep,
        session_id: str,
        remaining_ms: int,
        approval_token: dict[str, Any] | None = None,
    ) -> BrokerActionRequest:
        return BrokerActionRequest(
            action_id=str(uuid4()),
            command_id=command_id,
            step_id=step.step_id,
            capability=step.capability,
            tab_id=step.authorized_tab_id,
            authorized_tab_id=step.authorized_tab_id,
            execution_scope="normal",
            session_id=session_id,
            deadline_ms=max(100, remaining_ms),
            arguments=step.arguments,
            approval_token=approval_token,
        )
