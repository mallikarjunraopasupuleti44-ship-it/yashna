"""Pure-Python / NumPy push-to-talk audio validation, normalization, and resampling."""

from __future__ import annotations

import base64
import binascii
import io
import wave
from dataclasses import dataclass

import numpy as np

TARGET_SAMPLE_RATE = 16000
MAX_AUDIO_BYTES = 12 * 1024 * 1024
MIN_DURATION_SECONDS = 0.25
MIN_SPEECH_RMS = 0.002
MIN_SPEECH_PEAK = 0.012


class AudioValidationError(Exception):
    """Structured error raised when submitted audio cannot be safely processed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedAudio:
    """Normalized 16 kHz mono float32 PCM buffer ready for local STT inference."""

    samples: np.ndarray
    sample_rate: int
    audio_duration_ms: int
    rms: float
    peak: float
    active_frame_ratio: float


def _decode_pcm_bytes(raw: bytes, sample_width: int) -> np.ndarray:
    if sample_width == 1:
        u8 = np.frombuffer(raw, dtype=np.uint8)
        return (u8.astype(np.float32) - 128.0) / 128.0
    if sample_width == 2:
        i16 = np.frombuffer(raw, dtype="<i2")
        return i16.astype(np.float32) / 32768.0
    if sample_width == 4:
        i32 = np.frombuffer(raw, dtype="<i4")
        return i32.astype(np.float32) / 2147483648.0
    raise AudioValidationError(
        "UNSUPPORTED_AUDIO_FORMAT",
        f"Unsupported WAV sample width: {sample_width} bytes.",
    )


def _decode_wav_container(raw: bytes) -> tuple[np.ndarray, int, int]:
    try:
        with wave.open(io.BytesIO(raw), "rb") as wf:
            if wf.getcomptype() != "NONE":
                raise AudioValidationError(
                    "UNSUPPORTED_AUDIO_FORMAT",
                    "Only uncompressed PCM WAV audio is supported.",
                )
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            nframes = wf.getnframes()
            if channels not in {1, 2}:
                raise AudioValidationError(
                    "UNSUPPORTED_AUDIO_FORMAT", "Audio must be mono or stereo."
                )
            if not 8000 <= sample_rate <= 96000:
                raise AudioValidationError(
                    "UNSUPPORTED_SAMPLE_RATE",
                    f"Sample rate {sample_rate} Hz is outside the supported 8-96 kHz range.",
                )
            if nframes <= 0:
                raise AudioValidationError("AUDIO_EMPTY", "Audio recording is empty.")
            expected_bytes = nframes * channels * sample_width
            if expected_bytes > MAX_AUDIO_BYTES or expected_bytes > len(raw):
                raise AudioValidationError(
                    "AUDIO_CORRUPT", "WAV header frame size exceeds payload bounds."
                )
            frames = wf.readframes(nframes)
    except AudioValidationError:
        raise
    except (wave.Error, EOFError, ValueError):
        raise AudioValidationError(
            "AUDIO_CORRUPT", "Submitted WAV audio could not be parsed safely."
        ) from None

    if len(frames) != nframes * channels * sample_width:
        raise AudioValidationError("AUDIO_CORRUPT", "Truncated WAV sample buffer.")
    samples = _decode_pcm_bytes(frames, sample_width)
    return samples, sample_rate, channels


def _decode_to_mono_16k(
    audio_base64: str,
    *,
    fmt: str,
    sample_rate: int,
    channels: int,
    max_bytes: int,
    min_duration_seconds: float,
    max_duration_seconds: float,
) -> tuple[np.ndarray, float]:
    """Decode validated base64 audio to clamped, demeaned 16 kHz mono float32."""
    try:
        raw = base64.b64decode(audio_base64.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError):
        raise AudioValidationError(
            "AUDIO_CORRUPT", "Audio payload is not valid base64."
        ) from None

    try:
        if not raw:
            raise AudioValidationError("AUDIO_EMPTY", "Audio recording is empty.")
        if len(raw) > max_bytes:
            raise AudioValidationError(
                "AUDIO_TOO_LARGE", "Audio buffer exceeds maximum allowed memory limit."
            )

        actual_sr = sample_rate
        actual_ch = channels
        if fmt == "wav":
            samples, actual_sr, actual_ch = _decode_wav_container(raw)
        elif fmt == "pcm_f32le":
            stride = 4 * channels
            if len(raw) % stride != 0:
                raise AudioValidationError(
                    "AUDIO_CORRUPT", "Float32 PCM payload alignment is invalid."
                )
            samples = np.frombuffer(raw, dtype="<f4").copy()
        elif fmt == "pcm_s16le":
            stride = 2 * channels
            if len(raw) % stride != 0:
                raise AudioValidationError(
                    "AUDIO_CORRUPT", "Int16 PCM payload alignment is invalid."
                )
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        else:
            raise AudioValidationError(
                "UNSUPPORTED_AUDIO_FORMAT", f"Unsupported audio format: {fmt}"
            )
    finally:
        del raw

    if samples.size == 0:
        raise AudioValidationError(
            "AUDIO_EMPTY", "Audio recording contains no samples."
        )
    if not np.all(np.isfinite(samples)):
        raise AudioValidationError(
            "AUDIO_CORRUPT", "Audio buffer contains non-finite samples."
        )

    if actual_ch > 1:
        samples = samples.reshape(-1, actual_ch).mean(axis=1)

    duration_s = float(samples.size) / float(actual_sr)
    if duration_s < min_duration_seconds:
        raise AudioValidationError(
            "AUDIO_TOO_SHORT",
            "Recording is too short. Hold and speak a full English command.",
        )
    if duration_s > max_duration_seconds:
        raise AudioValidationError(
            "AUDIO_TOO_LONG",
            f"Recording exceeds the {int(max_duration_seconds)}s maximum duration limit.",
        )

    samples = np.clip(samples.astype(np.float32, copy=False), -1.0, 1.0)
    samples = samples - float(np.mean(samples))

    if actual_sr != TARGET_SAMPLE_RATE:
        out_len = max(1, round(samples.size * TARGET_SAMPLE_RATE / actual_sr))
        old_idx = np.linspace(0.0, float(samples.size - 1), num=samples.size)
        new_idx = np.linspace(0.0, float(samples.size - 1), num=out_len)
        samples = np.interp(new_idx, old_idx, samples).astype(np.float32)

    return samples, duration_s


def decode_streaming_chunk(
    audio_base64: str,
    *,
    fmt: str,
    sample_rate: int,
    channels: int,
) -> np.ndarray:
    """Decode an ambient or streaming wake/VAD chunk without silence rejection."""
    samples, _ = _decode_to_mono_16k(
        audio_base64,
        fmt=fmt,
        sample_rate=sample_rate,
        channels=channels,
        max_bytes=512 * 1024,
        min_duration_seconds=0.02,
        max_duration_seconds=2.5,
    )
    return samples


def encode_pcm_s16le_base64(samples: np.ndarray) -> str:
    """Encode 16 kHz mono float32 samples cleanly as signed 16-bit PCM base64."""
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    return base64.b64encode(pcm.tobytes()).decode("ascii")


def prepare_audio(
    audio_base64: str,
    *,
    fmt: str,
    sample_rate: int,
    channels: int,
    max_duration_seconds: float,
) -> ValidatedAudio:
    """Decode, validate, demean, mix to mono, and resample transient audio to 16 kHz."""
    samples, duration_s = _decode_to_mono_16k(
        audio_base64,
        fmt=fmt,
        sample_rate=sample_rate,
        channels=channels,
        max_bytes=MAX_AUDIO_BYTES,
        min_duration_seconds=MIN_DURATION_SECONDS,
        max_duration_seconds=max_duration_seconds,
    )

    rms = float(np.sqrt(np.mean(np.square(samples))))
    peak = float(np.max(np.abs(samples)))
    if rms < MIN_SPEECH_RMS and peak < MIN_SPEECH_PEAK:
        raise AudioValidationError(
            "SILENCE_DETECTED",
            "No speech detected (microphone audio is silent). Speak clearly and try again.",
        )

    # Frame energy ratio across 20ms windows (320 samples at 16 kHz).
    frame_len = 320
    usable = (samples.size // frame_len) * frame_len
    if usable >= frame_len:
        framed = samples[:usable].reshape(-1, frame_len)
        frame_rms = np.sqrt(np.mean(np.square(framed), axis=1))
        noise_floor = float(np.percentile(frame_rms, 20))
        speech_thresh = max(0.008, noise_floor * 2.2)
        active_ratio = float(np.mean(frame_rms > speech_thresh))
    else:
        active_ratio = 1.0

    return ValidatedAudio(
        samples=samples,
        sample_rate=TARGET_SAMPLE_RATE,
        audio_duration_ms=round(duration_s * 1000.0),
        rms=rms,
        peak=peak,
        active_frame_ratio=active_ratio,
    )
