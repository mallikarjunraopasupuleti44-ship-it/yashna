import { contextBridge, ipcRenderer } from "electron";
import type { Bridge, Snapshot } from "./contract";
const api: Bridge = {
  showDownloads: () => ipcRenderer.invoke("show-downloads"),
  openPrivate: () => ipcRenderer.invoke("new-private"),
  showLibrary: () => ipcRenderer.invoke("show-library"),
  tab: (command, id) => ipcRenderer.invoke("tab", command, id),
  navigate: (id, url) => ipcRenderer.invoke("navigate", id, url),
  action: (id, name) => ipcRenderer.invoke("action", id, name),
  runAssistant: (instruction, tabId) =>
    ipcRenderer.invoke("assistant-run", instruction, tabId),
  approveAssistant: (commandId, proposalId) =>
    ipcRenderer.invoke("assistant-approve", commandId, proposalId),
  rejectAssistant: (commandId, proposalId) =>
    ipcRenderer.invoke("assistant-reject", commandId, proposalId),
  cancelAssistant: (commandId) =>
    ipcRenderer.invoke("assistant-cancel", commandId),
  emergencyStopAssistant: () => ipcRenderer.invoke("assistant-emergency-stop"),
  resetAssistant: () => ipcRenderer.invoke("assistant-reset"),
  listTasks: () => ipcRenderer.invoke("tasks-list"),
  submitTask: (payload) => ipcRenderer.invoke("task-submit", payload),
  pauseTask: (taskId) => ipcRenderer.invoke("task-pause", taskId),
  resumeTask: (taskId) => ipcRenderer.invoke("task-resume", taskId),
  cancelTask: (taskId) => ipcRenderer.invoke("task-cancel", taskId),
  deleteTask: (taskId) => ipcRenderer.invoke("task-delete", taskId),
  recoverTask: (taskId, tabId) =>
    ipcRenderer.invoke("task-recover", taskId, tabId),
  listWorkflows: () => ipcRenderer.invoke("workflows-list"),
  runWorkflow: (payload) => ipcRenderer.invoke("workflow-run", payload),
  listSchedules: () => ipcRenderer.invoke("schedules-list"),
  createSchedule: (payload) => ipcRenderer.invoke("schedule-create", payload),
  updateSchedule: (scheduleId, patch) =>
    ipcRenderer.invoke("schedule-update", scheduleId, patch),
  deleteSchedule: (scheduleId) =>
    ipcRenderer.invoke("schedule-delete", scheduleId),
  configureTaskPersistence: (enabled, retentionDays) =>
    ipcRenderer.invoke("task-persistence-configure", enabled, retentionDays),
  clearTaskCheckpoints: () => ipcRenderer.invoke("task-checkpoints-clear"),
  voiceStatus: () => ipcRenderer.invoke("voice-status"),
  updateVoiceSettings: (update) => ipcRenderer.invoke("voice-settings", update),
  armVoiceMic: (arm, continuous) =>
    ipcRenderer.invoke("voice-mic-arm", arm, continuous),
  transcribeVoice: (payload, tabId) =>
    ipcRenderer.invoke("voice-transcribe", payload, tabId),
  cancelVoice: (requestId) => ipcRenderer.invoke("voice-cancel", requestId),
  sendWakeChunk: (payload) => ipcRenderer.invoke("voice-wake-chunk", payload),
  resetWakeListening: () => ipcRenderer.invoke("voice-wake-reset"),
  synthesizeSpeech: (payload) =>
    ipcRenderer.invoke("voice-tts-synthesize", payload),
  cancelSpeech: (requestId) =>
    ipcRenderer.invoke("voice-tts-cancel", requestId),
  reportSpeechPlayback: (speaking, tailCooldownMs) =>
    ipcRenderer.invoke("voice-tts-playback", speaking, tailCooldownMs),
  getSpokenText: (commandId) => ipcRenderer.invoke("voice-spoken", commandId),
  whatsappSettings: () => ipcRenderer.invoke("whatsapp-settings"),
  setWhatsAppEnabled: (enabled) =>
    ipcRenderer.invoke("whatsapp-configure", enabled),
  openWhatsApp: () => ipcRenderer.invoke("whatsapp-open"),
  clearWhatsAppContext: () => ipcRenderer.invoke("whatsapp-reset-context"),
  memoryState: () => ipcRenderer.invoke("memory-state"),
  memoryConfigureConsent: (patch) =>
    ipcRenderer.invoke("memory-configure-consent", patch),
  memorySearch: (query, category) =>
    ipcRenderer.invoke("memory-search", query, category),
  memoryCreate: (input) => ipcRenderer.invoke("memory-create", input),
  memoryUpdate: (input) => ipcRenderer.invoke("memory-update", input),
  memoryDelete: (memoryId) => ipcRenderer.invoke("memory-delete", memoryId),
  memoryClearAll: (confirmClearAll) =>
    ipcRenderer.invoke("memory-clear-all", confirmClearAll),
  memoryExport: (options) => ipcRenderer.invoke("memory-export", options),
  state: () => ipcRenderer.invoke("state"),
  listen: (handler) => {
    const listener = (_event: unknown, state: Snapshot) => handler(state);
    ipcRenderer.on("changed", listener);
    return () => ipcRenderer.removeListener("changed", listener);
  },
};
contextBridge.exposeInMainWorld("yashna", api);
