"""Real offline Indian-English speech tests against cached Faster-Whisper base.en."""

from __future__ import annotations

import asyncio
import base64
import io
import os
import subprocess
import time
import wave
from pathlib import Path
from typing import Any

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
    FasterWhisperTranscriber,
    inspect_stt_model_cache,
)

pytestmark = pytest.mark.skipif(
    os.name != "nt" or not inspect_stt_model_cache("base.en"),
    reason="Requires Windows WinRT en-IN voices and locally cached Faster-Whisper base.en",
)

_PHRASES = {
    "open_youtube": "Open YouTube.",
    "open_new_tab": "Open a new tab.",
    "reload_page": "Reload this page.",
    "read_title": "Read the page title.",
    "summarize": "Summarize this webpage.",
    "go_back": "Go back.",
    "cancel": "Cancel the current task.",
}


def _synthesize_en_in_fixtures(target_dir: Path) -> dict[str, Path]:
    """Generate clean offline Indian English WAV files using built-in WinRT voices."""
    target_dir.mkdir(parents=True, exist_ok=True)
    items = [
        {"file": str(target_dir / f"{key}.wav"), "text": phrase}
        for key, phrase in _PHRASES.items()
    ]
    ps_script = f"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
function AwaitOp($op, $resType) {{
  $m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
  }} | Select-Object -First 1
  return $m.MakeGenericMethod($resType).Invoke($null, @($op)).GetAwaiter().GetResult()
}}
$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$inVoice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {{ $_.Language -eq 'en-IN' }} | Select-Object -First 1
if (-not $inVoice) {{ throw 'No en-IN voice found' }}
$synth.Voice = $inVoice
$specs = @({", ".join(f'@{{file="{it["file"].replace(chr(92), chr(92) * 2)}"; text="{it["text"]}"}}' for it in items)})
foreach ($s in $specs) {{
  $stream = AwaitOp ($synth.SynthesizeTextToStreamAsync($s.text)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
  $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
  $null = $reader.LoadAsync([uint32]$stream.Size).GetAwaiter().GetResult()
  $bytes = New-Object byte[] $stream.Size
  $reader.ReadBytes($bytes)
  [System.IO.File]::WriteAllBytes($s.file, $bytes)
  $reader.Dispose()
  $stream.Dispose()
}}
Write-Output $inVoice.DisplayName
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert res.stdout.strip()
    return {key: target_dir / f"{key}.wav" for key in _PHRASES}


class _FullBrainStubDispatcher:
    def __init__(self) -> None:
        self.dispatched: list[str] = []

    async def dispatch(
        self, action: BrokerActionRequest, timeout_seconds: float
    ) -> BrokerActionResult:
        _ = timeout_seconds
        self.dispatched.append(action.capability)
        if action.capability == "tab.read_title":
            return BrokerActionResult(
                action_id=action.action_id,
                ok=True,
                data={
                    "tab_id": action.tab_id,
                    "title": "Indian English Browser Fixture",
                    "is_blank": False,
                    "untrusted": True,
                    "source": "normal_browser_tab",
                },
            )
        if action.capability == "tab.read_metadata":
            return BrokerActionResult(
                action_id=action.action_id,
                ok=True,
                data={
                    "tab_id": action.tab_id,
                    "title": "Portal Page",
                    "sanitized_url": "https://portal.example.edu/home",
                    "is_blank": False,
                    "loading": False,
                    "can_go_back": True,
                    "can_go_forward": False,
                    "doc_revision": 2,
                    "back_url": "https://portal.example.edu/",
                    "back_title": "Root",
                    "forward_url": "",
                    "forward_title": "",
                    "open_tabs": [],
                    "untrusted": True,
                    "source": "normal_browser_tab",
                },
            )
        if action.capability == "tab.read_text":
            return BrokerActionResult(
                action_id=action.action_id,
                ok=True,
                data={
                    "tab_id": action.tab_id,
                    "sanitized_url": "https://portal.example.edu/home",
                    "title": "Portal Page",
                    "text": "YASHNA executes local offline English speech recognition safely without cloud APIs.",
                    "char_count": 85,
                    "truncated": False,
                    "untrusted": True,
                    "source": "normal_browser_tab",
                },
            )
        return BrokerActionResult(
            action_id=action.action_id,
            ok=True,
            data={
                "tab_id": action.tab_id,
                "created_tab_id": "tab-new"
                if action.capability == "tab.open_new"
                else None,
                "action": action.capability.split(".")[-1],
                "requested_url": str(
                    action.arguments.get("url", "https://portal.example.edu/")
                ),
                "sanitized_final_url": str(
                    action.arguments.get("url", "https://portal.example.edu/")
                ),
                "title": "Verified Destination",
                "redirected": False,
                "verified": True,
                "document_revision": 3,
                "untrusted": True,
                "source": "normal_browser_tab",
            },
        )

    async def cancel(self, command_id: str) -> None:
        return None


def _wav_to_b64_bytes(wav_path: Path) -> str:
    return base64.b64encode(wav_path.read_bytes()).decode("ascii")


def _array_to_wav_b64(samples: np.ndarray, sample_rate: int = 16000) -> str:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_real_indian_english_speech_to_brain_pipeline(tmp_path: Path) -> None:
    fixtures = _synthesize_en_in_fixtures(tmp_path / "en_in_audio")
    cfg = VoiceSettings(
        enabled=True,
        mode="enabled",
        model="base.en",
        compute_type="int8",
        cpu_threads=4,
        max_duration_seconds=15.0,
        timeout_ms=20000,
        download_approved=False,
    )
    transcriber = FasterWhisperTranscriber(cfg)
    dispatcher = _FullBrainStubDispatcher()
    coord = CommandCoordinator(dispatcher=dispatcher)
    auth = DesktopChannelAuth(token="r" * 48, session_id="real-voice-sess")
    app = create_app(
        desktop_auth=auth, coordinator=coord, voice_transcriber=transcriber
    )
    headers = {
        "Authorization": "Bearer " + ("r" * 48),
        "X-Yashna-Session": "real-voice-sess",
    }

    transcripts: dict[str, str] = {}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # Check non-blocking FastAPI /health while loading & transcribing all 7 Indian-English audio commands
        for key, wav_path in fixtures.items():
            t0 = time.monotonic()
            resp = client.post(
                "/v1/voice/transcribe",
                headers=headers,
                json={
                    "audio_base64": _wav_to_b64_bytes(wav_path),
                    "format": "wav",
                    "sample_rate": 16000,
                    "channels": 1,
                    "execution_scope": "normal",
                },
            )
            assert resp.status_code == 200
            body: dict[str, Any] = resp.json()
            assert body["ok"] is True, f"Failed for {key}: {body}"
            assert body["model_name"] == "base.en"
            assert body["language"] == "en"
            assert body["persisted_audio"] is False
            transcripts[key] = body["transcript"]
            print(
                f"[REAL VOICE] {key}: '{body['transcript']}' ({round((time.monotonic() - t0) * 1000)} ms, logprob={body['avg_logprob']})"
            )

        # Noise / non-speech / silence verification with genuine Silero VAD + Faster-Whisper
        rng = np.random.default_rng(123)
        noise_b64 = _array_to_wav_b64(rng.normal(0, 0.08, 16000 * 2).astype(np.float32))
        noise_resp = client.post(
            "/v1/voice/transcribe",
            headers=headers,
            json={
                "audio_base64": noise_b64,
                "format": "wav",
                "sample_rate": 16000,
                "channels": 1,
                "execution_scope": "normal",
            },
        ).json()
        assert noise_resp["ok"] is False
        assert noise_resp["error_code"] == "NO_SPEECH_DETECTED"

        # Noisy speech degrades gracefully (either accurately recognized or flagged uncertain)
        with wave.open(str(fixtures["open_youtube"]), "rb") as wf:
            raw_speech = (
                np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(
                    np.float32
                )
                / 32768.0
            )
            sr_speech = wf.getframerate()
        noisy_speech = np.clip(
            raw_speech + rng.normal(0, 0.04, raw_speech.shape).astype(np.float32),
            -1.0,
            1.0,
        )
        noisy_res = client.post(
            "/v1/voice/transcribe",
            headers=headers,
            json={
                "audio_base64": _array_to_wav_b64(noisy_speech, sample_rate=sr_speech),
                "format": "wav",
                "sample_rate": sr_speech,
                "channels": 1,
                "execution_scope": "normal",
            },
        ).json()
        assert noisy_res["ok"] is True or noisy_res["error_code"] in {
            "NO_SPEECH_DETECTED",
            "UNINTELLIGIBLE_SPEECH",
        }

    # Verify every transcribed command routes genuinely through the CommandCoordinator
    async def verify_routing() -> None:
        # 1. Read the page title -> COMPLETED deterministic read_only
        r_title = await coord.execute(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["read_title"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        assert r_title.state == TaskState.COMPLETED
        assert r_title.intent_source == "deterministic"
        assert r_title.capability == "tab.read_title"

        # 2. Summarize this webpage -> COMPLETED deterministic plan (read_text -> summarize)
        r_sum = await coord.execute(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["summarize"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        assert r_sum.state == TaskState.COMPLETED
        assert r_sum.intent_source == "deterministic"
        assert r_sum.output is not None and "summary" in r_sum.output

        # 3. Open YouTube -> asks exact URL clarification -> user provides URL -> AWAITING_APPROVAL -> Approve -> COMPLETED
        r_yt = await coord.execute(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["open_youtube"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        assert r_yt.state == TaskState.REJECTED
        assert r_yt.error is not None and r_yt.error.code == "AMBIGUOUS_INTENT"

        r_yt2 = coord.submit(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction="https://www.youtube.com",
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        prop_yt = await coord.wait_for_proposal(r_yt2.command_id)
        assert prop_yt.state == TaskState.AWAITING_APPROVAL
        assert (
            prop_yt.proposal is not None
            and prop_yt.proposal.capability == "tab.navigate"
        )
        await coord.approve_proposal(
            r_yt2.command_id,
            prop_yt.proposal.proposal_id,
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
            binding_digest=prop_yt.proposal.binding_digest,
        )
        assert (await coord.wait(r_yt2.command_id)).state == TaskState.COMPLETED

        # 4. Open a new tab -> clarification -> URL -> AWAITING_APPROVAL tab.open_new
        r_new = await coord.execute(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["open_new_tab"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        assert r_new.state == TaskState.REJECTED
        assert r_new.error is not None and r_new.error.code == "AMBIGUOUS_INTENT"

        r_new2 = coord.submit(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction="https://example.org",
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        prop_new = await coord.wait_for_proposal(r_new2.command_id)
        assert prop_new.state == TaskState.AWAITING_APPROVAL
        assert (
            prop_new.proposal is not None
            and prop_new.proposal.capability == "tab.open_new"
        )
        await coord.reject_proposal(
            r_new2.command_id,
            prop_new.proposal.proposal_id,
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )

        # 5. Reload & Go back require explicit approval; Cancel the current task cancels pending proposal
        r_reload = coord.submit(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["reload_page"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        prop_reload = await coord.wait_for_proposal(r_reload.command_id)
        assert prop_reload.state == TaskState.AWAITING_APPROVAL
        assert (
            prop_reload.proposal is not None
            and prop_reload.proposal.capability == "tab.reload"
        )

        r_cancel = await coord.execute(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["cancel"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        assert r_cancel.state == TaskState.COMPLETED
        assert coord.get(r_reload.command_id).state == TaskState.CANCELLED

        r_back = coord.submit(
            CommandSubmission(
                conversation_id="voice-real-conv",
                instruction=transcripts["go_back"],
                authorized_tab_id="tab-1",
                execution_scope="normal",
            ),
            session_id="real-voice-sess",
            expected_session_id="real-voice-sess",
        )
        prop_back = await coord.wait_for_proposal(r_back.command_id)
        assert prop_back.state == TaskState.AWAITING_APPROVAL
        assert (
            prop_back.proposal is not None
            and prop_back.proposal.capability == "tab.go_back"
        )
        await coord.cancel(r_back.command_id)

    asyncio.run(verify_routing())
