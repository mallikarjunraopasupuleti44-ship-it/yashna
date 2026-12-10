"""Optional runtime-only local task schedules for read-only local acceptance workflows."""

from __future__ import annotations

import asyncio
import contextlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .scheduler import TaskScheduler, TaskSchedulerError, TaskSubmissionRequest
from .workflows import WorkflowError, WorkflowRegistry, origin_matches_patterns

_TIME_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_LOCAL_ORIGINS = ("http://127.0.0.1", "http://localhost")


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _parse_iso(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_local_now().tzinfo or UTC)
    return dt


class ScheduleError(Exception):
    """Structured error for schedule validation, policy blocks, or lookups."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ScheduleSubmission(BaseModel):
    """Explicit user request to create an active-runtime local scheduled workflow."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schedule_id: str | None = Field(default=None, max_length=96)
    name: str = Field(min_length=2, max_length=96)
    workflow_id: str = Field(min_length=3, max_length=96)
    workflow_version: str | None = Field(default=None, max_length=24)
    authorized_tab_id: str = Field(default="", max_length=128)
    allowed_origin: str = Field(min_length=7, max_length=256)
    execution_scope: str = Field(default="normal", max_length=32)
    schedule_kind: Literal["once", "interval", "daily"] = "interval"
    run_at: str | None = Field(default=None, max_length=64)
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    daily_time: str | None = Field(default=None, max_length=8)
    timezone_name: str = Field(default="local", max_length=64)
    missed_run_policy: Literal["skip", "run_once"] = "skip"
    enabled: bool = True
    priority: int = Field(default=7, ge=1, le=10)
    deadline_ms: int = Field(default=25000, ge=500, le=120000)
    inputs: dict[str, Any] = Field(default_factory=dict)
    allocate_task_tab: bool = False
    target_url: str | None = Field(default=None, max_length=512)

    @field_validator("daily_time")
    @classmethod
    def _v_daily_time(cls, value: str | None) -> str | None:
        if value is not None and not _TIME_HHMM_RE.fullmatch(value):
            raise ValueError("daily_time must be HH:MM (24-hour)")
        return value


class ScheduleUpdate(BaseModel):
    """Mutable settings allowed for editing an existing local schedule."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str | None = Field(default=None, min_length=2, max_length=96)
    enabled: bool | None = None
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    daily_time: str | None = Field(default=None, max_length=8)
    run_at: str | None = Field(default=None, max_length=64)
    missed_run_policy: Literal["skip", "run_once"] | None = None
    authorized_tab_id: str | None = Field(default=None, max_length=128)
    inputs: dict[str, Any] | None = None


class ScheduledTaskRecord(BaseModel):
    """Serializable local schedule state stored in encrypted SQLite when opted in."""

    model_config = ConfigDict(extra="forbid")

    schedule_id: str
    session_id: str = ""
    name: str
    workflow_id: str
    workflow_version: str
    authorized_tab_id: str
    allowed_origin: str
    schedule_kind: Literal["once", "interval", "daily"]
    run_at: str | None = None
    interval_seconds: int | None = None
    daily_time: str | None = None
    timezone_name: str = "local"
    missed_run_policy: Literal["skip", "run_once"] = "skip"
    enabled: bool = True
    halted_by_emergency: bool = False
    emergency_generation: int = 0
    priority: int = 7
    deadline_ms: int = 25000
    inputs: dict[str, Any] = Field(default_factory=dict)
    allocate_task_tab: bool = False
    target_url: str | None = None
    runtime_active_only: Literal[True] = True
    next_run_at: str | None = None
    last_run_at: str | None = None
    last_run_slot: str | None = None
    active_task_id: str | None = None
    last_status: str = "idle"
    run_count: int = 0
    missed_skipped_count: int = 0
    created_at: str
    updated_at: str


class ScheduleManager:
    """In-runtime scheduler timer bounded to local read-only workflows."""

    def __init__(
        self,
        scheduler: TaskScheduler,
        workflows: WorkflowRegistry,
        *,
        tick_interval_seconds: float = 0.25,
    ) -> None:
        self.scheduler = scheduler
        self.workflows = workflows
        self._tick_interval = tick_interval_seconds
        self._schedules: dict[str, ScheduledTaskRecord] = {}
        self._loop_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._dispatch_lock = asyncio.Lock()
        self.scheduler.bind_schedule_halt_callback(self.halt_for_emergency)

    def ensure_started(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._stopping = False
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            self._loop_task = loop.create_task(self._ticker())

    async def shutdown(self) -> None:
        self._stopping = True
        if self._loop_task is not None and not self._loop_task.done():
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task

    def _validate_policy(
        self, sub: ScheduleSubmission, session_id: str, expected_session_id: str
    ) -> str:
        if sub.execution_scope == "private":
            raise ScheduleError(
                "PRIVATE_TAB_DENIED",
                "Schedules are disabled in private browsing windows.",
                status_code=403,
            )
        if sub.execution_scope != "normal":
            raise ScheduleError("SCOPE_DENIED", "Normal browsing scope required.", 403)
        if not session_id or session_id != expected_session_id:
            raise ScheduleError("UNAUTHORIZED_SESSION", "Session check failed.", 403)

        norm_origin = sub.allowed_origin.rstrip("/").lower()
        if not norm_origin.startswith(_LOCAL_ORIGINS):
            raise ScheduleError(
                "SCHEDULE_ORIGIN_RESTRICTED",
                "Scheduled automation is restricted to the controlled local acceptance environment.",
                status_code=403,
            )

        try:
            wf = self.workflows.get(sub.workflow_id, sub.workflow_version)
            self.workflows.validate_inputs(wf, sub.inputs)
        except WorkflowError as exc:
            raise ScheduleError(exc.code, exc.message, status_code=400) from None

        if not wf.read_only or any(
            cap.startswith("whatsapp.") for cap in wf.required_capabilities
        ):
            raise ScheduleError(
                "SCHEDULE_READONLY_REQUIRED",
                "Scheduled tasks in this milestone only support approved read-only workflows.",
                status_code=403,
            )
        if not origin_matches_patterns(norm_origin, wf.allowed_origins):
            raise ScheduleError(
                "ORIGIN_MISMATCH",
                f"Workflow '{wf.workflow_id}' does not allow origin '{sub.allowed_origin}'.",
                status_code=403,
            )
        if not sub.allocate_task_tab and not sub.authorized_tab_id:
            raise ScheduleError(
                "INVALID_TAB",
                "Provide an authorized normal tab ID or enable dedicated background tab allocation.",
                status_code=400,
            )
        return wf.version

    def _compute_initial_next_run(self, sub: ScheduleSubmission) -> str | None:
        now = _local_now()
        if sub.schedule_kind == "once":
            if not sub.run_at:
                raise ScheduleError(
                    "MISSING_RUN_AT", "One-time schedule requires run_at.", 400
                )
            return _parse_iso(sub.run_at).isoformat()
        if sub.schedule_kind == "interval":
            secs = sub.interval_seconds or 60
            return (now + timedelta(seconds=secs)).isoformat()
        if not sub.daily_time:
            raise ScheduleError(
                "MISSING_DAILY_TIME", "Daily schedule requires HH:MM.", 400
            )
        hh, mm = (int(p) for p in sub.daily_time.split(":"))
        candidate = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate.isoformat()

    def create(
        self,
        sub: ScheduleSubmission,
        *,
        session_id: str,
        expected_session_id: str,
    ) -> ScheduledTaskRecord:
        self.ensure_started()
        wf_ver = self._validate_policy(sub, session_id, expected_session_id)
        sid = sub.schedule_id or f"sched_{uuid4().hex[:10]}"
        if sid in self._schedules:
            raise ScheduleError(
                "DUPLICATE_SCHEDULE_ID", "Schedule ID already exists.", 409
            )
        now_iso = _local_now().isoformat()
        next_run = self._compute_initial_next_run(sub)
        rec = ScheduledTaskRecord(
            schedule_id=sid,
            session_id=session_id,
            name=sub.name,
            workflow_id=sub.workflow_id,
            workflow_version=wf_ver,
            authorized_tab_id=sub.authorized_tab_id,
            allowed_origin=sub.allowed_origin.rstrip("/"),
            schedule_kind=sub.schedule_kind,
            run_at=sub.run_at,
            interval_seconds=sub.interval_seconds,
            daily_time=sub.daily_time,
            timezone_name=sub.timezone_name or "local",
            missed_run_policy=sub.missed_run_policy,
            enabled=sub.enabled,
            halted_by_emergency=False,
            emergency_generation=self.scheduler.coordinator.emergency_generation,
            priority=sub.priority,
            deadline_ms=sub.deadline_ms,
            inputs=dict(sub.inputs),
            allocate_task_tab=sub.allocate_task_tab,
            target_url=sub.target_url,
            next_run_at=next_run,
            created_at=now_iso,
            updated_at=now_iso,
        )
        self._schedules[sid] = rec
        return rec

    def update(
        self,
        schedule_id: str,
        patch: ScheduleUpdate,
        *,
        session_id: str,
        expected_session_id: str,
    ) -> ScheduledTaskRecord:
        if not session_id or session_id != expected_session_id:
            raise ScheduleError("UNAUTHORIZED_SESSION", "Session check failed.", 403)
        rec = self._schedules.get(schedule_id)
        if rec is None:
            raise ScheduleError("SCHEDULE_NOT_FOUND", "Unknown schedule.", 404)
        wf = self.workflows.get(rec.workflow_id, rec.workflow_version)
        updates: dict[str, Any] = {"updated_at": _local_now().isoformat()}
        if patch.name is not None:
            updates["name"] = patch.name
        if patch.missed_run_policy is not None:
            updates["missed_run_policy"] = patch.missed_run_policy
        if patch.authorized_tab_id is not None:
            updates["authorized_tab_id"] = patch.authorized_tab_id
        if patch.inputs is not None:
            try:
                self.workflows.validate_inputs(wf, patch.inputs)
            except WorkflowError as exc:
                raise ScheduleError(exc.code, exc.message, 400) from None
            updates["inputs"] = dict(patch.inputs)
        if patch.interval_seconds is not None:
            updates["interval_seconds"] = patch.interval_seconds
        if patch.daily_time is not None:
            if not _TIME_HHMM_RE.fullmatch(patch.daily_time):
                raise ScheduleError("INVALID_TIME", "daily_time must be HH:MM", 400)
            updates["daily_time"] = patch.daily_time
        if patch.run_at is not None:
            updates["run_at"] = _parse_iso(patch.run_at).isoformat()
            updates["next_run_at"] = updates["run_at"]
        if patch.enabled is True:
            updates["enabled"] = True
            updates["halted_by_emergency"] = False
            updates["emergency_generation"] = (
                self.scheduler.coordinator.emergency_generation
            )
            if rec.next_run_at is None and rec.schedule_kind == "interval":
                secs = int(updates.get("interval_seconds", rec.interval_seconds or 60))
                updates["next_run_at"] = (
                    _local_now() + timedelta(seconds=secs)
                ).isoformat()
        elif patch.enabled is False:
            updates["enabled"] = False
        updated = rec.model_copy(update=updates)
        self._schedules[schedule_id] = updated
        return updated

    def delete(self, schedule_id: str) -> dict[str, bool]:
        if schedule_id not in self._schedules:
            raise ScheduleError("SCHEDULE_NOT_FOUND", "Unknown schedule.", 404)
        self._schedules.pop(schedule_id, None)
        return {"deleted": True}

    def list_schedules(self) -> list[dict[str, Any]]:
        return [s.model_dump() for s in self._schedules.values()]

    def restore_schedules(
        self, raw_records: list[dict[str, Any]], *, session_id: str
    ) -> list[dict[str, Any]]:
        """Restore persisted read-only local schedules safely with missed-run policy respected."""
        self.ensure_started()
        restored: list[dict[str, Any]] = []
        now = _local_now()
        current_gen = self.scheduler.coordinator.emergency_generation
        for raw in raw_records:
            try:
                rec = ScheduledTaskRecord.model_validate(raw)
            except (ValidationError, ValueError, TypeError):
                continue
            if not rec.allowed_origin.lower().startswith(_LOCAL_ORIGINS):
                continue
            try:
                wf = self.workflows.get(rec.workflow_id, rec.workflow_version)
                if not wf.read_only:
                    continue
            except WorkflowError:
                continue
            updates: dict[str, Any] = {
                "session_id": session_id,
                "active_task_id": None,
                "emergency_generation": current_gen,
            }
            if rec.halted_by_emergency:
                updates["enabled"] = False
            if rec.next_run_at and rec.missed_run_policy == "skip":
                due = _parse_iso(rec.next_run_at)
                if due < now - timedelta(seconds=2):
                    if rec.schedule_kind == "interval":
                        secs = rec.interval_seconds or 60
                        updates["next_run_at"] = (
                            now + timedelta(seconds=secs)
                        ).isoformat()
                        updates["missed_skipped_count"] = rec.missed_skipped_count + 1
                    elif rec.schedule_kind == "once":
                        updates["enabled"] = False
                        updates["next_run_at"] = None
                        updates["last_status"] = "missed_skipped"
                        updates["missed_skipped_count"] = rec.missed_skipped_count + 1
            cleaned = rec.model_copy(update=updates)
            self._schedules[cleaned.schedule_id] = cleaned
            restored.append(cleaned.model_dump())
        return restored

    def halt_for_emergency(self, new_generation: int) -> None:
        for sid, rec in list(self._schedules.items()):
            if rec.emergency_generation < new_generation:
                self._schedules[sid] = rec.model_copy(
                    update={
                        "enabled": False,
                        "halted_by_emergency": True,
                        "active_task_id": None,
                        "last_status": "halted_by_emergency",
                        "updated_at": _local_now().isoformat(),
                    }
                )

    async def process_due_schedules(self, now: datetime | None = None) -> list[str]:
        """Evaluate all enabled schedules once, suppressing missed/duplicate triggers cleanly."""
        launched_task_ids: list[str] = []
        async with self._dispatch_lock:
            ref_now = now or _local_now()
            current_gen = self.scheduler.coordinator.emergency_generation
            for sid, rec in list(self._schedules.items()):
                if not rec.enabled or rec.halted_by_emergency:
                    continue
                if rec.emergency_generation != current_gen:
                    self._schedules[sid] = rec.model_copy(
                        update={"enabled": False, "halted_by_emergency": True}
                    )
                    continue
                if not rec.next_run_at:
                    continue
                due = _parse_iso(rec.next_run_at)
                if ref_now < due:
                    continue

                # Duplicate suppression while a previous run for this schedule is still active
                if rec.active_task_id:
                    continue

                # Missed-run policy evaluation
                if rec.schedule_kind == "interval":
                    secs = rec.interval_seconds or 60
                    grace = max(5.0, min(float(secs), 60.0))
                else:
                    grace = 60.0

                overdue_secs = (ref_now - due).total_seconds()
                if overdue_secs > grace and rec.missed_run_policy == "skip":
                    next_iso = self._advance_next_run(rec, ref_now)
                    self._schedules[sid] = rec.model_copy(
                        update={
                            "next_run_at": next_iso,
                            "enabled": rec.schedule_kind != "once",
                            "last_status": "missed_skipped",
                            "missed_skipped_count": rec.missed_skipped_count + 1,
                            "updated_at": ref_now.isoformat(),
                        }
                    )
                    continue

                slot_key = f"{rec.schedule_kind}:{due.isoformat()}"
                if rec.last_run_slot == slot_key:
                    continue

                tid = await self._launch_schedule_task(rec, slot_key, ref_now)
                if tid:
                    launched_task_ids.append(tid)
        return launched_task_ids

    def _advance_next_run(
        self, rec: ScheduledTaskRecord, ref_now: datetime
    ) -> str | None:
        if rec.schedule_kind == "once":
            return None
        if rec.schedule_kind == "interval":
            secs = rec.interval_seconds or 60
            return (ref_now + timedelta(seconds=secs)).isoformat()
        hh, mm = (int(p) for p in (rec.daily_time or "09:00").split(":"))
        nxt = ref_now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= ref_now:
            nxt += timedelta(days=1)
        return nxt.isoformat()

    async def _launch_schedule_task(
        self, rec: ScheduledTaskRecord, slot_key: str, ref_now: datetime
    ) -> str | None:
        task_id = f"sched_{rec.schedule_id}_{rec.run_count + 1}"

        def _on_done(task: Any) -> None:
            cur = self._schedules.get(rec.schedule_id)
            if cur is not None:
                self._schedules[rec.schedule_id] = cur.model_copy(
                    update={
                        "active_task_id": None,
                        "last_status": task.state.value,
                        "updated_at": _local_now().isoformat(),
                    }
                )

        try:
            snap = self.scheduler.submit_task(
                TaskSubmissionRequest(
                    task_id=task_id,
                    instruction=f"Scheduled: {rec.name}",
                    workflow_id=rec.workflow_id,
                    workflow_version=rec.workflow_version,
                    inputs=dict(rec.inputs),
                    schedule_id=rec.schedule_id,
                    authorized_tab_id=rec.authorized_tab_id,
                    execution_scope="normal",
                    execution_mode="background",
                    priority=rec.priority,
                    deadline_ms=rec.deadline_ms,
                    allocate_task_tab=rec.allocate_task_tab,
                    release_task_tab_on_finish=rec.allocate_task_tab,
                    target_url=rec.target_url,
                ),
                session_id=rec.session_id,
                expected_session_id=rec.session_id,
                on_finished=_on_done,
            )
        except TaskSchedulerError as exc:
            self._schedules[rec.schedule_id] = rec.model_copy(
                update={
                    "last_status": f"rejected:{exc.code}",
                    "updated_at": ref_now.isoformat(),
                }
            )
            return None

        next_iso = self._advance_next_run(rec, ref_now)
        self._schedules[rec.schedule_id] = rec.model_copy(
            update={
                "enabled": rec.enabled if rec.schedule_kind != "once" else False,
                "next_run_at": next_iso,
                "last_run_at": ref_now.isoformat(),
                "last_run_slot": slot_key,
                "active_task_id": snap["task_id"],
                "last_status": "RUNNING",
                "run_count": rec.run_count + 1,
                "updated_at": ref_now.isoformat(),
            }
        )
        return str(snap["task_id"])

    async def _ticker(self) -> None:
        while not self._stopping:
            with contextlib.suppress(Exception):
                await self.process_due_schedules()
            await asyncio.sleep(self._tick_interval)
