import {
  app,
  BrowserWindow,
  WebContentsView,
  ipcMain,
  session,
  Menu,
} from "electron";
import type { IpcMainInvokeEvent } from "electron";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { startBackend } from "./backend";
import { webURL } from "./policy";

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
    const view = new WebContentsView({
      webPreferences: { ...prefs, session: profile },
    });
    const page = view.webContents;
    win.contentView.addChildView(view);
    function resize() {
      const [w, h] = win.getContentSize();
      view.setBounds({
        x: 0,
        y: 98,
        width: w - 180,
        height: Math.max(0, h - 98),
      });
    }
    resize();
    win.on("resize", resize);
    for (const wc of [page, win.webContents])
      wc.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (event) => event.preventDefault());
    win.webContents.on("will-redirect", (event) => event.preventDefault());
    function restrictNavigation(event: {
      url: string;
      preventDefault(): void;
    }) {
      try {
        webURL(event.url);
      } catch {
        event.preventDefault();
      }
    }
    page.on("will-frame-navigate", restrictNavigation);
    page.on("will-redirect", restrictNavigation);
    page.setVisualZoomLevelLimits(1, 1);
    let error = "",
      backend = "Starting";
    const snapshot = () => ({
      url: page.getURL(),
      back: page.navigationHistory.canGoBack(),
      forward: page.navigationHistory.canGoForward(),
      error,
      backend,
    });
    function publish() {
      if (!win.isDestroyed() && !page.isDestroyed())
        win.webContents.send("changed", snapshot());
    }
    page.on("did-start-navigation", (e) => {
      if (e.isMainFrame) {
        error = "";
        publish();
      }
    });
    page.on("did-navigate", publish);
    page.on("did-navigate-in-page", publish);
    page.on("did-stop-loading", publish);
    page.on("did-fail-load", (_e, code, _description, _url, main) => {
      if (main && code !== -3) {
        error =
          "Page could not be loaded (" +
          code +
          "). Check the address or connection.";
        publish();
      }
    });
    page.on("render-process-gone", () => {
      error = "Page stopped responding. Reload to recover.";
      publish();
    });
    function trusted(e: IpcMainInvokeEvent) {
      if (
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
    ipcMain.handle("navigate", async (e, value: unknown) => {
      trusted(e);
      const url = webURL(value, true);
      try {
        await page.loadURL(url);
      } catch (err) {
        if ((err as { code?: string }).code !== "ERR_ABORTED")
          throw Error("Navigation failed.");
      }
    });
    ipcMain.handle("action", (e, name: unknown) => {
      trusted(e);
      const history = page.navigationHistory;
      switch (name) {
        case "back":
          if (history.canGoBack()) history.goBack();
          break;
        case "forward":
          if (history.canGoForward()) history.goForward();
          break;
        case "reload":
          page.reload();
          break;
        default:
          throw Error("Unknown action");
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
    let closing = false;
    win.on("close", (e) => {
      if (closing) {
        e.preventDefault();
        return;
      }
      e.preventDefault();
      closing = true;
      void Promise.allSettled([stop(), profile.cookies.flushStore()]).then(
        () => {
          if (!page.isDestroyed()) page.close();
          win.destroy();
        },
      );
    });
    await win.loadFile(shellFile);
  });
app.on("window-all-closed", () => app.quit());
