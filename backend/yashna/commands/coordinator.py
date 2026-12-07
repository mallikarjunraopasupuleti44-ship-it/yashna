"""Central Python command coordinator with task states, timeouts, and cancellation."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import uuid4

from pydantic import ValidationError

from .intent import IntentRecognizer
from .models import (
    TERMINAL_TASK_STATES,
    BrokerActionRequest,
    BrokerActionResult,
    CommandEnvelope,
    CommandError,
    CommandResult,
    CommandSubmission,
    TaskState,
    TaskTransition,
    utc_iso_now,
)
from .registry import ToolRegistry
from .validator import CommandValidationError, CommandValidator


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


@dataclass
class _CommandRecord:
    command_id: str
    authorized_tab_id: str
    execution_scope: str
    started_at: str
    started_mono: float
    state: TaskState = TaskState.PENDING
    capability: str | None = None
    intent_source: str | None = None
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
            state=self.state,
            capability=self.capability,
            intent_source=self.intent_source,  # type: ignore[arg-type]
            authorized_tab_id=self.authorized_tab_id,
            execution_scope=self.execution_scope,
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
    """Central Python command orchestrator coordinating routing, validation, and dispatch."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        recognizer: IntentRecognizer | None = None,
        validator: CommandValidator | None = None,
        dispatcher: ActionDispatcher | None = None,
        max_retained_commands: int = 200,
    ) -> None:
        self.registry = registry or ToolRegistry()
        self.recognizer = recognizer or IntentRecognizer(self.registry)
        self.validator = validator or CommandValidator(self.registry)
        self.dispatcher: ActionDispatcher = dispatcher or HttpBrokerDispatcher()
        self._records: dict[str, _CommandRecord] = {}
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
        pending_action: BrokerActionRequest | None = None,
    ) -> None:
        record.state = state
        record.pending_action = pending_action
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

    def _prune_old_records(self) -> None:
        if len(self._records) <= self._max_retained:
            return
        for key in list(self._records.keys()):
            if len(self._records) <= self._max_retained:
                break
            if self._records[key].state in TERMINAL_TASK_STATES:
                del self._records[key]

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
        record = _CommandRecord(
            command_id=command_id,
            authorized_tab_id=normalized_sub.authorized_tab_id,
            execution_scope=normalized_sub.execution_scope,
            started_at=utc_iso_now(),
            started_mono=time.monotonic(),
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

    async def cancel(self, command_id: str) -> CommandResult:
        record = self._records.get(command_id)
        if record is None:
            raise CommandNotFoundError("Unknown command")
        if record.state in TERMINAL_TASK_STATES:
            return record.snapshot()

        if record.task is not None and not record.task.done():
            record.task.cancel()
            try:
                await record.task
            except asyncio.CancelledError:
                pass
        else:
            await self.dispatcher.cancel(command_id)
            self._transition(
                record,
                TaskState.CANCELLED,
                "Command cancelled",
                error=CommandError(code="CANCELLED", message="Command was cancelled."),
            )
        return record.snapshot()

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
                self._transition(
                    record,
                    TaskState.CANCELLED,
                    "Command cancelled",
                    error=CommandError(
                        code="CANCELLED", message="Command was cancelled."
                    ),
                )
        except TimeoutError:
            await self.dispatcher.cancel(record.command_id)
            if record.state not in TERMINAL_TASK_STATES:
                self._transition(
                    record,
                    TaskState.TIMED_OUT,
                    "Command exceeded deadline",
                    error=CommandError(
                        code="TIMED_OUT",
                        message="Command timed out before completing.",
                    ),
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
                self._transition(
                    record,
                    TaskState.FAILED,
                    "Execution failed",
                    error=CommandError(
                        code="INTERNAL_ERROR",
                        message="Command failed due to an internal error.",
                    ),
                )

    async def _execute_pipeline(
        self,
        record: _CommandRecord,
        submission: CommandSubmission,
        session_id: str,
        expected_session_id: str,
    ) -> None:
        # 1. Fail-closed policy/session/scope check before intent routing or models.
        if (
            not session_id
            or not expected_session_id
            or session_id != expected_session_id
        ):
            self._transition(
                record,
                TaskState.REJECTED,
                "Session identity check failed",
                error=CommandError(
                    code="UNAUTHORIZED_SESSION",
                    message="Browser session identity could not be verified.",
                ),
            )
            return
        if submission.execution_scope == "private":
            self._transition(
                record,
                TaskState.REJECTED,
                "Private scope rejected",
                error=CommandError(
                    code="PRIVATE_TAB_DENIED",
                    message="Private tabs are isolated from AI commands.",
                ),
            )
            return
        if submission.execution_scope != "normal":
            self._transition(
                record,
                TaskState.REJECTED,
                "Non-normal scope rejected",
                error=CommandError(
                    code="SCOPE_DENIED",
                    message="Commands are only permitted in an authorized normal browser session.",
                ),
            )
            return

        # 2. Deterministic intent recognition (plus policy-constrained local model if enabled).
        self._transition(record, TaskState.ROUTING, "Resolving intent")
        remaining_ms = max(
            100,
            submission.deadline_ms
            - int((time.monotonic() - record.started_mono) * 1000),
        )
        resolution = await self.recognizer.resolve(
            submission.instruction,
            requested_capability=submission.requested_capability,
            deadline_ms=remaining_ms,
        )
        record.intent_source = resolution.source
        if resolution.status != "matched" or resolution.capability is None:
            code = {
                "disallowed": "CAPABILITY_NOT_ALLOWED",
                "ambiguous": "AMBIGUOUS_INTENT",
                "unsupported": "UNSUPPORTED_INTENT",
            }[resolution.status]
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

        # 3. Strongly typed envelope + tool registry validation.
        self._transition(record, TaskState.VALIDATING, "Validating envelope and tool")
        try:
            envelope, tool = self.validator.validate(
                submission=submission,
                resolved_capability=resolution.capability,
                session_id=session_id,
                expected_session_id=expected_session_id,
            )
        except CommandValidationError as exc:
            self._transition(
                record,
                TaskState.REJECTED,
                "Validation rejected command",
                error=CommandError(code=exc.code, message=exc.message),
            )
            return

        record.capability = envelope.requested_capability

        # 4. Dispatch scoped action to Electron main Action Broker.
        remaining_ms = max(
            100,
            envelope.deadline_ms - int((time.monotonic() - record.started_mono) * 1000),
        )
        action = self._build_action(envelope, remaining_ms)
        self._transition(
            record,
            TaskState.EXECUTING,
            f"Executing {envelope.requested_capability}",
            pending_action=action,
        )
        broker_result = await self.dispatcher.dispatch(
            action, timeout_seconds=remaining_ms / 1000.0
        )
        if not broker_result.ok:
            self._transition(
                record,
                TaskState.FAILED,
                "Broker reported error",
                error=CommandError(
                    code=broker_result.error_code or "BROKER_ERROR",
                    message=broker_result.error_message
                    or "Browser tab action could not be completed.",
                ),
            )
            return

        # 5. Validate and sanitize untrusted webpage output through tool output model.
        try:
            validated_output = tool.output_model.model_validate(
                broker_result.data or {}
            )
        except ValidationError:
            self._transition(
                record,
                TaskState.FAILED,
                "Output validation failed",
                error=CommandError(
                    code="INVALID_BROKER_OUTPUT",
                    message="Tab action output failed schema validation.",
                ),
            )
            return

        self._transition(
            record,
            TaskState.COMPLETED,
            "Command completed",
            output=validated_output.model_dump(),
        )

    @staticmethod
    def _build_action(
        envelope: CommandEnvelope, remaining_ms: int
    ) -> BrokerActionRequest:
        return BrokerActionRequest(
            action_id=str(uuid4()),
            command_id=envelope.command_id,
            capability=envelope.requested_capability,
            tab_id=envelope.authorized_tab_id,
            authorized_tab_id=envelope.authorized_tab_id,
            execution_scope=envelope.execution_scope,
            session_id=envelope.session_id,
            deadline_ms=remaining_ms,
            arguments=envelope.arguments,
        )
