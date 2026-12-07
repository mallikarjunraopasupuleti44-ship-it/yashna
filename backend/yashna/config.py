import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

HOST = "127.0.0.1"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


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
