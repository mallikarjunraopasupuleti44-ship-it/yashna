import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

HOST = "127.0.0.1"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_STT_MODEL = "base.en"
ALLOWED_STT_MODELS = frozenset({"tiny.en", "base.en", "small.en", "medium.en"})


@dataclass(frozen=True)
class Settings:
    port: int
    log_level: str

    @classmethod
    def from_env(cls) -> "Settings":
        raw = os.getenv("YASHNA_PORT", "8765")
        if not raw.isascii() or not raw.isdigit() or len(raw) > 5:
            raise ValueError("YASHNA_PORT must be an integer from 1 to 65535")
        port = int(raw)
        if not 1 <= port <= 65535:
            raise ValueError("YASHNA_PORT must be an integer from 1 to 65535")
        level = os.getenv("YASHNA_LOG_LEVEL", "INFO").upper()
        if level not in {"INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("Invalid YASHNA_LOG_LEVEL")
        return cls(port, level)


def validate_loopback_ollama_url(raw_url: str) -> str:
    """Validate that an Ollama endpoint is strictly local HTTP loopback."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("YASHNA_OLLAMA_URL must be a loopback HTTP URL")
    parsed = urlparse(raw_url.strip())
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "YASHNA_OLLAMA_URL must use http://127.0.0.1 or http://localhost"
        )
    port = parsed.port or 11434
    if not 1 <= port <= 65535:
        raise ValueError("YASHNA_OLLAMA_URL port must be between 1 and 65535")
    path = parsed.path.rstrip("/")
    return f"http://{parsed.hostname}:{port}{path}"


@dataclass(frozen=True)
class LocalAISettings:
    enabled: bool = False
    mode: Literal["auto", "enabled", "disabled"] = "auto"
    base_url: str = DEFAULT_OLLAMA_URL
    model: str = ""
    timeout_ms: int = 20000

    @classmethod
    def from_env(cls) -> "LocalAISettings":
        enabled_raw = os.getenv("YASHNA_OLLAMA_ENABLED", "auto").strip().lower()
        if enabled_raw not in {"auto", "true", "false", "1", "0"}:
            raise ValueError("YASHNA_OLLAMA_ENABLED must be auto, true, or false")
        if enabled_raw in {"false", "0"}:
            mode: Literal["auto", "enabled", "disabled"] = "disabled"
            enabled = False
        elif enabled_raw in {"true", "1"}:
            mode = "enabled"
            enabled = True
        else:
            mode = "auto"
            enabled = True

        base_url = validate_loopback_ollama_url(
            os.getenv("YASHNA_OLLAMA_URL", DEFAULT_OLLAMA_URL)
        )
        model = os.getenv("YASHNA_OLLAMA_MODEL", "").strip()
        if len(model) > 128 or any(ord(ch) < 32 for ch in model):
            raise ValueError("Invalid YASHNA_OLLAMA_MODEL")
        raw_timeout = os.getenv("YASHNA_OLLAMA_TIMEOUT_MS", "20000").strip()
        if not raw_timeout.isascii() or not raw_timeout.isdigit():
            raise ValueError("YASHNA_OLLAMA_TIMEOUT_MS must be an integer")
        timeout_ms = int(raw_timeout)
        if not 200 <= timeout_ms <= 45000:
            raise ValueError("YASHNA_OLLAMA_TIMEOUT_MS must be between 200 and 45000")
        return cls(
            enabled=enabled,
            mode=mode,
            base_url=base_url,
            model=model,
            timeout_ms=timeout_ms,
        )


@dataclass(frozen=True)
class VoiceSettings:
    enabled: bool = True
    mode: Literal["auto", "enabled", "disabled"] = "auto"
    model: str = DEFAULT_STT_MODEL
    compute_type: Literal["int8", "float32", "int8_float32"] = "int8"
    cpu_threads: int = 4
    max_duration_seconds: float = 15.0
    timeout_ms: int = 20000
    download_approved: bool = False
    language: Literal["en"] = "en"

    @classmethod
    def from_env(cls) -> "VoiceSettings":
        enabled_raw = os.getenv("YASHNA_STT_ENABLED", "auto").strip().lower()
        if enabled_raw not in {"auto", "true", "false", "1", "0"}:
            raise ValueError("YASHNA_STT_ENABLED must be auto, true, or false")
        if enabled_raw in {"false", "0"}:
            mode: Literal["auto", "enabled", "disabled"] = "disabled"
            enabled = False
        elif enabled_raw in {"true", "1"}:
            mode = "enabled"
            enabled = True
        else:
            mode = "auto"
            enabled = True

        model = (
            os.getenv("YASHNA_STT_MODEL", DEFAULT_STT_MODEL).strip()
            or DEFAULT_STT_MODEL
        )
        if model not in ALLOWED_STT_MODELS:
            raise ValueError(
                "Unsupported YASHNA_STT_MODEL; select an English local model"
            )

        compute_raw = os.getenv("YASHNA_STT_COMPUTE_TYPE", "int8").strip().lower()
        if compute_raw not in {"int8", "float32", "int8_float32"}:
            raise ValueError("Invalid YASHNA_STT_COMPUTE_TYPE")
        compute_type: Literal["int8", "float32", "int8_float32"] = compute_raw  # type: ignore[assignment]

        threads_raw = os.getenv("YASHNA_STT_CPU_THREADS", "4").strip()
        if not threads_raw.isascii() or not threads_raw.isdigit():
            raise ValueError("YASHNA_STT_CPU_THREADS must be an integer")
        cpu_threads = int(threads_raw)
        if not 1 <= cpu_threads <= 16:
            raise ValueError("YASHNA_STT_CPU_THREADS must be between 1 and 16")

        max_sec_raw = os.getenv("YASHNA_STT_MAX_SECONDS", "15").strip()
        if not max_sec_raw.isascii() or not max_sec_raw.isdigit():
            raise ValueError("YASHNA_STT_MAX_SECONDS must be an integer")
        max_duration_seconds = float(int(max_sec_raw))
        if not 1.0 <= max_duration_seconds <= 30.0:
            raise ValueError("YASHNA_STT_MAX_SECONDS must be between 1 and 30")

        timeout_raw = os.getenv("YASHNA_STT_TIMEOUT_MS", "20000").strip()
        if not timeout_raw.isascii() or not timeout_raw.isdigit():
            raise ValueError("YASHNA_STT_TIMEOUT_MS must be an integer")
        timeout_ms = int(timeout_raw)
        if not 1000 <= timeout_ms <= 45000:
            raise ValueError("YASHNA_STT_TIMEOUT_MS must be between 1000 and 45000")

        dl_raw = os.getenv("YASHNA_STT_ALLOW_DOWNLOAD", "false").strip().lower()
        download_approved = dl_raw in {"true", "1", "yes"}

        return cls(
            enabled=enabled,
            mode=mode,
            model=model,
            compute_type=compute_type,
            cpu_threads=cpu_threads,
            max_duration_seconds=max_duration_seconds,
            timeout_ms=timeout_ms,
            download_approved=download_approved,
            language="en",
        )
