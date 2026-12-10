"""Central async task scheduler with priorities, dependencies, pause/resume, and checkpoints."""

from __future__ import annotations

import asyncio
import contextlib
import heapq
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

logger = logging.getLogger(__name__)

from yashna.commands.models import (
    TERMINAL_TASK_STATES,
    CommandError,
    CommandResult,
    CommandSubmission,
    TaskState,
    sanitize_http_url,
    sanitize_untrusted_title,
    utc_iso_now,
)

from .resources import ResourceManager
from .workflows import WorkflowError, WorkflowRegistry

_NON_TERMINAL_CHECKPOINT_STATES = frozenset(
    {
        "PENDING",
        "QUEUED",
        "ROUTING",
        "PLANNING",
        "VALIDATING",
        "AWAITING_APPROVAL",
        "WAITING_FOR_USER",
        "EXECUTING",
        "RUNNING",
        "VERIFYING",
        "PAUSED",
    }
)


class TaskSchedulerError(Exception):
    """Structured error raised by the central task scheduler."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class TaskSubmissionRequest(BaseModel):
    """Typed task submission for queued, concurrent, background, or workflow execution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str | None = Field(default=None, min_length=1, max_length=128)
    instruction: str = Field(default="", max_length=2000)
    workflow_id: str | None = Field(default=None, min_length=3, max_length=96)
    workflow_version: str | None = Field(default=None, max_length=24)
    inputs: dict[str, Any] = Field(default_factory=dict)
    schedule_id: str | None = Field(default=None, max_length=128)
    authorized_tab_id: str = Field(default="", max_length=128)
    execution_scope: str = Field(default="normal", min_length=1, max_length=32)
    execution_mode: Literal["foreground", "background"] = "background"
    priority: int = Field(default=5, ge=1, le=10)
    deadline_ms: int = Field(default=45000, ge=200, le=120000)
    approval_ttl_ms: int = Field(default=30000, ge=200, le=120000)
    allocate_task_tab: bool = False
    task_owned_tab_id: str | None = Field(default=None, max_length=128)
    release_task_tab_on_finish: bool = True
    target_url: str | None = Field(default=None, max_length=512)
    depends_on_task_ids: list[str] = Field(default_factory=list, max_length=6)
    conversation_id: str | None = Field(default=None, max_length=128)
    browser_context: Any | None = None

    @field_validator("target_url", mode="before")
    @classmethod
    def _v_url(cls, value: Any) -> str | None:
        if value is None or value == "":
            return None
        return sanitize_http_url(str(value), allow_blank=False)


class TaskCheckpointPayload(BaseModel):
    """Sanitized, versioned checkpoint safe for AES-256-GCM SQLite persistence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    checkpoint_version: Literal[1] = 1
    task_id: str
    command_id: str
    workflow_id: str | None = None
    workflow_version: str | None = None
    schedule_id: str | None = None
    title: str = ""
    sanitized_instruction: str = ""
    execution_mode: Literal["foreground", "background"] = "background"
    execution_scope: Literal["normal"] = "normal"
    authorized_tab_id: str
    target_origin: str = ""
    target_url: str = ""
    last_known_title: str = ""
    state: str
    outcome_status: str
    completed_step_ids: list[str] = Field(default_factory=list)
    total_steps: int = 0
    next_step_index: int = 0
    paused_at_step_id: str | None = None
    step_summaries: list[dict[str, Any]] = Field(default_factory=list)
    dispatched_side_effect: bool = False
    was_uncertain: bool = False
    recoverable: bool = False
    created_at: str
    updated_at: str
    duration_ms: int | None = None


@dataclass
class _ManagedTask:
    task_id: str
    command_id: str
    session_id: str
    expected_session_id: str
    request: TaskSubmissionRequest
    state: TaskState
    priority: int
    seq: int
    created_at: str
    created_mono: float
    expires_mono: float
    emergency_generation: int
    execution_scope: str
    execution_mode: Literal["foreground", "background"]
    authorized_tab_id: str
    task_owned_tab_id: str | None = None
    release_task_tab_on_finish: bool = True
    awaiting_tab_allocation: bool = False
    workflow_id: str | None = None
    workflow_version: str | None = None
    schedule_id: str | None = None
    target_origin: str = ""
    target_url: str = ""
    target_title: str = ""
    paused_at_step_id: str | None = None
    completed_step_ids: list[str] = field(default_factory=list)
    total_steps: int = 0
    dispatched_side_effect: bool = False
    recoverable: bool = False
    result: CommandResult | None = None
    error: CommandError | None = None
    worker_task: asyncio.Task[None] | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    pause_event: asyncio.Event = field(default_factory=asyncio.Event)
    paused_in_queue: bool = False
    tab_attached_event: asyncio.Event = field(default_factory=asyncio.Event)
    on_finished: list[Callable[[_ManagedTask], Awaitable[None] | None]] = field(
        default_factory=list
    )

    def __post_init__(self) -> None:
        self.pause_event.set()
        if not self.awaiting_tab_allocation:
            self.tab_attached_event.set()

    def snapshot(self) -> dict[str, Any]:
        if self.result is not None:
            base = self.result.model_dump()
            # Keep wrapper-level queue/pause/interrupted state authoritative if coordinator hasn't started or overrode cleanly
            base["task_id"] = self.task_id
            base["execution_mode"] = self.execution_mode
            base["priority"] = self.priority
            base["workflow_id"] = self.workflow_id or base.get("workflow_id")
            base["workflow_version"] = self.workflow_version or base.get(
                "workflow_version"
            )
            base["schedule_id"] = self.schedule_id or base.get("schedule_id")
            base["task_owned_tab_id"] = self.task_owned_tab_id or base.get(
                "task_owned_tab_id"
            )
            base["recoverable"] = self.recoverable or bool(base.get("recoverable"))
            if (
                self.state
                in {
                    TaskState.QUEUED,
                    TaskState.PAUSED,
                    TaskState.WAITING_FOR_USER,
                    TaskState.INTERRUPTED,
                    TaskState.TIMED_OUT,
                    TaskState.CANCELLED,
                }
                and self.result.state not in TERMINAL_TASK_STATES
            ):
                base["state"] = self.state.value
            return base
        return {
            "command_id": self.command_id,
            "task_id": self.task_id,
            "conversation_id": self.request.conversation_id,
            "state": self.state.value,
            "outcome_status": (
                "interrupted"
                if self.state == TaskState.INTERRUPTED
                else "cancelled"
                if self.state == TaskState.CANCELLED
                else "timed_out"
                if self.state == TaskState.TIMED_OUT
                else "failed"
                if self.state in {TaskState.FAILED, TaskState.REJECTED}
                else "uncertain"
                if self.state == TaskState.UNCERTAIN
                else "pending"
            ),
            "capability": None,
            "intent_source": "explicit" if self.workflow_id else "deterministic",
            "interpretation": self._title(),
            "authorized_tab_id": self.authorized_tab_id,
            "execution_scope": self.execution_scope,
            "execution_mode": self.execution_mode,
            "priority": self.priority,
            "workflow_id": self.workflow_id,
            "workflow_version": self.workflow_version,
            "schedule_id": self.schedule_id,
            "task_owned_tab_id": self.task_owned_tab_id,
            "emergency_generation": self.emergency_generation,
            "paused_at_step_id": self.paused_at_step_id,
            "completed_step_ids": list(self.completed_step_ids),
            "dispatched_side_effect": self.dispatched_side_effect,
            "recoverable": self.recoverable,
            "target_origin": self.target_origin,
            "target_url": self.target_url,
            "target_title": self.target_title,
            "steps": [],
            "started_at": self.created_at,
            "finished_at": utc_iso_now()
            if self.state in TERMINAL_TASK_STATES
            else None,
            "duration_ms": max(0, int((time.monotonic() - self.created_mono) * 1000)),
            "error": self.error.model_dump() if self.error else None,
            "awaiting_tab_allocation": self.awaiting_tab_allocation,
        }

    def _title(self) -> str:
        if self.workflow_id:
            return f"Workflow {self.workflow_id}"
        return sanitize_untrusted_title(self.request.instruction or self.task_id, 120)

    def to_checkpoint(self) -> TaskCheckpointPayload | None:
        if self.execution_scope != "normal":
            return None
        snap = self.snapshot()
        raw_steps = snap.get("steps") or []
        completed_ids = [
            str(s["step_id"])
            for s in raw_steps
            if isinstance(s, dict) and s.get("state") == TaskState.COMPLETED.value
        ] or list(self.completed_step_ids)
        step_summaries = [
            {
                "step_id": str(s.get("step_id", "")),
                "capability": str(s.get("capability", "")),
                "state": str(s.get("state", "")),
                "outcome_status": str(s.get("outcome_status", "")),
                "requires_approval": bool(s.get("requires_approval", False)),
            }
            for s in raw_steps
            if isinstance(s, dict)
        ]
        safe_url = ""
        raw_url = str(snap.get("target_url") or self.target_url or "")
        if raw_url:
            try:
                safe_url = sanitize_http_url(raw_url, allow_blank=True)
            except (ValueError, TypeError):
                safe_url = ""
        origin = str(snap.get("target_origin") or self.target_origin or "")
        if not origin and safe_url.startswith("http"):
            origin = "/".join(safe_url.split("/")[:3])
        dispatched = bool(
            snap.get("dispatched_side_effect") or self.dispatched_side_effect
        )
        was_uncertain = snap.get("state") == TaskState.UNCERTAIN.value
        instr_lower = (self.request.instruction or "").lower()
        looks_like_messaging = bool(
            "whatsapp" in instr_lower
            or re.search(
                r"\b(?:message\s+\w+|send\s+.+\s+to\s+\w+|tell\s+\w+\s+that)\b",
                instr_lower,
            )
        )
        is_external_message = bool(
            snap.get("capability") == "whatsapp.send_message"
            or snap.get("messaging_intent") is not None
            or snap.get("message_proposal") is not None
            or any(
                s.get("capability") == "whatsapp.send_message" for s in step_summaries
            )
            or looks_like_messaging
        )
        recoverable = (
            snap.get("state") in _NON_TERMINAL_CHECKPOINT_STATES
            and not dispatched
            and not was_uncertain
            and not is_external_message
        )
        # Never persist contact names, phone numbers, or message text in checkpoints
        cp_title = (
            "External messaging task"
            if is_external_message
            else sanitize_untrusted_title(
                str(snap.get("interpretation") or self._title()), 120
            )
        )
        cp_instruction = (
            "External messaging task"
            if is_external_message
            else sanitize_untrusted_title(self.request.instruction or "", 256)
        )
        cp_page_title = (
            "WhatsApp Web"
            if is_external_message
            else sanitize_untrusted_title(
                str(snap.get("target_title") or self.target_title or ""), 160
            )
        )
        return TaskCheckpointPayload(
            checkpoint_version=1,
            task_id=self.task_id,
            command_id=self.command_id,
            workflow_id=self.workflow_id,
            workflow_version=self.workflow_version,
            schedule_id=self.schedule_id,
            title=cp_title,
            sanitized_instruction=cp_instruction,
            execution_mode=self.execution_mode,
            execution_scope="normal",
            authorized_tab_id=self.authorized_tab_id,
            target_origin=origin[:256],
            target_url=safe_url,
            last_known_title=cp_page_title,
            state=str(snap.get("state") or self.state.value),
            outcome_status=str(snap.get("outcome_status") or "pending"),
            completed_step_ids=completed_ids,
            total_steps=len(raw_steps) if raw_steps else self.total_steps,
            next_step_index=len(completed_ids),
            paused_at_step_id=snap.get("paused_at_step_id"),
            step_summaries=step_summaries,
            dispatched_side_effect=dispatched,
            was_uncertain=was_uncertain,
            recoverable=recoverable,
            created_at=self.created_at,
            updated_at=utc_iso_now(),
            duration_ms=snap.get("duration_ms"),
        )


class TaskScheduler:
    """Priority-aware, bounded concurrent task scheduler coordinated with CommandCoordinator."""

    def __init__(
        self,
        coordinator: Any,
        resources: ResourceManager,
        workflows: WorkflowRegistry,
        *,
        max_retained_tasks: int = 200,
    ) -> None:
        self.coordinator = coordinator
        self.resources = resources
        self.workflows = workflows
        self._max_retained = max(20, max_retained_tasks)
        self._tasks: dict[str, _ManagedTask] = {}
        self._heap: list[tuple[float, int, str]] = []
        self._seq = 0
        self._wakeup = asyncio.Event()
        self._dispatcher_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._stream_subscribers: list[asyncio.Queue[dict[str, Any] | None]] = []
        self._schedule_halt_callback: Callable[[int], None] | None = None
        # Observe coordinator live transitions to mirror step/state progress immediately
        if hasattr(self.coordinator, "set_record_observer"):
            self.coordinator.set_record_observer(self._on_coordinator_update)

    def bind_schedule_halt_callback(self, cb: Callable[[int], None]) -> None:
        self._schedule_halt_callback = cb

    def ensure_started(self) -> None:
        if self._dispatcher_task is None or self._dispatcher_task.done():
            self._stopping = False
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            self._dispatcher_task = loop.create_task(self._dispatch_loop())

    async def shutdown(self) -> None:
        self._stopping = True
        self._wakeup.set()
        for q in list(self._stream_subscribers):
            q.put_nowait(None)
        if self._dispatcher_task is not None and not self._dispatcher_task.done():
            self._dispatcher_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._dispatcher_task
        for task in list(self._tasks.values()):
            task.tab_attached_event.set()
            task.pause_event.set()
            if task.worker_task is not None and not task.worker_task.done():
                task.worker_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task.worker_task

    def _emit_event(self, event: dict[str, Any]) -> None:
        for q in list(self._stream_subscribers):
            q.put_nowait(event)

    def _publish_task(
        self, task: _ManagedTask, event_type: str = "task_update"
    ) -> None:
        cp = task.to_checkpoint()
        payload = {
            "type": event_type,
            "task": task.snapshot(),
            "checkpoint": cp.model_dump() if cp is not None else None,
            "metrics": self.resources.metrics(),
            "emergency_generation": self.coordinator.emergency_generation,
        }
        self._emit_event(payload)

    def _on_coordinator_update(self, result: CommandResult) -> None:
        task_id = result.task_id or result.command_id
        task = self._tasks.get(task_id)
        if task is None:
            # Foreground or direct command submitted to coordinator without pre-queueing
            payload = {
                "type": "task_update",
                "task": result.model_dump(),
                "checkpoint": None,
                "metrics": self.resources.metrics(),
                "emergency_generation": self.coordinator.emergency_generation,
            }
            self._emit_event(payload)
            return
        task.result = result
        task.state = result.state
        task.paused_at_step_id = result.paused_at_step_id
        task.completed_step_ids = list(result.completed_step_ids)
        task.total_steps = len(result.steps)
        task.dispatched_side_effect = result.dispatched_side_effect
        task.target_origin = result.target_origin or task.target_origin
        task.target_url = result.target_url or task.target_url
        task.target_title = result.target_title or task.target_title
        task.recoverable = result.recoverable
        self._publish_task(task)

    def _queued_count(self) -> int:
        return sum(1 for t in self._tasks.values() if t.state == TaskState.QUEUED)

    def submit_task(
        self,
        request: TaskSubmissionRequest,
        *,
        session_id: str,
        expected_session_id: str,
        on_finished: Callable[[_ManagedTask], Awaitable[None] | None] | None = None,
    ) -> dict[str, Any]:
        self.ensure_started()
        if request.execution_scope == "private":
            raise TaskSchedulerError(
                "PRIVATE_TAB_DENIED",
                "Private tabs are isolated from AI tasks and background scheduling.",
                status_code=403,
            )
        if request.execution_scope != "normal":
            raise TaskSchedulerError(
                "SCOPE_DENIED",
                "Only normal browser tabs are permitted for task scheduling.",
                status_code=403,
            )
        if not session_id or session_id != expected_session_id:
            raise TaskSchedulerError(
                "UNAUTHORIZED_SESSION",
                "Desktop channel session verification failed.",
                status_code=403,
            )

        if not request.allocate_task_tab and not request.authorized_tab_id:
            raise TaskSchedulerError(
                "INVALID_TAB",
                "An authorized normal tab ID is required unless allocating a task tab.",
                status_code=400,
            )

        # Validate workflow definition & parameters eagerly BEFORE queuing.
        wf_def = None
        if request.workflow_id:
            try:
                wf_def = self.workflows.get(
                    request.workflow_id, request.workflow_version
                )
                self.workflows.validate_inputs(wf_def, request.inputs)
            except WorkflowError as exc:
                raise TaskSchedulerError(
                    exc.code, exc.message, status_code=400
                ) from None

        queued_now = self._queued_count()
        if queued_now >= self.resources.limits.max_queue_size:
            self.resources.record_backpressure()
            raise TaskSchedulerError(
                "QUEUE_FULL",
                "Task queue capacity reached; try again once active work finishes.",
                status_code=429,
            )

        task_id = request.task_id or f"task_{uuid4().hex[:12]}"
        if task_id in self._tasks:
            raise TaskSchedulerError(
                "DUPLICATE_TASK_ID",
                "Task ID already exists.",
                status_code=409,
            )

        # Reject circular or unknown dependencies cleanly.
        for dep_id in request.depends_on_task_ids:
            if dep_id == task_id or dep_id not in self._tasks:
                raise TaskSchedulerError(
                    "INVALID_DEPENDENCY",
                    f"Dependency task '{dep_id}' does not exist.",
                    status_code=400,
                )

        self._prune_finished()
        self._seq += 1
        now_mono = time.monotonic()
        task = _ManagedTask(
            task_id=task_id,
            command_id=task_id,
            session_id=session_id,
            expected_session_id=expected_session_id,
            request=request,
            state=TaskState.QUEUED,
            priority=request.priority,
            seq=self._seq,
            created_at=utc_iso_now(),
            created_mono=now_mono,
            expires_mono=now_mono + (request.deadline_ms / 1000.0),
            emergency_generation=self.coordinator.emergency_generation,
            execution_scope="normal",
            execution_mode=request.execution_mode,
            authorized_tab_id=request.authorized_tab_id or "__pending_task_tab__",
            task_owned_tab_id=request.task_owned_tab_id,
            release_task_tab_on_finish=request.release_task_tab_on_finish,
            awaiting_tab_allocation=bool(
                request.allocate_task_tab and not request.authorized_tab_id
            ),
            workflow_id=wf_def.workflow_id if wf_def else None,
            workflow_version=wf_def.version if wf_def else None,
            schedule_id=request.schedule_id,
            target_url=request.target_url or "",
            total_steps=len(wf_def.steps) if wf_def else 0,
            recoverable=bool(wf_def.read_only) if wf_def else False,
            on_finished=[on_finished] if on_finished else [],
        )
        self._tasks[task_id] = task
        heapq.heappush(self._heap, (float(task.priority), task.seq, task_id))
        self.resources.set_queued_count(self._queued_count())
        self._publish_task(task)
        if task.awaiting_tab_allocation:
            self._emit_event(
                {
                    "type": "allocate_task_tab",
                    "task_id": task.task_id,
                    "session_id": task.session_id,
                    "execution_scope": "normal",
                    "emergency_generation": task.emergency_generation,
                    "target_url": task.target_url or "",
                    "allowed_origins": list(wf_def.allowed_origins)
                    if wf_def
                    else ["http://127.0.0.1:*", "http://localhost:*"],
                }
            )
        self._wakeup.set()
        return task.snapshot()

    def attach_task_tab(
        self, task_id: str, *, tab_id: str, session_id: str
    ) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskSchedulerError("TASK_NOT_FOUND", "Unknown task", status_code=404)
        if task.session_id != session_id:
            raise TaskSchedulerError(
                "UNAUTHORIZED_SESSION", "Session mismatch", status_code=403
            )
        if not task.awaiting_tab_allocation:
            raise TaskSchedulerError(
                "TAB_ALREADY_ATTACHED", "Task tab already bound", status_code=409
            )
        if (
            task.state in TERMINAL_TASK_STATES
            or task.emergency_generation != self.coordinator.emergency_generation
        ):
            raise TaskSchedulerError(
                "TASK_TERMINAL", "Task has already finished", status_code=409
            )
        task.authorized_tab_id = tab_id
        task.task_owned_tab_id = tab_id
        task.awaiting_tab_allocation = False
        task.tab_attached_event.set()
        self._publish_task(task)
        self._wakeup.set()
        return task.snapshot()

    async def _dispatch_loop(self) -> None:
        while not self._stopping:
            await self._wakeup.wait()
            self._wakeup.clear()
            while not self._stopping and self._heap:
                # Re-score queued priorities with gentle aging (-0.15 per second) to prevent starvation
                now_mono = time.monotonic()
                rescored: list[tuple[float, int, str]] = []
                while self._heap:
                    _, seq, tid = heapq.heappop(self._heap)
                    t = self._tasks.get(tid)
                    if t is None or t.state != TaskState.QUEUED:
                        continue
                    if t.emergency_generation != self.coordinator.emergency_generation:
                        self._terminate_direct(
                            t,
                            TaskState.CANCELLED,
                            CommandError(
                                code="EMERGENCY_STOPPED",
                                message="Task halted by emergency stop before starting.",
                            ),
                        )
                        continue
                    if now_mono > t.expires_mono:
                        self._terminate_direct(
                            t,
                            TaskState.TIMED_OUT,
                            CommandError(
                                code="TIMED_OUT",
                                message="Queued task expired before execution started.",
                            ),
                        )
                        continue
                    wait_secs = max(0.0, now_mono - t.created_mono)
                    effective = max(0.1, float(t.priority) - (wait_secs * 0.15))
                    rescored.append((effective, seq, tid))
                if not rescored:
                    break
                heapq.heapify(rescored)
                self._heap = rescored

                # Launch highest-priority eligible task whose dependencies & tab lock are ready
                launched_any = False
                deferred: list[tuple[float, int, str]] = []
                while self._heap:
                    eff, seq, tid = heapq.heappop(self._heap)
                    t = self._tasks.get(tid)
                    if t is None or t.state != TaskState.QUEUED:
                        continue
                    deps_ready, dep_failed_err = self._check_dependencies(t)
                    if dep_failed_err is not None:
                        self._terminate_direct(t, TaskState.FAILED, dep_failed_err)
                        continue
                    if t.paused_in_queue:
                        deferred.append((eff, seq, tid))
                        continue
                    if not deps_ready:
                        deferred.append((eff, seq, tid))
                        continue
                    if t.worker_task is None:
                        t.state = TaskState.PLANNING
                        self._publish_task(t)
                        t.worker_task = asyncio.create_task(self._run_worker(t))
                        launched_any = True
                for item in deferred:
                    heapq.heappush(self._heap, item)
                self.resources.set_queued_count(self._queued_count())
                if not launched_any:
                    break

    def _check_dependencies(
        self, task: _ManagedTask
    ) -> tuple[bool, CommandError | None]:
        for dep_id in task.request.depends_on_task_ids:
            dep = self._tasks.get(dep_id)
            if dep is None:
                return False, CommandError(
                    code="DEPENDENCY_MISSING",
                    message=f"Dependency '{dep_id}' is missing.",
                )
            if dep.state == TaskState.COMPLETED:
                continue
            if dep.state in TERMINAL_TASK_STATES:
                return False, CommandError(
                    code="DEPENDENCY_FAILED",
                    message=f"Dependency '{dep_id}' ended in state {dep.state.value}.",
                )
            return False, None
        return True, None

    def _terminate_direct(
        self, task: _ManagedTask, state: TaskState, err: CommandError
    ) -> None:
        task.state = state
        task.error = err
        task.done_event.set()
        self.resources.set_queued_count(self._queued_count())
        self._publish_task(task)
        self._request_tab_release_if_needed(task)
        self._run_finish_callbacks(task)

    def _run_finish_callbacks(self, task: _ManagedTask) -> None:
        for cb in task.on_finished:
            try:
                maybe = cb(task)
                if asyncio.iscoroutine(maybe):
                    asyncio.create_task(maybe)
            except (RuntimeError, ValueError, TypeError) as exc:
                logger.warning("Task completion callback failed: %s", exc)
        self._wakeup.set()

    def _request_tab_release_if_needed(self, task: _ManagedTask) -> None:
        if (
            task.task_owned_tab_id
            and task.release_task_tab_on_finish
            and task.state != TaskState.UNCERTAIN
        ):
            self._emit_event(
                {
                    "type": "release_task_tab",
                    "task_id": task.task_id,
                    "tab_id": task.task_owned_tab_id,
                    "session_id": task.session_id,
                }
            )

    async def _run_worker(self, task: _ManagedTask) -> None:
        async with self.resources.task_slot():
            try:
                await task.pause_event.wait()
                if task.awaiting_tab_allocation:
                    rem_alloc = max(0.2, task.expires_mono - time.monotonic())
                    await asyncio.wait_for(
                        task.tab_attached_event.wait(), timeout=rem_alloc
                    )
                await task.pause_event.wait()

                if task.emergency_generation != self.coordinator.emergency_generation:
                    self._terminate_direct(
                        task,
                        TaskState.CANCELLED,
                        CommandError(
                            code="EMERGENCY_STOPPED",
                            message="Task cancelled due to emergency stop.",
                        ),
                    )
                    return

                rem_ms = max(100, int((task.expires_mono - time.monotonic()) * 1000))
                pre_resolution = None
                allowed_origins: list[str] | None = None
                instruction = task.request.instruction
                wf_def = None
                if task.workflow_id:
                    wf_def = self.workflows.get(task.workflow_id, task.workflow_version)
                    cleaned_inputs = self.workflows.validate_inputs(
                        wf_def, task.request.inputs
                    )
                    pre_resolution = self.workflows.compile_resolution(
                        defn=wf_def,
                        validated_inputs=cleaned_inputs,
                        command_id=task.command_id,
                        authorized_tab_id=task.authorized_tab_id,
                    )
                    allowed_origins = list(wf_def.allowed_origins)
                    if not instruction:
                        instruction = f"Run workflow {wf_def.name}"

                submission = CommandSubmission(
                    command_id=task.command_id,
                    task_id=task.task_id,
                    conversation_id=task.request.conversation_id,
                    instruction=instruction,
                    authorized_tab_id=task.authorized_tab_id,
                    execution_scope="normal",
                    execution_mode=task.execution_mode,
                    priority=task.priority,
                    deadline_ms=rem_ms,
                    approval_ttl_ms=task.request.approval_ttl_ms,
                    browser_context=task.request.browser_context,
                    workflow_id=task.workflow_id,
                    workflow_version=task.workflow_version,
                    schedule_id=task.schedule_id,
                    task_owned_tab_id=task.task_owned_tab_id,
                    release_task_tab_on_finish=task.release_task_tab_on_finish,
                    depends_on_task_ids=list(task.request.depends_on_task_ids),
                )

                result = await self.coordinator.execute_managed_command(
                    submission=submission,
                    session_id=task.session_id,
                    expected_session_id=task.expected_session_id,
                    pre_resolution=pre_resolution,
                    allowed_origins=allowed_origins,
                )
                task.result = result
                task.state = result.state
                task.error = result.error
                task.dispatched_side_effect = result.dispatched_side_effect
                task.recoverable = result.recoverable
                task.done_event.set()
                self._publish_task(task)
            except TimeoutError:
                self._terminate_direct(
                    task,
                    TaskState.TIMED_OUT,
                    CommandError(
                        code="TIMED_OUT",
                        message="Task deadline expired waiting for tab or worker slot.",
                    ),
                )
            except asyncio.CancelledError:
                self._terminate_direct(
                    task,
                    TaskState.CANCELLED,
                    CommandError(code="CANCELLED", message="Task was cancelled."),
                )
            except (
                TaskSchedulerError,
                WorkflowError,
                RuntimeError,
                ValueError,
                TypeError,
                OSError,
            ) as exc:
                self._terminate_direct(
                    task,
                    TaskState.FAILED,
                    CommandError(code="SCHEDULER_ERROR", message=str(exc)[:200]),
                )
            finally:
                task.done_event.set()
                self.resources.set_queued_count(self._queued_count())
                self._request_tab_release_if_needed(task)
                self._run_finish_callbacks(task)

    async def pause_task(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is not None:
            if task.state in TERMINAL_TASK_STATES or task.state == TaskState.PAUSED:
                return task.snapshot()
            if task.command_id in self.coordinator._records:
                res = await self.coordinator.pause(task.command_id)
                task.result = res
                task.state = res.state
                self._publish_task(task)
                return task.snapshot()
            task.paused_in_queue = True
            task.pause_event.clear()
            task.state = TaskState.PAUSED
            self._publish_task(task)
            return task.snapshot()
        # Fallback for foreground commands directly tracked in coordinator
        res = await self.coordinator.pause(task_id)
        return res.model_dump()

    async def resume_task(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is not None:
            if task.emergency_generation != self.coordinator.emergency_generation:
                raise TaskSchedulerError(
                    "EMERGENCY_STOPPED",
                    "Task was halted by Emergency Stop and cannot resume; start a fresh task.",
                    status_code=409,
                )
            if task.state == TaskState.PAUSED and task.paused_in_queue:
                task.paused_in_queue = False
                if task.worker_task is None:
                    task.state = TaskState.QUEUED
                    task.pause_event.set()
                    heapq.heappush(
                        self._heap, (float(task.priority), task.seq, task_id)
                    )
                    self.resources.set_queued_count(self._queued_count())
                    self._publish_task(task)
                    self._wakeup.set()
                else:
                    task.state = TaskState.RUNNING
                    task.pause_event.set()
                    self._publish_task(task)
                return task.snapshot()
            if task.command_id in self.coordinator._records:
                res = await self.coordinator.resume(task.command_id)
                task.result = res
                task.state = res.state
                self._publish_task(task)
                return task.snapshot()
            if task.state == TaskState.INTERRUPTED:
                return self.resume_interrupted_task(
                    task_id,
                    session_id=task.session_id,
                    expected_session_id=task.expected_session_id,
                )
        res = await self.coordinator.resume(task_id)
        return res.model_dump()

    async def cancel_task(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is not None:
            if task.state in TERMINAL_TASK_STATES:
                return task.snapshot()
            task.tab_attached_event.set()
            task.pause_event.set()
            if task.command_id in self.coordinator._records:
                res = await self.coordinator.cancel(task.command_id)
                task.result = res
                task.state = res.state
            else:
                self._terminate_direct(
                    task,
                    TaskState.CANCELLED,
                    CommandError(code="CANCELLED", message="Task was cancelled."),
                )
            if task.worker_task is not None and not task.worker_task.done():
                task.worker_task.cancel()
            self._publish_task(task)
            self._wakeup.set()
            return task.snapshot()
        res = await self.coordinator.cancel(task_id)
        return res.model_dump()

    def delete_task(self, task_id: str) -> dict[str, bool]:
        task = self._tasks.get(task_id)
        if task is not None:
            if task.state not in TERMINAL_TASK_STATES:
                raise TaskSchedulerError(
                    "TASK_STILL_ACTIVE",
                    "Pause or cancel an active task before deleting it.",
                    status_code=409,
                )
            self._tasks.pop(task_id, None)
            self._emit_event({"type": "task_deleted", "task_id": task_id})
            return {"deleted": True}
        if self.coordinator.delete_record(task_id):
            self._emit_event({"type": "task_deleted", "task_id": task_id})
            return {"deleted": True}
        raise TaskSchedulerError("TASK_NOT_FOUND", "Unknown task", status_code=404)

    async def emergency_stop(self, session_id: str | None = None) -> dict[str, Any]:
        res = await self.coordinator.emergency_stop(session_id)
        new_gen = int(
            res.get("emergency_generation", self.coordinator.emergency_generation)
        )
        stopped = list(res.get("stopped_command_ids") or [])
        for tid, task in list(self._tasks.items()):
            if session_id and task.session_id != session_id:
                continue
            if task.state not in TERMINAL_TASK_STATES:
                task.tab_attached_event.set()
                task.pause_event.set()
                if task.state in {TaskState.QUEUED, TaskState.PAUSED}:
                    self._terminate_direct(
                        task,
                        TaskState.CANCELLED,
                        CommandError(
                            code="EMERGENCY_STOPPED",
                            message="Task halted immediately by Emergency Stop.",
                        ),
                    )
                if task.worker_task is not None and not task.worker_task.done():
                    task.worker_task.cancel()
                if tid not in stopped:
                    stopped.append(tid)
        if self._schedule_halt_callback is not None:
            self._schedule_halt_callback(new_gen)
        self._emit_event(
            {
                "type": "emergency_stop",
                "emergency_generation": new_gen,
                "stopped_command_ids": stopped,
                "uncertain_command_ids": res.get("uncertain_command_ids") or [],
            }
        )
        return {
            "stopped_command_ids": stopped,
            "uncertain_command_ids": res.get("uncertain_command_ids") or [],
            "emergency_generation": new_gen,
        }

    def restore_checkpoints(
        self, checkpoints: list[dict[str, Any]], *, session_id: str
    ) -> list[dict[str, Any]]:
        """Validate persisted checkpoints on startup without auto-executing side effects."""
        restored: list[dict[str, Any]] = []
        for raw in checkpoints:
            try:
                cp = TaskCheckpointPayload.model_validate(raw)
            except (ValidationError, ValueError, TypeError):
                continue
            if cp.execution_scope != "normal" or not cp.authorized_tab_id:
                continue
            # Never auto-retry uncertain or dispatched side-effecting tasks
            was_uncertain = cp.was_uncertain or cp.dispatched_side_effect
            target_state = (
                TaskState.UNCERTAIN if was_uncertain else TaskState.INTERRUPTED
            )
            recoverable = bool(cp.recoverable and not was_uncertain)
            err = (
                CommandError(
                    code="UNCERTAIN_AFTER_RESTART",
                    message=(
                        "Action may already have occurred before shutdown; automatic retry is disabled. "
                        "Inspect the target page before taking further action."
                    ),
                )
                if was_uncertain
                else CommandError(
                    code="INTERRUPTED_BY_RESTART",
                    message="Task was interrupted by application restart and awaits fresh confirmation.",
                )
            )
            if cp.task_id in self._tasks:
                restored.append(self._tasks[cp.task_id].snapshot())
                continue
            task = _ManagedTask(
                task_id=cp.task_id,
                command_id=cp.task_id,
                session_id=session_id,
                expected_session_id=session_id,
                request=TaskSubmissionRequest(
                    task_id=cp.task_id,
                    instruction=cp.sanitized_instruction or cp.title,
                    workflow_id=cp.workflow_id,
                    workflow_version=cp.workflow_version,
                    schedule_id=cp.schedule_id,
                    authorized_tab_id=cp.authorized_tab_id,
                    execution_scope="normal",
                    execution_mode=cp.execution_mode,
                    target_url=cp.target_url or None,
                ),
                state=target_state,
                priority=5,
                seq=0,
                created_at=cp.created_at,
                created_mono=time.monotonic(),
                expires_mono=time.monotonic() + 30.0,
                emergency_generation=self.coordinator.emergency_generation,
                execution_scope="normal",
                execution_mode=cp.execution_mode,
                authorized_tab_id=cp.authorized_tab_id,
                workflow_id=cp.workflow_id,
                workflow_version=cp.workflow_version,
                schedule_id=cp.schedule_id,
                target_origin=cp.target_origin,
                target_url=cp.target_url,
                target_title=cp.last_known_title,
                paused_at_step_id=cp.paused_at_step_id,
                completed_step_ids=list(cp.completed_step_ids),
                total_steps=cp.total_steps,
                dispatched_side_effect=cp.dispatched_side_effect,
                recoverable=recoverable,
                error=err,
            )
            task.done_event.set()
            self._tasks[task.task_id] = task
            restored.append(task.snapshot())
        return restored

    def resume_interrupted_task(
        self,
        task_id: str,
        *,
        session_id: str,
        expected_session_id: str,
        authorized_tab_id: str | None = None,
    ) -> dict[str, Any]:
        """Re-submit an interrupted safe checkpoint as a fresh validated run (no old approvals)."""
        prev = self._tasks.get(task_id)
        if prev is None:
            raise TaskSchedulerError("TASK_NOT_FOUND", "Unknown task", status_code=404)
        if prev.execution_scope != "normal":
            raise TaskSchedulerError(
                "PRIVATE_TAB_DENIED",
                "Private session checkpoints cannot be restored.",
                status_code=403,
            )
        if (
            prev.state == TaskState.UNCERTAIN
            or prev.dispatched_side_effect
            or not prev.recoverable
        ):
            raise TaskSchedulerError(
                "UNCERTAIN_NO_AUTO_RETRY",
                "This task had a dispatched or uncertain side effect and cannot be automatically resumed.",
                status_code=409,
            )
        if prev.state != TaskState.INTERRUPTED:
            raise TaskSchedulerError(
                "TASK_NOT_INTERRUPTED",
                "Only interrupted tasks can be recovered here.",
                status_code=409,
            )
        new_id = f"{task_id}_r{int(time.time()) % 10000}"
        target_tab = authorized_tab_id or prev.authorized_tab_id
        # Mark old interrupted record as replaced cleanly
        prev.recoverable = False
        return self.submit_task(
            TaskSubmissionRequest(
                task_id=new_id,
                instruction=prev.request.instruction,
                workflow_id=prev.workflow_id,
                workflow_version=prev.workflow_version,
                inputs=dict(prev.request.inputs),
                authorized_tab_id=target_tab,
                execution_scope="normal",
                execution_mode=prev.execution_mode,
                priority=4,
                deadline_ms=prev.request.deadline_ms,
                allocate_task_tab=False,
                target_url=prev.target_url or None,
            ),
            session_id=session_id,
            expected_session_id=expected_session_id,
        )

    def get_task(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is not None:
            return task.snapshot()
        rec = self.coordinator.get(task_id)
        return rec.model_dump()

    def list_tasks(self, session_id: str | None = None) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for rec in self.coordinator.list_records(session_id=session_id):
            key = rec.task_id or rec.command_id
            seen[key] = rec.model_dump()
        for tid, task in self._tasks.items():
            if session_id and task.session_id != session_id:
                continue
            seen[tid] = task.snapshot()
        return list(seen.values())

    def export_checkpoints(self, session_id: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for task in self._tasks.values():
            if session_id and task.session_id != session_id:
                continue
            cp = task.to_checkpoint()
            if cp is not None:
                out.append(cp.model_dump())
        return out

    async def stream_events(self) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._stream_subscribers.append(queue)
        try:
            yield {
                "type": "snapshot",
                "tasks": self.list_tasks(),
                "metrics": self.resources.metrics(),
                "emergency_generation": self.coordinator.emergency_generation,
            }
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if queue in self._stream_subscribers:
                self._stream_subscribers.remove(queue)

    def _prune_finished(self) -> None:
        if len(self._tasks) < self._max_retained:
            return
        terminal = [
            tid
            for tid, task in self._tasks.items()
            if task.state in TERMINAL_TASK_STATES
            and task.state != TaskState.INTERRUPTED
        ]
        for tid in terminal[: max(1, len(terminal) // 2)]:
            self._tasks.pop(tid, None)
