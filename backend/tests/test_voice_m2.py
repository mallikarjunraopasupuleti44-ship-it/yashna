"""Tests for Phase 4 Milestone 2: Sherpa-ONNX wake word, Silero VAD, Piper TTS, and spoken flows."""

from __future__ import annotations

import asyncio
import base64
import io
import os
import subprocess
import time
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from yashna.app import create_app
from yashna.auth import DesktopChannelAuth
from yashna.commands import (
    BrokerActionRequest,
    BrokerActionResult,
    CommandCoordinator,
    CommandSubmission,
    TaskState,
)
from yashna.config import VoiceSettings
from yashna.voice import (
    ContinuousVadStateMachine,
    ContinuousWakeManager,
    FasterWhisperTranscriber,
    PiperSpeechSynthesizer,
    StreamingSileroVad,
    WakeChunkSubmission,
    encode_pcm_s16le_base64,
    format_spoken_command_response,
    inspect_kws_model_cache,
    inspect_piper_voices,
)


class _StubVad:
    def __init__(self, probs_per_call: list[list[float]]) -> None:
        self._queue = list(probs_per_call)
        self.reset_calls = 0

    def reset(self) -> None:
        self.reset_calls += 1

    def speech_probs(self, samples_16k: np.ndarray) -> list[float]:
        _ = samples_16k
        if self._queue:
            return self._queue.pop(0)
        return [0.05] * 6


class _StubWakeDetector:
    def __init__(self, trigger_on_call: set[int] | None = None) -> None:
        self.calls = 0
        self.trigger_on = trigger_on_call or set()
        self.resets = 0
        self.unloaded = 0

    def is_cached(self) -> bool:
        return True

    def accept_chunk(self, samples_16k: np.ndarray) -> str | None:
        _ = samples_16k
        self.calls += 1
        return "Hey_Yashna" if self.calls in self.trigger_on else None

    def reset(self) -> None:
        self.resets += 1

    def unload(self) -> None:
        self.unloaded += 1


def test_spoken_formatter_all_categories() -> None:
    title_msg = format_spoken_command_response(
        {
            "state": "COMPLETED",
            "output": {"title": "University Portal", "is_blank": False},
        }
    )
    assert "University Portal" in title_msg

    clarify_msg = format_spoken_command_response(
        {
            "state": "REJECTED",
            "clarification": "Which college portal should I open?",
        }
    )
    assert clarify_msg == "Which college portal should I open?"

    approval_msg = format_spoken_command_response(
        {
            "state": "AWAITING_APPROVAL",
            "proposal": {
                "action_label": "Navigate tab",
                "destination": "https://example.org/login",
            },
        }
    )
    assert "Approve" in approval_msg
    assert "example.org" in approval_msg

    err_msg = format_spoken_command_response(
        {
            "state": "FAILED",
            "error": {"message": "Blocked unsafe redirect."},
        }
    )
    assert "Blocked unsafe redirect" in err_msg

    cancel_msg = format_spoken_command_response({"state": "CANCELLED"})
    assert "cancelled" in cancel_msg.lower()


def test_continuous_vad_state_machine_and_silero() -> None:
    chunk = 0.05 * np.ones(3072, dtype=np.float32)  # 192 ms @ 16 kHz
    # 1. Timeout when user never speaks after wake
    vad_timeout = ContinuousVadStateMachine(
        vad=_StubVad([[0.05] * 6] * 10),
        speech_start_timeout_ms=500,
    )
    vad_timeout.begin()
    states = [vad_timeout.process_chunk(chunk).state for _ in range(4)]
    assert "utterance_timeout" in states
    assert vad_timeout.active is False

    # 2. Speech onset -> trailing silence completes utterance with trimmed PCM base64
    vad_ok = ContinuousVadStateMachine(
        vad=_StubVad(
            [
                [0.85] * 6,  # 192ms speech
                [0.88] * 6,  # +192ms speech
                [0.02] * 6,  # silence
                [0.01] * 6,  # silence
                [0.01] * 6,  # silence (>500ms)
            ]
        ),
        end_silence_ms=500,
        min_speech_ms=250,
    )
    vad_ok.begin()
    step1 = vad_ok.process_chunk(chunk)
    assert step1.state == "listening"
    step2 = vad_ok.process_chunk(chunk)
    assert step2.state == "listening"
    _ = vad_ok.process_chunk(chunk)
    _ = vad_ok.process_chunk(chunk)
    final = vad_ok.process_chunk(chunk)
    assert final.state == "utterance_complete"
    assert final.utterance_audio_base64 is not None
    assert final.utterance_duration_ms > 200

    # 3. Genuine bundled silero_vad_v6.onnx returns low probabilities on silence
    real_vad = StreamingSileroVad()
    sil_probs = real_vad.speech_probs(np.zeros(3072, dtype=np.float32))
    assert len(sil_probs) == 6
    assert max(sil_probs) < 0.25


def test_wake_manager_opt_in_cooldown_echo_suppression_and_scope() -> None:
    det = _StubWakeDetector(trigger_on_call={1, 2})
    vad = _StubVad([[0.1] * 6] * 10)
    cfg = VoiceSettings(wake_enabled=False, wake_cooldown_ms=2000)
    mgr = ContinuousWakeManager(cfg, detector=det, vad=vad)

    chunk_b64 = encode_pcm_s16le_base64(np.zeros(3200, dtype=np.float32))

    # Disabled by default -> returns standby without invoking detector
    res_off = asyncio.run(
        mgr.process_chunk(
            WakeChunkSubmission(
                audio_base64=chunk_b64,
                format="pcm_s16le",
                sample_rate=16000,
                channels=1,
            )
        )
    )
    assert res_off.utterance_state == "standby"
    assert det.calls == 0

    # Private scope rejected strictly
    res_priv = asyncio.run(
        mgr.process_chunk(
            WakeChunkSubmission(
                audio_base64=chunk_b64,
                format="pcm_s16le",
                sample_rate=16000,
                channels=1,
                execution_scope="private",
            )
        )
    )
    assert res_priv.ok is False
    assert res_priv.error_code == "SCOPE_NOT_PERMITTED"

    # Explicit opt-in triggers once, suppresses while speaking & during cooldown
    mgr.set_enabled(True)
    res_hit = asyncio.run(
        mgr.process_chunk(
            WakeChunkSubmission(
                audio_base64=chunk_b64,
                format="pcm_s16le",
                sample_rate=16000,
                channels=1,
            )
        )
    )
    assert res_hit.detected is True
    assert res_hit.utterance_state == "wake_detected"

    mgr.set_speaking(True, tail_cooldown_ms=400)
    res_echo = asyncio.run(
        mgr.process_chunk(
            WakeChunkSubmission(
                audio_base64=chunk_b64,
                format="pcm_s16le",
                sample_rate=16000,
                channels=1,
            )
        )
    )
    assert res_echo.suppressed_echo is True
    assert res_echo.utterance_state == "suppressed"
    assert det.calls == 1

    mgr.set_enabled(False)
    assert det.unloaded == 1
    asyncio.run(mgr.shutdown())


def _synthesize_winrt_fixture(out_path: Path, voice_display: str, text: str) -> None:
    ps = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]; "
        "$m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1; "
        "$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer; "
        f"$v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {{ $_.DisplayName -eq '{voice_display}' }} | Select-Object -First 1; "
        "if ($v) { $s.Voice = $v }; "
        "$txt = [System.Environment]::GetEnvironmentVariable('YASHNA_SYNTH_TXT'); "
        "$st = $m.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($s.SynthesizeTextToStreamAsync($txt))).GetAwaiter().GetResult(); "
        "$net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($st); "
        "$ms = New-Object System.IO.MemoryStream; "
        "$net.CopyTo($ms); "
        f"[System.IO.File]::WriteAllBytes('{str(out_path).replace(chr(39), chr(39) * 2)}', $ms.ToArray()); "
        "$ms.Dispose(); $net.Dispose(); $st.Dispose();"
    )
    env = dict(os.environ)
    env["YASHNA_SYNTH_TXT"] = text
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True)


def _load_wav_16k(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        ch, sr, n = wf.getnchannels(), wf.getframerate(), wf.getnframes()
        raw = wf.readframes(n)
    arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1)
    if sr != 16000 and arr.size > 0:
        out_len = round(arr.size * 16000 / sr)
        arr = np.interp(
            np.linspace(0, arr.size - 1, out_len),
            np.linspace(0, arr.size - 1, arr.size),
            arr,
        ).astype(np.float32)
    return arr


class _M2BrokerDispatcher:
    async def dispatch(
        self, action: BrokerActionRequest, timeout_seconds: float
    ) -> BrokerActionResult:
        _ = timeout_seconds
        return BrokerActionResult(
            action_id=action.action_id,
            ok=True,
            data={
                "tab_id": action.tab_id,
                "title": "YASHNA Real Voice Page",
                "is_blank": False,
                "untrusted": True,
                "source": "normal_browser_tab",
            },
        )

    async def cancel(self, command_id: str) -> None:
        _ = command_id


@pytest.mark.skipif(
    os.name != "nt" or not inspect_kws_model_cache() or not inspect_piper_voices(),
    reason="Requires Windows WinRT en-IN voices plus locally cached Sherpa KWS and Piper TTS models",
)
def test_real_wake_word_vad_piper_tts_and_echo_prevention(tmp_path: Path) -> None:
    cfg = VoiceSettings(
        enabled=True,
        mode="enabled",
        wake_enabled=False,
        tts_enabled=True,
        tts_voice="en_US-amy-medium",
        vad_end_silence_ms=700,
    )
    wake_mgr = ContinuousWakeManager(cfg)
    tts_engine = PiperSpeechSynthesizer(cfg)
    stt_engine = FasterWhisperTranscriber(cfg)
    coord = CommandCoordinator(dispatcher=_M2BrokerDispatcher())
    auth = DesktopChannelAuth(token="m" * 48, session_id="m2-real-sess")
    app = create_app(
        desktop_auth=auth,
        coordinator=coord,
        voice_transcriber=stt_engine,
        wake_manager=wake_mgr,
        speech_synthesizer=tts_engine,
    )
    headers = {
        "Authorization": "Bearer " + ("m" * 48),
        "X-Yashna-Session": "m2-real-sess",
    }

    # Synthesize real offline fixtures (Heera, Ravi, Zira positives + negatives + command)
    w_heera_wake = tmp_path / "heera_wake.wav"
    w_ravi_wake = tmp_path / "ravi_wake.wav"
    w_heera_cmd = tmp_path / "heera_read_title.wav"
    w_neg_google = tmp_path / "neg_google.wav"
    w_neg_joshua = tmp_path / "neg_joshua.wav"
    _synthesize_winrt_fixture(w_heera_wake, "Microsoft Heera", "Hey Yashna.")
    _synthesize_winrt_fixture(w_ravi_wake, "Microsoft Ravi", "Hey Yashna.")
    _synthesize_winrt_fixture(w_heera_cmd, "Microsoft Heera", "Read the page title.")
    _synthesize_winrt_fixture(w_neg_google, "Microsoft Heera", "Hey Google.")
    _synthesize_winrt_fixture(w_neg_joshua, "Microsoft Zira", "Hey Joshua.")

    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Verify wake word defaults OFF and Piper voice is discovered
        st = client.get("/v1/voice/status", headers=headers).json()
        assert st["wake_word_enabled"] is False
        assert st["wake_word_cached"] is True
        assert st["tts_enabled"] is True
        assert any(v["id"] == "en_US-amy-medium" for v in st["tts_available_voices"])

        # Private settings / TTS blocked
        assert (
            client.post(
                "/v1/voice/settings",
                headers=headers,
                json={"wake_word_enabled": True, "execution_scope": "private"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/voice/tts/synthesize",
                headers=headers,
                json={"text": "Hello", "execution_scope": "private"},
            ).status_code
            == 403
        )

        # 2. Explicitly opt into "Hey Yashna" wake mode
        upd = client.post(
            "/v1/voice/settings",
            headers=headers,
            json={"wake_word_enabled": True, "tts_rate": 1.1, "tts_volume": 0.85},
        )
        assert upd.status_code == 200
        assert upd.json()["wake_word_enabled"] is True

        # Helper to stream 16k float32 array in 200ms chunks with >=0.8s trailing silence
        # so the streaming Zipformer KWS lookahead window flushes completely.
        def stream_chunks(arr: np.ndarray):
            padded = np.concatenate([arr, np.zeros(12800, dtype=np.float32)])
            results = []
            for i in range(0, len(padded), 3200):
                b64 = encode_pcm_s16le_base64(padded[i : i + 3200])
                r = client.post(
                    "/v1/voice/wake/chunk",
                    headers=headers,
                    json={
                        "audio_base64": b64,
                        "format": "pcm_s16le",
                        "sample_rate": 16000,
                        "channels": 1,
                        "execution_scope": "normal",
                    },
                )
                assert r.status_code == 200
                results.append(r.json())
            return results

        # 3. Real negatives must produce 0 false accepts
        for neg_path in (w_neg_google, w_neg_joshua):
            neg_res = stream_chunks(_load_wav_16k(neg_path))
            assert not any(r["detected"] for r in neg_res), (
                f"False accept on {neg_path.name}"
            )
            client.post("/v1/voice/wake/reset", headers=headers)

        # 4. Real Indian English "Hey Yashna" (Heera) -> continuous VAD command ("Read the page title.") -> STT -> Brain
        wake_res = stream_chunks(_load_wav_16k(w_heera_wake))
        assert any(r["detected"] for r in wake_res), "Missed Heera 'Hey Yashna'"

        # Now feed command speech + trailing silence -> Silero VAD completes utterance cleanly!
        cmd_plus_silence = np.concatenate(
            [_load_wav_16k(w_heera_cmd), np.zeros(16000 * 2, dtype=np.float32)]
        )
        cmd_res = stream_chunks(cmd_plus_silence)
        complete = next(
            (r for r in cmd_res if r["utterance_state"] == "utterance_complete"), None
        )
        assert complete is not None and complete["utterance_audio_base64"]

        stt_resp = client.post(
            "/v1/voice/transcribe",
            headers=headers,
            json={
                "audio_base64": complete["utterance_audio_base64"],
                "format": "pcm_s16le",
                "sample_rate": 16000,
                "channels": 1,
                "execution_scope": "normal",
            },
        ).json()
        assert stt_resp["ok"] is True
        assert "read the page title" in stt_resp["transcript"].lower()

        # Submit recognized transcript to brain & format spoken response
        async def run_and_check():
            return await coord.execute(
                CommandSubmission(
                    instruction=stt_resp["transcript"],
                    authorized_tab_id="tab-m2",
                    execution_scope="normal",
                ),
                session_id="m2-real-sess",
                expected_session_id="m2-real-sess",
            )

        cmd_done = asyncio.run(run_and_check())
        assert cmd_done.state == TaskState.COMPLETED
        spoken = client.get(
            f"/v1/voice/spoken/{cmd_done.command_id}", headers=headers
        ).json()
        assert "YASHNA Real Voice Page" in spoken["spoken_text"]

        # 5. Real Piper TTS synthesis (`en_US-amy-medium`) -> WAV verification
        t_tts = time.perf_counter()
        tts_out = client.post(
            "/v1/voice/tts/synthesize",
            headers=headers,
            json={"text": spoken["spoken_text"], "execution_scope": "normal"},
        ).json()
        assert tts_out["ok"] is True
        assert tts_out["engine"] == "piper"
        assert tts_out["voice_id"] == "en_US-amy-medium"
        assert tts_out["persisted_audio"] is False
        assert tts_out["duration_ms"] > 400
        raw_wav = base64.b64decode(tts_out["audio_base64"])
        with wave.open(io.BytesIO(raw_wav), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getframerate() == 22050
            assert wf.getnframes() > 8000
        print(
            f"[REAL PIPER TTS] '{spoken['spoken_text']}' dur={tts_out['duration_ms']}ms ttfa={tts_out['ttfa_ms']}ms total={round((time.perf_counter() - t_tts) * 1000)}ms"
        )

        # 6. Self-speech feedback suppression with Piper speaking "Hey Yashna is ready."
        echo_tts = client.post(
            "/v1/voice/tts/synthesize",
            headers=headers,
            json={"text": "Hey Yashna is ready.", "execution_scope": "normal"},
        ).json()
        echo_wav_path = tmp_path / "piper_self_echo.wav"
        echo_wav_path.write_bytes(base64.b64decode(echo_tts["audio_base64"]))
        echo_arr = _load_wav_16k(echo_wav_path)

        client.post(
            "/v1/voice/tts/playback",
            headers=headers,
            json={
                "speaking": True,
                "tail_cooldown_ms": 600,
                "execution_scope": "normal",
            },
        )
        echo_res = stream_chunks(echo_arr)
        assert all(
            r["suppressed_echo"] is True and r["detected"] is False for r in echo_res
        )
        client.post(
            "/v1/voice/tts/playback",
            headers=headers,
            json={
                "speaking": False,
                "tail_cooldown_ms": 600,
                "execution_scope": "normal",
            },
        )

        # Verify cooldown protects immediate tail echo right after playback ends
        tail_res = stream_chunks(echo_arr[:3200])
        assert all(
            r["suppressed_echo"] is True and r["detected"] is False for r in tail_res
        )

        # Also check Ravi en-IN wake recognition after tail + wake cooldown expire
        time.sleep(1.0)
        client.post("/v1/voice/wake/reset", headers=headers)
        ravi_res = stream_chunks(_load_wav_16k(w_ravi_wake))
        assert any(r["detected"] for r in ravi_res), "Missed Ravi 'Hey Yashna'"

        # Disable wake word cleanly releases resources
        off_res = client.post(
            "/v1/voice/settings",
            headers=headers,
            json={"wake_word_enabled": False},
        ).json()
        assert off_res["wake_word_enabled"] is False
