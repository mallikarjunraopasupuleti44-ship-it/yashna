import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import type {
  Snapshot,
  Action,
  TabCommand,
  TabState,
  AssistantCommandResult,
  LocalModelStatus,
  MemoryCategory,
  MemoryConsentSnapshot,
  MemoryExportPayload,
  MemoryRecordSnapshot,
  RuntimeMetricsSnapshot,
  ScheduleSummarySnapshot,
  TaskPersistencePrefsSnapshot,
  VoiceStatus,
  VoiceTranscriptionResult,
  WhatsAppSettingsSnapshot,
  WorkflowSummarySnapshot,
} from "./contract";
import {
  createWebAudioSpeaker,
  listAudioInputDevices,
  startContinuousMicStream,
  startMicCapture,
  type AudioInputOption,
  type ContinuousMicSession,
  type MicCaptureSession,
  type WebAudioSpeaker,
} from "./audio-capture";

export type VoiceDisplayState =
  | "Standby"
  | "Wake word detected"
  | "Listening"
  | "Processing"
  | "Thinking"
  | "Awaiting clarification"
  | "Awaiting approval"
  | "Executing"
  | "Speaking"
  | "Completed"
  | "Failed";

export type MicActivityLabel =
  | "OFF"
  | "Standby (Hey Yashna)"
  | "Listening"
  | "Paused (Speaking)"
  | "Disabled";
const isPrivate = document.body.classList.contains("private");
const TERMINAL_STATES = new Set([
  "COMPLETED",
  "INTERRUPTED",
  "FAILED",
  "REJECTED",
  "TIMED_OUT",
  "CANCELLED",
  "UNCERTAIN",
]);
function Shell() {
  const [state, set] = useState<Snapshot>({
    tabs: [],
    active: "",
    backend: "Starting",
  });
  const [shellError, report] = useState("");
  const [globalMicOff, setGlobalMicOff] = useState(false);
  const [micActivity, setMicActivity] = useState<MicActivityLabel>("OFF");
  useEffect(() => {
    let received = false;
    const off = window.yashna.listen((snapshot) => {
      received = true;
      set(snapshot);
    });
    window.yashna
      .state()
      .then((snapshot) => {
        if (!received) set(snapshot);
      })
      .catch(() => report("Browser controls unavailable."));
    return off;
  }, []);
  function command(name: TabCommand, id?: string) {
    report("");
    window.yashna
      .tab(name, id)
      .catch(() => report("Tab is no longer available."));
  }
  async function toggleGlobalMicOff() {
    const nextOff = !globalMicOff;
    setGlobalMicOff(nextOff);
    if (nextOff) {
      setMicActivity("Disabled");
      await window.yashna.cancelSpeech?.().catch(() => {});
      await window.yashna.armVoiceMic?.(false, false).catch(() => {});
      await window.yashna
        .updateVoiceSettings?.({ wake_word_enabled: false })
        .catch(() => {});
    } else {
      setMicActivity("OFF");
    }
  }
  const active = state.tabs.find((tab) => tab.id === state.active);
  const index = state.tabs.findIndex((tab) => tab.id === state.active);
  return (
    <>
      <header>
        <strong>{isPrivate ? "YASHNA · Private" : "YASHNA"}</strong>
        <button
          onClick={() =>
            window.yashna
              .openPrivate()
              .catch(() => report("Private window unavailable."))
          }
        >
          New private window
        </button>
        <button
          onClick={() =>
            window.yashna
              .showDownloads()
              .catch(() => report("Downloads unavailable."))
          }
        >
          Downloads
        </button>
        {!isPrivate && (
          <button
            onClick={() =>
              window.yashna
                .showLibrary()
                .catch(() => report("Library unavailable."))
            }
          >
            History &amp; bookmarks
          </button>
        )}
        {state.workspaceIssue && (
          <span>Saved workspace unavailable · see Startup settings</span>
        )}
        {state.storageProblem && <span>Browser storage unavailable</span>}
        {!isPrivate && (
          <>
            <span
              className="mic-indicator"
              data-mic-active={
                micActivity === "Standby (Hey Yashna)" ||
                micActivity === "Listening"
              }
            >
              Mic: {globalMicOff ? "Disabled" : micActivity}
            </span>
            <button
              type="button"
              className="global-mic-btn"
              aria-label="Global microphone off"
              aria-pressed={globalMicOff}
              onClick={() => void toggleGlobalMicOff()}
            >
              {globalMicOff ? "Enable mic" : "Mic off"}
            </button>
            <span role="status">Backend · {state.backend}</span>
          </>
        )}
      </header>
      <nav aria-label="Browser tabs">
        <div className="strip">
          {state.tabs.map((tab) => (
            <button
              key={tab.id}
              aria-pressed={tab.id === state.active}
              title={tab.title || tab.url || "Blank tab"}
              onClick={() => command("select", tab.id)}
            >
              {tab.loading ? "… " : ""}
              {tab.title || tab.url || "Blank tab"}
            </button>
          ))}
        </div>
        <button aria-label="New tab" onClick={() => command("create")}>
          +
        </button>
        <button
          aria-label="Move tab left"
          disabled={index <= 0}
          onClick={() => command("left", state.active)}
        >
          ‹
        </button>
        <button
          aria-label="Move tab right"
          disabled={index < 0 || index === state.tabs.length - 1}
          onClick={() => command("right", state.active)}
        >
          ›
        </button>
        <button
          aria-label="Close tab"
          disabled={!active}
          onClick={() => command("close", state.active)}
        >
          ×
        </button>
      </nav>
      {active ? (
        <Toolbar
          key={active.id}
          state={active}
          backend={state.backend}
          assistantReady={Boolean(state.assistantReady)}
          localModel={state.localModel}
          assistant={state.assistant ?? null}
          tasks={state.tasks ?? []}
          workflows={state.workflows ?? []}
          schedules={state.schedules ?? []}
          runtimeMetrics={state.runtimeMetrics ?? null}
          taskPrefs={state.taskPrefs ?? null}
          voiceReady={Boolean(state.voiceReady)}
          voiceStatus={state.voiceStatus ?? null}
          whatsapp={state.whatsapp ?? null}
          memoryConsent={state.memoryConsent ?? null}
          memoryRecords={state.memoryRecords ?? []}
          memoryStoredCount={state.memoryStoredCount ?? 0}
          globalMicOff={globalMicOff}
          onMicActivityChange={setMicActivity}
          shellError={shellError}
        />
      ) : (
        <p role="alert">{shellError}</p>
      )}
    </>
  );
}
function Toolbar({
  state,
  backend,
  assistantReady,
  localModel,
  assistant,
  tasks,
  workflows,
  schedules,
  runtimeMetrics,
  taskPrefs,
  voiceReady,
  voiceStatus,
  whatsapp,
  memoryConsent,
  memoryRecords,
  memoryStoredCount,
  globalMicOff,
  onMicActivityChange,
  shellError,
}: {
  state: TabState;
  backend: string;
  assistantReady: boolean;
  localModel?: LocalModelStatus;
  assistant: AssistantCommandResult | null;
  tasks: AssistantCommandResult[];
  workflows: WorkflowSummarySnapshot[];
  schedules: ScheduleSummarySnapshot[];
  runtimeMetrics: RuntimeMetricsSnapshot | null;
  taskPrefs: TaskPersistencePrefsSnapshot | null;
  voiceReady: boolean;
  voiceStatus?: VoiceStatus | null;
  whatsapp?: WhatsAppSettingsSnapshot | null;
  memoryConsent?: MemoryConsentSnapshot | null;
  memoryRecords?: MemoryRecordSnapshot[];
  memoryStoredCount?: number;
  globalMicOff: boolean;
  onMicActivityChange: (label: MicActivityLabel) => void;
  shellError: string;
}) {
  const [address, edit] = useState(""),
    [issue, fail] = useState("");
  useEffect(() => {
    edit(state.url === "about:blank" ? "" : state.url);
  }, [state.id, state.url]);
  function act(name: Action) {
    fail("");
    window.yashna
      .action(state.id, name)
      .catch(() => fail("Browser action failed."));
  }
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          fail("");
          window.yashna
            .navigate(state.id, address)
            .catch(() =>
              fail("Unable to open this address. Use HTTP or HTTPS."),
            );
        }}
      >
        <button
          type="button"
          aria-label="Back"
          disabled={!state.back}
          onClick={() => act("back")}
        >
          ←
        </button>
        <button
          type="button"
          aria-label="Forward"
          disabled={!state.forward}
          onClick={() => act("forward")}
        >
          →
        </button>
        <button type="button" aria-label="Reload" onClick={() => act("reload")}>
          ↻
        </button>
        <input
          autoFocus
          aria-label="Address"
          placeholder="Enter a website address"
          value={address}
          onChange={(e) => edit(e.target.value)}
        />
        <button>Go</button>
      </form>
      <aside>
        {isPrivate ? (
          <>
            <h2>Private browsing</h2>
            <p>
              Tabs share logins only inside this window. Closing it clears this
              session. Saved files remain on your device. Websites and network
              operators can still see your activity.
            </p>
          </>
        ) : (
          <AssistantSidebar
            tabId={state.id}
            tabUrl={state.url}
            backend={backend}
            assistantReady={assistantReady}
            localModel={localModel}
            assistant={assistant}
            tasks={tasks}
            workflows={workflows}
            schedules={schedules}
            runtimeMetrics={runtimeMetrics}
            taskPrefs={taskPrefs}
            voiceReady={voiceReady}
            voiceStatus={voiceStatus}
            whatsapp={whatsapp}
            memoryConsent={memoryConsent}
            memoryRecords={memoryRecords}
            memoryStoredCount={memoryStoredCount}
            globalMicOff={globalMicOff}
            onMicActivityChange={onMicActivityChange}
          />
        )}
        <p role="alert">{state.error || issue || shellError}</p>
      </aside>
    </>
  );
}
function AssistantSidebar({
  tabId,
  tabUrl,
  backend,
  assistantReady,
  localModel,
  assistant,
  tasks,
  workflows,
  schedules,
  runtimeMetrics,
  taskPrefs,
  voiceReady,
  voiceStatus,
  whatsapp,
  memoryConsent,
  memoryRecords,
  memoryStoredCount,
  globalMicOff,
  onMicActivityChange,
}: {
  tabId: string;
  tabUrl: string;
  backend: string;
  assistantReady: boolean;
  localModel?: LocalModelStatus;
  assistant: AssistantCommandResult | null;
  tasks: AssistantCommandResult[];
  workflows: WorkflowSummarySnapshot[];
  schedules: ScheduleSummarySnapshot[];
  runtimeMetrics: RuntimeMetricsSnapshot | null;
  taskPrefs: TaskPersistencePrefsSnapshot | null;
  voiceReady: boolean;
  voiceStatus?: VoiceStatus | null;
  whatsapp?: WhatsAppSettingsSnapshot | null;
  memoryConsent?: MemoryConsentSnapshot | null;
  memoryRecords?: MemoryRecordSnapshot[];
  memoryStoredCount?: number;
  globalMicOff: boolean;
  onMicActivityChange: (label: MicActivityLabel) => void;
}) {
  const [instruction, setInstruction] = useState("");
  const [localResult, setLocalResult] = useState<AssistantCommandResult | null>(
    null,
  );
  const [assistantError, setAssistantError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [decidingProposalId, setDecidingProposalId] = useState<string | null>(
    null,
  );
  const [voicePhase, setVoicePhase] = useState<
    | "standby"
    | "wake_detected"
    | "listening"
    | "processing"
    | "awaiting_clarification"
    | "awaiting_confirm"
    | "speaking"
    | "failed"
  >("standby");
  const [voiceSessionActive, setVoiceSessionActive] = useState(false);
  const [recognizedTranscript, setRecognizedTranscript] = useState("");
  const [voiceNote, setVoiceNote] = useState("");
  const [voiceError, setVoiceError] = useState("");
  const [reviewBeforeRun, setReviewBeforeRun] = useState(false);
  const [waBusy, setWaBusy] = useState(false);
  const [waEnabledLocal, setWaEnabledLocal] = useState(
    Boolean(whatsapp?.enabled),
  );
  useEffect(() => {
    if (!waBusy) {
      setWaEnabledLocal(Boolean(whatsapp?.enabled));
    }
  }, [whatsapp?.enabled, waBusy]);

  const [localVoiceStatus, setLocalVoiceStatus] = useState<VoiceStatus | null>(
    voiceStatus ?? null,
  );
  const [selectedMicId, setSelectedMicId] = useState("default");
  const [micDevices, setMicDevices] = useState<AudioInputOption[]>([]);
  const [pushToTalkOnly, setPushToTalkOnly] = useState(
    !(voiceStatus?.wake_word_enabled ?? false),
  );
  const [ttsRate, setTtsRate] = useState(voiceStatus?.tts_rate ?? 1.0);
  const [ttsVolume, setTtsVolume] = useState(voiceStatus?.tts_volume ?? 0.9);
  const [ttsMuted, setTtsMuted] = useState(voiceStatus?.tts_muted ?? false);
  const [ttsVoice, setTtsVoice] = useState(
    voiceStatus?.tts_voice ?? "en_US-amy-medium",
  );

  const captureRef = useRef<MicCaptureSession | null>(null);
  const continuousRef = useRef<ContinuousMicSession | null>(null);
  const speakerRef = useRef<WebAudioSpeaker | null>(null);
  const activeVoiceReqRef = useRef<string | null>(null);
  const holdTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const ackTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const echoTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const startedByHoldRef = useRef(false);
  const suppressClickRef = useRef(false);
  const wakeSuppressRef = useRef(false);
  const forceNextVadRef = useRef(false);
  const handlingWakeRef = useRef(false);

  const activeVoiceStatus = localVoiceStatus ?? voiceStatus ?? null;
  const wakeChecked = !globalMicOff && !pushToTalkOnly;
  const wakeOptedIn =
    wakeChecked && Boolean(activeVoiceStatus?.wake_word_enabled);

  function setWakeWordOptIn(enable: boolean) {
    setPushToTalkOnly(!enable);
    void updateSettings({ wake_word_enabled: enable }).catch((err) => {
      setPushToTalkOnly(enable);
      setVoiceError(
        err instanceof Error ? err.message : "Unable to change wake mode.",
      );
    });
  }

  useEffect(() => {
    if (voiceStatus) {
      setLocalVoiceStatus(voiceStatus);
      setPushToTalkOnly(!voiceStatus.wake_word_enabled);
      if (typeof voiceStatus.tts_rate === "number")
        setTtsRate(voiceStatus.tts_rate);
      if (typeof voiceStatus.tts_volume === "number")
        setTtsVolume(voiceStatus.tts_volume);
      if (typeof voiceStatus.tts_muted === "boolean")
        setTtsMuted(voiceStatus.tts_muted);
      if (voiceStatus.tts_voice) setTtsVoice(voiceStatus.tts_voice);
    }
  }, [voiceStatus]);

  useEffect(() => {
    if (!speakerRef.current) {
      speakerRef.current = createWebAudioSpeaker();
    }
    return () => {
      if (holdTimerRef.current !== null) clearTimeout(holdTimerRef.current);
      if (ackTimerRef.current !== null) clearTimeout(ackTimerRef.current);
      if (echoTimerRef.current !== null) clearTimeout(echoTimerRef.current);
      void captureRef.current?.cancel().catch(() => {});
      captureRef.current = null;
      void continuousRef.current?.stop().catch(() => {});
      continuousRef.current = null;
      void speakerRef.current?.stop().catch(() => {});
    };
  }, []);

  useEffect(() => {
    if (globalMicOff) {
      setVoiceSessionActive(false);
      void stopAllVoiceHardware(true);
      onMicActivityChange("Disabled");
    } else if (voicePhase === "speaking") {
      onMicActivityChange("Paused (Speaking)");
    } else if (voicePhase === "listening" || voicePhase === "wake_detected") {
      onMicActivityChange("Listening");
    } else if (wakeOptedIn && assistantReady && voiceReady) {
      onMicActivityChange("Standby (Hey Yashna)");
    } else {
      onMicActivityChange("OFF");
    }
  }, [globalMicOff, voicePhase, wakeOptedIn, assistantReady, voiceReady]);

  useEffect(() => {
    let cancelled = false;
    async function syncWakeStream() {
      if (
        !wakeOptedIn ||
        !assistantReady ||
        !voiceReady ||
        globalMicOff ||
        !window.yashna.sendWakeChunk
      ) {
        if (continuousRef.current) {
          await continuousRef.current.stop().catch(() => {});
          continuousRef.current = null;
        }
        return;
      }
      if (continuousRef.current?.active || captureRef.current?.active) return;
      try {
        const stream = await startContinuousMicStream({
          deviceId: selectedMicId,
          isSuppressed: () =>
            wakeSuppressRef.current ||
            Boolean(captureRef.current?.active) ||
            handlingWakeRef.current,
          onChunk: async (chunk) => {
            if (cancelled || wakeSuppressRef.current) return;
            const force = forceNextVadRef.current;
            if (force) forceNextVadRef.current = false;
            const res = await window.yashna.sendWakeChunk!({
              ...chunk,
              session_key: tabId,
              force_listening: force,
            });
            if (cancelled || !res.ok || res.suppressed_echo) return;

            if (res.utterance_state === "wake_detected" || res.detected) {
              setVoiceSessionActive(true);
              setVoiceError("");
              setVoicePhase("wake_detected");
              setVoiceNote('Wake phrase "Hey Yashna" detected — listening…');
            } else if (res.utterance_state === "listening") {
              setVoicePhase("listening");
            } else if (res.utterance_state === "utterance_timeout") {
              setVoicePhase("standby");
              setVoiceNote("Listening timed out; back on Hey Yashna standby.");
            } else if (
              res.utterance_state === "utterance_complete" &&
              res.utterance_audio_base64
            ) {
              handlingWakeRef.current = true;
              try {
                await transcribeCapturedBuffer({
                  audio_base64: res.utterance_audio_base64,
                  format: "pcm_s16le",
                  sample_rate: 16000,
                  channels: 1,
                });
              } finally {
                handlingWakeRef.current = false;
              }
            }
          },
          onError: (err) => {
            if (!cancelled) {
              setVoiceError(err.message);
              setVoicePhase("failed");
            }
          },
        });
        if (cancelled) {
          await stream.stop().catch(() => {});
        } else {
          continuousRef.current = stream;
        }
      } catch (err) {
        if (!cancelled) {
          setVoiceError(
            err instanceof Error
              ? err.message
              : "Unable to start wake-word microphone.",
          );
          setVoicePhase("failed");
          await updateSettings({ wake_word_enabled: false }).catch(() => {});
        }
      }
    }
    void syncWakeStream();
    return () => {
      cancelled = true;
    };
  }, [
    wakeOptedIn,
    assistantReady,
    voiceReady,
    globalMicOff,
    selectedMicId,
    tabId,
  ]);

  const displayed = assistant ?? localResult;
  const isRunning =
    submitting || (displayed ? !TERMINAL_STATES.has(displayed.state) : false);
  const awaitingApproval =
    displayed?.state === "AWAITING_APPROVAL" && Boolean(displayed.proposal);
  const deciding = Boolean(
    displayed?.proposal?.proposal_id &&
    decidingProposalId === displayed.proposal.proposal_id,
  );

  function resolveVoiceDisplayState(): VoiceDisplayState {
    if (voicePhase === "speaking") return "Speaking";
    if (voicePhase === "wake_detected") return "Wake word detected";
    if (voicePhase === "listening") return "Listening";
    if (voicePhase === "processing") return "Processing";
    if (voicePhase === "awaiting_clarification")
      return "Awaiting clarification";
    if (voicePhase === "awaiting_confirm") return "Awaiting approval";
    if (voicePhase === "failed") return "Failed";
    if (!voiceSessionActive) return "Standby";
    if (displayed) {
      switch (displayed.state) {
        case "PENDING":
        case "ROUTING":
        case "PLANNING":
        case "VALIDATING":
          return "Thinking";
        case "AWAITING_APPROVAL":
          return "Awaiting approval";
        case "EXECUTING":
          return "Executing";
        case "COMPLETED":
          return submitting ? "Thinking" : "Completed";
        case "FAILED":
        case "REJECTED":
        case "TIMED_OUT":
        case "CANCELLED":
        case "UNCERTAIN":
          if (submitting) return "Thinking";
          if (
            displayed.clarification ||
            displayed.error?.code === "AMBIGUOUS_INTENT"
          )
            return "Awaiting clarification";
          return "Failed";
      }
    }
    if (submitting) return "Thinking";
    return "Standby";
  }
  const voiceDisplayState = resolveVoiceDisplayState();

  async function stopAllVoiceHardware(resetToStandby = true) {
    if (holdTimerRef.current !== null) {
      clearTimeout(holdTimerRef.current);
      holdTimerRef.current = null;
    }
    if (ackTimerRef.current !== null) {
      clearTimeout(ackTimerRef.current);
      ackTimerRef.current = null;
    }
    if (echoTimerRef.current !== null) {
      clearTimeout(echoTimerRef.current);
      echoTimerRef.current = null;
    }
    const cap = captureRef.current;
    captureRef.current = null;
    if (cap) await cap.cancel().catch(() => {});
    const cont = continuousRef.current;
    continuousRef.current = null;
    if (cont) await cont.stop().catch(() => {});
    await speakerRef.current?.stop().catch(() => {});
    await window.yashna
      .cancelVoice?.(activeVoiceReqRef.current || undefined)
      .catch(() => {});
    activeVoiceReqRef.current = null;
    await window.yashna.cancelSpeech?.().catch(() => {});
    await window.yashna.reportSpeechPlayback?.(false, 0).catch(() => {});
    wakeSuppressRef.current = false;
    if (resetToStandby) setVoicePhase("standby");
  }

  async function updateSettings(patch: Record<string, unknown>) {
    if (!window.yashna.updateVoiceSettings) return null;
    const st = await window.yashna.updateVoiceSettings(patch);
    if (st) {
      setLocalVoiceStatus(st);
      setPushToTalkOnly(!st.wake_word_enabled);
      setTtsRate(st.tts_rate ?? ttsRate);
      setTtsVolume(st.tts_volume ?? ttsVolume);
      setTtsMuted(Boolean(st.tts_muted));
      if (st.tts_voice) setTtsVoice(st.tts_voice);
    }
    return st;
  }

  async function stopSpeakingOnly() {
    if (echoTimerRef.current !== null) {
      clearTimeout(echoTimerRef.current);
      echoTimerRef.current = null;
    }
    await speakerRef.current?.stop().catch(() => {});
    await window.yashna.cancelSpeech?.().catch(() => {});
    await window.yashna.reportSpeechPlayback?.(false, 300).catch(() => {});
    echoTimerRef.current = setTimeout(() => {
      wakeSuppressRef.current = false;
      echoTimerRef.current = null;
    }, 300);
    setVoicePhase("standby");
  }

  async function speakText(
    text: string,
    options?: {
      afterState?: typeof voicePhase;
      expectClarificationFollowup?: boolean;
    },
  ) {
    const cleaned = text.trim();
    const afterPhase = options?.afterState ?? "standby";
    if (
      !cleaned ||
      ttsMuted ||
      globalMicOff ||
      activeVoiceStatus?.tts_enabled === false ||
      !window.yashna.synthesizeSpeech
    ) {
      setVoicePhase(afterPhase);
      return;
    }

    if (echoTimerRef.current !== null) {
      clearTimeout(echoTimerRef.current);
      echoTimerRef.current = null;
    }
    wakeSuppressRef.current = true;
    await window.yashna.reportSpeechPlayback?.(true, 550).catch(() => {});
    setVoicePhase("speaking");
    try {
      const synth = await window.yashna.synthesizeSpeech({
        text: cleaned,
        voice: ttsVoice,
        rate: ttsRate,
        volume: ttsVolume,
      });
      if (synth.ok && synth.audio_base64 && speakerRef.current) {
        await speakerRef.current.speakWavBase64(synth.audio_base64, ttsVolume);
      }
    } catch {
      /* Ignore interrupted or unavailable speaker device errors cleanly. */
    } finally {
      await window.yashna.reportSpeechPlayback?.(false, 500).catch(() => {});
      echoTimerRef.current = setTimeout(() => {
        wakeSuppressRef.current = false;
        echoTimerRef.current = null;
        if (
          options?.expectClarificationFollowup &&
          wakeOptedIn &&
          !globalMicOff
        ) {
          forceNextVadRef.current = true;
          setVoicePhase("listening");
          setVoiceNote("Listening for spoken clarification…");
        }
      }, 500);
      setVoicePhase(afterPhase);
    }
  }

  async function executeInstruction(text: string, fromVoice: boolean) {
    if (!text.trim() || !window.yashna.runAssistant) return;
    setAssistantError("");
    setVoiceError("");
    if (fromVoice) {
      setVoicePhase("standby");
      setVoiceSessionActive(true);
    } else {
      setVoicePhase("standby");
      setVoiceSessionActive(false);
    }
    setSubmitting(true);

    if (fromVoice && !ttsMuted && !globalMicOff) {
      if (ackTimerRef.current !== null) clearTimeout(ackTimerRef.current);
      ackTimerRef.current = setTimeout(() => {
        ackTimerRef.current = null;
        if (speakerRef.current && !speakerRef.current.speaking) {
          void speakText("Working on it.", { afterState: "standby" });
        }
      }, 650);
    }

    try {
      const res = await window.yashna.runAssistant(text, tabId);
      if (ackTimerRef.current !== null) {
        clearTimeout(ackTimerRef.current);
        ackTimerRef.current = null;
      }
      setLocalResult(res);

      if (fromVoice) {
        let spoken = "";
        if (window.yashna.getSpokenText) {
          try {
            const fmt = await window.yashna.getSpokenText(res.command_id);
            spoken = fmt.spoken_text;
          } catch {
            spoken = res.clarification || res.error?.message || "";
          }
        }
        const isClarify =
          Boolean(res.clarification) || res.error?.code === "AMBIGUOUS_INTENT";
        if (isClarify) {
          await speakText(spoken || res.clarification || "", {
            afterState: "awaiting_clarification",
            expectClarificationFollowup: true,
          });
        } else if (res.state === "AWAITING_APPROVAL") {
          await speakText(spoken, { afterState: "standby" });
        } else if (res.state === "COMPLETED") {
          await speakText(spoken, { afterState: "standby" });
        } else if (
          res.state === "FAILED" ||
          res.state === "REJECTED" ||
          res.state === "TIMED_OUT" ||
          res.state === "UNCERTAIN"
        ) {
          await speakText(spoken, { afterState: "failed" });
        }
      }
    } catch (err) {
      if (ackTimerRef.current !== null) {
        clearTimeout(ackTimerRef.current);
        ackTimerRef.current = null;
      }
      const msg =
        err instanceof Error ? err.message : "Assistant command failed.";
      setAssistantError(msg);
      if (fromVoice) {
        setVoicePhase("failed");
        await speakText(msg, { afterState: "failed" });
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function runCommand(e: React.FormEvent) {
    e.preventDefault();
    const pendingVoiceConfirm =
      voicePhase === "awaiting_confirm" ||
      voicePhase === "awaiting_clarification";
    await executeInstruction(
      instruction,
      pendingVoiceConfirm || voiceSessionActive,
    );
  }

  async function transcribeCapturedBuffer(payload: {
    audio_base64: string;
    format: "pcm_f32le" | "pcm_s16le" | "wav";
    sample_rate: number;
    channels: number;
    request_id?: string;
  }) {
    setVoicePhase("processing");
    setVoiceSessionActive(true);
    setVoiceError("");
    setVoiceNote("");
    try {
      const reqId = `voice-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
      activeVoiceReqRef.current = reqId;
      payload.request_id = reqId;
      if (!window.yashna.transcribeVoice) {
        throw Error("Local speech recognition bridge is unavailable.");
      }
      const res: VoiceTranscriptionResult = await window.yashna.transcribeVoice(
        payload,
        tabId,
      );
      activeVoiceReqRef.current = null;
      if (!res.ok) {
        if (res.error_code === "CANCELLED") {
          setVoicePhase("standby");
          setVoiceSessionActive(false);
          return;
        }
        const errMsg =
          res.error_message || "Could not recognize clear English speech.";
        setVoiceError(errMsg);
        setVoicePhase("failed");
        await speakText(errMsg, { afterState: "failed" });
        return;
      }

      setRecognizedTranscript(res.transcript);
      setInstruction(res.transcript);
      if (res.uncertain) {
        const cl =
          res.clarification ||
          "I was not certain of what you said. Please edit or confirm the transcript.";
        setVoiceNote(cl);
        await speakText(cl, {
          afterState: "awaiting_clarification",
          expectClarificationFollowup: true,
        });
        return;
      }
      if (reviewBeforeRun) {
        setVoiceNote(
          "Review or edit the recognized transcript, then click Run.",
        );
        setVoicePhase("awaiting_confirm");
        return;
      }

      setVoiceNote(
        `Recognized (${res.model_name || "local"}, ${res.duration_ms} ms)`,
      );
      await executeInstruction(res.transcript, true);
    } catch (err) {
      activeVoiceReqRef.current = null;
      const errMsg =
        err instanceof Error ? err.message : "Voice processing failed.";
      setVoiceError(errMsg);
      setVoicePhase("failed");
    }
  }

  async function handleAudioPayload(
    payloadPromise: ReturnType<MicCaptureSession["stop"]>,
  ) {
    setVoicePhase("processing");
    setVoiceSessionActive(true);
    try {
      const payload = await payloadPromise;
      await transcribeCapturedBuffer(payload);
    } catch (err) {
      setVoiceError(
        err instanceof Error ? err.message : "Voice processing failed.",
      );
      setVoicePhase("failed");
    } finally {
      captureRef.current = null;
    }
  }

  async function beginListening() {
    if (
      globalMicOff ||
      voicePhase === "listening" ||
      voicePhase === "processing" ||
      !assistantReady ||
      !voiceReady
    )
      return;
    setVoiceError("");
    setAssistantError("");
    setVoiceNote("");
    // Stop TTS or continuous wake stream so one exclusive capture opens cleanly.
    await stopSpeakingOnly().catch(() => {});
    if (continuousRef.current) {
      await continuousRef.current.stop().catch(() => {});
      continuousRef.current = null;
    }
    try {
      const maxMs = Math.max(
        1000,
        Math.round((activeVoiceStatus?.max_duration_seconds ?? 15) * 1000),
      );
      const session = await startMicCapture({
        deviceId: selectedMicId,
        maxDurationMs: maxMs,
        onAutoStop: (payloadPromise) => {
          captureRef.current = null;
          void handleAudioPayload(payloadPromise);
        },
        onError: (err) => {
          captureRef.current = null;
          setVoiceError(err.message);
          setVoicePhase("failed");
        },
      });
      captureRef.current = session;
      setVoiceSessionActive(true);
      setVoicePhase("listening");
    } catch (err) {
      setVoiceError(
        err instanceof Error ? err.message : "Microphone capture failed.",
      );
      setVoicePhase("failed");
    }
  }

  async function stopListeningAndTranscribe() {
    const session = captureRef.current;
    if (!session) return;
    captureRef.current = null;
    await handleAudioPayload(session.stop());
  }

  async function cancelVoiceFlow() {
    await stopAllVoiceHardware(true);
    if (isRunning && displayed?.command_id && window.yashna.cancelAssistant) {
      const res = await window.yashna
        .cancelAssistant(displayed.command_id)
        .catch(() => null);
      if (res) setLocalResult(res);
    }
    setVoiceSessionActive(false);
    setVoiceNote("");
    setVoiceError("");
  }

  function onMicPointerDown() {
    if (
      globalMicOff ||
      voicePhase === "listening" ||
      voicePhase === "processing" ||
      !assistantReady ||
      !voiceReady
    )
      return;
    startedByHoldRef.current = false;
    suppressClickRef.current = false;
    holdTimerRef.current = setTimeout(() => {
      holdTimerRef.current = null;
      startedByHoldRef.current = true;
      void beginListening();
    }, 260);
  }

  function onMicPointerUp() {
    if (holdTimerRef.current !== null) {
      clearTimeout(holdTimerRef.current);
      holdTimerRef.current = null;
    }
    if (startedByHoldRef.current) {
      startedByHoldRef.current = false;
      suppressClickRef.current = true;
      if (captureRef.current) {
        void stopListeningAndTranscribe();
      }
    }
  }

  function onMicClick() {
    if (suppressClickRef.current) {
      suppressClickRef.current = false;
      return;
    }
    if (voicePhase === "listening") {
      void stopListeningAndTranscribe();
    } else {
      void beginListening();
    }
  }

  async function refreshMics() {
    const devices = await listAudioInputDevices().catch(() => []);
    setMicDevices(devices);
  }

  async function approveActive() {
    if (
      !displayed?.command_id ||
      !displayed.proposal?.proposal_id ||
      !window.yashna.approveAssistant
    )
      return;
    const pid = displayed.proposal.proposal_id;
    setAssistantError("");
    setDecidingProposalId(pid);
    try {
      const res = await window.yashna.approveAssistant(
        displayed.command_id,
        pid,
      );
      setLocalResult(res);
      if (voiceSessionActive && window.yashna.getSpokenText) {
        const fmt = await window.yashna
          .getSpokenText(res.command_id)
          .catch(() => null);
        if (fmt?.spoken_text) {
          await speakText(fmt.spoken_text, {
            afterState: res.state === "COMPLETED" ? "standby" : "failed",
          });
        }
      }
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to approve action.",
      );
    } finally {
      setDecidingProposalId((cur) => (cur === pid ? null : cur));
    }
  }

  async function rejectActive() {
    if (
      !displayed?.command_id ||
      !displayed.proposal?.proposal_id ||
      !window.yashna.rejectAssistant
    )
      return;
    const pid = displayed.proposal.proposal_id;
    setAssistantError("");
    setDecidingProposalId(pid);
    try {
      const res = await window.yashna.rejectAssistant(
        displayed.command_id,
        pid,
      );
      setLocalResult(res);
      if (voiceSessionActive) {
        await speakText("Action rejected.", { afterState: "standby" });
      }
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to reject action.",
      );
    } finally {
      setDecidingProposalId((cur) => (cur === pid ? null : cur));
    }
  }

  async function cancelActive() {
    if (!displayed?.command_id || !window.yashna.cancelAssistant) return;
    setAssistantError("");
    try {
      const res = await window.yashna.cancelAssistant(displayed.command_id);
      setLocalResult(res);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to cancel command.",
      );
    }
  }

  async function resetConversation() {
    if (!window.yashna.resetAssistant) return;
    setAssistantError("");
    setVoiceError("");
    setVoiceNote("");
    setRecognizedTranscript("");
    setVoiceSessionActive(false);
    await stopSpeakingOnly().catch(() => {});
    setVoicePhase("standby");
    try {
      await window.yashna.resetAssistant();
      setInstruction("");
      setLocalResult(null);
    } catch (err) {
      setAssistantError(
        err instanceof Error ? err.message : "Unable to reset conversation.",
      );
    }
  }

  const out =
    displayed?.output && typeof displayed.output === "object"
      ? (displayed.output as Record<string, unknown>)
      : null;

  const usesModel =
    displayed?.intent_source === "local_model" ||
    out?.summary_source === "local_model" ||
    Boolean(displayed?.model_name);

  const showVoiceCancel =
    voicePhase === "wake_detected" ||
    voicePhase === "listening" ||
    voicePhase === "processing" ||
    voicePhase === "awaiting_confirm" ||
    voicePhase === "awaiting_clarification" ||
    voicePhase === "speaking";

  return (
    <section aria-label="Assistant">
      <h2>Assistant</h2>
      <p className="assistant-status">
        {assistantReady
          ? localModel?.enabled
            ? `Authenticated channel ready · Local AI (${localModel.modelName || localModel.provider})`
            : "Authenticated channel ready · Deterministic mode"
          : backend === "Online"
            ? "Connecting channel…"
            : `Backend ${backend.toLowerCase()}`}
      </p>
      <div className="voice-panel" aria-label="Voice controls">
        <p className="voice-state">
          Voice: <strong>{voiceDisplayState}</strong>
          {activeVoiceStatus?.model_name
            ? ` · ${activeVoiceStatus.model_name}`
            : ""}
        </p>
        <div className="voice-actions">
          <button
            type="button"
            className="voice-mic-btn"
            aria-label="Push to talk"
            aria-pressed={voicePhase === "listening"}
            disabled={
              globalMicOff ||
              !assistantReady ||
              !voiceReady ||
              activeVoiceStatus?.enabled === false ||
              voicePhase === "processing" ||
              submitting
            }
            onPointerDown={onMicPointerDown}
            onPointerUp={onMicPointerUp}
            onClick={onMicClick}
          >
            {voicePhase === "listening"
              ? "Stop & transcribe"
              : voicePhase === "processing"
                ? "Transcribing…"
                : "Push to talk"}
          </button>
          {showVoiceCancel && (
            <button
              type="button"
              aria-label="Cancel voice"
              onClick={() => void cancelVoiceFlow()}
            >
              Cancel voice
            </button>
          )}
          {voicePhase === "speaking" && (
            <button
              type="button"
              aria-label="Stop speaking"
              onClick={() => void stopSpeakingOnly()}
            >
              Stop speaking
            </button>
          )}
          <button
            type="button"
            aria-label="Mute speech output"
            aria-pressed={ttsMuted}
            disabled={!voiceReady}
            onClick={() => {
              const nextMuted = !ttsMuted;
              setTtsMuted(nextMuted);
              if (nextMuted) void stopSpeakingOnly();
              void updateSettings({ tts_muted: nextMuted }).catch(() => {});
            }}
          >
            {ttsMuted ? "Unmute" : "Mute"}
          </button>
        </div>
        <label className="voice-review-toggle">
          <input
            type="checkbox"
            checked={wakeChecked}
            disabled={
              globalMicOff ||
              !assistantReady ||
              !voiceReady ||
              activeVoiceStatus?.wake_word_cached === false
            }
            onChange={(e) => setWakeWordOptIn(e.target.checked)}
          />
          <span>Wake word (&ldquo;Hey Yashna&rdquo;)</span>
        </label>
        <label className="voice-review-toggle">
          <input
            type="checkbox"
            checked={reviewBeforeRun}
            onChange={(e) => setReviewBeforeRun(e.target.checked)}
          />
          <span>Review transcript before running</span>
        </label>
        <details className="voice-settings" onToggle={() => void refreshMics()}>
          <summary>Voice settings</summary>
          <div className="voice-settings-grid">
            <label>
              <span>Mode</span>
              <select
                aria-label="Voice activation mode"
                value={pushToTalkOnly ? "ptt" : "wake"}
                disabled={globalMicOff || !voiceReady}
                onChange={(e) => setWakeWordOptIn(e.target.value !== "ptt")}
              >
                <option value="ptt">Push-to-talk only</option>
                <option
                  value="wake"
                  disabled={activeVoiceStatus?.wake_word_cached === false}
                >
                  Hey Yashna wake + PTT
                </option>
              </select>
            </label>
            <label>
              <span>Microphone</span>
              <select
                aria-label="Microphone device"
                value={selectedMicId}
                onChange={(e) => setSelectedMicId(e.target.value)}
              >
                <option value="default">Default Microphone</option>
                {micDevices
                  .filter((d) => d.deviceId !== "default")
                  .map((d) => (
                    <option key={d.deviceId} value={d.deviceId}>
                      {d.label}
                    </option>
                  ))}
              </select>
            </label>
            <label>
              <span>Voice</span>
              <select
                aria-label="TTS voice"
                value={ttsVoice}
                disabled={!voiceReady}
                onChange={(e) => {
                  const nextVoice = e.target.value;
                  setTtsVoice(nextVoice);
                  void updateSettings({ tts_voice: nextVoice }).catch((err) =>
                    setVoiceError(
                      err instanceof Error
                        ? err.message
                        : "Unable to change voice.",
                    ),
                  );
                }}
              >
                {(activeVoiceStatus?.tts_available_voices ?? []).length ===
                0 ? (
                  <option value={ttsVoice}>{ttsVoice}</option>
                ) : (
                  (activeVoiceStatus?.tts_available_voices ?? []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))
                )}
              </select>
            </label>
            <label>
              <span>Speech rate ({ttsRate.toFixed(1)}x)</span>
              <input
                type="range"
                aria-label="Speech rate"
                min={0.6}
                max={1.6}
                step={0.1}
                value={ttsRate}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setTtsRate(v);
                  void updateSettings({ tts_rate: v }).catch(() => {});
                }}
              />
            </label>
            <label>
              <span>Volume ({Math.round(ttsVolume * 100)}%)</span>
              <input
                type="range"
                aria-label="Speech volume"
                min={0}
                max={1}
                step={0.05}
                value={ttsVolume}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setTtsVolume(v);
                  speakerRef.current?.setVolume(v);
                  void updateSettings({ tts_volume: v }).catch(() => {});
                }}
              />
            </label>
          </div>
        </details>
        {recognizedTranscript && (
          <p className="voice-transcript" aria-live="polite">
            Transcript: <span>{recognizedTranscript}</span>
          </p>
        )}
        {voiceNote && <p className="voice-note">{voiceNote}</p>}
        {activeVoiceStatus &&
          !activeVoiceStatus.enabled &&
          activeVoiceStatus.last_error && (
            <p className="assistant-error" data-voice-error="true">
              {activeVoiceStatus.last_error}
            </p>
          )}
        {voiceError && (
          <p className="assistant-error" data-voice-error="true">
            {voiceError}
          </p>
        )}
      </div>
      {window.yashna.setWhatsAppEnabled && (
        <details className="whatsapp-settings">
          <summary>
            WhatsApp Web ({whatsapp?.enabled ? "Enabled" : "Disabled"}
            {whatsapp?.enabled && whatsapp.session_readiness
              ? ` · ${whatsapp.session_readiness.replaceAll("_", " ")}`
              : ""}
            )
          </summary>
          <div className="whatsapp-settings-body">
            <label className="voice-review-toggle">
              <input
                type="checkbox"
                aria-label="Enable WhatsApp integration"
                checked={waEnabledLocal}
                disabled={!assistantReady || waBusy}
                onChange={(e) => {
                  const want = e.target.checked;
                  setWaEnabledLocal(want);
                  setWaBusy(true);
                  setAssistantError("");
                  void window.yashna.setWhatsAppEnabled!(want)
                    .catch((err) => {
                      setWaEnabledLocal(!want);
                      setAssistantError(
                        err instanceof Error
                          ? err.message
                          : "Unable to update WhatsApp integration setting.",
                      );
                    })
                    .finally(() => setWaBusy(false));
                }}
              />
              <span>Enable WhatsApp messaging (opt-in)</span>
            </label>
            <div className="whatsapp-status-row">
              <span
                className="whatsapp-badge"
                data-ready={String(
                  Boolean(whatsapp?.enabled && whatsapp?.open_tab_id),
                )}
                data-env={whatsapp?.open_environment ?? "none"}
                data-whatsapp-readiness={
                  whatsapp?.session_readiness ?? "disabled"
                }
              >
                {!whatsapp?.enabled
                  ? "Integration disabled"
                  : whatsapp.open_environment === "local_acceptance_fixture"
                    ? "Test Fixture tab open"
                    : whatsapp.open_tab_id
                      ? "WhatsApp Web tab open"
                      : "WhatsApp not open"}
              </span>
              <div className="assistant-actions">
                {window.yashna.openWhatsApp && (
                  <button
                    type="button"
                    disabled={waBusy}
                    onClick={() => {
                      setWaBusy(true);
                      void window.yashna.openWhatsApp!()
                        .catch((err) =>
                          setAssistantError(
                            err instanceof Error
                              ? err.message
                              : "Could not open WhatsApp.",
                          ),
                        )
                        .finally(() => setWaBusy(false));
                    }}
                  >
                    Open WhatsApp
                  </button>
                )}
                {window.yashna.clearWhatsAppContext && (
                  <button
                    type="button"
                    disabled={!assistantReady || waBusy}
                    onClick={() => {
                      setWaBusy(true);
                      void window.yashna.clearWhatsAppContext!()
                        .then(() => setLocalResult(null))
                        .catch(() => {})
                        .finally(() => setWaBusy(false));
                    }}
                  >
                    Clear context
                  </button>
                )}
              </div>
            </div>
          </div>
        </details>
      )}
      <form className="assistant-form" onSubmit={runCommand}>
        <input
          aria-label="Assistant command"
          placeholder="Ask or command e.g. Open example.org"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
        />
        <div className="assistant-actions">
          <button
            type="submit"
            disabled={!assistantReady || isRunning || !instruction.trim()}
          >
            Run
          </button>
          {isRunning && displayed?.command_id && (
            <button type="button" onClick={cancelActive}>
              Cancel
            </button>
          )}
          {!isRunning && window.yashna.resetAssistant && (
            <button type="button" onClick={resetConversation}>
              Reset
            </button>
          )}
          {window.yashna.emergencyStopAssistant && (
            <button
              type="button"
              className="assistant-emergency"
              disabled={!assistantReady}
              onClick={async () => {
                setAssistantError("");
                try {
                  await stopAllVoiceHardware?.(true);
                  const stopped =
                    await window.yashna.emergencyStopAssistant?.();
                  if (stopped) {
                    setLocalResult((prev) =>
                      prev && !TERMINAL_STATES.has(prev.state)
                        ? {
                            ...prev,
                            state: "CANCELLED",
                            outcome_status: "cancelled",
                            proposal: null,
                            error: {
                              code: "CANCELLED",
                              message: "Halted by emergency stop.",
                            },
                          }
                        : prev,
                    );
                    if (
                      stopped.stopped_command_ids.length > 0 ||
                      stopped.uncertain_command_ids.length > 0
                    ) {
                      setAssistantError(
                        `Emergency stop halted ${stopped.stopped_command_ids.length} active command(s).`,
                      );
                    }
                  }
                } catch (err) {
                  setAssistantError(
                    err instanceof Error
                      ? err.message
                      : "Emergency stop failed.",
                  );
                }
              }}
            >
              Emergency stop
            </button>
          )}
        </div>
      </form>
      {assistantError && (
        <p className="assistant-error" data-assistant-error="true">
          {assistantError}
        </p>
      )}
      {displayed && (
        <div className="assistant-result" aria-live="polite">
          <p className="assistant-meta">
            State: <strong>{displayed.state}</strong>
            {displayed.capability ? ` · ${displayed.capability}` : ""}
            {displayed.dispatch_stage
              ? ` · Stage: ${displayed.dispatch_stage}`
              : ""}
            {typeof displayed.duration_ms === "number"
              ? ` · ${displayed.duration_ms} ms`
              : ""}
          </p>
          {displayed.state === "UNCERTAIN" && (
            <p className="assistant-uncertain" role="status">
              Outcome uncertain — stopped safely without retrying side-effecting
              operations.
            </p>
          )}
          {displayed.metrics && (
            <p className="assistant-metrics">
              Timing (ms): inspect {displayed.metrics.inspect_latency_ms} ·
              resolve {displayed.metrics.resolution_latency_ms} · plan{" "}
              {displayed.metrics.planning_latency_ms} · exec{" "}
              {displayed.metrics.execution_latency_ms} · verify{" "}
              {displayed.metrics.verification_latency_ms} · total{" "}
              {displayed.metrics.total_latency_ms}
            </p>
          )}
          {displayed.intent_source && (
            <p className="assistant-source">
              {usesModel
                ? `Source: Local model (${displayed.model_name || String(out?.model_name || "ollama")})`
                : "Source: Deterministic fast path"}
            </p>
          )}
          {displayed.interpretation && (
            <p className="assistant-interpretation">
              Plan: {displayed.interpretation}
            </p>
          )}
          {Array.isArray(displayed.memory_context_used) &&
            displayed.memory_context_used.length > 0 && (
              <p className="memory-context-banner" data-memory-context="true">
                Saved context used (untrusted):{" "}
                {displayed.memory_context_used
                  .map((m) => m.summary)
                  .join(" · ")}
              </p>
            )}
          {awaitingApproval && displayed.proposal && (
            <div
              className={
                displayed.message_proposal
                  ? "assistant-proposal assistant-message-proposal"
                  : displayed.memory_proposal
                    ? "assistant-proposal assistant-memory-proposal"
                    : "assistant-proposal"
              }
              aria-label="Action proposal"
            >
              {displayed.message_proposal ? (
                <>
                  <h3>Confirm external WhatsApp message</h3>
                  <p>
                    <span
                      className="whatsapp-badge"
                      data-env={displayed.message_proposal.environment_mode}
                    >
                      {displayed.message_proposal.environment_mode ===
                      "local_acceptance_fixture"
                        ? "LOCAL TEST FIXTURE"
                        : "Live WhatsApp Web"}
                    </span>
                  </p>
                  <p>
                    <strong>Recipient:</strong>{" "}
                    <span>
                      {displayed.message_proposal.verified_recipient_name}
                    </span>{" "}
                    (Individual chat ·{" "}
                    <code>{displayed.message_proposal.verified_chat_id}</code>)
                  </p>
                  <div>
                    <strong>Message:</strong>
                    <blockquote
                      className="whatsapp-exact-box"
                      data-whatsapp-exact-message="true"
                    >
                      {displayed.message_proposal.exact_message_text}
                    </blockquote>
                  </div>
                  <p className="assistant-proposal-meta">
                    Single-use · doc rev{" "}
                    {displayed.message_proposal.document_revision}
                    {displayed.message_proposal.replace_draft
                      ? " · Replaces existing draft"
                      : ""}
                    {" · "}External communication
                  </p>
                </>
              ) : displayed.memory_proposal ? (
                <>
                  <h3>Confirm personal memory</h3>
                  <p>
                    <span className="memory-badge" data-confirmed="true">
                      {displayed.memory_proposal.operation.toUpperCase()}
                    </span>{" "}
                    <span className="memory-badge">
                      {displayed.memory_proposal.category}
                    </span>
                  </p>
                  <p>
                    <strong>Summary:</strong>{" "}
                    <span>{displayed.memory_proposal.summary}</span>
                  </p>
                  {displayed.memory_proposal.value &&
                    displayed.memory_proposal.value !==
                      displayed.memory_proposal.summary && (
                      <p>
                        <strong>Value:</strong>{" "}
                        <span>{displayed.memory_proposal.value}</span>
                      </p>
                    )}
                  {displayed.memory_proposal.conflict_detected && (
                    <p className="memory-conflict-note">
                      Replaces existing saved preference upon confirmation
                      {displayed.memory_proposal.expected_revision
                        ? ` (rev ${displayed.memory_proposal.expected_revision})`
                        : ""}
                      .
                    </p>
                  )}
                  <p className="assistant-proposal-meta">
                    Single-use · {displayed.memory_proposal.provenance} ·
                    consent gen {displayed.memory_proposal.consent_generation}
                  </p>
                </>
              ) : (
                <>
                  <h3>Confirm browser action</h3>
                  <p>
                    <strong>Action:</strong> {displayed.proposal.action_label} (
                    {displayed.proposal.capability})
                  </p>
                  <p>
                    <strong>Target tab:</strong>{" "}
                    {displayed.proposal.target_tab_title ||
                      displayed.proposal.target_tab_id}
                  </p>
                  <p>
                    <strong>Destination:</strong>{" "}
                    {displayed.proposal.destination}
                  </p>
                  <p>
                    <strong>Expected effect:</strong>{" "}
                    {displayed.proposal.expected_effect}
                  </p>
                  {Array.isArray(displayed.proposal.approved_steps) &&
                    displayed.proposal.approved_steps.length > 0 && (
                      <ol className="assistant-steps-detail">
                        {displayed.proposal.approved_steps.map((s) => (
                          <li key={s.step_id}>
                            <code>{s.capability}</code>
                            {s.target_element_id
                              ? ` [${s.target_element_id}]`
                              : ""}
                            {s.verification_method
                              ? ` · verify: ${s.verification_method}`
                              : ""}
                          </li>
                        ))}
                      </ol>
                    )}
                  <p className="assistant-proposal-meta">
                    Single-use · rev {displayed.proposal.document_revision}
                  </p>
                </>
              )}
              <div className="assistant-actions">
                <button
                  type="button"
                  disabled={deciding}
                  onClick={approveActive}
                >
                  {displayed.message_proposal ? "Approve & Send" : "Approve"}
                </button>
                <button
                  type="button"
                  disabled={deciding}
                  onClick={rejectActive}
                >
                  Reject
                </button>
              </div>
            </div>
          )}
          {Array.isArray(displayed.steps) && displayed.steps.length > 0 && (
            <ul className="assistant-steps" aria-label="Plan steps">
              {displayed.steps.map((step) => (
                <li key={step.step_id}>
                  <span>{step.step_id}</span> · <span>{step.capability}</span> ·{" "}
                  <strong>{step.state}</strong>
                  {typeof step.duration_ms === "number"
                    ? ` (${step.duration_ms} ms)`
                    : ""}
                </li>
              ))}
            </ul>
          )}
          {out && <AssistantOutputView output={out} />}
          {displayed.error && (
            <p className="assistant-error" data-assistant-error="true">
              {displayed.error.message}
            </p>
          )}
          {displayed.clarification && (
            <p className="assistant-clarification">
              Clarification: {displayed.clarification}
            </p>
          )}
        </div>
      )}
      <TasksPanel
        tabId={tabId}
        tabUrl={tabUrl}
        assistantReady={assistantReady}
        activeCommandId={displayed?.command_id ?? null}
        tasks={tasks}
        workflows={workflows}
        schedules={schedules}
        runtimeMetrics={runtimeMetrics}
        taskPrefs={taskPrefs}
        onReportError={setAssistantError}
      />
      {!isPrivate && window.yashna.memoryConfigureConsent && (
        <MemoryCenterPanel
          consent={memoryConsent ?? null}
          records={memoryRecords ?? []}
          storedCount={memoryStoredCount ?? 0}
          onReportError={setAssistantError}
        />
      )}
    </section>
  );
}
function AssistantOutputView({ output }: { output: Record<string, unknown> }) {
  const stepOutputs =
    output.step_outputs && typeof output.step_outputs === "object"
      ? Object.values(
          output.step_outputs as Record<string, Record<string, unknown>>,
        )
      : [output];

  return (
    <div className="assistant-output">
      {stepOutputs.map((item, idx) => {
        if (!item || typeof item !== "object") return null;
        return (
          <div key={idx} className="assistant-output-block">
            {"action" in item &&
              (item.action === "reset" ||
                item.action === "cancel" ||
                item.action === "list_tasks" ||
                item.action === "pause" ||
                item.action === "resume" ||
                item.action === "memory_consent") &&
              "message" in item && (
                <div>
                  <p>
                    {item.action === "reset"
                      ? "Session:"
                      : item.action === "memory_consent"
                        ? "Personal memory:"
                        : "Task:"}{" "}
                    <span>{String(item.message ?? "")}</span>
                  </p>
                  {Array.isArray(item.tasks) && item.tasks.length > 0 && (
                    <ul>
                      {(item.tasks as Array<Record<string, unknown>>)
                        .slice(0, 6)
                        .map((tk, i) => (
                          <li key={i}>
                            <code>
                              {String(tk.task_id || tk.command_id || "")}
                            </code>{" "}
                            · {String(tk.state || "")} (
                            {String(tk.execution_mode || "fg")})
                          </li>
                        ))}
                    </ul>
                  )}
                </div>
              )}
            {"verified" in item && "verified_recipient_name" in item && (
              <div>
                <p>
                  WhatsApp send to{" "}
                  <strong>{String(item.verified_recipient_name || "")}</strong>:{" "}
                  <span>
                    {item.message_observed
                      ? `Observed (${String(item.delivery_status || "not_exposed").replaceAll("_", " ")})`
                      : item.uncertain
                        ? "Uncertain outcome — no retry"
                        : "Not observed"}
                  </span>
                </p>
                {Boolean(item.observed_detail) && (
                  <p>{String(item.observed_detail)}</p>
                )}
              </div>
            )}
            {"login_state" in item && "environment_mode" in item && (
              <div>
                <p>
                  WhatsApp session ({String(item.environment_mode)}):{" "}
                  <strong>{String(item.page_state || "")}</strong> · login:{" "}
                  {String(item.login_state || "unknown")}
                </p>
                {Boolean(item.observed_detail) && (
                  <p>{String(item.observed_detail)}</p>
                )}
              </div>
            )}
            {"verified" in item && "sanitized_final_url" in item && (
              <div>
                <p>
                  Verified ({String(item.action ?? "action")}):{" "}
                  <span>
                    {String(item.sanitized_final_url || "(Blank page)")}
                  </span>
                </p>
                <p>
                  Title (untrusted):{" "}
                  <span>{String(item.title || "(Untitled)")}</span>
                </p>
                {Boolean(item.redirected) && (
                  <p>
                    Note: Destination redirected to a verified HTTP(S) page.
                  </p>
                )}
              </div>
            )}
            {"verified" in item && "target_tab_id" in item && (
              <div>
                <p>
                  Switched to tab:{" "}
                  <span>
                    {String(item.target_title || item.target_tab_id || "")}
                  </span>
                </p>
                <p>
                  URL (untrusted):{" "}
                  <span>{String(item.sanitized_url || "(Blank tab)")}</span>
                </p>
              </div>
            )}
            {"title" in item &&
              !("summary" in item) &&
              !("loading" in item) &&
              !("text" in item) &&
              !("verified" in item) && (
                <p>
                  Page title (untrusted):{" "}
                  <span>
                    {item.is_blank
                      ? "(Blank page — no title)"
                      : String(item.title ?? "")}
                  </span>
                </p>
              )}
            {"sanitized_url" in item &&
              !("text" in item) &&
              !("summary" in item) &&
              !("loading" in item) &&
              !("verified" in item) && (
                <p>
                  URL (untrusted):{" "}
                  <span>
                    {item.is_blank
                      ? "(Blank tab)"
                      : String(item.sanitized_url ?? "")}
                  </span>
                </p>
              )}
            {"text" in item && (
              <p>
                Visible text ({String(item.char_count ?? 0)} chars, untrusted):{" "}
                <span>{String(item.text || "(Empty page)")}</span>
              </p>
            )}
            {"loading" in item && (
              <p>
                Metadata (untrusted):{" "}
                <span>
                  {String(item.title || "(Untitled)")} ·{" "}
                  {String(item.sanitized_url || "(Blank)")} ·{" "}
                  {item.loading ? "loading" : "idle"} · back:{" "}
                  {item.can_go_back ? "yes" : "no"} · forward:{" "}
                  {item.can_go_forward ? "yes" : "no"}
                </span>
              </p>
            )}
            {"headings" in item && Array.isArray(item.headings) && (
              <div>
                <p>Headings ({item.headings.length}, untrusted):</p>
                <ul>
                  {(item.headings as { level?: number; text?: string }[])
                    .slice(0, 8)
                    .map((h, i) => (
                      <li key={i}>
                        H{h.level}: {h.text}
                      </li>
                    ))}
                </ul>
              </div>
            )}
            {"links" in item && Array.isArray(item.links) && (
              <div>
                <p>Links ({item.links.length}, untrusted):</p>
                <ul>
                  {(item.links as { text?: string; sanitized_url?: string }[])
                    .slice(0, 8)
                    .map((l, i) => (
                      <li key={i}>
                        {l.text || "(Link)"} → {l.sanitized_url}
                      </li>
                    ))}
                </ul>
              </div>
            )}
            {"summary" in item && (
              <div>
                <p>
                  Summary ({String(item.summary_source || "deterministic")},
                  untrusted): <span>{String(item.summary ?? "")}</span>
                </p>
                {Array.isArray(item.key_points) &&
                  item.key_points.length > 0 && (
                    <ul>
                      {(item.key_points as string[]).map((pt, i) => (
                        <li key={i}>{pt}</li>
                      ))}
                    </ul>
                  )}
              </div>
            )}
            {"elements" in item && Array.isArray(item.elements) && (
              <div>
                <p>
                  Inspected elements ({item.elements.length}, rev{" "}
                  {String(item.document_revision ?? item.doc_revision ?? 0)},
                  untrusted):
                </p>
                <ul>
                  {(
                    item.elements as {
                      element_id?: string;
                      role?: string;
                      accessible_name?: string;
                      enabled?: boolean;
                      sensitive?: boolean;
                    }[]
                  )
                    .slice(0, 12)
                    .map((el, i) => (
                      <li key={i}>
                        <code>{el.element_id}</code> · {el.role}:{" "}
                        {el.accessible_name || "(unlabeled)"}
                        {!el.enabled ? " [disabled]" : ""}
                        {el.sensitive ? " [sensitive-blocked]" : ""}
                      </li>
                    ))}
                </ul>
              </div>
            )}
            {"waited_ms" in item && "found" in item && (
              <p>
                Wait condition ({String(item.query || "condition")}):{" "}
                <span>
                  {item.found ? "Satisfied" : "Not met"} (
                  {String(item.waited_ms ?? 0)} ms
                  {item.matched_label ? ` · ${String(item.matched_label)}` : ""}
                  )
                </span>
              </p>
            )}
            {"verified" in item &&
              "element_role" in item &&
              "action" in item && (
                <div>
                  <p>
                    Verified ({String(item.action)}):{" "}
                    <span>{String(item.element_name || "viewport")}</span>
                  </p>
                  {typeof item.value_preview === "string" &&
                    item.value_preview.length > 0 && (
                      <p>
                        Value: <span>{item.value_preview}</span>
                      </p>
                    )}
                  {typeof item.checked === "boolean" && (
                    <p>
                      Checked: <span>{item.checked ? "yes" : "no"}</span>
                    </p>
                  )}
                  {typeof item.selected_option === "string" &&
                    item.selected_option.length > 0 && (
                      <p>
                        Selected: <span>{item.selected_option}</span>
                      </p>
                    )}
                  {typeof item.observed_detail === "string" &&
                    item.observed_detail.length > 0 && (
                      <p>
                        Outcome: <span>{item.observed_detail}</span>
                      </p>
                    )}
                  {typeof item.post_text_preview === "string" &&
                    item.post_text_preview.length > 0 && (
                      <p>
                        Page state: <span>{item.post_text_preview}</span>
                      </p>
                    )}
                </div>
              )}
            {item.source === "personal_memory" &&
              Array.isArray(item.records) && (
                <div>
                  <p>
                    <strong>Saved personal memories:</strong>{" "}
                    <span>{String(item.summary || "")}</span>
                  </p>
                  {item.records.length > 0 && (
                    <ul>
                      {(
                        item.records as Array<{
                          memory_id?: string;
                          category?: string;
                          summary?: string;
                        }>
                      )
                        .slice(0, 8)
                        .map((m, i) => (
                          <li key={m.memory_id || i}>
                            [{String(m.category || "memory")}]{" "}
                            {String(m.summary || "")}
                          </li>
                        ))}
                    </ul>
                  )}
                </div>
              )}
            {item.source === "personal_memory" && Array.isArray(item.items) && (
              <div>
                <p>
                  <strong>Memory search:</strong>{" "}
                  <span>{String(item.summary || "")}</span>
                </p>
              </div>
            )}
            {item.source === "personal_memory" &&
              "operation" in item &&
              !("records" in item) && (
                <div>
                  <p>
                    <strong>Memory:</strong>{" "}
                    <span>{String(item.summary || "")}</span>
                  </p>
                </div>
              )}
          </div>
        );
      })}
    </div>
  );
}
function TasksPanel({
  tabId,
  tabUrl,
  assistantReady,
  activeCommandId,
  tasks,
  workflows,
  schedules,
  runtimeMetrics,
  taskPrefs,
  onReportError,
}: {
  tabId: string;
  tabUrl: string;
  assistantReady: boolean;
  activeCommandId: string | null;
  tasks: AssistantCommandResult[];
  workflows: WorkflowSummarySnapshot[];
  schedules: ScheduleSummarySnapshot[];
  runtimeMetrics: RuntimeMetricsSnapshot | null;
  taskPrefs: TaskPersistencePrefsSnapshot | null;
  onReportError: (msg: string) => void;
}) {
  const [filter, setFilter] = useState<
    "all" | "active" | "background" | "scheduled" | "history"
  >("all");
  const [wfId, setWfId] = useState("local_portal_catalog_read_v1");
  const [wfQuery, setWfQuery] = useState("laptop");
  const [wfCategory, setWfCategory] = useState("Electronics");
  const [wfBgTab, setWfBgTab] = useState(true);
  const [wfTargetUrl, setWfTargetUrl] = useState("");
  const [schedName, setSchedName] = useState("Local portal check");
  const [schedInterval, setSchedInterval] = useState(60);
  const [schedKind, setSchedKind] = useState<"interval" | "daily" | "once">(
    "interval",
  );
  const [schedDaily, setSchedDaily] = useState("09:00");
  const [schedPolicy, setSchedPolicy] = useState<"skip" | "run_once">("skip");
  const [schedBgTab, setSchedBgTab] = useState(false);
  const [retentionDays, setRetentionDays] = useState(
    taskPrefs?.retentionDays ?? 7,
  );
  const [persistEnabled, setPersistEnabled] = useState(
    taskPrefs?.enabled ?? false,
  );

  useEffect(() => {
    if (taskPrefs) {
      setRetentionDays(taskPrefs.retentionDays);
      setPersistEnabled(taskPrefs.enabled);
    }
  }, [taskPrefs]);

  const recoveredTasks = tasks.filter((t) => t.state === "INTERRUPTED");
  const uncertainTasks = tasks.filter((t) => t.state === "UNCERTAIN");
  const activeCount = tasks.filter((t) => !TERMINAL_STATES.has(t.state)).length;
  const queuedCount = tasks.filter((t) => t.state === "QUEUED").length;
  const bgCount = tasks.filter((t) => t.execution_mode === "background").length;
  const awaitingCount = tasks.filter(
    (t) => t.state === "AWAITING_APPROVAL",
  ).length;

  const filteredTasks = tasks.filter((t) => {
    if (filter === "active") return !TERMINAL_STATES.has(t.state);
    if (filter === "background") return t.execution_mode === "background";
    if (filter === "scheduled") return Boolean(t.schedule_id);
    if (filter === "history") return TERMINAL_STATES.has(t.state);
    return true;
  });

  const currentOrigin = (() => {
    try {
      return tabUrl && tabUrl.startsWith("http")
        ? new URL(tabUrl).origin
        : "http://127.0.0.1";
    } catch {
      return "http://127.0.0.1";
    }
  })();

  const runAction = async (work: () => Promise<unknown>) => {
    onReportError("");
    try {
      await work();
    } catch (err) {
      onReportError(
        err instanceof Error ? err.message : "Task operation failed.",
      );
    }
  };

  return (
    <section className="tasks-panel" aria-label="Tasks & Schedules">
      <div className="tasks-header">
        <strong>Tasks &amp; Schedules</strong>
        <span className="tasks-counts">
          Active {activeCount} · Queued {queuedCount} · BG {bgCount} · Sched{" "}
          {schedules.length}
          {awaitingCount > 0 ? ` · Approval ${awaitingCount}` : ""}
          {runtimeMetrics
            ? ` · ${runtimeMetrics.process_rss_mb.toFixed(0)} MB`
            : ""}
        </span>
      </div>

      {recoveredTasks.length > 0 && (
        <div className="tasks-recovery" role="status">
          <p>
            <strong>
              Recovered {recoveredTasks.length} interrupted task(s)
            </strong>{" "}
            — confirm target inspection before resuming:
          </p>
          {recoveredTasks.map((t) => {
            const tid = String(t.task_id || t.command_id);
            return (
              <div key={tid} className="task-row">
                <span>
                  {t.interpretation || tid} ({t.state})
                </span>
                <div className="task-row-actions">
                  {t.recoverable && window.yashna.recoverTask && (
                    <button
                      type="button"
                      disabled={!assistantReady}
                      onClick={() =>
                        void runAction(() =>
                          window.yashna.recoverTask!(tid, tabId),
                        )
                      }
                    >
                      Restore &amp; Re-inspect
                    </button>
                  )}
                  {window.yashna.deleteTask && (
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(() => window.yashna.deleteTask!(tid))
                      }
                    >
                      Dismiss
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {uncertainTasks.length > 0 && (
        <p className="assistant-uncertain" role="status">
          {uncertainTasks.length} task(s) stopped with UNCERTAIN outcome —
          automatic retry disabled; inspect webpage manually.
        </p>
      )}

      <div className="tasks-filters" role="tablist" aria-label="Task filters">
        {(
          [
            ["all", "All"],
            ["active", "Active"],
            ["background", "Background"],
            ["scheduled", "Scheduled"],
            ["history", "History"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={filter === key}
            onClick={() => setFilter(key)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="tasks-list">
        {filteredTasks.length === 0 ? (
          <p className="tasks-empty">No matching tasks.</p>
        ) : (
          filteredTasks.slice(0, 12).map((t) => {
            const tid = String(t.task_id || t.command_id);
            const stepsTotal = Array.isArray(t.steps) ? t.steps.length : 0;
            const stepsDone = Array.isArray(t.completed_step_ids)
              ? t.completed_step_ids.length
              : 0;
            const isTerminal = TERMINAL_STATES.has(t.state);
            const isPaused = t.state === "PAUSED";
            const outRecord =
              t.output && typeof t.output === "object"
                ? (t.output as Record<string, unknown>)
                : null;
            const outSnippet =
              (outRecord && typeof outRecord.summary === "string"
                ? outRecord.summary
                : outRecord && typeof outRecord.title === "string"
                  ? outRecord.title
                  : outRecord && typeof outRecord.message === "string"
                    ? outRecord.message
                    : "") || "";
            return (
              <div key={tid} className="task-card" data-task-id={tid}>
                <div className="task-card-top">
                  <span className="task-title">
                    {t.interpretation || t.workflow_id || tid}
                  </span>
                  <span className="task-badge">
                    {t.execution_mode === "background" ? "BG" : "FG"} ·{" "}
                    <strong>{t.state}</strong>
                  </span>
                </div>
                <div className="task-card-meta">
                  <span>
                    {stepsTotal > 0 ? `Steps ${stepsDone}/${stepsTotal}` : tid}
                    {typeof t.duration_ms === "number"
                      ? ` · ${t.duration_ms} ms`
                      : ""}
                  </span>
                </div>
                {outSnippet && (
                  <p className="task-snippet">{outSnippet.slice(0, 140)}</p>
                )}
                {t.error?.message && (
                  <p className="task-snippet">{t.error.message}</p>
                )}
                <div className="task-row-actions">
                  {!isTerminal && !isPaused && window.yashna.pauseTask && (
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(() => window.yashna.pauseTask!(tid))
                      }
                    >
                      Pause
                    </button>
                  )}
                  {isPaused && window.yashna.resumeTask && (
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(() => window.yashna.resumeTask!(tid))
                      }
                    >
                      Resume
                    </button>
                  )}
                  {!isTerminal && window.yashna.cancelTask && (
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(() => window.yashna.cancelTask!(tid))
                      }
                    >
                      Cancel
                    </button>
                  )}
                  {t.state === "AWAITING_APPROVAL" &&
                    t.proposal &&
                    t.command_id !== activeCommandId &&
                    window.yashna.approveAssistant &&
                    window.yashna.rejectAssistant && (
                      <>
                        {t.message_proposal && (
                          <span className="task-msg-summary">
                            To:{" "}
                            <strong>
                              {t.message_proposal.verified_recipient_name}
                            </strong>{" "}
                            &mdash; &ldquo;
                            {t.message_proposal.exact_message_text}&rdquo;
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(() =>
                              window.yashna.approveAssistant!(
                                t.command_id,
                                t.proposal!.proposal_id,
                              ),
                            )
                          }
                        >
                          {t.message_proposal
                            ? "Approve & Send task"
                            : "Confirm task"}
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void runAction(() =>
                              window.yashna.rejectAssistant!(
                                t.command_id,
                                t.proposal!.proposal_id,
                              ),
                            )
                          }
                        >
                          Decline task
                        </button>
                      </>
                    )}
                  {isTerminal && window.yashna.deleteTask && (
                    <button
                      type="button"
                      onClick={() =>
                        void runAction(() => window.yashna.deleteTask!(tid))
                      }
                    >
                      Delete
                    </button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>

      <details className="tasks-section">
        <summary>Workflows ({workflows.length})</summary>
        <div className="tasks-form-grid">
          <label>
            Workflow
            <select
              aria-label="Workflow selection"
              value={wfId}
              onChange={(e) => setWfId(e.target.value)}
            >
              {workflows.map((wf) => (
                <option key={wf.workflow_id} value={wf.workflow_id}>
                  {wf.name} (v{wf.version})
                </option>
              ))}
            </select>
          </label>
          {wfId === "local_portal_catalog_search_v1" && (
            <>
              <label>
                Query
                <input
                  aria-label="Workflow query"
                  value={wfQuery}
                  onChange={(e) => setWfQuery(e.target.value)}
                />
              </label>
              <label>
                Category
                <input
                  aria-label="Workflow category"
                  value={wfCategory}
                  onChange={(e) => setWfCategory(e.target.value)}
                />
              </label>
            </>
          )}
          <label className="voice-check">
            <input
              type="checkbox"
              checked={wfBgTab}
              onChange={(e) => setWfBgTab(e.target.checked)}
            />
            Dedicated background tab
          </label>
          {wfBgTab && (
            <label>
              Target portal URL (optional)
              <input
                aria-label="Workflow target URL"
                placeholder="Uses active tab URL if blank"
                value={wfTargetUrl}
                onChange={(e) => setWfTargetUrl(e.target.value)}
              />
            </label>
          )}
          {window.yashna.runWorkflow && (
            <button
              type="button"
              disabled={!assistantReady}
              onClick={() =>
                void runAction(() =>
                  window.yashna.runWorkflow!({
                    workflow_id: wfId,
                    inputs:
                      wfId === "local_portal_catalog_search_v1"
                        ? { query: wfQuery, category: wfCategory }
                        : {},
                    authorized_tab_id: tabId,
                    execution_mode: "background",
                    task_owned_tab: wfBgTab,
                    target_url: wfBgTab
                      ? wfTargetUrl.trim() ||
                        (tabUrl.startsWith("http") ? tabUrl : undefined)
                      : undefined,
                    opt_in_confirmed: true,
                  }),
                )
              }
            >
              Run workflow
            </button>
          )}
        </div>
      </details>

      <details className="tasks-section">
        <summary>Schedules ({schedules.length}) · Active runtime only</summary>
        <div className="tasks-form-grid">
          <label>
            Name
            <input
              aria-label="Schedule name"
              value={schedName}
              onChange={(e) => setSchedName(e.target.value)}
            />
          </label>
          <label>
            Kind
            <select
              aria-label="Schedule kind"
              value={schedKind}
              onChange={(e) =>
                setSchedKind(e.target.value as "interval" | "daily" | "once")
              }
            >
              <option value="interval">Interval</option>
              <option value="daily">Daily</option>
              <option value="once">One-time</option>
            </select>
          </label>
          {schedKind === "interval" ? (
            <label>
              Every (sec)
              <input
                aria-label="Interval seconds"
                type="number"
                min={5}
                max={86400}
                value={schedInterval}
                onChange={(e) => setSchedInterval(Number(e.target.value) || 60)}
              />
            </label>
          ) : schedKind === "daily" ? (
            <label>
              Time (HH:MM)
              <input
                aria-label="Daily time"
                value={schedDaily}
                onChange={(e) => setSchedDaily(e.target.value)}
              />
            </label>
          ) : null}
          <label>
            Missed run
            <select
              aria-label="Missed run policy"
              value={schedPolicy}
              onChange={(e) =>
                setSchedPolicy(e.target.value as "skip" | "run_once")
              }
            >
              <option value="skip">Skip missed</option>
              <option value="run_once">Run once</option>
            </select>
          </label>
          <label className="voice-check">
            <input
              type="checkbox"
              checked={schedBgTab}
              onChange={(e) => setSchedBgTab(e.target.checked)}
            />
            Background tab
          </label>
          {window.yashna.createSchedule && (
            <button
              type="button"
              disabled={!assistantReady}
              onClick={() =>
                void runAction(() =>
                  window.yashna.createSchedule!({
                    name: schedName,
                    workflow_id: "local_portal_catalog_read_v1",
                    authorized_tab_id: tabId,
                    allowed_origin: currentOrigin,
                    schedule_kind: schedKind,
                    interval_seconds:
                      schedKind === "interval" ? schedInterval : undefined,
                    daily_time: schedKind === "daily" ? schedDaily : undefined,
                    run_at:
                      schedKind === "once"
                        ? new Date(Date.now() + 10000).toISOString()
                        : undefined,
                    missed_run_policy: schedPolicy,
                    enabled: true,
                    allocate_task_tab: schedBgTab,
                    target_url:
                      schedBgTab && tabUrl.startsWith("http")
                        ? tabUrl
                        : undefined,
                  }),
                )
              }
            >
              Create schedule
            </button>
          )}
        </div>
        {schedules.map((s) => (
          <div key={s.schedule_id} className="task-row">
            <span>
              {s.name} ({s.schedule_kind} · {s.last_status || "idle"} · runs{" "}
              {s.run_count ?? 0})
            </span>
            <div className="task-row-actions">
              {window.yashna.updateSchedule && (
                <button
                  type="button"
                  onClick={() =>
                    void runAction(() =>
                      window.yashna.updateSchedule!(s.schedule_id, {
                        enabled: !s.enabled,
                      }),
                    )
                  }
                >
                  {s.enabled ? "Disable" : "Enable"}
                </button>
              )}
              {window.yashna.deleteSchedule && (
                <button
                  type="button"
                  onClick={() =>
                    void runAction(() =>
                      window.yashna.deleteSchedule!(s.schedule_id),
                    )
                  }
                >
                  Remove
                </button>
              )}
            </div>
          </div>
        ))}
      </details>

      <details className="tasks-section">
        <summary>Checkpoint storage (encrypted opt-in)</summary>
        <div className="tasks-form-grid">
          <label className="voice-check">
            <input
              type="checkbox"
              checked={persistEnabled}
              onChange={(e) => {
                const next = e.target.checked;
                setPersistEnabled(next);
                void window.yashna.configureTaskPersistence!(
                  next,
                  retentionDays,
                ).catch((err) => {
                  setPersistEnabled(!next);
                  onReportError(
                    err instanceof Error
                      ? err.message
                      : "Unable to update checkpoint setting.",
                  );
                });
              }}
            />
            Persist sanitized task checkpoints locally
          </label>
          <label>
            Retention (days)
            <input
              aria-label="Checkpoint retention days"
              type="number"
              min={1}
              max={90}
              value={retentionDays}
              onChange={(e) => {
                const days = Math.max(
                  1,
                  Math.min(90, Number(e.target.value) || 7),
                );
                setRetentionDays(days);
                if (persistEnabled) {
                  void runAction(() =>
                    window.yashna.configureTaskPersistence!(true, days),
                  );
                }
              }}
            />
          </label>
          {window.yashna.clearTaskCheckpoints && (
            <button
              type="button"
              onClick={() =>
                void runAction(() => window.yashna.clearTaskCheckpoints!())
              }
            >
              Clear checkpoints
            </button>
          )}
        </div>
      </details>
    </section>
  );
}
function MemoryCenterPanel({
  consent,
  records,
  storedCount,
  onReportError,
}: {
  consent: MemoryConsentSnapshot | null;
  records: MemoryRecordSnapshot[];
  storedCount: number;
  onReportError: (msg: string) => void;
}) {
  const [searchQuery, setSearchQuery] = useState("");
  const [catFilter, setCatFilter] = useState<MemoryCategory | "all">("all");
  const [filteredItems, setFilteredItems] = useState<
    MemoryRecordSnapshot[] | null
  >(null);
  const [localConsent, setLocalConsent] =
    useState<MemoryConsentSnapshot | null>(consent);
  const [busy, setBusy] = useState(false);
  const [addCat, setAddCat] = useState<MemoryCategory>("preference");
  const [addSummary, setAddSummary] = useState("");
  const [addValue, setAddValue] = useState("");
  const [addSiteUrl, setAddSiteUrl] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editSummary, setEditSummary] = useState("");
  const [editValue, setEditValue] = useState("");
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [exportConfirmOpen, setExportConfirmOpen] = useState(false);
  const [exportPayload, setExportPayload] =
    useState<MemoryExportPayload | null>(null);

  useEffect(() => {
    setLocalConsent(consent);
  }, [consent]);

  useEffect(() => {
    setFilteredItems(null);
  }, [records, consent?.explicit_memory_enabled, consent?.paused]);

  const effectiveConsent = localConsent;
  const enabled = Boolean(effectiveConsent?.explicit_memory_enabled);
  const paused = Boolean(effectiveConsent?.paused);
  const visibleRecords =
    !enabled || paused
      ? []
      : (filteredItems ??
        records.filter((r) => {
          if (catFilter !== "all" && r.category !== catFilter) return false;
          const q = searchQuery.trim().toLowerCase();
          if (!q) return true;
          return (
            r.summary.toLowerCase().includes(q) ||
            r.value.toLowerCase().includes(q) ||
            r.key.toLowerCase().includes(q)
          );
        }));

  const categoriesCount = visibleRecords.reduce(
    (acc, r) => {
      acc[r.category] = (acc[r.category] || 0) + 1;
      return acc;
    },
    {} as Record<string, number>,
  );

  async function refreshSearch(
    nextQuery = searchQuery,
    nextCat: MemoryCategory | "all" = catFilter,
  ) {
    if (!window.yashna.memorySearch) return;
    try {
      const res = await window.yashna.memorySearch(nextQuery, nextCat);
      setFilteredItems(res.allowed ? res.items : []);
    } catch (err) {
      onReportError(
        err instanceof Error ? err.message : "Could not search memories.",
      );
    }
  }

  async function updateConsent(patch: {
    explicit_memory_enabled?: boolean;
    paused?: boolean;
    retention_days?: number;
  }) {
    if (!window.yashna.memoryConfigureConsent) return;
    const prevConsent = localConsent;
    const optimistic: MemoryConsentSnapshot = {
      explicit_memory_enabled:
        patch.explicit_memory_enabled ??
        prevConsent?.explicit_memory_enabled ??
        false,
      paused: patch.paused ?? prevConsent?.paused ?? false,
      behavioral_observation_enabled: false,
      routine_learning_enabled: false,
      proactive_suggestions_enabled: false,
      retention_days: patch.retention_days ?? prevConsent?.retention_days ?? 90,
      consent_generation: prevConsent?.consent_generation ?? 0,
      updated_at: prevConsent?.updated_at ?? "",
      disclosure: prevConsent?.disclosure ?? "",
    };
    setLocalConsent(optimistic);
    setBusy(true);
    onReportError("");
    try {
      const next = await window.yashna.memoryConfigureConsent(patch);
      setLocalConsent(next);
      setExportPayload(null);
      setConfirmClearOpen(false);
    } catch (err) {
      setLocalConsent(prevConsent);
      onReportError(
        err instanceof Error
          ? err.message
          : "Could not update memory consent settings.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!window.yashna.memoryCreate || !addSummary.trim()) return;
    setBusy(true);
    onReportError("");
    try {
      await window.yashna.memoryCreate({
        category: addCat,
        summary: addSummary.trim(),
        value: addValue.trim() || addSummary.trim(),
        site_url:
          addCat === "site_alias" && addSiteUrl.trim()
            ? addSiteUrl.trim()
            : undefined,
      });
      setAddSummary("");
      setAddValue("");
      setAddSiteUrl("");
    } catch (err) {
      onReportError(
        err instanceof Error ? err.message : "Could not save memory item.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveEdit(rec: MemoryRecordSnapshot) {
    if (!window.yashna.memoryUpdate || !editSummary.trim()) return;
    setBusy(true);
    onReportError("");
    try {
      await window.yashna.memoryUpdate({
        memory_id: rec.memory_id,
        expected_revision: rec.revision,
        summary: editSummary.trim(),
        value: editValue.trim() || editSummary.trim(),
      });
      setEditingId(null);
    } catch (err) {
      onReportError(
        err instanceof Error ? err.message : "Could not update memory item.",
      );
    } finally {
      setBusy(false);
    }
  }

  const stateLabel = !enabled ? "Disabled" : paused ? "Paused" : "Enabled";

  return (
    <section className="memory-center" aria-label="Memory Center">
      <div className="memory-header">
        <strong>Memory Center</strong>
        <span
          className="memory-badge"
          data-memory-status={stateLabel.toLowerCase()}
        >
          {stateLabel}
        </span>
      </div>
      <p className="memory-counts">
        Saved {storedCount} encrypted record(s) · Visible{" "}
        {visibleRecords.length}
        {effectiveConsent
          ? ` · Retention ${effectiveConsent.retention_days}d · Gen ${effectiveConsent.consent_generation}`
          : ""}
      </p>
      <p className="memory-disclosure">
        Disabling or pausing memory stops new captures and lookups while keeping
        existing encrypted records in <code>memory.sqlite</code>. Clear all
        permanently deletes saved records.
      </p>

      <div className="memory-consent-controls">
        <label className="voice-check">
          <input
            type="checkbox"
            aria-label="Enable personal memory"
            checked={enabled}
            disabled={busy}
            onChange={(e) =>
              void updateConsent({ explicit_memory_enabled: e.target.checked })
            }
          />
          <span>Enable explicit personal memory (opt-in)</span>
        </label>
        {enabled && (
          <div className="task-row-actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => void updateConsent({ paused: !paused })}
            >
              {paused ? "Resume memory" : "Pause memory"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void updateConsent({ explicit_memory_enabled: false })
              }
            >
              Disable memory
            </button>
          </div>
        )}
        <label className="memory-retention-row">
          Retention (days)
          <input
            type="number"
            aria-label="Memory retention days"
            min={1}
            max={3650}
            value={effectiveConsent?.retention_days ?? 90}
            disabled={busy}
            onChange={(e) => {
              const days = Math.max(
                1,
                Math.min(3650, Number(e.target.value) || 90),
              );
              void updateConsent({ retention_days: days });
            }}
          />
        </label>
        <div className="memory-locked-scopes">
          <label className="voice-check">
            <input type="checkbox" checked={false} disabled readOnly />
            <span>Behavioral observation (Phase 6 M2 · locked)</span>
          </label>
          <label className="voice-check">
            <input type="checkbox" checked={false} disabled readOnly />
            <span>Routine learning (Phase 6 M3 · locked)</span>
          </label>
          <label className="voice-check">
            <input type="checkbox" checked={false} disabled readOnly />
            <span>Proactive suggestions (Phase 6 M4 · locked)</span>
          </label>
        </div>
      </div>

      {Object.keys(categoriesCount).length > 0 && (
        <p className="memory-categories-summary">
          Categories:{" "}
          {Object.entries(categoriesCount)
            .map(([k, v]) => `${k}: ${v}`)
            .join(" · ")}
        </p>
      )}

      {enabled && !paused && (
        <>
          <div className="memory-search-bar">
            <input
              aria-label="Search memories"
              placeholder="Search saved memories..."
              value={searchQuery}
              onChange={(e) => {
                const q = e.target.value;
                setSearchQuery(q);
                void refreshSearch(q, catFilter);
              }}
            />
            <select
              aria-label="Filter memory category"
              value={catFilter}
              onChange={(e) => {
                const c = e.target.value as MemoryCategory | "all";
                setCatFilter(c);
                void refreshSearch(searchQuery, c);
              }}
            >
              <option value="all">All categories</option>
              <option value="preference">preference</option>
              <option value="instruction">instruction</option>
              <option value="site_alias">site_alias</option>
              <option value="fact">fact</option>
              <option value="correction">correction</option>
            </select>
          </div>

          <details className="memory-section">
            <summary>Add personal memory</summary>
            <form
              className="memory-add-form"
              onSubmit={(e) => void handleAdd(e)}
            >
              <select
                aria-label="New memory category"
                value={addCat}
                onChange={(e) => setAddCat(e.target.value as MemoryCategory)}
              >
                <option value="preference">preference</option>
                <option value="instruction">instruction</option>
                <option value="site_alias">site_alias</option>
                <option value="fact">fact</option>
              </select>
              <input
                aria-label="New memory summary"
                placeholder="Summary (e.g. I prefer C++)"
                value={addSummary}
                onChange={(e) => setAddSummary(e.target.value)}
              />
              <input
                aria-label="New memory value"
                placeholder="Value (optional if same as summary)"
                value={addValue}
                onChange={(e) => setAddValue(e.target.value)}
              />
              {addCat === "site_alias" && (
                <input
                  aria-label="New memory site URL"
                  placeholder="https://example.org"
                  value={addSiteUrl}
                  onChange={(e) => setAddSiteUrl(e.target.value)}
                />
              )}
              <button type="submit" disabled={busy || !addSummary.trim()}>
                Save memory
              </button>
            </form>
          </details>

          <div className="memory-list" data-memory-list="true">
            {visibleRecords.length === 0 ? (
              <p className="tasks-empty">No matching personal memories.</p>
            ) : (
              visibleRecords.map((rec) => (
                <div
                  key={rec.memory_id}
                  className="memory-card"
                  data-memory-id={rec.memory_id}
                >
                  <div className="task-card-top">
                    <span className="memory-badge">{rec.category}</span>
                    <span
                      className="memory-badge"
                      data-confirmed={String(rec.confirmed)}
                    >
                      {rec.confirmed ? "Confirmed" : "Inferred"} · rev{" "}
                      {rec.revision}
                    </span>
                  </div>
                  {editingId === rec.memory_id ? (
                    <div className="memory-edit-box">
                      <input
                        aria-label="Edit memory summary"
                        value={editSummary}
                        onChange={(e) => setEditSummary(e.target.value)}
                      />
                      <input
                        aria-label="Edit memory value"
                        value={editValue}
                        onChange={(e) => setEditValue(e.target.value)}
                      />
                      <div className="task-row-actions">
                        <button
                          type="button"
                          disabled={busy || !editSummary.trim()}
                          onClick={() => void handleSaveEdit(rec)}
                        >
                          Save edit
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                        >
                          Cancel edit
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <p className="memory-summary-text">{rec.summary}</p>
                      <p className="task-card-meta">
                        Value: {rec.value} · Source: {rec.source} · Created{" "}
                        {rec.created_at.slice(0, 10)} · Updated{" "}
                        {rec.updated_at.slice(0, 10)}
                      </p>
                      <div className="task-row-actions">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            setEditingId(rec.memory_id);
                            setEditSummary(rec.summary);
                            setEditValue(rec.value);
                          }}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete memory ${rec.summary}`}
                          disabled={busy}
                          onClick={() => {
                            setBusy(true);
                            void window.yashna
                              .memoryDelete?.(rec.memory_id)
                              .catch((err) =>
                                onReportError(
                                  err instanceof Error
                                    ? err.message
                                    : "Delete failed.",
                                ),
                              )
                              .finally(() => setBusy(false));
                          }}
                        >
                          Delete
                        </button>
                      </div>
                    </>
                  )}
                </div>
              ))
            )}
          </div>
        </>
      )}

      {storedCount > 0 && (
        <div className="memory-bulk-actions">
          <div className="task-row-actions">
            {window.yashna.memoryExport && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setExportConfirmOpen((v) => !v);
                  setConfirmClearOpen(false);
                }}
              >
                Export memories
              </button>
            )}
            {window.yashna.memoryClearAll && (
              <button
                type="button"
                className="assistant-emergency"
                disabled={busy}
                onClick={() => {
                  setConfirmClearOpen((v) => !v);
                  setExportConfirmOpen(false);
                }}
              >
                Clear all memories
              </button>
            )}
          </div>

          {exportConfirmOpen && (
            <div className="memory-warning-box" role="status">
              <p>
                <strong>Unencrypted export warning:</strong> Exported JSON is
                plaintext and sits outside <code>memory.sqlite</code> encryption
                at rest.
              </p>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setBusy(true);
                  void window.yashna
                    .memoryExport?.({
                      memoryIds: visibleRecords.map((r) => r.memory_id),
                      acknowledgePlaintextExport: true,
                    })
                    .then((res) => {
                      if (res) setExportPayload(res);
                      setExportConfirmOpen(false);
                    })
                    .catch((err) =>
                      onReportError(
                        err instanceof Error ? err.message : "Export failed.",
                      ),
                    )
                    .finally(() => setBusy(false));
                }}
              >
                Confirm plaintext export
              </button>
            </div>
          )}

          {exportPayload && (
            <div className="memory-export-preview" data-memory-export="true">
              <p className="memory-disclosure">{exportPayload.disclosure}</p>
              <a
                href={`data:application/json;charset=utf-8,${encodeURIComponent(
                  JSON.stringify(exportPayload, null, 2),
                )}`}
                download="yashna-personal-memory-plaintext.json"
              >
                Download JSON ({exportPayload.count} records)
              </a>
            </div>
          )}

          {confirmClearOpen && (
            <div className="memory-warning-box" role="alert">
              <p>
                Permanently erase all {storedCount} saved personal memories from{" "}
                <code>memory.sqlite</code>?
              </p>
              <div className="task-row-actions">
                <button
                  type="button"
                  className="assistant-emergency"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    void window.yashna
                      .memoryClearAll?.(true)
                      .then(() => {
                        setConfirmClearOpen(false);
                        setExportPayload(null);
                      })
                      .catch((err) =>
                        onReportError(
                          err instanceof Error ? err.message : "Clear failed.",
                        ),
                      )
                      .finally(() => setBusy(false));
                  }}
                >
                  Confirm permanent clear all
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmClearOpen(false)}
                >
                  Keep memories
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
createRoot(document.getElementById("root")!).render(<Shell />);
