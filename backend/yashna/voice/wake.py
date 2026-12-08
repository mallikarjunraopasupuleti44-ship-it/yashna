"""Local Sherpa-ONNX streaming wake-word engine ("Hey Yashna") with continuous VAD and echo suppression."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

import numpy as np

from yashna.config import VoiceSettings

from .audio import AudioValidationError, decode_streaming_chunk
from .models import WakeChunkResult, WakeChunkSubmission
from .vad import ContinuousVadStateMachine, StreamingVad

_KWS_DIR_NAME = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
_HY_KEYWORDS = (
    "▁HE Y ▁ Y A SH N A @Hey_Yashna\n"
    "▁HE Y ▁ Y AS H N A @Hey_Yashna\n"
    "▁HE Y ▁ Y A S H N A @Hey_Yashna\n"
)


def _kws_model_dir() -> Path:
    env_dir = os.getenv("YASHNA_KWS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".cache" / "yashna" / "models" / "kws" / _KWS_DIR_NAME


def inspect_kws_model_cache() -> bool:
    """Verify locally cached Sherpa-ONNX KWS weights without network access."""
    root = _kws_model_dir()
    required = (
        "tokens.txt",
        "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
        "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
        "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx",
    )
    return root.is_dir() and all((root / name).is_file() for name in required)


class WakeWordDetector(Protocol):
    """Streaming keyword spotter contract for "Hey Yashna" detection."""

    def is_cached(self) -> bool: ...

    def accept_chunk(self, samples_16k: np.ndarray) -> str | None: ...

    def reset(self) -> None: ...

    def unload(self) -> None: ...


class SherpaOnnxWakeDetector:
    """Lightweight (~24 MB RAM, ~0.13% real-time CPU) streaming Zipformer KWS detector."""

    def __init__(self, *, score: float = 1.8, threshold: float = 0.20) -> None:
        self._score = score
        self._threshold = threshold
        self._lock = threading.Lock()
        self._kws = None
        self._stream = None

    def is_cached(self) -> bool:
        return inspect_kws_model_cache()

    def _ensure_loaded(self):
        if self._kws is not None and self._stream is not None:
            return self._kws, self._stream
        root = _kws_model_dir()
        if not self.is_cached():
            raise AudioValidationError(
                "WAKE_MODEL_NOT_CACHED",
                "Local 'Hey Yashna' wake-word model is not cached.",
            )
        kw_file = root / "yashna_keywords.txt"
        kw_file.write_text(_HY_KEYWORDS, encoding="utf-8")
        import sherpa_onnx

        self._kws = sherpa_onnx.KeywordSpotter(
            tokens=str(root / "tokens.txt"),
            encoder=str(root / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            decoder=str(root / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            joiner=str(root / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            keywords_file=str(kw_file),
            num_threads=1,
            keywords_score=self._score,
            keywords_threshold=self._threshold,
        )
        self._stream = self._kws.create_stream()
        return self._kws, self._stream

    def accept_chunk(self, samples_16k: np.ndarray) -> str | None:
        with self._lock:
            kws, stream = self._ensure_loaded()
            stream.accept_waveform(16000, samples_16k.astype(np.float32, copy=False))
            detected: str | None = None
            while kws.is_ready(stream):
                kws.decode_stream(stream)
                res = str(kws.get_result(stream) or "").strip()
                if res:
                    detected = res
                    kws.reset_stream(stream)
            return detected

    def reset(self) -> None:
        with self._lock:
            if self._kws is not None and self._stream is not None:
                self._kws.reset_stream(self._stream)

    def unload(self) -> None:
        with self._lock:
            self._stream = None
            self._kws = None


class WakeManagerProtocol(Protocol):
    """Contract shared by real ContinuousWakeManager and deterministic test doubles."""

    @property
    def enabled(self) -> bool: ...

    @property
    def speaking(self) -> bool: ...

    def is_cached(self) -> bool: ...

    def set_enabled(self, enabled: bool) -> None: ...

    def set_speaking(self, speaking: bool, tail_cooldown_ms: int = 500) -> None: ...

    async def process_chunk(
        self, submission: WakeChunkSubmission
    ) -> WakeChunkResult: ...

    async def reset_listening(self) -> None: ...

    async def shutdown(self) -> None: ...


class ContinuousWakeManager:
    """Coordinates opt-in wake standby, echo suppression, cooldown, and post-wake VAD."""

    def __init__(
        self,
        settings: VoiceSettings | None = None,
        *,
        detector: WakeWordDetector | None = None,
        vad: StreamingVad | None = None,
    ) -> None:
        self._settings = settings or VoiceSettings.from_env()
        self._detector: WakeWordDetector = detector or SherpaOnnxWakeDetector(
            score=self._settings.wake_score,
            threshold=self._settings.wake_threshold,
        )
        self._vad_sm = ContinuousVadStateMachine(
            vad=vad,
            threshold=self._settings.vad_threshold,
            end_silence_ms=self._settings.vad_end_silence_ms,
            speech_start_timeout_ms=self._settings.vad_speech_start_timeout_ms,
            max_utterance_ms=round(self._settings.max_duration_seconds * 1000.0),
        )
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="yashna-wake"
        )
        self._state_lock = threading.Lock()
        self._enabled = (
            self._settings.wake_enabled and self._settings.wake_engine != "disabled"
        )
        self._speaking = False
        self._echo_guard_until = 0.0
        self._last_trigger_mono = 0.0
        self._shutdown = False

    @property
    def enabled(self) -> bool:
        with self._state_lock:
            return self._enabled

    @property
    def speaking(self) -> bool:
        with self._state_lock:
            return self._speaking

    def is_cached(self) -> bool:
        return self._detector.is_cached()

    def set_enabled(self, enabled: bool) -> None:
        with self._state_lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._vad_sm.reset()
                self._last_trigger_mono = 0.0
                self._detector.unload()

    def set_speaking(self, speaking: bool, tail_cooldown_ms: int = 500) -> None:
        now = time.monotonic()
        with self._state_lock:
            self._speaking = bool(speaking)
            if speaking:
                self._echo_guard_until = now + 30.0
                self._vad_sm.reset()
                self._detector.reset()
            else:
                self._echo_guard_until = now + (max(0, tail_cooldown_ms) / 1000.0)
                self._detector.reset()

    def _process_sync(self, submission: WakeChunkSubmission) -> WakeChunkResult:
        t0 = time.perf_counter()
        if self._shutdown:
            return WakeChunkResult(
                ok=False,
                error_code="WAKE_SHUTDOWN",
                error_message="Wake engine is shutting down.",
            )

        try:
            samples = decode_streaming_chunk(
                submission.audio_base64,
                fmt=submission.format,
                sample_rate=submission.sample_rate,
                channels=submission.channels,
            )
        except AudioValidationError as exc:
            return WakeChunkResult(
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
            )

        try:
            with self._state_lock:
                enabled = self._enabled or submission.force_listening
                if not enabled:
                    samples.fill(0.0)
                    return WakeChunkResult(ok=True, utterance_state="standby")

                now = time.monotonic()
                if self._speaking or now < self._echo_guard_until:
                    self._detector.reset()
                    self._vad_sm.reset()
                    samples.fill(0.0)
                    return WakeChunkResult(
                        ok=True,
                        suppressed_echo=True,
                        utterance_state="suppressed",
                        eval_ms=max(0, round((time.perf_counter() - t0) * 1000.0)),
                    )

                if submission.reset_before:
                    self._detector.reset()
                    self._vad_sm.reset()

                if submission.force_listening and not self._vad_sm.active:
                    self._vad_sm.begin()

                # Branch A: Already listening for command after wake activation / clarification.
                if self._vad_sm.active:
                    step = self._vad_sm.process_chunk(samples)
                    samples.fill(0.0)
                    return WakeChunkResult(
                        ok=True,
                        detected=False,
                        vad_speech=step.vad_speech,
                        vad_probability=step.vad_probability,
                        utterance_state=step.state,  # type: ignore[arg-type]
                        utterance_audio_base64=step.utterance_audio_base64,
                        utterance_duration_ms=step.utterance_duration_ms,
                        eval_ms=max(0, round((time.perf_counter() - t0) * 1000.0)),
                    )

                # Branch B: Standby streaming wake-word spotting ("Hey Yashna").
                hit = self._detector.accept_chunk(samples)
                vad_step = self._vad_sm.process_chunk(samples)
                cooldown_s = self._settings.wake_cooldown_ms / 1000.0
                if hit and (now - self._last_trigger_mono) >= cooldown_s:
                    self._last_trigger_mono = now
                    self._vad_sm.begin()
                    samples.fill(0.0)
                    return WakeChunkResult(
                        ok=True,
                        detected=True,
                        vad_speech=vad_step.vad_speech,
                        vad_probability=vad_step.vad_probability,
                        utterance_state="wake_detected",
                        eval_ms=max(0, round((time.perf_counter() - t0) * 1000.0)),
                    )

                samples.fill(0.0)
                return WakeChunkResult(
                    ok=True,
                    detected=False,
                    vad_speech=vad_step.vad_speech,
                    vad_probability=vad_step.vad_probability,
                    utterance_state="standby",
                    eval_ms=max(0, round((time.perf_counter() - t0) * 1000.0)),
                )
        except AudioValidationError as exc:
            samples.fill(0.0)
            return WakeChunkResult(
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
            )
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            samples.fill(0.0)
            return WakeChunkResult(
                ok=False,
                error_code="WAKE_ENGINE_ERROR",
                error_message=f"Wake detection failed: {type(exc).__name__}",
            )

    async def process_chunk(self, submission: WakeChunkSubmission) -> WakeChunkResult:
        if submission.execution_scope != "normal":
            return WakeChunkResult(
                ok=False,
                error_code="SCOPE_NOT_PERMITTED",
                error_message="Wake listening is disabled outside the normal browser window.",
            )
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor, self._process_sync, submission
        )

    async def reset_listening(self) -> None:
        with self._state_lock:
            self._vad_sm.reset()
            self._detector.reset()

    async def shutdown(self) -> None:
        self._shutdown = True
        self.set_enabled(False)
        self._executor.shutdown(wait=False, cancel_futures=True)
