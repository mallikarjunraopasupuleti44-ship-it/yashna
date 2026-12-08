"""Local offline neural TTS synthesis using Piper TTS and Windows WinRT fallback."""

from __future__ import annotations

import asyncio
import base64
import io
import os
import subprocess
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import numpy as np

from yashna.config import DEFAULT_TTS_VOICE, VoiceSettings

from .models import (
    TtsSynthesizeResult,
    TtsSynthesizeSubmission,
    sanitize_transcript_text,
)


def _piper_models_dir() -> Path:
    env_dir = os.getenv("YASHNA_PIPER_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".cache" / "yashna" / "models" / "piper"


def inspect_piper_voices() -> list[dict[str, str]]:
    """List locally cached Piper ONNX voice models without network calls."""
    root = _piper_models_dir()
    if not root.is_dir():
        return []
    voices: list[dict[str, str]] = []
    for onnx_path in sorted(root.glob("*.onnx")):
        json_path = Path(f"{onnx_path}.json")
        if json_path.is_file():
            vid = onnx_path.stem
            label = f"Piper {vid}"
            if vid == "en_US-amy-medium":
                label = "Piper Amy (Natural English Female)"
            elif "cori" in vid:
                label = f"Piper Cori ({vid})"
            voices.append(
                {
                    "id": vid,
                    "label": label,
                    "engine": "piper",
                    "gender": "Female"
                    if ("amy" in vid or "cori" in vid or "alba" in vid)
                    else "Neutral",
                    "language": vid.split("-")[0] if "-" in vid else "en",
                }
            )
    return voices


def inspect_winrt_voices() -> list[dict[str, str]]:
    """Inspect offline installed Windows WinRT voices cleanly once."""
    if os.name != "nt":
        return []
    ps_cmd = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]; "
        "[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | "
        "Where-Object { $_.Language -like 'en*' } | "
        'ForEach-Object { "$($_.DisplayName)|$($_.Language)|$($_.Gender)" }'
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=6,
            check=True,
        )
        items: list[dict[str, str]] = []
        for line in res.stdout.splitlines():
            parts = line.strip().split("|")
            if len(parts) == 3:
                dname, lang, gender = parts
                items.append(
                    {
                        "id": f"winrt:{dname}",
                        "label": f"{dname} ({lang} {gender}, System)",
                        "engine": "winrt",
                        "gender": gender,
                        "language": lang,
                    }
                )
        return items
    except (OSError, subprocess.SubprocessError):
        return []


class SpeechSynthesizer(Protocol):
    """Contract for offline local text-to-speech engines."""

    @property
    def engine_name(self) -> str: ...

    @property
    def current_voice(self) -> str: ...

    def available_voices(self) -> list[dict[str, str]]: ...

    def configure(self, *, voice: str | None = None) -> None: ...

    async def synthesize(
        self, submission: TtsSynthesizeSubmission
    ) -> TtsSynthesizeResult: ...

    async def cancel(self, request_id: str | None = None) -> dict[str, Any]: ...

    async def shutdown(self) -> None: ...


class DisabledSpeechSynthesizer:
    """Explicit offline-disabled stub when TTS is disabled."""

    def __init__(self, reason: str = "Local speech synthesis is disabled.") -> None:
        self._reason = reason

    @property
    def engine_name(self) -> str:
        return "disabled"

    @property
    def current_voice(self) -> str:
        return DEFAULT_TTS_VOICE

    def available_voices(self) -> list[dict[str, str]]:
        return []

    def configure(self, *, voice: str | None = None) -> None:
        _ = voice

    async def synthesize(
        self, submission: TtsSynthesizeSubmission
    ) -> TtsSynthesizeResult:
        return TtsSynthesizeResult(
            ok=False,
            request_id=submission.request_id or str(uuid4()),
            error_code="TTS_DISABLED",
            error_message=self._reason,
        )

    async def cancel(self, request_id: str | None = None) -> dict[str, Any]:
        return {"cancelled": False, "request_id": request_id}

    async def shutdown(self) -> None:
        return None


class _TtsCancelledError(Exception):
    pass


class PiperSpeechSynthesizer:
    """Dedicated single-worker thread synthesizer supporting Piper ONNX and WinRT voices."""

    def __init__(self, settings: VoiceSettings | None = None) -> None:
        self._settings = settings or VoiceSettings.from_env()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="yashna-tts"
        )
        self._model_lock = threading.Lock()
        self._loaded_voice_id: str | None = None
        self._piper_model: Any = None
        self._state_lock = threading.Lock()
        self._active_cancels: dict[str, threading.Event] = {}
        self._shutdown = False
        self._current_voice = self._settings.tts_voice
        self._cached_winrt: list[dict[str, str]] | None = None

    @property
    def engine_name(self) -> str:
        return "winrt" if self._current_voice.startswith("winrt:") else "piper"

    @property
    def current_voice(self) -> str:
        return self._current_voice

    def available_voices(self) -> list[dict[str, str]]:
        voices = inspect_piper_voices()
        if self._cached_winrt is None:
            self._cached_winrt = inspect_winrt_voices()
        voices.extend(self._cached_winrt)
        return voices

    def configure(self, *, voice: str | None = None) -> None:
        if voice is None:
            return
        known_ids = {v["id"] for v in self.available_voices()}
        if known_ids and voice not in known_ids:
            raise ValueError(f"Unknown or uncached local voice: {voice}")
        self._current_voice = voice

    def _resolve_piper_paths(self, voice_id: str) -> tuple[Path, Path] | None:
        root = _piper_models_dir()
        onnx_path = root / f"{voice_id}.onnx"
        json_path = root / f"{voice_id}.onnx.json"
        if onnx_path.is_file() and json_path.is_file():
            return onnx_path, json_path
        return None

    def _get_or_load_piper(self, voice_id: str) -> Any:
        with self._model_lock:
            if self._piper_model is not None and self._loaded_voice_id == voice_id:
                return self._piper_model
            paths = self._resolve_piper_paths(voice_id)
            if paths is None:
                raise FileNotFoundError(
                    f"Piper voice '{voice_id}' is not cached locally."
                )
            from piper_tts import PiperVoice, SynthesisConfig

            self._piper_model = PiperVoice.load(paths[0], paths[1])
            self._loaded_voice_id = voice_id
            # Warm up ONNX Runtime graph once so live utterances hit <200ms TTFA.
            for _ in self._piper_model.synthesize(
                "Ready.", syn_config=SynthesisConfig()
            ):
                break
            return self._piper_model

    def _synthesize_piper_sync(
        self,
        text: str,
        voice_id: str,
        rate: float,
        volume: float,
        cancel_event: threading.Event,
    ) -> tuple[str, int, int, int]:
        if cancel_event.is_set():
            raise _TtsCancelledError()
        from piper_tts import SynthesisConfig

        t0 = time.perf_counter()
        model = self._get_or_load_piper(voice_id)
        syn_cfg = SynthesisConfig(
            length_scale=max(0.5, min(1.8, 1.0 / max(rate, 0.5))),
            volume=max(0.0, min(1.0, volume)),
            normalize_audio=True,
        )
        ttfa_ms: int | None = None
        chunks: list[np.ndarray] = []
        sample_rate = 22050
        for chunk in model.synthesize(text, syn_config=syn_cfg):
            if cancel_event.is_set():
                raise _TtsCancelledError()
            if ttfa_ms is None:
                ttfa_ms = round((time.perf_counter() - t0) * 1000.0)
            sample_rate = int(getattr(chunk, "sample_rate", 22050))
            chunks.append(np.asarray(chunk.audio_float_array, dtype=np.float32))
        if cancel_event.is_set():
            raise _TtsCancelledError()

        audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        duration_ms = round((audio.size / float(sample_rate)) * 1000.0)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm.tobytes())
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        audio.fill(0.0)
        return b64, sample_rate, duration_ms, (ttfa_ms or 0)

    def _synthesize_winrt_sync(
        self,
        text: str,
        voice_display_name: str,
        rate: float,
        volume: float,
        cancel_event: threading.Event,
    ) -> tuple[str, int, int, int]:
        if cancel_event.is_set() or os.name != "nt":
            raise _TtsCancelledError()
        t0 = time.perf_counter()
        safe_voice = voice_display_name.replace("'", "''")
        ps = (
            "$ErrorActionPreference = 'Stop'; "
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]; "
            "$m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1; "
            "$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer; "
            f"$s.Options.SpeakingRate = {rate:.2f}; "
            f"$s.Options.AudioVolume = {volume:.2f}; "
            f"$v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {{ $_.DisplayName -eq '{safe_voice}' }} | Select-Object -First 1; "
            "if ($v) { $s.Voice = $v }; "
            "$txt = [System.Environment]::GetEnvironmentVariable('YASHNA_TTS_TEXT'); "
            "$st = $m.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($s.SynthesizeTextToStreamAsync($txt))).GetAwaiter().GetResult(); "
            "$net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($st); "
            "$ms = New-Object System.IO.MemoryStream; "
            "$net.CopyTo($ms); "
            "[Convert]::ToBase64String($ms.ToArray()); "
            "$ms.Dispose(); $net.Dispose(); $st.Dispose();"
        )
        env = dict(os.environ)
        env["YASHNA_TTS_TEXT"] = text
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            env=env,
            timeout=12,
            check=True,
        )
        if cancel_event.is_set():
            raise _TtsCancelledError()
        b64 = res.stdout.strip()
        raw = base64.b64decode(b64.encode("ascii"))
        with wave.open(io.BytesIO(raw), "rb") as wf:
            sr = wf.getframerate()
            dur_ms = round((wf.getnframes() / float(sr)) * 1000.0)
        ttfa_ms = round((time.perf_counter() - t0) * 1000.0)
        return b64, sr, dur_ms, ttfa_ms

    async def synthesize(
        self, submission: TtsSynthesizeSubmission
    ) -> TtsSynthesizeResult:
        request_id = submission.request_id or str(uuid4())
        t0 = time.monotonic()

        if self._shutdown or not self._settings.tts_enabled:
            return TtsSynthesizeResult(
                ok=False,
                request_id=request_id,
                error_code="TTS_DISABLED",
                error_message="Local offline speech synthesis is disabled.",
            )
        if submission.execution_scope != "normal":
            return TtsSynthesizeResult(
                ok=False,
                request_id=request_id,
                error_code="SCOPE_NOT_PERMITTED",
                error_message="Speech output is disabled outside the normal browser window.",
            )

        clean_text = sanitize_transcript_text(submission.text, 1200)
        if not clean_text:
            return TtsSynthesizeResult(
                ok=False,
                request_id=request_id,
                error_code="EMPTY_TEXT",
                error_message="Cannot synthesize empty text.",
            )

        voice_id = submission.voice or self._current_voice
        rate = (
            submission.rate if submission.rate is not None else self._settings.tts_rate
        )
        volume = (
            submission.volume
            if submission.volume is not None
            else self._settings.tts_volume
        )

        # Fallback gracefully to an available local WinRT voice only if Piper isn't cached.
        use_winrt = voice_id.startswith("winrt:")
        if not use_winrt and self._resolve_piper_paths(voice_id) is None:
            cached_winrt = [
                v["id"] for v in self.available_voices() if v["engine"] == "winrt"
            ]
            if cached_winrt:
                voice_id = cached_winrt[0]
                use_winrt = True

        cancel_event = threading.Event()
        with self._state_lock:
            self._active_cancels[request_id] = cancel_event

        loop = asyncio.get_running_loop()
        try:
            if use_winrt:
                fn = self._synthesize_winrt_sync
                args = (
                    clean_text,
                    voice_id.removeprefix("winrt:"),
                    rate,
                    volume,
                    cancel_event,
                )
                engine = "winrt"
            else:
                fn = self._synthesize_piper_sync
                args = (clean_text, voice_id, rate, volume, cancel_event)
                engine = "piper"
            b64, sr, dur_ms, ttfa_ms = await asyncio.wait_for(
                loop.run_in_executor(self._executor, fn, *args),
                timeout=max(1.0, self._settings.tts_timeout_ms / 1000.0),
            )
            synth_ms = round((time.monotonic() - t0) * 1000.0)
            return TtsSynthesizeResult(
                ok=True,
                request_id=request_id,
                audio_base64=b64,
                format="wav",
                sample_rate=sr,
                duration_ms=max(0, dur_ms),
                ttfa_ms=max(0, ttfa_ms),
                synthesis_ms=max(0, synth_ms),
                voice_id=voice_id,
                engine=engine,
                persisted_audio=False,
            )
        except asyncio.CancelledError:
            cancel_event.set()
            raise
        except _TtsCancelledError:
            return TtsSynthesizeResult(
                ok=False,
                request_id=request_id,
                voice_id=voice_id,
                error_code="CANCELLED",
                error_message="Speech synthesis cancelled.",
            )
        except TimeoutError:
            cancel_event.set()
            return TtsSynthesizeResult(
                ok=False,
                request_id=request_id,
                voice_id=voice_id,
                error_code="TIMED_OUT",
                error_message="Local speech synthesis timed out.",
            )
        except (
            FileNotFoundError,
            OSError,
            RuntimeError,
            ValueError,
            subprocess.SubprocessError,
        ) as exc:
            return TtsSynthesizeResult(
                ok=False,
                request_id=request_id,
                voice_id=voice_id,
                error_code="TTS_ENGINE_ERROR",
                error_message=f"Local speech synthesis failed: {type(exc).__name__}",
            )
        finally:
            with self._state_lock:
                self._active_cancels.pop(request_id, None)

    async def cancel(self, request_id: str | None = None) -> dict[str, Any]:
        cancelled: list[str] = []
        with self._state_lock:
            if request_id is not None:
                ev = self._active_cancels.get(request_id)
                if ev is not None:
                    ev.set()
                    cancelled.append(request_id)
            else:
                for rid, ev in self._active_cancels.items():
                    ev.set()
                    cancelled.append(rid)
        return {"cancelled": bool(cancelled), "cancelled_request_ids": cancelled}

    async def shutdown(self) -> None:
        self._shutdown = True
        await self.cancel(None)
        self._executor.shutdown(wait=False, cancel_futures=True)
        with self._model_lock:
            self._piper_model = None
