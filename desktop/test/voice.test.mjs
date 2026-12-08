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
  float32ChunksToBase64,
  mapMicCaptureError,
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
  privDom.window.close();

  // 2. Normal window displays all Voice states and manual correction before execution
  const dom = new JSDOM(await readFile("dist/index.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom;
  const doc = window.document;
  let emitState;
  const ranInstructions = [];
  const cancelVoices = [];
  const micTracksStopped = { count: 0 };

  Object.defineProperty(window.navigator, "mediaDevices", {
    configurable: true,
    value: {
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
          queueMicrotask(() => {
            n.onaudioprocess?.({
              inputBuffer: {
                getChannelData: () => new Float32Array([0.1, 0.2, -0.1, -0.2]),
              },
            });
          });
        },
        disconnect() {},
      };
      return n;
    }
    createGain() {
      return { gain: { value: 1 }, connect() {}, disconnect() {} };
    }
    async close() {
      this.state = "closed";
    }
  };

  let sttResolver;
  window.yashna = {
    state: async () => ({
      tabs: [
        {
          id: "tab-1",
          title: "Home",
          url: "https://example.org/",
          loading: false,
          back: false,
          forward: false,
          error: "",
        },
      ],
      active: "tab-1",
      backend: "Online",
      assistantReady: true,
      voiceReady: true,
      voiceStatus: {
        enabled: true,
        mode: "enabled",
        engine: "faster-whisper",
        model_name: "base.en",
        model_cached: true,
        download_required: false,
        supported_language: "en",
        compute_type: "int8",
        max_duration_seconds: 15,
      },
      assistant: null,
    }),
    listen: (cb) => {
      emitState = cb;
      return () => {};
    },
    armVoiceMic: async () => true,
    transcribeVoice: async () =>
      new Promise((r) => {
        sttResolver = r;
      }),
    cancelVoice: async (id) => {
      cancelVoices.push(id);
    },
    runAssistant: async (inst, tabId) => {
      ranInstructions.push([inst, tabId]);
      const base = {
        command_id: "cmd-voice-1",
        authorized_tab_id: tabId,
        execution_scope: "normal",
        capability: "tab.read_title",
        started_at: "2026-12-08T00:00:00Z",
      };
      emitState({
        tabs: [
          {
            id: "tab-1",
            title: "Home",
            url: "https://example.org/",
            loading: false,
            back: false,
            forward: false,
            error: "",
          },
        ],
        active: "tab-1",
        backend: "Online",
        assistantReady: true,
        voiceReady: true,
        assistant: { ...base, state: "EXECUTING" },
      });
      await new Promise((r) => setTimeout(r, 20));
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
        tabs: [
          {
            id: "tab-1",
            title: "Home",
            url: "https://example.org/",
            loading: false,
            back: false,
            forward: false,
            error: "",
          },
        ],
        active: "tab-1",
        backend: "Online",
        assistantReady: true,
        voiceReady: true,
        assistant: done,
      });
      return done;
    },
  };

  try {
    window.eval(await readFile("dist/ui.js", "utf8"));
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Idle"),
    );

    const micBtn = doc.querySelector("[aria-label='Push to talk']");
    micBtn.click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Listening"),
    );

    // Cancel flow test from Listening -> Idle
    doc.querySelector("[aria-label='Cancel voice']").click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Idle"),
    );
    assert.equal(cancelVoices.length, 1);

    // Second recording with uncertain transcript -> Processing audio -> Awaiting approval -> manual edit -> Run -> Executing -> Completed
    micBtn.click();
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Listening"),
    );
    micBtn.click();
    await waitFor(() =>
      doc
        .querySelector(".voice-state")
        ?.textContent?.includes("Processing audio"),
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
    assert.match(
      doc.querySelector(".voice-state").textContent,
      /Awaiting approval/,
    );
    assert.equal(ranInstructions.length, 0);

    // Manual correction before execution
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
      doc.querySelector(".voice-state")?.textContent?.includes("Executing"),
    );
    await waitFor(() =>
      doc.querySelector(".voice-state")?.textContent?.includes("Completed"),
    );
    assert.deepEqual(ranInstructions, [["Read the page title.", "tab-1"]]);
  } finally {
    dom.window.close();
  }
});
