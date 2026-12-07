import { contextBridge, ipcRenderer } from "electron";
import type { DownloadsBridge, DownloadRow } from "./download-types";
const api: DownloadsBridge = {
  list: () => ipcRenderer.invoke("download-list"),
  act: (id, action) => ipcRenderer.invoke("download-action", id, action),
  listen: (cb) => {
    const listener = (_event: unknown, row: DownloadRow) => cb(row);
    ipcRenderer.on("download-updated", listener);
    return () => ipcRenderer.removeListener("download-updated", listener);
  },
};
contextBridge.exposeInMainWorld("downloads", api);
