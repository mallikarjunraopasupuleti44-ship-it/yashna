"""Central Python command coordinator supporting multi-step validated plans."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import uuid4

from pydantic import ValidationError

from yashna.ai.provider import DisabledLocalModelProvider, LocalModelProvider

from .intent import IntentRecognizer
from .models import (
    TERMINAL_TASK_STATES,
    BrokerActionRequest,
    BrokerActionResult,
    CommandError,
    CommandResult,
    CommandSubmission,
    ExecutionPlan,
    PlanStep,
    PlanStepResult,
    TabSummaryOutput,
    TaskState,
    TaskTransition,
    utc_iso_now,
)
from .registry import ToolDefinition, ToolRegistry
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
    interpretation: str | None = None
    model_name: str | None = None
    model_latency_ms: int | None = None
    plan: ExecutionPlan | None = None
    steps: list[PlanStepResult] = field(default_factory=list)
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
            interpretation=self.interpretation,
            model_name=self.model_name,
            model_latency_ms=self.model_latency_ms,
            authorized_tab_id=self.authorized_tab_id,
            execution_scope=self.execution_scope,
            plan=self.plan,
            steps=list(self.steps),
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
    """Central Python command orchestrator coordinating planning, validation, and dispatch."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        recognizer: IntentRecognizer | None = None,
        validator: CommandValidator | None = None,
        dispatcher: ActionDispatcher | None = None,
        local_model: LocalModelProvider | None = None,
        max_retained_commands: int = 200,
    ) -> None:
        self.registry = registry or ToolRegistry()
        self.local_model = local_model or DisabledLocalModelProvider()
        self.recognizer = recognizer or IntentRecognizer(
            self.registry, local_model=self.local_model
        )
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
        )
        record.intent_source = resolution.source
        record.model_name = resolution.model_name
        record.model_latency_ms = resolution.model_latency_ms

        if resolution.status != "matched" or resolution.plan is None:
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

        plan = resolution.plan
        record.interpretation = plan.interpretation
        record.plan = plan
        record.steps = [
            PlanStepResult(
                step_id=s.step_id,
                capability=s.capability,
                depends_on=list(s.depends_on),
                expected_output=s.expected_output,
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

        # 4. Execute validated steps sequentially in dependency order, revalidating before each step.
        self._transition(record, TaskState.EXECUTING, "Executing validated plan")
        step_outputs: dict[str, dict[str, Any]] = {}

        for idx, (step, tool) in enumerate(zip(plan.steps, tools, strict=True)):
            # Revalidate session, scope, tab identity, and deadline before EVERY step.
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

            step_start = time.monotonic()
            if tool.requires_broker:
                action = self._build_action(
                    command_id=plan.command_id,
                    step=step,
                    session_id=session_id,
                    remaining_ms=remaining_ms,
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
            else:
                # Coordinator-local step (tab.summarize): revalidate tab authorization with broker first!
                recheck_action = BrokerActionRequest(
                    action_id=str(uuid4()),
                    command_id=plan.command_id,
                    step_id=step.step_id,
                    capability="tab.read_metadata",
                    tab_id=step.authorized_tab_id,
                    authorized_tab_id=step.authorized_tab_id,
                    execution_scope="normal",
                    session_id=session_id,
                    deadline_ms=min(remaining_ms, 5000),
                    arguments={},
                )
                self._update_step(
                    record, idx, TaskState.EXECUTING, pending_action=recheck_action
                )
                recheck_res = await self.dispatcher.dispatch(
                    recheck_action, timeout_seconds=min(remaining_ms, 5000) / 1000.0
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

                record.pending_action = None
                self._emit(record)
                validated = await self._run_summarize_step(
                    record, step, tool, step_outputs, remaining_ms
                )
                step_dur = max(0, int((time.monotonic() - step_start) * 1000))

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
        )
