import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

HOST = "127.0.0.1"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_STT_MODEL = "base.en"
ALLOWED_STT_MODELS = frozenset({"tiny.en", "base.en", "small.en", "medium.en"})
DEFAULT_TTS_VOICE = "en_US-amy-medium"
DEFAULT_WAKE_PHRASE = "Hey Yashna"


def _parse_int_env(name: str, default: int, min_val: int, max_val: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{name} must be an integer")
    val = int(raw)
    if not min_val <= val <= max_val:
        raise ValueError(f"{name} must be between {min_val} and {max_val}")
    return val


def _parse_float_env(
    name: str, default: float, min_val: float, max_val: float
) -> float:
    raw = os.getenv(name, str(default)).strip()
    try:
        val = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number") from None
    if not min_val <= val <= max_val:
        raise ValueError(f"{name} must be between {min_val} and {max_val}")
    return val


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
    wake_enabled: bool = False
    wake_engine: Literal["sherpa_onnx", "disabled"] = "sherpa_onnx"
    wake_phrase: str = DEFAULT_WAKE_PHRASE
    wake_score: float = 1.8
    wake_threshold: float = 0.20
    wake_cooldown_ms: int = 1800
    vad_threshold: float = 0.50
    vad_end_silence_ms: int = 900
    vad_speech_start_timeout_ms: int = 3800
    tts_enabled: bool = True
    tts_mode: Literal["auto", "enabled", "disabled"] = "auto"
    tts_voice: str = DEFAULT_TTS_VOICE
    tts_rate: float = 1.0
    tts_volume: float = 0.9
    tts_muted: bool = False
    tts_timeout_ms: int = 15000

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

        cpu_threads = _parse_int_env("YASHNA_STT_CPU_THREADS", 4, 1, 16)
        max_duration_seconds = float(
            _parse_int_env("YASHNA_STT_MAX_SECONDS", 15, 1, 30)
        )
        timeout_ms = _parse_int_env("YASHNA_STT_TIMEOUT_MS", 20000, 1000, 45000)

        dl_raw = os.getenv("YASHNA_STT_ALLOW_DOWNLOAD", "false").strip().lower()
        download_approved = dl_raw in {"true", "1", "yes"}

        wake_raw = os.getenv("YASHNA_WAKE_ENABLED", "false").strip().lower()
        if wake_raw not in {"false", "true", "0", "1"}:
            raise ValueError("YASHNA_WAKE_ENABLED must be true or false")
        wake_enabled = wake_raw in {"true", "1"}

        wake_eng_raw = os.getenv("YASHNA_WAKE_ENGINE", "sherpa_onnx").strip().lower()
        if wake_eng_raw not in {"sherpa_onnx", "disabled"}:
            raise ValueError("YASHNA_WAKE_ENGINE must be sherpa_onnx or disabled")
        wake_engine: Literal["sherpa_onnx", "disabled"] = wake_eng_raw  # type: ignore[assignment]

        wake_score = _parse_float_env("YASHNA_WAKE_SCORE", 1.8, 0.5, 4.0)
        wake_threshold = _parse_float_env("YASHNA_WAKE_THRESHOLD", 0.20, 0.05, 0.95)
        wake_cooldown_ms = _parse_int_env("YASHNA_WAKE_COOLDOWN_MS", 1800, 500, 10000)
        vad_threshold = _parse_float_env("YASHNA_VAD_THRESHOLD", 0.50, 0.10, 0.95)
        vad_end_silence_ms = _parse_int_env("YASHNA_VAD_END_SILENCE_MS", 900, 300, 3000)
        vad_start_timeout_ms = _parse_int_env(
            "YASHNA_VAD_START_TIMEOUT_MS", 3800, 1000, 10000
        )

        tts_raw = os.getenv("YASHNA_TTS_ENABLED", "auto").strip().lower()
        if tts_raw not in {"auto", "true", "false", "1", "0"}:
            raise ValueError("YASHNA_TTS_ENABLED must be auto, true, or false")
        if tts_raw in {"false", "0"}:
            tts_mode: Literal["auto", "enabled", "disabled"] = "disabled"
            tts_enabled = False
        elif tts_raw in {"true", "1"}:
            tts_mode = "enabled"
            tts_enabled = True
        else:
            tts_mode = "auto"
            tts_enabled = True

        tts_voice = (
            os.getenv("YASHNA_TTS_VOICE", DEFAULT_TTS_VOICE).strip()
            or DEFAULT_TTS_VOICE
        )
        if len(tts_voice) > 128 or any(ord(ch) < 32 for ch in tts_voice):
            raise ValueError("Invalid YASHNA_TTS_VOICE")
        tts_rate = _parse_float_env("YASHNA_TTS_RATE", 1.0, 0.6, 1.6)
        tts_volume = _parse_float_env("YASHNA_TTS_VOLUME", 0.9, 0.0, 1.0)
        tts_muted = os.getenv("YASHNA_TTS_MUTED", "false").strip().lower() in {
            "true",
            "1",
            "yes",
        }
        tts_timeout_ms = _parse_int_env("YASHNA_TTS_TIMEOUT_MS", 15000, 1000, 45000)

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
            wake_enabled=wake_enabled,
            wake_engine=wake_engine,
            wake_phrase=DEFAULT_WAKE_PHRASE,
            wake_score=wake_score,
            wake_threshold=wake_threshold,
            wake_cooldown_ms=wake_cooldown_ms,
            vad_threshold=vad_threshold,
            vad_end_silence_ms=vad_end_silence_ms,
            vad_speech_start_timeout_ms=vad_start_timeout_ms,
            tts_enabled=tts_enabled,
            tts_mode=tts_mode,
            tts_voice=tts_voice,
            tts_rate=tts_rate,
            tts_volume=tts_volume,
            tts_muted=tts_muted,
            tts_timeout_ms=tts_timeout_ms,
        )


@dataclass(frozen=True)
class WhatsAppSettings:
    """Opt-in runtime configuration for secure personal WhatsApp Web integration."""

    enabled: bool = False
    allow_local_fixture: bool = True
    max_message_chars: int = 500
    approval_ttl_ms: int = 45000
    send_verify_timeout_ms: int = 5000
    default_background: bool = True

    @classmethod
    def from_env(cls) -> "WhatsAppSettings":
        raw_enabled = os.getenv("YASHNA_WHATSAPP_ENABLED", "false").strip().lower()
        if raw_enabled not in {"false", "true", "0", "1", "yes", "no"}:
            raise ValueError("YASHNA_WHATSAPP_ENABLED must be true or false")
        enabled = raw_enabled in {"true", "1", "yes"}
        allow_fixture = os.getenv(
            "YASHNA_WHATSAPP_ALLOW_FIXTURE", "true"
        ).strip().lower() in {"true", "1", "yes"}
        max_chars = _parse_int_env("YASHNA_WHATSAPP_MAX_CHARS", 500, 32, 1000)
        ttl_ms = _parse_int_env("YASHNA_WHATSAPP_APPROVAL_TTL_MS", 45000, 5000, 120000)
        verify_ms = _parse_int_env(
            "YASHNA_WHATSAPP_VERIFY_TIMEOUT_MS", 5000, 1000, 15000
        )
        bg = os.getenv("YASHNA_WHATSAPP_BACKGROUND", "true").strip().lower() in {
            "true",
            "1",
            "yes",
        }
        return cls(
            enabled=enabled,
            allow_local_fixture=allow_fixture,
            max_message_chars=max_chars,
            approval_ttl_ms=ttl_ms,
            send_verify_timeout_ms=verify_ms,
            default_background=bg,
        )


@dataclass(frozen=True)
class MemorySettings:
    """Opt-in runtime configuration for Phase 6 personal memory (disabled by default)."""

    enabled: bool = False
    retention_days: int = 90
    max_context_items: int = 3

    @classmethod
    def from_env(cls) -> "MemorySettings":
        raw_enabled = os.getenv("YASHNA_MEMORY_ENABLED", "false").strip().lower()
        if raw_enabled not in {"false", "true", "0", "1", "yes", "no"}:
            raise ValueError("YASHNA_MEMORY_ENABLED must be true or false")
        enabled = raw_enabled in {"true", "1", "yes"}
        retention_days = _parse_int_env("YASHNA_MEMORY_RETENTION_DAYS", 90, 1, 3650)
        max_ctx = _parse_int_env("YASHNA_MEMORY_MAX_CONTEXT_ITEMS", 3, 1, 5)
        return cls(
            enabled=enabled,
            retention_days=retention_days,
            max_context_items=max_ctx,
        )
