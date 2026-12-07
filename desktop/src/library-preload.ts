import { contextBridge, ipcRenderer } from "electron";
import type { LibraryCommand } from "./library-types";
contextBridge.exposeInMainWorld("libraryCommand", (command: LibraryCommand) =>
  ipcRenderer.invoke("library-command", command),
);
