import type { VoiceAudioPayload } from "./contract";

export interface MicCaptureSession {
  readonly active: boolean;
  stop(): Promise<VoiceAudioPayload>;
  cancel(): Promise<void>;
}

export interface MicCaptureOptions {
  maxDurationMs?: number;
  onAutoStop?: (payloadPromise: Promise<VoiceAudioPayload>) => void;
  onError?: (err: Error) => void;
  armMic?: (arm: boolean) => Promise<boolean>;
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

export async function startMicCapture(
  options: MicCaptureOptions = {},
): Promise<MicCaptureSession> {
  const maxDurationMs = Math.max(
    1000,
    Math.min(30000, options.maxDurationMs ?? 15000),
  );
  const armMic =
    options.armMic ??
    ((arm: boolean) =>
      window.yashna.armVoiceMic
        ? window.yashna.armVoiceMic(arm)
        : Promise.resolve(true));

  if (!navigator.mediaDevices?.getUserMedia) {
    throw Error("Microphone audio capture is unavailable in this window.");
  }

  const armed = await armMic(true);
  if (!armed) {
    throw Error("Microphone access is not permitted.");
  }

  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
      video: false,
    });
  } catch (err) {
    await armMic(false).catch(() => false);
    throw mapMicCaptureError(err);
  }

  const AudioCtx = window.AudioContext;
  if (!AudioCtx) {
    stream.getTracks().forEach((t) => t.stop());
    await armMic(false).catch(() => false);
    throw Error("Web Audio API is unavailable in this browser shell.");
  }

  const audioCtx = new AudioCtx();
  const sampleRate = Math.round(audioCtx.sampleRate) || 16000;
  const source = audioCtx.createMediaStreamSource(stream);
  const processor = audioCtx.createScriptProcessor(4096, 1, 1);
  // Zero-gain node keeps Web Audio processing active while preventing speaker feedback.
  const silentGain = audioCtx.createGain();
  silentGain.gain.value = 0;

  const chunks: Float32Array[] = [];
  let closed = false;
  let maxTimer: ReturnType<typeof setTimeout> | undefined;

  processor.onaudioprocess = (event: AudioProcessingEvent) => {
    if (closed) return;
    const channelData = event.inputBuffer.getChannelData(0);
    if (channelData.length > 0) {
      chunks.push(new Float32Array(channelData));
    }
  };

  source.connect(processor);
  processor.connect(silentGain);
  silentGain.connect(audioCtx.destination);
  if (audioCtx.state === "suspended") {
    await audioCtx.resume();
  }

  async function releaseResources() {
    if (closed) return;
    closed = true;
    if (maxTimer !== undefined) {
      clearTimeout(maxTimer);
      maxTimer = undefined;
    }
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
    await armMic(false).catch(() => false);
  }

  const finalize = async (): Promise<VoiceAudioPayload> => {
    await releaseResources();
    const { base64, totalSamples } = float32ChunksToBase64(chunks);
    chunks.length = 0;
    if (totalSamples === 0) {
      throw Error("No microphone audio samples were captured.");
    }
    return {
      audio_base64: base64,
      format: "pcm_f32le",
      sample_rate: sampleRate,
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
    if (!closed) {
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
      return !closed;
    },
    stop: stopOnce,
    async cancel() {
      chunks.length = 0;
      await releaseResources();
    },
  };
}
