import { contextBridge, ipcRenderer } from "electron";
import type { Bridge, Snapshot } from "./contract";
const api: Bridge = {
  navigate: (url) => ipcRenderer.invoke("navigate", url),
  action: (name) => ipcRenderer.invoke("action", name),
  state: () => ipcRenderer.invoke("state"),
  listen: (handler) => {
    const listener = (_event: unknown, state: Snapshot) => handler(state);
    ipcRenderer.on("changed", listener);
    return () => ipcRenderer.removeListener("changed", listener);
  },
};
contextBridge.exposeInMainWorld("yashna", api);
