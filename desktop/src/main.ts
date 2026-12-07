import { app, BrowserWindow, ipcMain, session, Menu } from "electron";
import type { IpcMainInvokeEvent, Event, Input } from "electron";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { startBackend } from "./backend";
import { TabManager } from "./tabs";
import { createGuest } from "./guest";

app.enableSandbox();
if (!app.requestSingleInstanceLock()) app.quit();
else
  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    const shellFile = path.join(__dirname, "index.html");
    const prefs = {
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      devTools: false,
    };
    const win = new BrowserWindow({
      title: "YASHNA",
      width: 1180,
      height: 780,
      minWidth: 760,
      minHeight: 460,
      backgroundColor: "#15181d",
      webPreferences: {
        ...prefs,
        preload: path.join(__dirname, "preload.cjs"),
      },
    });
    const profile = session.fromPartition("persist:yashna-browser");
    profile.setPermissionRequestHandler((_contents, _perm, callback) =>
      callback(false),
    );
    profile.setPermissionCheckHandler(() => false);
    profile.on("will-download", (event) => event.preventDefault());
    let backend = "Starting",
      closing = false,
      shellReady = false;
    const tabs = new TabManager(
      (id) =>
        createGuest(id, win, profile, publish, (e, input) => {
          if (tabs.active === id) shortcut(e, input);
        }),
      publish,
    );
    function snapshot() {
      return { active: tabs.active, tabs: tabs.states(), backend };
    }
    function publish() {
      if (shellReady && !closing && !win.isDestroyed())
        win.webContents.send("changed", snapshot());
    }
    function shortcut(e: Event, input: Input) {
      if (
        closing ||
        input.type !== "keyDown" ||
        !input.control ||
        input.shift ||
        input.alt ||
        input.meta
      )
        return;
      const key = input.key.toLowerCase();
      if (!["t", "w", "tab"].includes(key)) return;
      e.preventDefault();
      if (input.isAutoRepeat) return;
      if (key === "t") tabs.create();
      else if (key === "w") tabs.close(tabs.active);
      else tabs.cycle();
      win.webContents.focus();
    }
    win.webContents.on("before-input-event", shortcut);
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.on("will-redirect", (e) => e.preventDefault());
    win.webContents.on("did-finish-load", () => {
      shellReady = true;
      publish();
    });
    tabs.create();
    win.on("resize", () => {
      if (tabs.active) tabs.get(tabs.active).resize();
    });
    function trusted(e: IpcMainInvokeEvent) {
      if (
        closing ||
        win.isDestroyed() ||
        e.sender !== win.webContents ||
        e.senderFrame !== win.webContents.mainFrame ||
        e.senderFrame.url !== pathToFileURL(shellFile).href
      )
        throw Error("Unauthorized");
    }
    ipcMain.handle("state", (e) => {
      trusted(e);
      return snapshot();
    });
    ipcMain.handle("navigate", (e, id, value) => {
      trusted(e);
      return tabs.get(id).navigate(value);
    });
    ipcMain.handle("action", (e, id, name) => {
      trusted(e);
      tabs.get(id).action(name);
    });
    ipcMain.handle("tab", (e, command, id) => {
      trusted(e);
      switch (command) {
        case "create":
          if (id !== undefined) throw Error("Unexpected tab ID");
          tabs.create();
          break;
        case "close":
          tabs.close(id);
          break;
        case "select":
          tabs.select(id);
          break;
        case "left":
          tabs.move(id, -1);
          break;
        case "right":
          tabs.move(id, 1);
          break;
        default:
          throw Error("Unknown tab command");
      }
    });
    const root = path.resolve(__dirname, "../..");
    const python = path.join(
      root,
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
    );
    const stop = startBackend(python, (status) => {
      if (backend !== status) {
        backend = status;
        publish();
      }
    });

    win.on("close", (e) => {
      if (closing) {
        e.preventDefault();
        return;
      }
      e.preventDefault();
      closing = true;
      tabs.dispose();
      void Promise.allSettled([stop(), profile.cookies.flushStore()]).then(
        () => {
          win.destroy();
        },
      );
    });
    await win.loadFile(shellFile);
  });
app.on("window-all-closed", () => app.quit());
