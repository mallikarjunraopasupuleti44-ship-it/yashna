import type { VoiceAudioPayload, WakeChunkPayload } from "./contract";

export interface MicCaptureSession {
  readonly active: boolean;
  stop(): Promise<VoiceAudioPayload>;
  cancel(): Promise<void>;
}

export interface ContinuousMicSession {
  readonly active: boolean;
  stop(): Promise<void>;
}

export interface MicCaptureOptions {
  deviceId?: string;
  maxDurationMs?: number;
  onAutoStop?: (payloadPromise: Promise<VoiceAudioPayload>) => void;
  onError?: (err: Error) => void;
  armMic?: (arm: boolean, continuous?: boolean) => Promise<boolean>;
}

export interface ContinuousMicOptions {
  deviceId?: string;
  isSuppressed?: () => boolean;
  onChunk: (payload: WakeChunkPayload) => Promise<void> | void;
  onError?: (err: Error) => void;
  armMic?: (arm: boolean, continuous?: boolean) => Promise<boolean>;
}

export interface AudioInputOption {
  deviceId: string;
  label: string;
}

export interface WebAudioSpeaker {
  readonly speaking: boolean;
  speakWavBase64(wavBase64: string, volume: number): Promise<void>;
  setVolume(volume: number): void;
  stop(): Promise<void>;
}

export function float32ChunksToBase64(chunks: Float32Array[]): {
  base64: string;
  totalSamples: number;
} {
  let totalSamples = 0;
  for (const chunk of chunks) totalSamples += chunk.length;
  const merged = new Float32Array(totalSamples);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.length;
  }
  const bytes = new Uint8Array(
    merged.buffer,
    merged.byteOffset,
    merged.byteLength,
  );
  let binary = "";
  const blockSize = 0x8000;
  for (let i = 0; i < bytes.length; i += blockSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + blockSize));
  }
  const encoded = btoa(binary);
  merged.fill(0);
  return { base64: encoded, totalSamples };
}

export function downsampleFloat32ToInt16Base64(
  samples: Float32Array,
  sourceRate: number,
  targetRate = 16000,
): string {
  const outLen =
    sourceRate === targetRate
      ? samples.length
      : Math.max(1, Math.round((samples.length * targetRate) / sourceRate));
  const int16 = new Int16Array(outLen);
  if (outLen === samples.length) {
    for (let i = 0; i < outLen; i += 1) {
      const clamped = Math.max(-1, Math.min(1, samples[i]));
      int16[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    }
  } else {
    const ratio = (samples.length - 1) / Math.max(1, outLen - 1);
    for (let i = 0; i < outLen; i += 1) {
      const pos = i * ratio;
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const s0 = samples[idx] ?? 0;
      const s1 = samples[Math.min(idx + 1, samples.length - 1)] ?? s0;
      const val = s0 + (s1 - s0) * frac;
      const clamped = Math.max(-1, Math.min(1, val));
      int16[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    }
  }
  const bytes = new Uint8Array(
    int16.buffer,
    int16.byteOffset,
    int16.byteLength,
  );
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  const encoded = btoa(binary);
  int16.fill(0);
  return encoded;
}

export function mapMicCaptureError(err: unknown): Error {
  const name =
    err && typeof err === "object" && "name" in err
      ? String((err as { name: unknown }).name)
      : "";
  const msg = err instanceof Error ? err.message : String(err || "");
  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return Error(
      "Microphone permission was denied. Allow microphone access for YASHNA to use voice commands.",
    );
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return Error("No microphone was found on this device.");
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return Error(
      "Microphone is currently in use or unavailable in Windows sound settings.",
    );
  }
  return Error(msg || "Unable to start microphone capture.");
}

export async function listAudioInputDevices(): Promise<AudioInputOption[]> {
  if (!navigator.mediaDevices?.enumerateDevices) return [];
  const devices = await navigator.mediaDevices.enumerateDevices();
  return devices
    .filter((d) => d.kind === "audioinput")
    .map((d, idx) => ({
      deviceId: d.deviceId,
      label:
        d.label ||
        (d.deviceId === "default"
          ? "System Default Microphone"
          : `Microphone ${idx + 1}`),
    }));
}

interface OpenedAudioPipeline {
  readonly sampleRate: number;
  readonly isClosed: () => boolean;
  onSamples: (cb: (data: Float32Array, sampleRate: number) => void) => void;
  close: () => Promise<void>;
}

async function openMicPipeline(options: {
  deviceId?: string;
  continuous: boolean;
  armMic: (arm: boolean, continuous?: boolean) => Promise<boolean>;
  onSample?: (data: Float32Array, sampleRate: number) => void;
}): Promise<OpenedAudioPipeline> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw Error("Microphone audio capture is unavailable in this window.");
  }

  const armed = await options.armMic(true, options.continuous);
  if (!armed) {
    throw Error("Microphone access is not permitted.");
  }

  const audioConstraints: MediaTrackConstraints = {
    channelCount: 1,
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
    ...(options.deviceId && options.deviceId !== "default"
      ? { deviceId: { exact: options.deviceId } }
      : {}),
  };

  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: audioConstraints,
      video: false,
    });
  } catch (err) {
    await options.armMic(false, false).catch(() => false);
    throw mapMicCaptureError(err);
  }

  const AudioCtx = window.AudioContext;
  if (!AudioCtx) {
    stream.getTracks().forEach((t) => t.stop());
    await options.armMic(false, false).catch(() => false);
    throw Error("Web Audio API is unavailable in this browser shell.");
  }

  const audioCtx = new AudioCtx();
  const sampleRate = Math.round(audioCtx.sampleRate) || 16000;
  const source = audioCtx.createMediaStreamSource(stream);
  const processor = audioCtx.createScriptProcessor(4096, 1, 1);
  // Zero-gain node keeps Web Audio processing active while preventing speaker feedback.
  const silentGain = audioCtx.createGain();
  silentGain.gain.value = 0;

  let closed = false;
  let handler: ((data: Float32Array, sampleRate: number) => void) | null =
    options.onSample ?? null;

  processor.onaudioprocess = (event: AudioProcessingEvent) => {
    if (closed || !handler) return;
    const channelData = event.inputBuffer.getChannelData(0);
    if (channelData.length > 0) {
      handler(channelData, sampleRate);
    }
  };

  source.connect(processor);
  processor.connect(silentGain);
  silentGain.connect(audioCtx.destination);
  if (audioCtx.state === "suspended") {
    await audioCtx.resume();
  }

  return {
    sampleRate,
    isClosed: () => closed,
    onSamples: (cb) => {
      handler = cb;
    },
    async close() {
      if (closed) return;
      closed = true;
      handler = null;
      try {
        processor.disconnect();
        source.disconnect();
        silentGain.disconnect();
        processor.onaudioprocess = null;
      } catch {
        /* Ignore disconnect errors during cleanup. */
      }
      for (const track of stream.getTracks()) {
        try {
          track.stop();
        } catch {
          /* Ignore track stop failure. */
        }
      }
      try {
        if (audioCtx.state !== "closed") {
          await audioCtx.close();
        }
      } catch {
        /* Ignore close failure. */
      }
      await options.armMic(false, false).catch(() => false);
    },
  };
}

function defaultArmMic(arm: boolean, continuous = false): Promise<boolean> {
  return window.yashna.armVoiceMic
    ? window.yashna.armVoiceMic(arm, continuous)
    : Promise.resolve(true);
}

export async function startMicCapture(
  options: MicCaptureOptions = {},
): Promise<MicCaptureSession> {
  const maxDurationMs = Math.max(
    1000,
    Math.min(30000, options.maxDurationMs ?? 15000),
  );
  const chunks: Float32Array[] = [];
  const pipeline = await openMicPipeline({
    deviceId: options.deviceId,
    continuous: false,
    armMic: options.armMic ?? defaultArmMic,
    onSample: (data) => {
      chunks.push(new Float32Array(data));
    },
  });

  let maxTimer: ReturnType<typeof setTimeout> | undefined;

  const finalize = async (): Promise<VoiceAudioPayload> => {
    if (maxTimer !== undefined) {
      clearTimeout(maxTimer);
      maxTimer = undefined;
    }
    await pipeline.close();
    const { base64, totalSamples } = float32ChunksToBase64(chunks);
    chunks.length = 0;
    if (totalSamples === 0) {
      throw Error("No microphone audio samples were captured.");
    }
    return {
      audio_base64: base64,
      format: "pcm_f32le",
      sample_rate: pipeline.sampleRate,
      channels: 1,
    };
  };

  let stopPromise: Promise<VoiceAudioPayload> | null = null;
  const stopOnce = () => {
    if (!stopPromise) {
      stopPromise = finalize();
    }
    return stopPromise;
  };

  maxTimer = setTimeout(() => {
    if (!pipeline.isClosed()) {
      try {
        options.onAutoStop?.(stopOnce());
      } catch (err) {
        options.onError?.(
          err instanceof Error
            ? err
            : Error("Recording timeout handler failed."),
        );
      }
    }
  }, maxDurationMs);

  return {
    get active() {
      return !pipeline.isClosed();
    },
    stop: stopOnce,
    async cancel() {
      if (maxTimer !== undefined) {
        clearTimeout(maxTimer);
        maxTimer = undefined;
      }
      chunks.length = 0;
      await pipeline.close();
    },
  };
}

export async function startContinuousMicStream(
  options: ContinuousMicOptions,
): Promise<ContinuousMicSession> {
  let stopped = false;
  let inFlight = false;
  const pipeline = await openMicPipeline({
    deviceId: options.deviceId,
    continuous: true,
    armMic: options.armMic ?? defaultArmMic,
    onSample: (data, sampleRate) => {
      if (stopped || options.isSuppressed?.() || inFlight) {
        return;
      }
      const b64 = downsampleFloat32ToInt16Base64(data, sampleRate, 16000);
      inFlight = true;
      void Promise.resolve(
        options.onChunk({
          audio_base64: b64,
          format: "pcm_s16le",
          sample_rate: 16000,
          channels: 1,
        }),
      )
        .catch((err) => {
          if (!stopped) {
            options.onError?.(
              err instanceof Error ? err : Error("Wake audio streaming error."),
            );
          }
        })
        .finally(() => {
          inFlight = false;
        });
    },
  });

  return {
    get active() {
      return !stopped && !pipeline.isClosed();
    },
    async stop() {
      stopped = true;
      await pipeline.close();
    },
  };
}

export function createWebAudioSpeaker(): WebAudioSpeaker {
  let activeCtx: AudioContext | null = null;
  let activeSource: AudioBufferSourceNode | null = null;
  let activeGain: GainNode | null = null;
  let activeResolve: (() => void) | null = null;
  let activeTimer: ReturnType<typeof setTimeout> | undefined;
  let speaking = false;

  async function stopCurrent() {
    if (activeTimer !== undefined) {
      clearTimeout(activeTimer);
      activeTimer = undefined;
    }
    try {
      activeSource?.stop();
    } catch {
      /* already stopped */
    }
    try {
      activeSource?.disconnect();
      activeGain?.disconnect();
    } catch {
      /* ignore */
    }
    activeSource = null;
    activeGain = null;
    if (activeCtx && activeCtx.state !== "closed") {
      try {
        await activeCtx.close();
      } catch {
        /* ignore */
      }
    }
    activeCtx = null;
    speaking = false;
    const done = activeResolve;
    activeResolve = null;
    done?.();
  }

  return {
    get speaking() {
      return speaking;
    },
    setVolume(volume: number) {
      const clamped = Math.max(0, Math.min(1, volume));
      if (activeGain) {
        activeGain.gain.value = clamped;
      }
    },
    stop: stopCurrent,
    async speakWavBase64(wavBase64: string, volume: number): Promise<void> {
      await stopCurrent();
      if (!wavBase64) return;
      const AudioCtx = window.AudioContext;
      if (!AudioCtx) return;

      const binary = atob(wavBase64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) {
        bytes[i] = binary.charCodeAt(i);
      }

      const ctx = new AudioCtx();
      activeCtx = ctx;
      if (typeof ctx.decodeAudioData !== "function") {
        await stopCurrent();
        return;
      }

      const decoded = await ctx.decodeAudioData(bytes.buffer.slice(0));
      if (activeCtx !== ctx) {
        await ctx.close().catch(() => {});
        return;
      }

      const source = ctx.createBufferSource();
      source.buffer = decoded;
      const gain = ctx.createGain();
      gain.gain.value = Math.max(0, Math.min(1, volume));
      source.connect(gain);
      gain.connect(ctx.destination);
      activeSource = source;
      activeGain = gain;
      speaking = true;

      if (ctx.state === "suspended") {
        await ctx.resume().catch(() => {});
      }

      await new Promise<void>((resolve) => {
        activeResolve = resolve;
        const finish = () => {
          void stopCurrent();
        };
        source.onended = finish;
        const fallbackMs = Math.max(
          250,
          Math.round(decoded.duration * 1000) + 400,
        );
        activeTimer = setTimeout(finish, fallbackMs);
        source.start(0);
      });
    },
  };
}
