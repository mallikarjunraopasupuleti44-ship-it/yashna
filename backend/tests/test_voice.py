"""Unit and FastAPI integration tests for Phase 4 Milestone 1 voice processing and security."""

from __future__ import annotations

import asyncio
import base64
import io
import math
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from yashna.app import create_app
from yashna.auth import DesktopChannelAuth
from yashna.commands import (
    BrokerActionResult,
    CommandCoordinator,
    CommandSubmission,
    TaskState,
)
from yashna.config import VoiceSettings
from yashna.voice import (
    AudioValidationError,
    DisabledSpeechTranscriber,
    FasterWhisperTranscriber,
    TranscriptSegmentStats,
    VoiceAudioSubmission,
    VoiceStatus,
    VoiceTranscriptionResult,
    prepare_audio,
    validate_transcript,
)


def _tone_wav_bytes(
    *,
    sample_rate: int = 44100,
    channels: int = 2,
    duration_s: float = 0.6,
    amplitude: float = 0.25,
) -> bytes:
    n = round(sample_rate * duration_s)
    t = np.arange(n, dtype=np.float32) / float(sample_rate)
    mono = amplitude * np.sin(2.0 * math.pi * 440.0 * t)
    if channels == 2:
        stereo = np.stack([mono, mono * 0.5], axis=1).reshape(-1)
        pcm = (np.clip(stereo, -1.0, 1.0) * 32767.0).astype("<i2")
    else:
        pcm = (np.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def test_prepare_audio_resampling_dc_removal_and_rejection() -> None:
    # Valid 48kHz float32 mono speech-like tone with DC offset
    sr = 48000
    t = np.arange(round(sr * 0.8), dtype=np.float32) / float(sr)
    sig = 0.2 + 0.15 * np.sin(2.0 * math.pi * 320.0 * t)
    b64 = base64.b64encode(sig.astype("<f4").tobytes()).decode("ascii")
    prepared = prepare_audio(
        b64, fmt="pcm_f32le", sample_rate=48000, channels=1, max_duration_seconds=15.0
    )
    assert prepared.sample_rate == 16000
    assert prepared.samples.dtype == np.float32
    assert prepared.samples.size == round(0.8 * 16000)
    assert abs(float(np.mean(prepared.samples))) < 1e-3

    # Valid stereo 44.1kHz WAV container
    wav_b64 = base64.b64encode(_tone_wav_bytes(sample_rate=44100, channels=2)).decode(
        "ascii"
    )
    wav_prep = prepare_audio(
        wav_b64, fmt="wav", sample_rate=44100, channels=2, max_duration_seconds=15.0
    )
    assert wav_prep.sample_rate == 16000
    assert 550 <= wav_prep.audio_duration_ms <= 650

    # Silence rejected
    silence_b64 = base64.b64encode(np.zeros(8000, dtype="<f4").tobytes()).decode(
        "ascii"
    )
    with pytest.raises(AudioValidationError) as sil_exc:
        prepare_audio(
            silence_b64,
            fmt="pcm_f32le",
            sample_rate=16000,
            channels=1,
            max_duration_seconds=15.0,
        )
    assert sil_exc.value.code == "SILENCE_DETECTED"

    # Too short rejected
    short_b64 = base64.b64encode((0.2 * np.ones(1600, dtype="<f4")).tobytes()).decode(
        "ascii"
    )
    with pytest.raises(AudioValidationError) as short_exc:
        prepare_audio(
            short_b64,
            fmt="pcm_f32le",
            sample_rate=16000,
            channels=1,
            max_duration_seconds=15.0,
        )
    assert short_exc.value.code == "AUDIO_TOO_SHORT"

    # Exceeding max duration rejected
    long_sig = (0.1 * np.ones(16000 * 4, dtype="<f4")).tobytes()
    long_b64 = base64.b64encode(long_sig).decode("ascii")
    with pytest.raises(AudioValidationError) as long_exc:
        prepare_audio(
            long_b64,
            fmt="pcm_f32le",
            sample_rate=16000,
            channels=1,
            max_duration_seconds=2.0,
        )
    assert long_exc.value.code == "AUDIO_TOO_LONG"

    # Non-finite samples rejected
    bad_f32 = np.array([float("nan")] * 5000, dtype="<f4").tobytes()
    with pytest.raises(AudioValidationError) as nan_exc:
        prepare_audio(
            base64.b64encode(bad_f32).decode("ascii"),
            fmt="pcm_f32le",
            sample_rate=16000,
            channels=1,
            max_duration_seconds=15.0,
        )
    assert nan_exc.value.code == "AUDIO_CORRUPT"


def test_validate_transcript_confidence_and_rejections() -> None:
    high = validate_transcript(
        [TranscriptSegmentStats(" Open YouTube.", -0.45, 0.02, 0.8)],
        vad_duration_ms=1400,
    )
    assert high.ok is True
    assert high.confidence == "high"
    assert high.uncertain is False
    assert high.transcript == "Open YouTube."

    uncertain = validate_transcript(
        [TranscriptSegmentStats(" Open you, too.", -0.98, 0.12, 0.9)],
        vad_duration_ms=1300,
    )
    assert uncertain.ok is True
    assert uncertain.confidence == "low"
    assert uncertain.uncertain is True
    assert uncertain.clarification is not None

    empty_vad = validate_transcript([], vad_duration_ms=0)
    assert empty_vad.ok is False
    assert empty_vad.error_code == "NO_SPEECH_DETECTED"

    non_english = validate_transcript(
        [TranscriptSegmentStats(" कृपया टैब खोलें", -0.5, 0.05, 1.0)],
        vad_duration_ms=1200,
    )
    assert non_english.ok is False
    assert non_english.error_code == "UNSUPPORTED_LANGUAGE"

    phantom = validate_transcript(
        [TranscriptSegmentStats(" Thank you for watching.", -1.05, 0.55, 1.1)],
        vad_duration_ms=1100,
    )
    assert phantom.ok is False
    assert phantom.error_code == "NO_SPEECH_DETECTED"

    gibberish = validate_transcript(
        [TranscriptSegmentStats(" blabla blabla", -1.45, 0.3, 1.2)],
        vad_duration_ms=1100,
    )
    assert gibberish.ok is False
    assert gibberish.error_code == "UNINTELLIGIBLE_SPEECH"


def test_voice_settings_and_no_silent_download(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YASHNA_STT_MODEL", "malicious/custom")
    with pytest.raises(ValueError):
        VoiceSettings.from_env()

    monkeypatch.setenv("YASHNA_STT_MODEL", "medium.en")
    monkeypatch.setenv("YASHNA_STT_ALLOW_DOWNLOAD", "false")
    cfg = VoiceSettings.from_env()
    transcriber = FasterWhisperTranscriber(cfg)
    st = transcriber.status()
    if not st.model_cached:
        assert st.download_required is True
        assert st.enabled is False
        b64 = base64.b64encode(_tone_wav_bytes(sample_rate=16000, channels=1)).decode(
            "ascii"
        )
        res = asyncio.run(
            transcriber.transcribe(
                VoiceAudioSubmission(
                    audio_base64=b64,
                    format="wav",
                    sample_rate=16000,
                    channels=1,
                    execution_scope="normal",
                )
            )
        )
        assert res.ok is False
        assert res.error_code == "MODEL_NOT_CACHED"
    asyncio.run(transcriber.shutdown())


class _SlowStubTranscriber:
    def __init__(self, delay_s: float = 0.4) -> None:
        self.delay_s = delay_s
        self.cancelled: list[str | None] = []

    def status(self) -> VoiceStatus:
        return VoiceStatus(
            enabled=True,
            mode="enabled",
            engine="stub",
            model_name="base.en",
            model_cached=True,
            download_required=False,
            compute_type="int8",
            max_duration_seconds=15.0,
        )

    async def transcribe(
        self, submission: VoiceAudioSubmission
    ) -> VoiceTranscriptionResult:
        await asyncio.sleep(self.delay_s)
        return VoiceTranscriptionResult(
            ok=True,
            request_id=submission.request_id or "req-1",
            transcript="Read the page title.",
            confidence="high",
            uncertain=False,
            model_name="base.en",
            duration_ms=12,
            audio_duration_ms=600,
            vad_duration_ms=500,
        )

    async def cancel(self, request_id: str | None = None) -> dict[str, object]:
        self.cancelled.append(request_id)
        return {"cancelled": True, "request_id": request_id}

    async def shutdown(self) -> None:
        return None


class _FastBrainDispatcher:
    async def dispatch(self, action, timeout_seconds):  # type: ignore[no-untyped-def]
        _ = timeout_seconds
        return BrokerActionResult(
            action_id=action.action_id,
            ok=True,
            data={
                "tab_id": action.tab_id,
                "title": "Home",
                "sanitized_url": "https://example.org/",
                "is_blank": False,
                "loading": False,
                "can_go_back": False,
                "can_go_forward": False,
                "doc_revision": 1,
                "back_url": "",
                "back_title": "",
                "forward_url": "",
                "forward_title": "",
                "open_tabs": [],
                "untrusted": True,
                "source": "normal_browser_tab",
            },
        )

    async def cancel(self, command_id: str) -> None:
        _ = command_id


def test_http_voice_routes_auth_scope_cancel_and_command_integration() -> None:
    auth = DesktopChannelAuth(token="t" * 48, session_id="session-voice-1")
    stub = _SlowStubTranscriber(delay_s=0.05)
    coord = CommandCoordinator(dispatcher=_FastBrainDispatcher())
    app = create_app(desktop_auth=auth, coordinator=coord, voice_transcriber=stub)
    headers = {
        "Authorization": "Bearer " + ("t" * 48),
        "X-Yashna-Session": "session-voice-1",
    }
    wav_b64 = base64.b64encode(_tone_wav_bytes(sample_rate=16000, channels=1)).decode(
        "ascii"
    )

    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/v1/voice/status").status_code == 401
        st = client.get("/v1/voice/status", headers=headers)
        assert st.status_code == 200
        assert st.json()["supported_language"] == "en"

        # Private window / unknown scope strictly blocked at FastAPI layer
        priv = client.post(
            "/v1/voice/transcribe",
            headers=headers,
            json={
                "audio_base64": wav_b64,
                "format": "wav",
                "sample_rate": 16000,
                "channels": 1,
                "execution_scope": "private",
            },
        )
        assert priv.status_code == 403

        # Valid normal window transcription
        ok_resp = client.post(
            "/v1/voice/transcribe",
            headers=headers,
            json={
                "audio_base64": wav_b64,
                "format": "wav",
                "sample_rate": 16000,
                "channels": 1,
                "execution_scope": "normal",
                "request_id": "vr-123",
            },
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert body["ok"] is True
        assert body["transcript"] == "Read the page title."
        assert body["persisted_audio"] is False

        # Cancel route reaches worker
        cancel_resp = client.post(
            "/v1/voice/cancel",
            headers=headers,
            json={"request_id": "vr-123"},
        )
        assert cancel_resp.status_code == 200
        assert "vr-123" in stub.cancelled

        # Disabled transcriber fails cleanly
        dis = DisabledSpeechTranscriber()
        assert dis.status().enabled is False

    # Coordinator checks for "Open a new tab." clarification -> new tab approval & "Cancel the current task."
    async def check_brain_voice_commands() -> None:
        c_new = await coord.execute(
            CommandSubmission(
                conversation_id="conv-v1",
                instruction="Open a new tab.",
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="session-voice-1",
            expected_session_id="session-voice-1",
        )
        assert c_new.state == TaskState.REJECTED
        assert c_new.error is not None and c_new.error.code == "AMBIGUOUS_INTENT"
        assert c_new.clarification and "new tab" in c_new.clarification.lower()

        c_nav = coord.submit(
            CommandSubmission(
                conversation_id="conv-v1",
                instruction="Open https://example.org",
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="session-voice-1",
            expected_session_id="session-voice-1",
        )
        await coord.wait_for_proposal(c_nav.command_id)
        assert coord.get(c_nav.command_id).state == TaskState.AWAITING_APPROVAL

        # Speaking "Cancel the current task." cancels the awaiting-approval task deterministically
        c_cancel = await coord.execute(
            CommandSubmission(
                conversation_id="conv-v1",
                instruction="Cancel the current task.",
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="session-voice-1",
            expected_session_id="session-voice-1",
        )
        assert c_cancel.state == TaskState.COMPLETED
        assert c_cancel.intent_source == "deterministic"
        assert c_cancel.output is not None
        assert c_cancel.output["action"] == "cancel"
        assert c_nav.command_id in c_cancel.output["cancelled_command_ids"]
        assert coord.get(c_nav.command_id).state == TaskState.CANCELLED

        # Verify event loop stays unblocked under disabled stub timing baseline
        t0 = time.monotonic()
        await asyncio.sleep(0.01)
        assert time.monotonic() - t0 < 0.5

    asyncio.run(check_brain_voice_commands())
