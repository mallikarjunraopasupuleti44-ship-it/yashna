import { randomUUID } from "node:crypto";
import type { BackendChannel } from "./backend";
import type {
  VoiceAudioPayload,
  VoiceStatus,
  VoiceTranscriptionResult,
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
    return !this.isClosing() && Date.now() <= this.armedUntil;
  }

  arm(durationMs = 20000): boolean {
    if (this.isClosing()) return false;
    const clamped = Math.max(1000, Math.min(35000, durationMs));
    this.armedUntil = Date.now() + clamped;
    return true;
  }

  disarm() {
    this.armedUntil = 0;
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
      signal: AbortSignal.timeout(2500),
    });
    if (!resp.ok) return null;
    return (await resp.json()) as VoiceStatus;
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
