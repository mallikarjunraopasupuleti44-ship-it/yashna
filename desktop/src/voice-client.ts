import { randomUUID } from "node:crypto";
import type { BackendChannel } from "./backend";
import type {
  SpokenTextResult,
  TtsSynthesizePayload,
  TtsSynthesizeResult,
  VoiceAudioPayload,
  VoiceSettingsUpdatePayload,
  VoiceStatus,
  VoiceTranscriptionResult,
  WakeChunkPayload,
  WakeChunkResult,
} from "./contract";

export interface ShellPermissionDetails {
  mediaTypes?: string[];
  mediaType?: string;
  requestingUrl?: string;
  isMainFrame?: boolean;
  requestingFrame?: { url?: string } | null;
}

export class ShellMicGate {
  private readonly shellUrl: string;
  private readonly isClosing: () => boolean;
  private readonly ownerMatches: (contents: unknown) => boolean;
  private armedUntil = 0;
  private continuousArmed = false;

  constructor(options: {
    shellUrl: string;
    ownerMatches: (contents: unknown) => boolean;
    isClosing: () => boolean;
  }) {
    this.shellUrl = options.shellUrl;
    this.ownerMatches = options.ownerMatches;
    this.isClosing = options.isClosing;
  }

  get isArmed() {
    return (
      !this.isClosing() &&
      (this.continuousArmed || Date.now() <= this.armedUntil)
    );
  }

  arm(durationMs = 20000): boolean {
    if (this.isClosing()) return false;
    const clamped = Math.max(1000, Math.min(35000, durationMs));
    this.armedUntil = Date.now() + clamped;
    return true;
  }

  armContinuous(enabled: boolean): boolean {
    if (this.isClosing()) {
      this.disarm();
      return false;
    }
    this.continuousArmed = Boolean(enabled);
    if (!this.continuousArmed) {
      this.armedUntil = 0;
    }
    return this.continuousArmed;
  }

  disarm() {
    this.armedUntil = 0;
    this.continuousArmed = false;
  }

  private matchesShellFrame(
    contents: unknown,
    details?: ShellPermissionDetails,
  ): boolean {
    if (!this.isArmed || !contents || !this.ownerMatches(contents))
      return false;
    const wc = contents as {
      isDestroyed?: () => boolean;
      mainFrame?: { url?: string } | null;
      getURL?: () => string;
    };
    if (typeof wc.isDestroyed === "function" && wc.isDestroyed()) return false;
    const mainUrl = wc.mainFrame?.url || wc.getURL?.() || "";
    if (mainUrl !== this.shellUrl) return false;
    if (details?.isMainFrame === false) return false;
    if (
      details?.requestingFrame &&
      wc.mainFrame &&
      details.requestingFrame !== wc.mainFrame
    ) {
      return false;
    }
    return true;
  }

  canCheck(
    contents: unknown,
    permission: string,
    details?: ShellPermissionDetails,
  ): boolean {
    if (permission !== "media") return false;
    if (!this.matchesShellFrame(contents, details)) return false;
    if (details?.mediaType && details.mediaType !== "audio") return false;
    return true;
  }

  canRequest(
    contents: unknown,
    permission: string,
    details?: ShellPermissionDetails,
  ): boolean {
    if (permission !== "media") return false;
    if (!this.matchesShellFrame(contents, details)) return false;
    const mediaTypes = details?.mediaTypes;
    if (Array.isArray(mediaTypes)) {
      if (!mediaTypes.includes("audio") || mediaTypes.includes("video")) {
        return false;
      }
    }
    return true;
  }
}

export class VoiceClient {
  private channel: BackendChannel | null = null;
  private activeControllers = new Map<string, AbortController>();

  setChannel(channel: BackendChannel | null) {
    if (!channel) {
      this.dispose();
    }
    this.channel = channel;
  }

  get ready() {
    return Boolean(this.channel);
  }

  async status(): Promise<VoiceStatus | null> {
    if (!this.channel) return null;
    const resp = await this.channel.request("/v1/voice/status", {
      signal: AbortSignal.timeout(3500),
    });
    if (!resp.ok) return null;
    return (await resp.json()) as VoiceStatus;
  }

  async updateSettings(
    update: VoiceSettingsUpdatePayload,
    executionScope: "normal" | "private" | "unknown",
  ): Promise<VoiceStatus | null> {
    if (!this.channel) {
      throw Error("Local AI voice backend channel is unavailable.");
    }
    if (executionScope !== "normal") {
      throw Error("Voice settings are disabled outside the normal window.");
    }
    const resp = await this.channel.request("/v1/voice/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...update, execution_scope: executionScope }),
    });
    if (!resp.ok) {
      let msg = "Could not update voice settings.";
      try {
        const d = (await resp.json()) as { detail?: string };
        if (typeof d?.detail === "string") msg = d.detail;
      } catch {
        /* ignore */
      }
      throw Error(msg);
    }
    return (await resp.json()) as VoiceStatus;
  }

  async sendWakeChunk(
    payload: WakeChunkPayload,
    executionScope: "normal" | "private" | "unknown",
  ): Promise<WakeChunkResult> {
    if (!this.channel) {
      throw Error("Local AI speech backend channel is unavailable.");
    }
    if (executionScope !== "normal") {
      throw Error("Wake listening is disabled outside the normal window.");
    }
    const resp = await this.channel.request("/v1/voice/wake/chunk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: AbortSignal.timeout(4000),
      body: JSON.stringify({ ...payload, execution_scope: executionScope }),
    });
    if (!resp.ok) {
      throw Error("Wake-word chunk processing failed.");
    }
    return (await resp.json()) as WakeChunkResult;
  }

  async resetWakeListening(): Promise<void> {
    if (!this.channel) return;
    await this.channel
      .request("/v1/voice/wake/reset", { method: "POST" })
      .catch(() => {});
  }

  async synthesizeSpeech(
    payload: TtsSynthesizePayload,
    executionScope: "normal" | "private" | "unknown",
  ): Promise<TtsSynthesizeResult> {
    if (!this.channel) {
      throw Error("Local speech synthesis channel is unavailable.");
    }
    if (executionScope !== "normal") {
      throw Error("Speech synthesis is disabled outside the normal window.");
    }
    const requestId = payload.request_id || `tts-${randomUUID()}`;
    const controller = new AbortController();
    this.activeControllers.set(requestId, controller);
    try {
      const resp = await this.channel.request("/v1/voice/tts/synthesize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({
          ...payload,
          request_id: requestId,
          execution_scope: executionScope,
        }),
      });
      if (!resp.ok) {
        throw Error("Local speech synthesis request failed.");
      }
      return (await resp.json()) as TtsSynthesizeResult;
    } catch (err) {
      if (controller.signal.aborted) {
        return {
          ok: false,
          request_id: requestId,
          audio_base64: "",
          format: "wav",
          sample_rate: 22050,
          duration_ms: 0,
          ttfa_ms: 0,
          synthesis_ms: 0,
          voice_id: "",
          engine: "",
          error_code: "CANCELLED",
          error_message: "Speech synthesis cancelled.",
          persisted_audio: false,
        };
      }
      throw err;
    } finally {
      this.activeControllers.delete(requestId);
    }
  }

  async cancelSpeech(requestId?: string): Promise<void> {
    if (requestId) {
      this.activeControllers.get(requestId)?.abort();
    } else {
      for (const [k, ctrl] of this.activeControllers.entries()) {
        if (k.startsWith("tts-")) ctrl.abort();
      }
    }
    if (!this.channel) return;
    await this.channel
      .request("/v1/voice/tts/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestId ? { request_id: requestId } : {}),
      })
      .catch(() => {});
  }

  async reportPlayback(
    speaking: boolean,
    tailCooldownMs: number,
    executionScope: "normal" | "private" | "unknown",
  ): Promise<void> {
    if (!this.channel || executionScope !== "normal") return;
    await this.channel
      .request("/v1/voice/tts/playback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          speaking,
          tail_cooldown_ms: tailCooldownMs,
          execution_scope: executionScope,
        }),
      })
      .catch(() => {});
  }

  async getSpokenText(commandId: string): Promise<SpokenTextResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/voice/spoken/${encodeURIComponent(commandId)}`,
    );
    if (!resp.ok) throw Error("Could not format spoken response.");
    return (await resp.json()) as SpokenTextResult;
  }

  async transcribe(
    payload: VoiceAudioPayload,
    authorizedTabId: string,
    executionScope: "normal" | "private" | "unknown",
  ): Promise<VoiceTranscriptionResult> {
    if (!this.channel) {
      throw Error("Local AI speech backend channel is unavailable.");
    }
    if (executionScope !== "normal") {
      throw Error("Voice commands are disabled outside the normal window.");
    }
    if (!payload || typeof payload.audio_base64 !== "string") {
      throw Error("Invalid voice audio payload.");
    }
    const requestId = payload.request_id || randomUUID();
    const controller = new AbortController();
    this.activeControllers.set(requestId, controller);
    try {
      const resp = await this.channel.request("/v1/voice/transcribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({
          audio_base64: payload.audio_base64,
          format: payload.format,
          sample_rate: payload.sample_rate,
          channels: payload.channels,
          request_id: requestId,
          authorized_tab_id: authorizedTabId,
          execution_scope: executionScope,
        }),
      });
      if (!resp.ok) {
        let msg = "Speech recognition failed.";
        try {
          const detail = (await resp.json()) as {
            detail?: { message?: string } | string;
          };
          if (typeof detail?.detail === "string") msg = detail.detail;
          else if (detail?.detail?.message) msg = detail.detail.message;
        } catch {
          /* Ignore parse failure. */
        }
        throw Error(msg);
      }
      return (await resp.json()) as VoiceTranscriptionResult;
    } catch (err) {
      if (controller.signal.aborted) {
        return {
          ok: false,
          request_id: requestId,
          transcript: "",
          language: "en",
          confidence: "none",
          uncertain: false,
          model_name: "",
          duration_ms: 0,
          audio_duration_ms: 0,
          vad_duration_ms: 0,
          error_code: "CANCELLED",
          error_message: "Voice transcription was cancelled.",
          persisted_audio: false,
        };
      }
      throw err;
    } finally {
      this.activeControllers.delete(requestId);
    }
  }

  async cancel(requestId?: string): Promise<void> {
    if (requestId) {
      this.activeControllers.get(requestId)?.abort();
    } else {
      for (const ctrl of this.activeControllers.values()) {
        ctrl.abort();
      }
    }
    if (!this.channel) return;
    try {
      await this.channel.request("/v1/voice/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestId ? { request_id: requestId } : {}),
      });
    } catch {
      /* Ignore cancellation transport failures during teardown. */
    }
  }

  dispose() {
    for (const ctrl of this.activeControllers.values()) {
      ctrl.abort();
    }
    this.activeControllers.clear();
  }
}
