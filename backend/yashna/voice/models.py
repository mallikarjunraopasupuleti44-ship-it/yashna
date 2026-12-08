"""Typed voice transcription request, status, and result schemas."""

from __future__ import annotations

import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def sanitize_transcript_text(raw: str, max_len: int = 400) -> str:
    """Normalize whitespace and strip control or bidirectional override characters."""
    cleaned = _CONTROL_RE.sub("", raw)
    cleaned = " ".join(cleaned.split()).strip()
    return cleaned[:max_len]


class VoiceAudioSubmission(BaseModel):
    """Transient push-to-talk audio buffer submitted over the desktop channel."""

    model_config = ConfigDict(extra="forbid")

    audio_base64: str = Field(min_length=4, max_length=16_777_216)
    format: Literal["pcm_f32le", "pcm_s16le", "wav"] = "pcm_f32le"
    sample_rate: int = Field(default=16000, ge=8000, le=96000)
    channels: int = Field(default=1, ge=1, le=2)
    request_id: str | None = Field(default=None, max_length=128)
    authorized_tab_id: str | None = Field(default=None, max_length=128)
    execution_scope: Literal["normal", "private", "unknown"] = "normal"

    @field_validator("request_id", "authorized_tab_id")
    @classmethod
    def _validate_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid identifier")
        return value


class VoiceCancelSubmission(BaseModel):
    """Cancel an in-flight or queued voice transcription request."""

    model_config = ConfigDict(extra="forbid")

    request_id: str | None = Field(default=None, max_length=128)

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid request_id")
        return value


class VoiceStatus(BaseModel):
    """Read-only status of local offline English speech recognition, wake word, and TTS."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool
    mode: Literal["auto", "enabled", "disabled"]
    engine: str
    model_name: str
    model_cached: bool
    download_required: bool
    supported_language: Literal["en"] = "en"
    compute_type: str
    max_duration_seconds: float
    busy: bool = False
    last_error: str | None = None
    wake_word_enabled: bool = False
    wake_word_engine: str = "sherpa_onnx"
    wake_word_phrase: str = "Hey Yashna"
    wake_word_cached: bool = False
    wake_word_active: bool = False
    tts_enabled: bool = True
    tts_engine: str = "piper"
    tts_voice: str = "en_US-amy-medium"
    tts_available_voices: list[dict[str, str]] = Field(default_factory=list)
    tts_rate: float = 1.0
    tts_volume: float = 0.9
    tts_muted: bool = False
    speaking: bool = False


class VoiceSettingsUpdate(BaseModel):
    """Opt-in runtime voice settings confined to the active normal browser session."""

    model_config = ConfigDict(extra="forbid")

    wake_word_enabled: bool | None = None
    tts_voice: str | None = Field(default=None, min_length=1, max_length=128)
    tts_rate: float | None = Field(default=None, ge=0.6, le=1.6)
    tts_volume: float | None = Field(default=None, ge=0.0, le=1.0)
    tts_muted: bool | None = None
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class WakeChunkSubmission(BaseModel):
    """Streaming audio chunk fed to local wake-word and continuous VAD workers."""

    model_config = ConfigDict(extra="forbid")

    audio_base64: str = Field(min_length=4, max_length=1_048_576)
    format: Literal["pcm_f32le", "pcm_s16le"] = "pcm_s16le"
    sample_rate: int = Field(default=16000, ge=8000, le=96000)
    channels: int = Field(default=1, ge=1, le=2)
    session_key: str = Field(default="default", min_length=1, max_length=128)
    execution_scope: Literal["normal", "private", "unknown"] = "normal"
    force_listening: bool = False
    reset_before: bool = False

    @field_validator("session_key")
    @classmethod
    def _validate_session_key(cls, value: str) -> str:
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid session_key")
        return value


class WakeChunkResult(BaseModel):
    """Wake-word detection and continuous post-wake VAD endpointing result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    detected: bool = False
    suppressed_echo: bool = False
    vad_speech: bool = False
    vad_probability: float = 0.0
    utterance_state: Literal[
        "standby",
        "wake_detected",
        "listening",
        "utterance_complete",
        "utterance_timeout",
        "suppressed",
    ] = "standby"
    utterance_audio_base64: str | None = None
    utterance_duration_ms: int = Field(default=0, ge=0)
    eval_ms: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_message: str | None = None
    persisted_audio: Literal[False] = False


class TtsSynthesizeSubmission(BaseModel):
    """Offline text-to-speech synthesis request."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1200)
    voice: str | None = Field(default=None, min_length=1, max_length=128)
    rate: float | None = Field(default=None, ge=0.6, le=1.6)
    volume: float | None = Field(default=None, ge=0.0, le=1.0)
    request_id: str | None = Field(default=None, max_length=128)
    execution_scope: Literal["normal", "private", "unknown"] = "normal"

    @field_validator("request_id")
    @classmethod
    def _validate_tts_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _ID_RE.fullmatch(value):
            raise ValueError("Invalid request_id")
        return value


class TtsSynthesizeResult(BaseModel):
    """In-memory synthesized WAV payload returned from local Piper or WinRT TTS."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    request_id: str = Field(default_factory=lambda: str(uuid4()))
    audio_base64: str = ""
    format: Literal["wav"] = "wav"
    sample_rate: int = 22050
    duration_ms: int = Field(default=0, ge=0)
    ttfa_ms: int = Field(default=0, ge=0)
    synthesis_ms: int = Field(default=0, ge=0)
    voice_id: str = ""
    engine: str = ""
    error_code: str | None = None
    error_message: str | None = None
    persisted_audio: Literal[False] = False


class TtsPlaybackReport(BaseModel):
    """Playback status sync used to suppress microphone wake/command echo."""

    model_config = ConfigDict(extra="forbid")

    speaking: bool
    tail_cooldown_ms: int = Field(default=500, ge=0, le=3000)
    execution_scope: Literal["normal", "private", "unknown"] = "normal"


class VoiceTranscriptionResult(BaseModel):
    """Structured local speech-to-text response with strict validation metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    request_id: str = Field(default_factory=lambda: str(uuid4()))
    transcript: str = ""
    language: Literal["en"] = "en"
    confidence: Literal["high", "low", "none"] = "none"
    uncertain: bool = False
    clarification: str | None = None
    model_name: str = ""
    duration_ms: int = Field(default=0, ge=0)
    audio_duration_ms: int = Field(default=0, ge=0)
    vad_duration_ms: int = Field(default=0, ge=0)
    avg_logprob: float | None = None
    no_speech_prob: float | None = None
    error_code: str | None = None
    error_message: str | None = None
    persisted_audio: Literal[False] = False
