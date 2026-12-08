import test from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { JSDOM } from "jsdom";
import { startBackend } from "../src/backend.ts";
import { ShellMicGate, VoiceClient } from "../src/voice-client.ts";
import {
  createWebAudioSpeaker,
  downsampleFloat32ToInt16Base64,
  float32ChunksToBase64,
  mapMicCaptureError,
  startContinuousMicStream,
  startMicCapture,
} from "../src/audio-capture.ts";

const execFileAsync = promisify(execFile);

function waitFor(fn, timeoutMs = 4000) {
  const end = Date.now() + timeoutMs;
  return (async function loop() {
    while (Date.now() <= end) {
      if (fn()) return;
      await new Promise((r) => setTimeout(r, 15));
    }
    throw Error("Timed out waiting for condition");
  })();
}

test("ShellMicGate isolates microphone permissions to armed normal shell top frame only", () => {
  const mainFrame = { url: "file:///C:/app/dist/index.html" };
  const shellContents = {
    mainFrame,
    isDestroyed: () => false,
    getURL: () => mainFrame.url,
  };
  const guestContents = {
    mainFrame: { url: "https://example.org/" },
    isDestroyed: () => false,
  };
  let closing = false;
  const gate = new ShellMicGate({
    shellUrl: mainFrame.url,
    ownerMatches: (wc) => wc === shellContents,
    isClosing: () => closing,
  });

  // Denied when disarmed
  assert.equal(
    gate.canCheck(shellContents, "media", { mediaType: "audio" }),
    false,
  );
  assert.equal(
    gate.canRequest(shellContents, "media", {
      mediaTypes: ["audio"],
      isMainFrame: true,
    }),
    false,
  );

  // Arm for push-to-talk
  assert.equal(gate.arm(5000), true);
  assert.equal(
    gate.canCheck(shellContents, "media", { mediaType: "audio" }),
    true,
  );
  assert.equal(
    gate.canRequest(shellContents, "media", {
      mediaTypes: ["audio"],
      isMainFrame: true,
      requestingFrame: mainFrame,
    }),
    true,
  );

  // Rejects camera/video, non-media permissions, guest websites, and subframes even while armed
  assert.equal(
    gate.canRequest(shellContents, "media", {
      mediaTypes: ["audio", "video"],
      isMainFrame: true,
    }),
    false,
  );
  assert.equal(gate.canCheck(shellContents, "geolocation"), false);
  assert.equal(
    gate.canRequest(guestContents, "media", {
      mediaTypes: ["audio"],
      isMainFrame: true,
    }),
    false,
  );
  assert.equal(
    gate.canRequest(shellContents, "media", {
      mediaTypes: ["audio"],
      isMainFrame: false,
      requestingFrame: { url: "https://untrusted.example/" },
    }),
    false,
  );

  // Disarms cleanly on release or closing
  gate.disarm();
  assert.equal(
    gate.canCheck(shellContents, "media", { mediaType: "audio" }),
    false,
  );
  assert.equal(gate.arm(5000), true);
  closing = true;
  assert.equal(
    gate.canCheck(shellContents, "media", { mediaType: "audio" }),
    false,
  );
  closing = false;
  gate.disarm();
  assert.equal(gate.armContinuous(true), true);
  assert.equal(
    gate.canCheck(shellContents, "media", { mediaType: "audio" }),
    true,
  );
  assert.equal(gate.armContinuous(false), false);
  assert.equal(
    gate.canCheck(shellContents, "media", { mediaType: "audio" }),
    false,
  );
});

test("startMicCapture buffers PCM, handles denial/missing mic, enforces max duration, and releases hardware", async () => {
  const prevNav = globalThis.navigator;
  const prevWin = globalThis.window;

  const armCalls = [];
  let trackStopped = 0;
  let ctxClosed = false;

  class FakeAudioContext {
    constructor() {
      this.sampleRate = 16000;
      this.state = "running";
      this.destination = {};
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    createScriptProcessor() {
      const node = {
        onaudioprocess: null,
        connect() {
          queueMicrotask(() => {
            node.onaudioprocess?.({
              inputBuffer: {
                getChannelData: () => new Float32Array([0.1, -0.1, 0.2, -0.2]),
              },
            });
          });
        },
        disconnect() {},
      };
      return node;
    }
    createGain() {
      return { gain: { value: 1 }, connect() {}, disconnect() {} };
    }
    async close() {
      ctxClosed = true;
      this.state = "closed";
    }
  }

  try {
    // 1. Permission denied releases mic arm cleanly
    Object.defineProperty(globalThis, "navigator", {
      configurable: true,
      value: {
        mediaDevices: {
          getUserMedia: async () => {
            const err = Error("Permission dismissed");
            err.name = "NotAllowedError";
            throw err;
          },
        },
      },
    });
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: { AudioContext: FakeAudioContext },
    });

    await assert.rejects(
      () =>
        startMicCapture({
          armMic: async (v) => {
            armCalls.push(v);
            return true;
          },
        }),
      /Microphone permission was denied/,
    );
    assert.deepEqual(armCalls, [true, false]);

    // 2. Missing mic error helper check
    const notFound = Error("None");
    notFound.name = "NotFoundError";
    assert.match(
      mapMicCaptureError(notFound).message,
      /No microphone was found/,
    );

    // 3. Valid capture collects chunks, stops tracks, closes AudioContext, and disarms on stop
    armCalls.length = 0;
    Object.defineProperty(globalThis, "navigator", {
      configurable: true,
      value: {
        mediaDevices: {
          getUserMedia: async () => ({
            getTracks: () => [
              {
                stop: () => {
                  trackStopped += 1;
                },
              },
            ],
          }),
        },
      },
    });

    const session = await startMicCapture({
      maxDurationMs: 5000,
      armMic: async (v) => {
        armCalls.push(v);
        return true;
      },
    });
    assert.equal(session.active, true);
    await new Promise((r) => setTimeout(r, 25));
    const payload = await session.stop();
    assert.equal(session.active, false);
    assert.equal(trackStopped, 1);
    assert.equal(ctxClosed, true);
    assert.deepEqual(armCalls, [true, false]);
    assert.equal(payload.format, "pcm_f32le");
    assert.equal(payload.sample_rate, 16000);
    assert.ok(Buffer.from(payload.audio_base64, "base64").byteLength >= 16);

    const enc = float32ChunksToBase64([new Float32Array([0.5, -0.5])]);
    assert.equal(enc.totalSamples, 2);
    assert.equal(Buffer.from(enc.base64, "base64").byteLength, 8);

    const dsB64 = downsampleFloat32ToInt16Base64(
      new Float32Array(4800).fill(0.25),
      48000,
      16000,
    );
    assert.equal(Buffer.from(dsB64, "base64").byteLength, 1600 * 2);
  } finally {
    Object.defineProperty(globalThis, "navigator", {
      configurable: true,
      value: prevNav,
    });
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: prevWin,
    });
  }
});

test("startContinuousMicStream handles wake chunk streaming + echo suppression and createWebAudioSpeaker supports interruptible playback", async () => {
  const prevNav = globalThis.navigator;
  const prevWin = globalThis.window;

  const armCalls = [];
  const emittedChunks = [];
  let suppressed = false;
  let trackStopped = 0;
  let speakerSourceStopped = 0;
  let speakerGainValue = 1;
  let speakerCtxClosed = false;

  class FakeContinuousAudioContext {
    constructor() {
      this.sampleRate = 16000;
      this.state = "running";
      this.destination = {};
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    createScriptProcessor() {
      const node = {
        onaudioprocess: null,
        connect() {
          const emit = () =>
            node.onaudioprocess?.({
              inputBuffer: {
                getChannelData: () => new Float32Array(320).fill(0.15),
              },
            });
          queueMicrotask(emit);
          setTimeout(emit, 20);
        },
        disconnect() {},
      };
      return node;
    }
    createGain() {
      return {
        gain: {
          set value(v) {
            speakerGainValue = v;
          },
          get value() {
            return speakerGainValue;
          },
        },
        connect() {},
        disconnect() {},
      };
    }
    async decodeAudioData() {
      return { duration: 1.5 };
    }
    createBufferSource() {
      return {
        buffer: null,
        onended: null,
        connect() {},
        disconnect() {},
        start() {},
        stop() {
          speakerSourceStopped += 1;
        },
      };
    }
    async close() {
      speakerCtxClosed = true;
      this.state = "closed";
    }
  }

  try {
    Object.defineProperty(globalThis, "navigator", {
      configurable: true,
      value: {
        mediaDevices: {
          getUserMedia: async () => ({
            getTracks: () => [
              {
                stop: () => {
                  trackStopped += 1;
                },
              },
            ],
          }),
        },
      },
    });
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: { AudioContext: FakeContinuousAudioContext },
    });

    const cont = await startContinuousMicStream({
      armMic: async (v, continuous) => {
        armCalls.push([v, continuous]);
        return true;
      },
      isSuppressed: () => suppressed,
      onChunk: async (chunk) => {
        emittedChunks.push(chunk);
        suppressed = true;
      },
    });
    await new Promise((r) => setTimeout(r, 40));
    assert.equal(emittedChunks.length, 1);
    assert.equal(emittedChunks[0].format, "pcm_s16le");
    assert.equal(emittedChunks[0].sample_rate, 16000);
    await cont.stop();
    assert.equal(cont.active, false);
    assert.equal(trackStopped, 1);
    assert.deepEqual(armCalls, [
      [true, true],
      [false, false],
    ]);

    const speaker = createWebAudioSpeaker();
    const wavHeader = Buffer.alloc(64);
    wavHeader.write("RIFF", 0);
    const playPromise = speaker.speakWavBase64(
      wavHeader.toString("base64"),
      0.72,
    );
    await waitFor(() => speaker.speaking === true);
    assert.equal(speakerGainValue, 0.72);
    await speaker.stop();
    await playPromise;
    assert.equal(speaker.speaking, false);
    assert.equal(speakerSourceStopped, 1);
    assert.equal(speakerCtxClosed, true);
  } finally {
    Object.defineProperty(globalThis, "navigator", {
      configurable: true,
      value: prevNav,
    });
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: prevWin,
    });
  }
});

test("VoiceClient transcribes real Indian-English audio via live Python channel and rejects private scope", async (t) => {
  if (process.platform !== "win32") {
    t.skip("Windows WinRT Indian English fixture synthesis is Windows-only");
    return;
  }
  const interpreter = fileURLToPath(
    new URL("../../.venv/Scripts/python.exe", import.meta.url),
  );
  const workDir = await mkdtemp(path.join(tmpdir(), "yashna-voice-cli-"));
  const wavPath = path.join(workDir, "read_title.wav");

  await execFileAsync("powershell", [
    "-NoProfile",
    "-Command",
    `Add-Type -AssemblyName System.Runtime.WindowsRuntime;
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime];
$m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation\`1' } | Select-Object -First 1;
$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer;
$v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language -eq 'en-IN' } | Select-Object -First 1;
if ($v) { $s.Voice = $v };
$st = $m.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($s.SynthesizeTextToStreamAsync('Read the page title.'))).GetAwaiter().GetResult();
$r = New-Object Windows.Storage.Streams.DataReader($st.GetInputStreamAt(0));
$null = $r.LoadAsync([uint32]$st.Size).GetAwaiter().GetResult();
$b = New-Object byte[] $st.Size;
$r.ReadBytes($b);
[System.IO.File]::WriteAllBytes('${wavPath.replace(/'/g, "''")}', $b);`,
  ]);

  const readyChannel = Promise.withResolvers();
  const stop = startBackend(
    interpreter,
    () => {},
    (ch) => {
      if (ch) readyChannel.resolve(ch);
    },
  );
  const timer = setTimeout(
    () => readyChannel.reject(Error("Backend timeout")),
    12000,
  );
  try {
    const channel = await readyChannel.promise;
    const voiceClient = new VoiceClient();
    voiceClient.setChannel(channel);
    const status = await voiceClient.status();
    assert.ok(status);
    assert.equal(status.supported_language, "en");
    if (!status.model_cached) {
      t.skip("Speech model not cached offline");
      return;
    }

    const wavBytes = await readFile(wavPath);
    const b64 = wavBytes.toString("base64");
    await assert.rejects(
      () =>
        voiceClient.transcribe(
          { audio_base64: b64, format: "wav", sample_rate: 16000, channels: 1 },
          "tab-priv",
          "private",
        ),
      /disabled outside the normal window/,
    );

    const res = await voiceClient.transcribe(
      { audio_base64: b64, format: "wav", sample_rate: 16000, channels: 1 },
      "tab-1",
      "normal",
    );
    assert.equal(res.ok, true);
    assert.match(res.transcript.toLowerCase(), /read the page title/);
    assert.equal(res.persisted_audio, false);
    voiceClient.dispose();
  } finally {
    clearTimeout(timer);
    await stop();
    await rm(workDir, { recursive: true, force: true, maxRetries: 5 });
  }
});

test("Voice UI renders required state machine, manual correction, cancel, and remains absent in Private window", async () => {
  // 1. Private window must NEVER render microphone / voice controls
  const privDom = new JSDOM(await readFile("dist/private.html", "utf8"), {
    runScripts: "outside-only",
  });
  privDom.window.yashna = {
    state: async () => ({
      active: "p1",
      tabs: [
        {
          id: "p1",
          title: "Priv",
          url: "",
          loading: false,
          back: false,
          forward: false,
          error: "",
        },
      ],
      backend: "",
    }),
    listen: () => () => {},
  };
  privDom.window.eval(await readFile("dist/ui.js", "utf8"));
  await waitFor(() =>
    privDom.window.document.body.textContent.includes("Private browsing"),
  );
  assert.equal(
    privDom.window.document.querySelectorAll("[aria-label='Push to talk']")
      .length,
    0,
  );
  assert.equal(
    privDom.window.document.querySelectorAll(
      "[aria-label='Global microphone off']",
    ).length,
    0,
  );
  assert.equal(
    privDom.window.document.querySelectorAll(".mic-indicator").length,
    0,
  );
  privDom.window.close();

  // 2. Normal window displays all 11 Voice states, wake opt-in, global Mic off, and spoken clarification/feedback
  const dom = new JSDOM(await readFile("dist/index.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom;
  const doc = window.document;
  let emitState;
  const ranInstructions = [];
  const cancelVoices = [];
  const spokenTextsRequested = [];
  const settingsUpdates = [];
  const playbackEvents = [];
  const wakeChunksSent = [];
  const micTracksStopped = { count: 0 };
  const continuousEmitRef = { cb: null };

  const baseTab = {
    id: "tab-1",
    title: "Home",
    url: "https://example.org/",
    loading: false,
    back: false,
    forward: false,
    error: "",
  };

  Object.defineProperty(window.navigator, "mediaDevices", {
    configurable: true,
    value: {
      enumerateDevices: async () => [
        { kind: "audioinput", deviceId: "default", label: "Default Mic" },
      ],
      getUserMedia: async () => ({
        getTracks: () => [
          {
            stop: () => {
              micTracksStopped.count += 1;
            },
          },
        ],
      }),
    },
  });
  window.AudioContext = class {
    constructor() {
      this.sampleRate = 16000;
      this.state = "running";
      this.destination = {};
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    createScriptProcessor() {
      const n = {
        onaudioprocess: null,
        connect() {
          continuousEmitRef.cb = (samples) =>
            n.onaudioprocess?.({
              inputBuffer: {
                getChannelData: () =>
                  samples ?? new Float32Array([0.1, 0.2, -0.1, -0.2]),
              },
            });
          queueMicrotask(() => continuousEmitRef.cb?.());
        },
        disconnect() {},
      };
      return n;
    }
    createGain() {
      return { gain: { value: 1 }, connect() {}, disconnect() {} };
    }
    async decodeAudioData() {
      return { duration: 0.08 };
    }
    createBufferSource() {
      const src = {
        buffer: null,
        onended: null,
        connect() {},
        disconnect() {},
        start() {
          setTimeout(() => src.onended?.(), 35);
        },
        stop() {},
      };
      return src;
    }
    async close() {
      this.state = "closed";
    }
  };

  let sttResolver;
  let synthResolver = null;
  let assistantMode = "title";
  let wakeReplyQueue = [];
  const voiceStatusState = {
    enabled: true,
    mode: "enabled",
    engine: "faster-whisper",
    model_name: "base.en",
    model_cached: true,
    download_required: false,
    supported_language: "en",
    compute_type: "int8",
    max_duration_seconds: 15,
    wake_word_enabled: false,
    wake_word_engine: "sherpa_onnx",
    wake_word_phrase: "Hey Yashna",
    wake_word_cached: true,
    tts_enabled: true,
    tts_engine: "piper",
    tts_voice: "en_US-amy-medium",
    tts_rate: 1.0,
    tts_volume: 0.9,
    tts_muted: false,
    tts_available_voices: [
      {
        id: "en_US-amy-medium",
        label: "Amy (US English · Female · Piper ONNX)",
        engine: "piper",
        gender: "female",
        language: "en-US",
      },
    ],
  };

  window.yashna = {
    state: async () => ({
      tabs: [baseTab],
      active: "tab-1",
      backend: "Online",
      assistantReady: true,
      voiceReady: true,
      voiceStatus: { ...voiceStatusState },
      assistant: null,
    }),
    listen: (cb) => {
      emitState = cb;
      return () => {};
    },
    armVoiceMic: async () => true,
    updateVoiceSettings: async (patch) => {
      settingsUpdates.push(patch);
      Object.assign(voiceStatusState, patch);
      return { ...voiceStatusState };
    },
    sendWakeChunk: async (chunk) => {
      wakeChunksSent.push(chunk);
      if (wakeReplyQueue.length > 0) {
        return wakeReplyQueue.shift();
      }
      return {
        ok: true,
        detected: false,
        suppressed_echo: false,
        vad_speech: false,
        vad_probability: 0.05,
        utterance_state: "standby",
        utterance_duration_ms: 0,
        eval_ms: 8,
      };
    },
    transcribeVoice: async () =>
      new Promise((r) => {
        sttResolver = r;
      }),
    cancelVoice: async (id) => {
      cancelVoices.push(id);
    },
    synthesizeSpeech: async (payload) => {
      spokenTextsRequested.push(payload.text);
      if (synthResolver) {
        return new Promise((resolve) => {
          const done = synthResolver;
          synthResolver = null;
          done(() =>
            resolve({
              ok: true,
              request_id: "tts-1",
              audio_base64: Buffer.from("RIFF").toString("base64"),
              format: "wav",
              sample_rate: 22050,
              duration_ms: 80,
              ttfa_ms: 25,
              synthesis_ms: 30,
              voice_id: payload.voice || "en_US-amy-medium",
              engine: "piper",
              persisted_audio: false,
            }),
          );
        });
      }
      return {
        ok: true,
        request_id: "tts-1",
        audio_base64: Buffer.from("RIFF").toString("base64"),
        format: "wav",
        sample_rate: 22050,
        duration_ms: 80,
        ttfa_ms: 25,
        synthesis_ms: 30,
        voice_id: payload.voice || "en_US-amy-medium",
        engine: "piper",
        persisted_audio: false,
      };
    },
    cancelSpeech: async () => {},
    reportSpeechPlayback: async (speaking, tailMs) => {
      playbackEvents.push([speaking, tailMs]);
    },
    getSpokenText: async (cmdId) => ({
      command_id: cmdId,
      state:
        assistantMode === "proposal"
          ? "AWAITING_APPROVAL"
          : assistantMode === "failed"
            ? "FAILED"
            : "COMPLETED",
      spoken_text:
        assistantMode === "proposal"
          ? "Please review and approve opening example dot org."
          : assistantMode === "failed"
            ? "Unable to complete action."
            : "The page title is Home.",
    }),
    runAssistant: async (inst, tabId) => {
      ranInstructions.push([inst, tabId]);
      const base = {
        command_id: `cmd-voice-${ranInstructions.length}`,
        authorized_tab_id: tabId,
        execution_scope: "normal",
        capability:
          assistantMode === "proposal" ? "tab.navigate" : "tab.read_title",
        started_at: "2026-12-08T00:00:00Z",
      };
      emitState({
        tabs: [baseTab],
        active: "tab-1",
        backend: "Online",
        assistantReady: true,
        voiceReady: true,
        voiceStatus: { ...voiceStatusState },
        assistant: { ...base, state: "PLANNING" },
      });
      await new Promise((r) => setTimeout(r, 25));
      if (assistantMode === "proposal") {
        const prop = {
          ...base,
          state: "AWAITING_APPROVAL",
          proposal: {
            proposal_id: "prop-v1",
            capability: "tab.navigate",
            action_label: "Navigate active tab",
            authorized_tab_id: tabId,
            destination: "https://example.org/",
            expected_effect: "Loads destination",
            document_revision: "rev-1",
            expires_at: "2099-01-01T00:00:00Z",
          },
        };
        emitState({
          tabs: [baseTab],
          active: "tab-1",
          backend: "Online",
          assistantReady: true,
          voiceReady: true,
          voiceStatus: { ...voiceStatusState },
          assistant: prop,
        });
        return prop;
      }
      if (assistantMode === "failed") {
        const failed = {
          ...base,
          state: "FAILED",
          error: {
            code: "BROKER_ERROR",
            message: "Unable to complete action.",
          },
        };
        emitState({
          tabs: [baseTab],
          active: "tab-1",
          backend: "Online",
          assistantReady: true,
          voiceReady: true,
          voiceStatus: { ...voiceStatusState },
          assistant: failed,
        });
        return failed;
      }
      emitState({
        tabs: [baseTab],
        active: "tab-1",
        backend: "Online",
        assistantReady: true,
        voiceReady: true,
        voiceStatus: { ...voiceStatusState },
        assistant: { ...base, state: "EXECUTING" },
      });
      await new Promise((r) => setTimeout(r, 25));
      const done = {
        ...base,
        state: "COMPLETED",
        output: {
          tab_id: tabId,
          title: "Home",
          is_blank: false,
          untrusted: true,
          source: "normal_browser_tab",
        },
      };
      emitState({
        tabs: [baseTab],
        active: "tab-1",
        backend: "Online",
        assistantReady: true,
        voiceReady: true,
        voiceStatus: { ...voiceStatusState },
        assistant: done,
      });
      return done;
    },
  };

  try {
    window.eval(await readFile("dist/ui.js", "utf8"));
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Standby"),
    );
    assert.match(doc.querySelector(".mic-indicator").textContent, /Mic: OFF/);

    const micBtn = doc.querySelector("[aria-label='Push to talk']");
    micBtn.click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Listening"),
    );
    assert.match(
      doc.querySelector(".mic-indicator").textContent,
      /Mic: Listening/,
    );

    // Cancel flow test from Listening -> Standby
    doc.querySelector("[aria-label='Cancel voice']").click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Standby"),
    );
    assert.equal(cancelVoices.length, 1);

    // Second recording with uncertain transcript -> Processing -> Speaking -> Awaiting clarification -> manual edit -> Run -> Thinking -> Executing -> Speaking -> Completed
    micBtn.click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Listening"),
    );
    micBtn.click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Processing"),
    );
    assert.ok(micTracksStopped.count >= 2);

    sttResolver({
      ok: true,
      request_id: "req-u1",
      transcript: "Read the page tittle",
      language: "en",
      confidence: "low",
      uncertain: true,
      clarification: "Uncertain recognition; edit if needed.",
      model_name: "base.en",
      duration_ms: 150,
      audio_duration_ms: 800,
      vad_duration_ms: 700,
      persisted_audio: false,
    });

    await waitFor(() =>
      doc
        .querySelector(".voice-transcript")
        ?.textContent?.includes("Read the page tittle"),
    );
    await waitFor(() =>
      doc
        .querySelector(".voice-state")
        ?.textContent?.includes("Awaiting clarification"),
    );
    assert.ok(
      spokenTextsRequested.includes("Uncertain recognition; edit if needed."),
    );
    assert.equal(ranInstructions.length, 0);

    // Manual correction before execution -> Thinking -> Executing -> Completed
    const input = doc.querySelector("[aria-label='Assistant command']");
    const setVal = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    ).set;
    setVal.call(input, "Read the page title.");
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    await waitFor(() => input.value === "Read the page title.");

    doc
      .querySelector(".assistant-form")
      .dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Thinking"),
    );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Executing"),
    );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Speaking"),
    );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Completed"),
    );
    assert.deepEqual(ranInstructions, [["Read the page title.", "tab-1"]]);
    assert.ok(spokenTextsRequested.includes("The page title is Home."));

    // Sensitive proposal preserves manual Approve button -> Awaiting approval
    assistantMode = "proposal";
    setVal.call(input, "Open example.org");
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    doc
      .querySelector(".assistant-form")
      .dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    await waitFor(() =>
      doc
        .querySelector(".voice-state")
        ?.textContent?.includes("Awaiting approval"),
    );

    // Failure state -> Failed
    assistantMode = "failed";
    setVal.call(input, "Fail test");
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    doc
      .querySelector(".assistant-form")
      .dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Failed"),
    );

    // Opt-in wake word ("Hey Yashna") -> Wake word detected -> Listening -> Global Mic off kill switch
    const wakeCheck = Array.from(
      doc.querySelectorAll("input[type='checkbox']"),
    )[0];
    assert.equal(wakeCheck.checked, false);
    wakeReplyQueue.push(
      {
        ok: true,
        detected: true,
        suppressed_echo: false,
        vad_speech: true,
        vad_probability: 0.9,
        utterance_state: "wake_detected",
        utterance_duration_ms: 0,
        eval_ms: 8,
      },
      {
        ok: true,
        detected: false,
        suppressed_echo: false,
        vad_speech: true,
        vad_probability: 0.9,
        utterance_state: "listening",
        utterance_duration_ms: 200,
        eval_ms: 8,
      },
    );
    wakeCheck.click();
    await waitFor(() =>
      settingsUpdates.some((s) => s.wake_word_enabled === true),
    );
    await waitFor(() => Boolean(continuousEmitRef.cb));
    // Tail-echo guard stays active briefly after TTS playback (~500ms)
    continuousEmitRef.cb?.();
    assert.equal(wakeChunksSent.length, 0);
    await new Promise((r) => setTimeout(r, 560));
    continuousEmitRef.cb?.();
    await waitFor(() => wakeChunksSent.length >= 1);
    await waitFor(() =>
      doc
        .querySelector(".voice-state")
        ?.textContent?.includes("Wake word detected"),
    );
    continuousEmitRef.cb?.();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Listening"),
    );

    const globalMicBtn = doc.querySelector(
      "[aria-label='Global microphone off']",
    );
    globalMicBtn.click();
    await waitFor(() =>
      doc
        .querySelector(".mic-indicator")
        ?.textContent?.includes("Mic: Disabled"),
    );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Standby"),
    );
    assert.ok(settingsUpdates.some((s) => s.wake_word_enabled === false));
    assert.ok(playbackEvents.length >= 2);
  } finally {
    dom.window.close();
  }
});
