import os
from dataclasses import dataclass

HOST = "127.0.0.1"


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
