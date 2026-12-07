"""Local hardware and Ollama model discovery for CPU/RAM-aware model selection."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from yashna.config import DEFAULT_OLLAMA_URL, validate_loopback_ollama_url

_PREFERRED_TEXT_PREFIXES = (
    "llama3.2",
    "qwen2.5",
    "llama3.1",
    "phi3",
    "mistral",
    "gemma2",
    "qwen",
)
_UNSUITABLE_NAME_PARTS = ("moondream", "llava", "embed", "nomic", "bge", "whisper")


class HardwareProfile(BaseModel):
    """Summary of host CPU, memory, and GPU details."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    platform: str
    cpu_name: str
    logical_cpus: int = Field(ge=1)
    total_ram_mb: int = Field(ge=0)
    free_ram_mb: int = Field(ge=0)
    gpu_name: str = "Unknown"
    vram_mb: int = Field(default=0, ge=0)


class DiscoveredModel(BaseModel):
    """Evaluation of one locally installed Ollama model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    size_mb: int = Field(ge=0)
    suitable_for_planning: bool
    reason: str


class OllamaDiscoveryReport(BaseModel):
    """Discovery report for local Ollama availability and model selection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    binary_path: str | None = None
    daemon_running: bool = False
    base_url: str = DEFAULT_OLLAMA_URL
    installed_models: list[DiscoveredModel] = Field(default_factory=list)
    selected_model: str | None = None
    requires_download: bool = False
    recommended_download: str | None = None
    hardware: HardwareProfile


def _windows_cpu_name() -> str:
    if sys.platform != "win32":
        return platform.processor() or platform.machine() or "unknown"
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            if isinstance(value, str) and value.strip():
                return value.strip()
    except OSError:
        pass
    return platform.processor() or platform.machine() or "unknown"


def _windows_gpu_info() -> tuple[str, int]:
    if sys.platform != "win32":
        return ("Unknown", 0)
    try:
        import winreg

        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as class_key:
            for idx in range(8):
                try:
                    sub_name = winreg.EnumKey(class_key, idx)
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                with winreg.OpenKey(class_key, sub_name) as sub:
                    try:
                        desc, _ = winreg.QueryValueEx(sub, "DriverDesc")
                    except OSError:
                        continue
                    vram_mb = 0
                    for key_name in (
                        "HardwareInformation.qwMemorySize",
                        "HardwareInformation.MemorySize",
                    ):
                        try:
                            raw_mem, _ = winreg.QueryValueEx(sub, key_name)
                            if isinstance(raw_mem, int) and raw_mem > 0:
                                vram_mb = raw_mem // (1024 * 1024)
                                break
                            if isinstance(raw_mem, bytes) and len(raw_mem) >= 4:
                                raw_int = int.from_bytes(
                                    raw_mem[:8] if len(raw_mem) >= 8 else raw_mem[:4],
                                    "little",
                                )
                                if raw_int > 0:
                                    vram_mb = raw_int // (1024 * 1024)
                                    break
                        except OSError:
                            continue
                    if isinstance(desc, str) and desc.strip():
                        return (desc.strip(), vram_mb)
    except OSError:
        pass
    return ("Unknown", 0)


def _memory_mb() -> tuple[int, int]:
    if sys.platform == "win32":

        class _MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return (
                int(status.ullTotalPhys // (1024 * 1024)),
                int(status.ullAvailPhys // (1024 * 1024)),
            )
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        values: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split(":")
            if len(parts) == 2:
                num = parts[1].strip().split()[0]
                if num.isdigit():
                    values[parts[0]] = int(num) // 1024
        return (values.get("MemTotal", 0), values.get("MemAvailable", 0))
    return (0, 0)


def inspect_hardware() -> HardwareProfile:
    """Inspect local CPU, memory, and GPU details without external dependencies."""
    total_ram_mb, free_ram_mb = _memory_mb()
    gpu_name, vram_mb = _windows_gpu_info()
    return HardwareProfile(
        platform=sys.platform,
        cpu_name=_windows_cpu_name(),
        logical_cpus=max(1, os.cpu_count() or 1),
        total_ram_mb=total_ram_mb,
        free_ram_mb=free_ram_mb,
        gpu_name=gpu_name,
        vram_mb=vram_mb,
    )


def find_ollama_binary() -> str | None:
    """Locate the local Ollama executable if installed."""
    on_path = shutil.which("ollama")
    if on_path:
        return on_path
    if sys.platform == "win32":
        local_app_data = os.getenv("LOCALAPPDATA", "")
        if local_app_data:
            candidate = Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def evaluate_model_suitability(
    name: str,
    size_bytes: int,
    hardware: HardwareProfile,
) -> DiscoveredModel:
    """Assess whether an installed Ollama model fits hardware and structured planning."""
    lowered = name.lower()
    size_mb = max(0, int(size_bytes // (1024 * 1024)))
    if any(part in lowered for part in _UNSUITABLE_NAME_PARTS):
        return DiscoveredModel(
            name=name,
            size_mb=size_mb,
            suitable_for_planning=False,
            reason="Vision or embedding model is unsuitable for structured command planning.",
        )

    estimated_ram_mb = int(size_mb * 1.35)
    # Require the model to fit comfortably within total RAM (leave room for OS and Chromium).
    max_model_ram = max(2048, int(hardware.total_ram_mb * 0.55))
    if hardware.total_ram_mb > 0 and estimated_ram_mb > max_model_ram:
        return DiscoveredModel(
            name=name,
            size_mb=size_mb,
            suitable_for_planning=False,
            reason="Estimated memory footprint exceeds safe host RAM budget.",
        )

    return DiscoveredModel(
        name=name,
        size_mb=size_mb,
        suitable_for_planning=True,
        reason="Instruction-capable local model fits available CPU/RAM budget.",
    )


def _model_rank(model: DiscoveredModel) -> tuple[int, int]:
    lowered = model.name.lower()
    for idx, prefix in enumerate(_PREFERRED_TEXT_PREFIXES):
        if lowered.startswith(prefix):
            return (idx, model.size_mb)
    return (len(_PREFERRED_TEXT_PREFIXES), model.size_mb)


def discover_ollama(
    base_url: str = DEFAULT_OLLAMA_URL,
    timeout_seconds: float = 0.4,
) -> OllamaDiscoveryReport:
    """Probe loopback Ollama daemon and select a suitable locally installed model."""
    hardware = inspect_hardware()
    clean_url = validate_loopback_ollama_url(base_url)
    binary = find_ollama_binary()
    models: list[DiscoveredModel] = []
    daemon_running = False

    try:
        req = urllib.request.Request(f"{clean_url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw: dict[str, Any] = json.loads(resp.read(65536).decode("utf-8"))
        daemon_running = True
        raw_models = raw.get("models")
        if isinstance(raw_models, list):
            for entry in raw_models:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name")
                size = entry.get("size", 0)
                if isinstance(name, str) and name:
                    models.append(
                        evaluate_model_suitability(
                            name, int(size) if isinstance(size, int) else 0, hardware
                        )
                    )
    except (OSError, urllib.error.URLError, ValueError, TimeoutError):
        daemon_running = False

    suitable = sorted(
        (m for m in models if m.suitable_for_planning),
        key=_model_rank,
    )
    selected = suitable[0].name if suitable else None
    requires_download = daemon_running and selected is None
    recommended = "llama3.2:latest" if hardware.total_ram_mb >= 8192 else "qwen2.5:1.5b"
    return OllamaDiscoveryReport(
        binary_path=binary,
        daemon_running=daemon_running,
        base_url=clean_url,
        installed_models=models,
        selected_model=selected,
        requires_download=requires_download,
        recommended_download=recommended if requires_download else None,
        hardware=hardware,
    )
