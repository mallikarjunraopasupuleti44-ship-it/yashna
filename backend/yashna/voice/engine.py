"""Dedicated local offline Faster-Whisper worker and transcript validation."""

from __future__ import annotations

import asyncio
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import numpy as np

from yashna.config import DEFAULT_STT_MODEL, VoiceSettings

from .audio import AudioValidationError, prepare_audio
from .models import (
    VoiceAudioSubmission,
    VoiceStatus,
    VoiceTranscriptionResult,
    sanitize_transcript_text,
)

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

_MODEL_REPO_MAP = {
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "base.en": "Systran/faster-whisper-base.en",
    "small.en": "Systran/faster-whisper-small.en",
    "medium.en": "Systran/faster-whisper-medium.en",
}
_SAFE_EXTRA_CHARS = frozenset("’‘“”—–…₹€£°")
_NOISE_HALLUCINATIONS = frozenset(
    {
        "thank you",
        "thanks for watching",
        "thank you for watching",
        "you",
        "bye",
        "subtitles by",
        "amara org",
        "please subscribe",
    }
)
_WORD_RE = re.compile(r"[A-Za-z]+")


@dataclass(frozen=True)
class TranscriptSegmentStats:
    text: str
    avg_logprob: float
    no_speech_prob: float
    compression_ratio: float


@dataclass(frozen=True)
class TranscriptValidationOutcome:
    ok: bool
    transcript: str
    confidence: str
    uncertain: bool
    clarification: str | None = None
    avg_logprob: float | None = None
    no_speech_prob: float | None = None
    error_code: str | None = None
    error_message: str | None = None


def inspect_stt_model_cache(model_name: str) -> bool:
    """Check offline whether a Faster-Whisper English model exists on local disk."""
    local_dir = Path(model_name)
    if local_dir.is_dir() and (local_dir / "model.bin").is_file():
        return True
    repo_id = _MODEL_REPO_MAP.get(model_name, model_name)
    try:
        from huggingface_hub import try_to_load_from_cache

        cached = try_to_load_from_cache(repo_id=repo_id, filename="model.bin")
        return isinstance(cached, str) and Path(cached).is_file()
    except (ImportError, OSError, ValueError, RuntimeError):
        return False


def validate_transcript(
    segments: list[TranscriptSegmentStats],
    vad_duration_ms: int,
) -> TranscriptValidationOutcome:
    """Reject empty/noise/unintelligible/non-English outputs and flag uncertainty."""
    if vad_duration_ms < 150 or not segments:
        return TranscriptValidationOutcome(
            ok=False,
            transcript="",
            confidence="none",
            uncertain=False,
            error_code="NO_SPEECH_DETECTED",
            error_message=(
                "No clear English speech detected (silence or background noise only)."
            ),
        )

    joined = sanitize_transcript_text(" ".join(seg.text for seg in segments))
    if not joined:
        return TranscriptValidationOutcome(
            ok=False,
            transcript="",
            confidence="none",
            uncertain=False,
            error_code="NO_SPEECH_DETECTED",
            error_message="No recognizable English words detected.",
        )

    if any(ord(ch) > 127 and ch not in _SAFE_EXTRA_CHARS for ch in joined):
        return TranscriptValidationOutcome(
            ok=False,
            transcript="",
            confidence="none",
            uncertain=False,
            error_code="UNSUPPORTED_LANGUAGE",
            error_message="Only English speech commands are supported.",
        )

    if not _WORD_RE.search(joined):
        return TranscriptValidationOutcome(
            ok=False,
            transcript="",
            confidence="none",
            uncertain=False,
            error_code="NO_SPEECH_DETECTED",
            error_message="No recognizable English words detected.",
        )

    mean_lp = float(np.mean([s.avg_logprob for s in segments]))
    mean_nsp = float(np.mean([s.no_speech_prob for s in segments]))
    max_comp = max(s.compression_ratio for s in segments)

    normalized = re.sub(r"[^a-z\s]", " ", joined.lower()).strip()
    normalized = " ".join(normalized.split())
    if normalized in _NOISE_HALLUCINATIONS and (mean_nsp > 0.35 or mean_lp < -0.95):
        return TranscriptValidationOutcome(
            ok=False,
            transcript="",
            confidence="none",
            uncertain=False,
            avg_logprob=round(mean_lp, 3),
            no_speech_prob=round(mean_nsp, 3),
            error_code="NO_SPEECH_DETECTED",
            error_message="Only background noise was detected. Speak clearly and try again.",
        )

    if max_comp > 2.4 or mean_lp < -1.25 or mean_nsp > 0.72:
        return TranscriptValidationOutcome(
            ok=False,
            transcript="",
            confidence="none",
            uncertain=False,
            avg_logprob=round(mean_lp, 3),
            no_speech_prob=round(mean_nsp, 3),
            error_code="UNINTELLIGIBLE_SPEECH",
            error_message=(
                "Speech was unintelligible or overwhelmed by noise. Try again more clearly."
            ),
        )

    uncertain = mean_lp < -0.82 or mean_nsp > 0.40
    return TranscriptValidationOutcome(
        ok=True,
        transcript=joined,
        confidence="low" if uncertain else "high",
        uncertain=uncertain,
        clarification=(
            "Speech recognition confidence is low. Review or edit the transcript before running."
            if uncertain
            else None
        ),
        avg_logprob=round(mean_lp, 3),
        no_speech_prob=round(mean_nsp, 3),
    )


class _SpeechCancelledError(Exception):
    pass


class SpeechTranscriber(Protocol):
    """Contract for local push-to-talk English speech recognition engines."""

    def status(self) -> VoiceStatus: ...

    async def transcribe(
        self, submission: VoiceAudioSubmission
    ) -> VoiceTranscriptionResult: ...

    async def cancel(self, request_id: str | None = None) -> dict[str, Any]: ...

    async def shutdown(self) -> None: ...


class DisabledSpeechTranscriber:
    """Explicit offline-disabled stub when voice STT is disabled by configuration."""

    def __init__(
        self, reason: str = "Voice input is disabled by configuration."
    ) -> None:
        self._reason = reason

    def status(self) -> VoiceStatus:
        return VoiceStatus(
            enabled=False,
            mode="disabled",
            engine="disabled",
            model_name=DEFAULT_STT_MODEL,
            model_cached=False,
            download_required=False,
            compute_type="int8",
            max_duration_seconds=15.0,
            busy=False,
            last_error=self._reason,
        )

    async def transcribe(
        self, submission: VoiceAudioSubmission
    ) -> VoiceTranscriptionResult:
        request_id = submission.request_id or str(uuid4())
        return VoiceTranscriptionResult(
            ok=False,
            request_id=request_id,
            model_name=DEFAULT_STT_MODEL,
            error_code="VOICE_DISABLED",
            error_message=self._reason,
        )

    async def cancel(self, request_id: str | None = None) -> dict[str, Any]:
        return {"cancelled": False, "request_id": request_id}

    async def shutdown(self) -> None:
        return None


class FasterWhisperTranscriber:
    """Isolated single-worker thread engine using offline CPU int8 Faster-Whisper."""

    def __init__(self, settings: VoiceSettings | None = None) -> None:
        self._settings = settings or VoiceSettings.from_env()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="yashna-stt"
        )
        self._model_lock = threading.Lock()
        self._model: Any = None
        self._state_lock = threading.Lock()
        self._active_cancels: dict[str, threading.Event] = {}
        self._last_error: str | None = None
        self._shutdown = False

    def _is_cached(self) -> bool:
        return inspect_stt_model_cache(self._settings.model)

    def status(self) -> VoiceStatus:
        if not self._settings.enabled:
            return VoiceStatus(
                enabled=False,
                mode=self._settings.mode,
                engine="faster-whisper",
                model_name=self._settings.model,
                model_cached=self._is_cached(),
                download_required=False,
                compute_type=self._settings.compute_type,
                max_duration_seconds=self._settings.max_duration_seconds,
                busy=False,
                last_error="Voice recognition disabled via YASHNA_STT_ENABLED.",
            )
        cached = self._is_cached()
        need_dl = not cached and not self._settings.download_approved
        with self._state_lock:
            busy = bool(self._active_cancels)
            last_err = self._last_error
        return VoiceStatus(
            enabled=not need_dl,
            mode=self._settings.mode,
            engine="faster-whisper",
            model_name=self._settings.model,
            model_cached=cached,
            download_required=need_dl,
            compute_type=self._settings.compute_type,
            max_duration_seconds=self._settings.max_duration_seconds,
            busy=busy,
            last_error=(
                last_err
                or (
                    f"Model '{self._settings.model}' is not cached locally and download approval is required."
                    if need_dl
                    else None
                )
            ),
        )

    def _get_or_load_model(self) -> Any:
        with self._model_lock:
            if self._model is not None:
                return self._model
            from faster_whisper import WhisperModel

            cached = self._is_cached()
            if not cached and not self._settings.download_approved:
                raise AudioValidationError(
                    "MODEL_NOT_CACHED",
                    f"Speech model '{self._settings.model}' is not cached offline and requires download approval.",
                )
            self._model = WhisperModel(
                self._settings.model,
                device="cpu",
                compute_type=self._settings.compute_type,
                cpu_threads=self._settings.cpu_threads,
                local_files_only=not self._settings.download_approved or cached,
            )
            return self._model

    def _run_inference_sync(
        self,
        samples: np.ndarray,
        audio_duration_ms: int,
        cancel_event: threading.Event,
    ) -> tuple[TranscriptValidationOutcome, int]:
        if cancel_event.is_set():
            raise _SpeechCancelledError()
        model = self._get_or_load_model()
        if cancel_event.is_set():
            raise _SpeechCancelledError()

        segments_iter, info = model.transcribe(
            samples,
            language="en",
            beam_size=2,
            best_of=1,
            condition_on_previous_text=False,
            vad_filter=True,
            vad_parameters={
                "min_silence_duration_ms": 250,
                "speech_pad_ms": 150,
            },
        )
        collected: list[TranscriptSegmentStats] = []
        for seg in segments_iter:
            if cancel_event.is_set():
                raise _SpeechCancelledError()
            collected.append(
                TranscriptSegmentStats(
                    text=str(seg.text or ""),
                    avg_logprob=float(getattr(seg, "avg_logprob", -0.5)),
                    no_speech_prob=float(getattr(seg, "no_speech_prob", 0.0)),
                    compression_ratio=float(getattr(seg, "compression_ratio", 1.0)),
                )
            )
        if cancel_event.is_set():
            raise _SpeechCancelledError()

        vad_ms = round(float(getattr(info, "duration_after_vad", 0.0)) * 1000.0)
        outcome = validate_transcript(collected, vad_duration_ms=vad_ms)
        samples.fill(0.0)
        return outcome, min(vad_ms, audio_duration_ms)

    async def transcribe(
        self, submission: VoiceAudioSubmission
    ) -> VoiceTranscriptionResult:
        request_id = submission.request_id or str(uuid4())
        t0 = time.monotonic()

        if self._shutdown or not self._settings.enabled:
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                error_code="VOICE_DISABLED",
                error_message="Local offline voice recognition is disabled.",
            )

        if submission.execution_scope != "normal":
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                error_code="SCOPE_NOT_PERMITTED",
                error_message="AI voice commands are disabled outside the normal window.",
            )

        try:
            validated = prepare_audio(
                submission.audio_base64,
                fmt=submission.format,
                sample_rate=submission.sample_rate,
                channels=submission.channels,
                max_duration_seconds=self._settings.max_duration_seconds,
            )
        except AudioValidationError as exc:
            elapsed = int((time.monotonic() - t0) * 1000)
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                duration_ms=max(0, elapsed),
                error_code=exc.code,
                error_message=exc.message,
            )

        cancel_event = threading.Event()
        with self._state_lock:
            self._active_cancels[request_id] = cancel_event

        loop = asyncio.get_running_loop()
        samples = validated.samples
        try:
            fut = loop.run_in_executor(
                self._executor,
                self._run_inference_sync,
                samples,
                validated.audio_duration_ms,
                cancel_event,
            )
            outcome, vad_ms = await asyncio.wait_for(
                fut, timeout=max(1.0, self._settings.timeout_ms / 1000.0)
            )
            elapsed = int((time.monotonic() - t0) * 1000)
            with self._state_lock:
                self._last_error = outcome.error_message if not outcome.ok else None
            return VoiceTranscriptionResult(
                ok=outcome.ok,
                request_id=request_id,
                transcript=outcome.transcript,
                language="en",
                confidence=outcome.confidence,  # type: ignore[arg-type]
                uncertain=outcome.uncertain,
                clarification=outcome.clarification,
                model_name=self._settings.model,
                duration_ms=max(0, elapsed),
                audio_duration_ms=validated.audio_duration_ms,
                vad_duration_ms=max(0, vad_ms),
                avg_logprob=outcome.avg_logprob,
                no_speech_prob=outcome.no_speech_prob,
                error_code=outcome.error_code,
                error_message=outcome.error_message,
                persisted_audio=False,
            )
        except asyncio.CancelledError:
            cancel_event.set()
            raise
        except _SpeechCancelledError:
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                duration_ms=max(0, int((time.monotonic() - t0) * 1000)),
                audio_duration_ms=validated.audio_duration_ms,
                error_code="CANCELLED",
                error_message="Voice transcription was cancelled.",
            )
        except TimeoutError:
            cancel_event.set()
            msg = "Local speech recognition timed out."
            with self._state_lock:
                self._last_error = msg
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                duration_ms=max(0, int((time.monotonic() - t0) * 1000)),
                audio_duration_ms=validated.audio_duration_ms,
                error_code="TIMED_OUT",
                error_message=msg,
            )
        except AudioValidationError as exc:
            with self._state_lock:
                self._last_error = exc.message
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                duration_ms=max(0, int((time.monotonic() - t0) * 1000)),
                audio_duration_ms=validated.audio_duration_ms,
                error_code=exc.code,
                error_message=exc.message,
            )
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            msg = f"Local speech engine failed: {type(exc).__name__}"
            with self._state_lock:
                self._last_error = msg
            return VoiceTranscriptionResult(
                ok=False,
                request_id=request_id,
                model_name=self._settings.model,
                duration_ms=max(0, int((time.monotonic() - t0) * 1000)),
                audio_duration_ms=validated.audio_duration_ms,
                error_code="STT_ENGINE_ERROR",
                error_message="Speech recognition engine encountered an error.",
            )
        finally:
            del samples
            with self._state_lock:
                self._active_cancels.pop(request_id, None)

    async def cancel(self, request_id: str | None = None) -> dict[str, Any]:
        cancelled_ids: list[str] = []
        with self._state_lock:
            if request_id is not None:
                ev = self._active_cancels.get(request_id)
                if ev is not None:
                    ev.set()
                    cancelled_ids.append(request_id)
            else:
                for rid, ev in self._active_cancels.items():
                    ev.set()
                    cancelled_ids.append(rid)
        return {
            "cancelled": bool(cancelled_ids),
            "cancelled_request_ids": cancelled_ids,
        }

    async def shutdown(self) -> None:
        self._shutdown = True
        await self.cancel(None)
        self._executor.shutdown(wait=False, cancel_futures=True)
        with self._model_lock:
            self._model = None
