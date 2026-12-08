"""Central Python command coordinator for read-only plans and user-approved actions."""

from __future__ import annotations

import asyncio
import hmac
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import ValidationError

from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider

from .conversation import ConversationSession, ConversationStore, PendingClarification
from .intent import IntentRecognizer, PlanResolution
from .models import (
    TERMINAL_TASK_STATES,
    ActionProposal,
    BrokerActionRequest,
    BrokerActionResult,
    CommandError,
    CommandResult,
    CommandSubmission,
    ConversationActionOutput,
    ExecutionPlan,
    PlanStep,
    PlanStepResult,
    TabSummaryOutput,
    TaskState,
    TaskTransition,
    sanitize_http_url,
    utc_iso_now,
)
from .registry import ToolDefinition, ToolRegistry
from .validator import (
    CommandValidationError,
    CommandValidator,
    compute_proposal_digest,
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
    link_url = str(args["link_url"])
    link_text = str(args.get("link_text") or "")
    label = f"'{link_text}' -> {link_url}" if link_text else link_url
    return (
        "Open visible link",
        link_url,
        None,
        f"Navigate the active normal tab via visible link {label}",
    )


@dataclass
class _ApprovalEntry:
    proposal: ActionProposal
    expires_mono: float
    session_id: str
    consumed: bool = False
    decision_event: asyncio.Event = field(default_factory=asyncio.Event)
    decision: Literal["approve", "reject"] | None = None


@dataclass
class _CommandRecord:
    command_id: str
    conversation_id: str | None
    authorized_tab_id: str
    execution_scope: str
    started_at: str
    started_mono: float
    session_id: str = ""
    state: TaskState = TaskState.PENDING
    capability: str | None = None
    intent_source: str | None = None
    interpretation: str | None = None
    model_name: str | None = None
    model_latency_ms: int | None = None
    plan: ExecutionPlan | None = None
    steps: list[PlanStepResult] = field(default_factory=list)
    proposal: ActionProposal | None = None
    output: dict[str, Any] | None = None
    error: CommandError | None = None
    clarification: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    history: list[TaskTransition] = field(default_factory=list)
    pending_action: BrokerActionRequest | None = None
    task: asyncio.Task[None] | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: list[asyncio.Queue[CommandResult | None]] = field(default_factory=list)

    def snapshot(self) -> CommandResult:
        return CommandResult(
            command_id=self.command_id,
            conversation_id=self.conversation_id,
            state=self.state,
            capability=self.capability,
            intent_source=self.intent_source,  # type: ignore[arg-type]
            interpretation=self.interpretation,
            model_name=self.model_name,
            model_latency_ms=self.model_latency_ms,
            authorized_tab_id=self.authorized_tab_id,
            execution_scope=self.execution_scope,
            plan=self.plan,
            steps=list(self.steps),
            proposal=self.proposal,
            output=self.output,
            error=self.error,
            clarification=self.clarification,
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
        max_retained_commands: int = 200,
    ) -> None:
        self.registry = registry or ToolRegistry()
        self.local_model = local_model or DisabledLocalModelProvider()
        self.recognizer = recognizer or IntentRecognizer(
            self.registry, local_model=self.local_model
        )
        self.validator = validator or CommandValidator(self.registry)
        self.dispatcher: ActionDispatcher = dispatcher or HttpBrokerDispatcher()
        self.conversations = conversations or ConversationStore()
        self._records: dict[str, _CommandRecord] = {}
        self._approvals: dict[str, _ApprovalEntry] = {}
        self._max_retained = max(10, max_retained_commands)

    def _emit(self, record: _CommandRecord) -> None:
        snap = record.snapshot()
        for q in list(record.subscribers):
            q.put_nowait(snap)
        if record.state in TERMINAL_TASK_STATES:
            record.done_event.set()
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
            conversation_id=conv.conversation_id
            if conv
            else normalized_sub.conversation_id,
            authorized_tab_id=normalized_sub.authorized_tab_id,
            execution_scope=normalized_sub.execution_scope,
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

        entry.consumed = True
        entry.decision = "approve"
        entry.proposal = entry.proposal.model_copy(update={"status": "approved"})
        record.proposal = entry.proposal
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

    async def cancel(self, command_id: str) -> CommandResult:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        if record.state in TERMINAL_TASK_STATES:
            return record.snapshot()

        if record.proposal is not None:
            entry = self._approvals.get(record.proposal.proposal_id)
            if entry is not None and not entry.consumed:
                entry.consumed = True
                entry.decision = "reject"
                entry.proposal = entry.proposal.model_copy(
                    update={"status": "rejected"}
                )
                record.proposal = entry.proposal
                entry.decision_event.set()

        if record.task is not None and not record.task.done():
            record.task.cancel()
            try:
                await record.task
            except asyncio.CancelledError:
                pass
        else:
            await self.dispatcher.cancel(command_id)
            self._mark_incomplete_steps(
                record,
                TaskState.CANCELLED,
                CommandError(code="CANCELLED", message="Command was cancelled."),
            )
            self._transition(
                record,
                TaskState.CANCELLED,
                "Command cancelled",
                error=CommandError(code="CANCELLED", message="Command was cancelled."),
            )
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
    ) -> None:
        deadline_seconds = max(0.1, submission.deadline_ms / 1000.0)
        try:
            await asyncio.wait_for(
                self._execute_pipeline(
                    record, submission, session_id, expected_session_id
                ),
                timeout=deadline_seconds,
            )
        except asyncio.CancelledError:
            await self.dispatcher.cancel(record.command_id)
            if record.state not in TERMINAL_TASK_STATES:
                err = CommandError(code="CANCELLED", message="Command was cancelled.")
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
            arguments={},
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

    async def _execute_pipeline(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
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
        remaining_ms = max(
            100,
            submission.deadline_ms
            - int((time.monotonic() - record.started_mono) * 1000),
        )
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

        record.intent_source = resolution.source
        record.model_name = resolution.model_name
        record.model_latency_ms = resolution.model_latency_ms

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
            code = {
                "disallowed": "CAPABILITY_NOT_ALLOWED",
                "ambiguous": "AMBIGUOUS_INTENT",
                "unsupported": "UNSUPPORTED_INTENT",
            }[resolution.status]
            if resolution.status == "ambiguous":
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
                capability=s.capability,
                depends_on=list(s.depends_on),
                expected_output=s.expected_output,
                requires_approval=s.requires_approval,
                state=TaskState.PENDING,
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

        for idx, (step, tool) in enumerate(zip(plan.steps, tools, strict=True)):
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

            approval_token: dict[str, Any] | None = None
            if tool.requires_approval:
                gate_err, approval_token = await self._request_and_revalidate_approval(
                    record=record,
                    idx=idx,
                    step=step,
                    submission=submission,
                    conv=conv,
                    session_id=session_id,
                    remaining_ms=remaining_ms,
                    initial_meta=preflight_meta,
                )
                if gate_err is not None:
                    term_state = (
                        TaskState.TIMED_OUT
                        if gate_err.code == "APPROVAL_EXPIRED"
                        else TaskState.REJECTED
                    )
                    step_state = term_state
                    self._update_step(
                        record, idx, step_state, error=gate_err, emit=False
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

            remaining_ms = submission.deadline_ms - int(
                (time.monotonic() - record.started_mono) * 1000
            )
            if remaining_ms < 50:
                raise TimeoutError

            step_start = time.monotonic()
            if tool.requires_broker:
                action = self._build_action(
                    command_id=plan.command_id,
                    step=step,
                    session_id=session_id,
                    remaining_ms=remaining_ms,
                    approval_token=approval_token,
                )
                self._update_step(
                    record, idx, TaskState.EXECUTING, pending_action=action
                )
                broker_result = await self.dispatcher.dispatch(
                    action, timeout_seconds=remaining_ms / 1000.0
                )
                step_dur = max(0, int((time.monotonic() - step_start) * 1000))
                if not broker_result.ok:
                    err = CommandError(
                        code=broker_result.error_code or "BROKER_ERROR",
                        message=broker_result.error_message
                        or "Browser tab action could not be completed.",
                    )
                    self._update_step(
                        record, idx, TaskState.FAILED, duration_ms=step_dur, error=err
                    )
                    self._mark_incomplete_steps(record, TaskState.FAILED, err)
                    conv.add_turn(
                        "assistant",
                        err.message,
                        command_id=record.command_id,
                        capability=step.capability,
                        tab_id=submission.authorized_tab_id,
                        state=TaskState.FAILED.value,
                    )
                    self._transition(
                        record,
                        TaskState.FAILED,
                        f"Step {step.step_id} failed",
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
                        record, idx, TaskState.FAILED, duration_ms=step_dur, error=err
                    )
                    self._mark_incomplete_steps(record, TaskState.FAILED, err)
                    self._transition(
                        record, TaskState.FAILED, "Output validation failed", error=err
                    )
                    return

                if record.proposal is not None and tool.requires_approval:
                    entry = self._approvals.get(record.proposal.proposal_id)
                    if entry is not None:
                        entry.proposal = entry.proposal.model_copy(
                            update={"status": "consumed"}
                        )
                        record.proposal = entry.proposal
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
                        record, idx, TaskState.FAILED, duration_ms=step_dur, error=err
                    )
                    self._mark_incomplete_steps(record, TaskState.FAILED, err)
                    self._transition(
                        record, TaskState.FAILED, "Tab revalidation failed", error=err
                    )
                    return

                validated = await self._run_summarize_step(
                    record, step, tool, step_outputs, remaining_ms
                )
                step_dur = max(0, int((time.monotonic() - step_start) * 1000))

            self._update_conversation_after_step(conv, step.capability, validated)
            step_outputs[step.step_id] = validated
            self._update_step(
                record,
                idx,
                TaskState.COMPLETED,
                duration_ms=step_dur,
                output=validated,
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
                    message=meta_res.error_message or "Authorized tab is unavailable.",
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
        submission: CommandSubmission,
        conv: ConversationSession,
        session_id: str,
        remaining_ms: int,
        initial_meta: dict[str, Any] | None = None,
    ) -> tuple[CommandError | None, dict[str, Any] | None]:
        if initial_meta is not None:
            meta = initial_meta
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

        action_label, destination, dest_tab_id, expected_effect = _describe_proposal(
            step,
            tab_title=tab_title,
            page_url=page_url,
            browser_context=submission.browser_context,
        )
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
        )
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
            return (
                CommandError(
                    code="APPROVAL_EXPIRED",
                    message="Action proposal expired before user confirmation.",
                ),
                None,
            )

        if entry.decision != "approve":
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

        self._transition(record, TaskState.EXECUTING, "User approved action; executing")
        return (
            None,
            {
                "proposal_id": proposal.proposal_id,
                "binding_digest": proposal.binding_digest,
                "document_revision": proposal.document_revision,
                "page_url": proposal.page_url,
                "expires_at": proposal.expires_at,
                "session_id": proposal.session_id,
            },
        )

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

        if (
            self.local_model.enabled
            and self.local_model.is_local
            and visible_text.strip()
            and remaining_ms >= 1000
        ):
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
                return tool.output_model.model_validate(
                    {
                        "tab_id": step.authorized_tab_id,
                        "title": title,
                        "sanitized_url": sanitized_url,
                        "summary": proposal.summary,
                        "key_points": proposal.key_points,
                        "summary_source": "local_model",
                        "model_name": proposal.model_name,
                        "untrusted": True,
                        "source": "normal_browser_tab",
                    }
                ).model_dump()

        return _extractive_summary(
            step.authorized_tab_id, title, sanitized_url, visible_text
        ).model_dump()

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
