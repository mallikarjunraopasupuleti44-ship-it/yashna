"""Lightweight concurrency, per-tab RW locking, and hardware resource coordination."""

from __future__ import annotations

import asyncio
import ctypes
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any


def get_process_rss_mb() -> float:
    """Measure current process resident working-set memory in MiB without heavy deps."""
    if sys.platform == "win32":
        try:

            class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.K32GetProcessMemoryInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                ctypes.c_ulong,
            ]
            k32.K32GetProcessMemoryInfo.restype = ctypes.c_int
            handle = k32.GetCurrentProcess()
            if k32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return round(counters.WorkingSetSize / (1024 * 1024), 2)
        except (OSError, AttributeError, ValueError):
            return 0.0
    try:
        with open("/proc/self/status", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        return round(int(parts[1]) / 1024.0, 2)
    except OSError:
        pass
    return 0.0


class _TabRWLock:
    """Writer-fair async read/write lock serializing mutations on a single browser tab."""

    def __init__(self) -> None:
        self._cond = asyncio.Condition()
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0

    @property
    def busy(self) -> bool:
        return self._readers > 0 or self._writer or self._waiting_writers > 0

    async def acquire_read(self) -> None:
        async with self._cond:
            while self._writer or self._waiting_writers > 0:
                await self._cond.wait()
            self._readers += 1

    async def release_read(self) -> None:
        async with self._cond:
            self._readers = max(0, self._readers - 1)
            self._cond.notify_all()

    async def acquire_write(self) -> None:
        async with self._cond:
            self._waiting_writers += 1
            try:
                while self._writer or self._readers > 0:
                    await self._cond.wait()
                self._writer = True
            finally:
                self._waiting_writers = max(0, self._waiting_writers - 1)

    async def release_write(self) -> None:
        async with self._cond:
            self._writer = False
            self._cond.notify_all()


@dataclass(frozen=True)
class ResourceLimits:
    """Local resource caps tuned for AMD Ryzen AI 7 350 and 24 GB RAM."""

    max_concurrent_tasks: int = 3
    max_concurrent_readonly: int = 3
    max_concurrent_ollama: int = 1
    max_queue_size: int = 32
    max_background_tabs: int = 4


class ResourceManager:
    """Coordinates task concurrency, per-tab serialization, Ollama slots, and speech overlap."""

    def __init__(self, limits: ResourceLimits | None = None) -> None:
        self.limits = limits or ResourceLimits()
        self._task_sem = asyncio.Semaphore(self.limits.max_concurrent_tasks)
        self._readonly_sem = asyncio.Semaphore(self.limits.max_concurrent_readonly)
        self._ollama_sem = asyncio.Semaphore(self.limits.max_concurrent_ollama)
        self._tab_locks: dict[str, _TabRWLock] = {}
        self._active_tasks = 0
        self._active_readonly = 0
        self._active_ollama = 0
        self._queued_tasks = 0
        self._voice_stage = "idle"
        self._backpressure_events = 0

    def set_queued_count(self, queued: int) -> None:
        self._queued_tasks = max(0, queued)

    def set_voice_stage(self, stage: str) -> None:
        if stage in {"idle", "wake", "stt", "tts"}:
            self._voice_stage = stage

    @property
    def is_constrained(self) -> bool:
        return (
            self._active_tasks >= self.limits.max_concurrent_tasks
            or self._active_ollama >= self.limits.max_concurrent_ollama
            or self._voice_stage in {"stt", "tts"}
        )

    def record_backpressure(self) -> None:
        self._backpressure_events += 1

    @asynccontextmanager
    async def task_slot(self) -> AsyncIterator[None]:
        await self._task_sem.acquire()
        self._active_tasks += 1
        try:
            yield
        finally:
            self._active_tasks = max(0, self._active_tasks - 1)
            self._task_sem.release()

    @asynccontextmanager
    async def readonly_slot(self) -> AsyncIterator[None]:
        await self._readonly_sem.acquire()
        self._active_readonly += 1
        try:
            yield
        finally:
            self._active_readonly = max(0, self._active_readonly - 1)
            self._readonly_sem.release()

    @asynccontextmanager
    async def ollama_slot(self) -> AsyncIterator[None]:
        await self._ollama_sem.acquire()
        self._active_ollama += 1
        try:
            yield
        finally:
            self._active_ollama = max(0, self._active_ollama - 1)
            self._ollama_sem.release()

    @asynccontextmanager
    async def tab_guard(self, tab_id: str, *, exclusive: bool) -> AsyncIterator[None]:
        lock = self._tab_locks.get(tab_id)
        if lock is None:
            lock = _TabRWLock()
            self._tab_locks[tab_id] = lock
        if exclusive:
            await lock.acquire_write()
            try:
                yield
            finally:
                await lock.release_write()
        else:
            await lock.acquire_read()
            try:
                yield
            finally:
                await lock.release_read()
        if not lock.busy and len(self._tab_locks) > 64:
            self._tab_locks.pop(tab_id, None)

    def metrics(self) -> dict[str, Any]:
        return {
            "max_concurrent_tasks": self.limits.max_concurrent_tasks,
            "max_concurrent_readonly": self.limits.max_concurrent_readonly,
            "max_concurrent_ollama": self.limits.max_concurrent_ollama,
            "max_queue_size": self.limits.max_queue_size,
            "max_background_tabs": self.limits.max_background_tabs,
            "active_tasks": self._active_tasks,
            "active_readonly": self._active_readonly,
            "active_ollama": self._active_ollama,
            "queued_tasks": self._queued_tasks,
            "voice_stage": self._voice_stage,
            "constrained": self.is_constrained,
            "backpressure_events": self._backpressure_events,
            "busy_tab_locks": sum(1 for lock in self._tab_locks.values() if lock.busy),
            "process_rss_mb": get_process_rss_mb(),
        }
