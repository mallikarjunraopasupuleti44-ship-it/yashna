"""Streaming Silero VAD and continuous post-wake utterance endpointing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .audio import encode_pcm_s16le_base64

_VAD_WINDOW = 512
_VAD_CTX = 64
_SAMPLE_RATE = 16000


class StreamingVad(Protocol):
    """Frame-level speech probability detector over 16 kHz mono audio."""

    def reset(self) -> None: ...

    def speech_probs(self, samples_16k: np.ndarray) -> list[float]: ...


class StreamingSileroVad:
    """Stateful streaming wrapper around faster-whisper's bundled silero_vad_v6.onnx."""

    def __init__(self) -> None:
        self._session = None
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(_VAD_CTX, dtype=np.float32)
        self._tail = np.zeros(0, dtype=np.float32)

    def _get_session(self):
        if self._session is None:
            from faster_whisper.vad import get_vad_model

            self._session = get_vad_model().session
        return self._session

    def reset(self) -> None:
        self._h.fill(0.0)
        self._c.fill(0.0)
        self._context.fill(0.0)
        self._tail = np.zeros(0, dtype=np.float32)

    def speech_probs(self, samples_16k: np.ndarray) -> list[float]:
        if samples_16k.size == 0:
            return []
        merged = (
            np.concatenate([self._tail, samples_16k.astype(np.float32, copy=False)])
            if self._tail.size
            else samples_16k.astype(np.float32, copy=False)
        )
        n_windows = merged.size // _VAD_WINDOW
        if n_windows == 0:
            self._tail = merged.copy()
            return []

        usable = n_windows * _VAD_WINDOW
        self._tail = merged[usable:].copy()
        frames = merged[:usable].reshape(n_windows, _VAD_WINDOW)

        # Prepend trailing 64 samples from prior frame cleanly for each 512-sample window.
        contexts = np.empty((n_windows, _VAD_CTX), dtype=np.float32)
        contexts[0] = self._context
        if n_windows > 1:
            contexts[1:] = frames[:-1, -_VAD_CTX:]
        self._context = frames[-1, -_VAD_CTX:].copy()

        batched = np.concatenate([contexts, frames], axis=1)
        session = self._get_session()
        out, h_next, c_next = session.run(
            None,
            {"input": batched, "h": self._h, "c": self._c},
        )
        self._h = h_next
        self._c = c_next
        probs = np.atleast_1d(out).astype(float).tolist()
        return [float(p) for p in probs]


@dataclass(frozen=True)
class UtteranceStep:
    """State transition produced for an incoming audio chunk after wake activation."""

    state: str
    vad_speech: bool
    vad_probability: float
    utterance_audio_base64: str | None = None
    utterance_duration_ms: int = 0


class ContinuousVadStateMachine:
    """Post-wake speech boundary tracker with end-of-speech and no-speech timeouts."""

    def __init__(
        self,
        vad: StreamingVad | None = None,
        *,
        threshold: float = 0.50,
        end_silence_ms: int = 900,
        speech_start_timeout_ms: int = 3800,
        max_utterance_ms: int = 15000,
        min_speech_ms: int = 250,
    ) -> None:
        self._vad: StreamingVad = vad or StreamingSileroVad()
        self._threshold = threshold
        self._end_silence_ms = end_silence_ms
        self._speech_start_timeout_ms = speech_start_timeout_ms
        self._max_utterance_ms = max_utterance_ms
        self._min_speech_ms = min_speech_ms

        self._active = False
        self._speech_started = False
        self._speech_ms = 0
        self._silence_ms = 0
        self._elapsed_ms = 0
        self._buffers: list[np.ndarray] = []

    @property
    def active(self) -> bool:
        return self._active

    def begin(self, pre_roll: np.ndarray | None = None) -> None:
        """Start tracking a spoken user command right after wake activation."""
        self.reset()
        self._active = True
        if pre_roll is not None and pre_roll.size > 0:
            self._buffers.append(pre_roll.astype(np.float32, copy=True))

    def reset(self) -> None:
        self._active = False
        self._speech_started = False
        self._speech_ms = 0
        self._silence_ms = 0
        self._elapsed_ms = 0
        for buf in self._buffers:
            buf.fill(0.0)
        self._buffers.clear()
        self._vad.reset()

    def process_chunk(self, samples_16k: np.ndarray) -> UtteranceStep:
        probs = self._vad.speech_probs(samples_16k)
        peak_prob = max(probs, default=0.0)
        speech_frames = sum(1 for p in probs if p >= self._threshold)
        is_speech = speech_frames > 0
        chunk_ms = round((samples_16k.size / float(_SAMPLE_RATE)) * 1000.0)

        if not self._active:
            return UtteranceStep(
                state="standby",
                vad_speech=is_speech,
                vad_probability=round(peak_prob, 3),
            )

        self._buffers.append(samples_16k.astype(np.float32, copy=True))
        self._elapsed_ms += chunk_ms
        frame_ms = 32  # 512 / 16000

        if is_speech:
            self._speech_started = True
            self._speech_ms += speech_frames * frame_ms
            self._silence_ms = 0
        elif self._speech_started:
            self._silence_ms += chunk_ms

        # Timeout if user never started speaking after wake phrase.
        if (
            not self._speech_started
            and self._elapsed_ms >= self._speech_start_timeout_ms
        ):
            self.reset()
            return UtteranceStep(
                state="utterance_timeout",
                vad_speech=False,
                vad_probability=round(peak_prob, 3),
            )

        # Complete utterance on sustained trailing silence or max duration cap.
        complete_on_silence = (
            self._speech_started
            and self._speech_ms >= self._min_speech_ms
            and self._silence_ms >= self._end_silence_ms
        )
        complete_on_max = self._elapsed_ms >= self._max_utterance_ms

        if complete_on_silence or complete_on_max:
            if not self._speech_started or self._speech_ms < self._min_speech_ms:
                self.reset()
                return UtteranceStep(
                    state="utterance_timeout",
                    vad_speech=False,
                    vad_probability=round(peak_prob, 3),
                )
            merged = np.concatenate(self._buffers)
            # Trim excess silent tail while preserving 180 ms speech padding.
            excess_ms = max(0, self._silence_ms - 180)
            trim_samples = round((excess_ms / 1000.0) * _SAMPLE_RATE)
            if 0 < trim_samples < merged.size - 4000:
                merged = merged[: merged.size - trim_samples]
            b64 = encode_pcm_s16le_base64(merged)
            dur_ms = round((merged.size / float(_SAMPLE_RATE)) * 1000.0)
            merged.fill(0.0)
            self.reset()
            return UtteranceStep(
                state="utterance_complete",
                vad_speech=is_speech,
                vad_probability=round(peak_prob, 3),
                utterance_audio_base64=b64,
                utterance_duration_ms=dur_ms,
            )

        return UtteranceStep(
            state="listening",
            vad_speech=is_speech,
            vad_probability=round(peak_prob, 3),
        )
