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
  state: () => ipcRenderer.invoke("state"),
  listen: (handler) => {
    const listener = (_event: unknown, state: Snapshot) => handler(state);
    ipcRenderer.on("changed", listener);
    return () => ipcRenderer.removeListener("changed", listener);
  },
};
contextBridge.exposeInMainWorld("yashna", api);
