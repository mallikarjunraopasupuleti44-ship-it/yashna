import { BrowserWindow, session } from "electron";
import type { Session, IpcMainInvokeEvent, Event, Input } from "electron";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { PrivacyPolicy, privatePartition } from "./privacy";
import { createGuest } from "./guest";
import { TabManager } from "./tabs";
import { tabCommand, tabShortcut } from "./tab-controls";
import { authorize } from "./ipc-auth";
import { installDownloads } from "./download-window";

export function newPrivateWindow(
  policy: PrivacyPolicy<Session>,
  openAnother: () => void,
  onClosed: () => void,
) {
  const guests = privatePartition(
    (name, opts) => session.fromPartition(name, opts),
    policy,
  );
  const chrome = privatePartition(
    (name, opts) => session.fromPartition(name, opts),
    policy,
  );
  chrome.profile.on("will-download", (e) => e.preventDefault());
  for (const profile of [guests.profile, chrome.profile]) {
    profile.setPermissionCheckHandler(() => false);
    profile.setPermissionRequestHandler((_wc, _p, cb) => cb(false));
  }
  const file = path.join(__dirname, "private.html");
  const isolatedWindow = process.env.YASHNA_TEST_WINDOW_ISOLATED === "1";
  const win = new BrowserWindow({
    width: 1180,
    height: 780,
    minWidth: 760,
    minHeight: 460,
    ...(isolatedWindow ? { x: -3200, y: 0, skipTaskbar: true } : {}),
    title: "YASHNA · Private",
    backgroundColor: "#22182c",
    webPreferences: {
      session: chrome.profile,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      devTools: false,
      spellcheck: false,
      preload: path.join(__dirname, "preload.cjs"),
    },
  });
  let ready = false,
    closing = false,
    finished: Promise<void> | undefined;
  const guestDestructions = new Set<Promise<void>>();
  function track(page: Electron.WebContents) {
    const destroyed = new Promise<void>((resolve) =>
      page.once("destroyed", () => resolve()),
    );
    guestDestructions.add(destroyed);
    void destroyed.then(() => guestDestructions.delete(destroyed));
  }
  const tabs = new TabManager(
    (id) =>
      createGuest(
        id,
        win,
        guests.profile,
        null,
        publish,
        (e, input) => {
          if (tabs.active === id) shortcut(e, input);
        },
        track,
      ),
    publish,
    () => win.close(),
  );
  const downloads = installDownloads(
    win,
    guests.profile,
    (c) => tabs.states().find((t) => tabs.get(t.id).owns(c))?.id,
    () => closing || policy.scope(guests.profile) !== "private",
    "private",
  );
  function snapshot() {
    return {
      active: tabs.active,
      tabs: tabs.states(),
      backend: "",
    };
  }
  function publish() {
    if (ready && !closing && !win.isDestroyed())
      win.webContents.send("changed", snapshot());
  }
  function shortcut(e: Event, input: Input) {
    if (!closing)
      tabShortcut(e, input, tabs, openAnother, () => {
        if (!closing) win.webContents.focus();
      });
  }
  function trusted(e: IpcMainInvokeEvent) {
    authorize(e, win.webContents, pathToFileURL(file).href, closing);
  }
  const ipc = win.webContents.ipc;
  ipc.handle("state", (e) => {
    trusted(e);
    return snapshot();
  });
  ipc.handle("navigate", (e, id, url) => {
    trusted(e);
    return tabs.get(id).navigate(url);
  });
  ipc.handle("action", (e, id, name) => {
    trusted(e);
    tabs.get(id).action(name);
  });
  ipc.handle("tab", (e, cmd, id) => {
    trusted(e);
    tabCommand(tabs, cmd, id);
  });
  ipc.handle("show-downloads", (e) => {
    trusted(e);
    return downloads.show();
  });
  ipc.handle("new-private", (e) => {
    trusted(e);
    openAnother();
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (e) => e.preventDefault());
  win.webContents.on("will-redirect", (e) => e.preventDefault());
  win.webContents.on("before-input-event", shortcut);
  win.webContents.on("did-finish-load", () => {
    ready = true;
    publish();
  });
  win.on("resize", () => {
    if (!closing && tabs.active) tabs.get(tabs.active).resize();
  });
  function close() {
    if (!finished) {
      closing = true;
      finished = (async () => {
        try {
          const draining = downloads.close();
          tabs.dispose();
          if (!win.isDestroyed()) win.destroy();
          await Promise.all([draining, ...guestDestructions]);
        } finally {
          const outcomes = await Promise.allSettled([
            guests.clear(),
            chrome.clear(),
          ]);
          onClosed();
          if (outcomes.some((r) => r.status === "rejected"))
            throw Error("Private session cleanup incomplete");
        }
      })();
    }
    return finished;
  }
  win.on("close", (e) => {
    e.preventDefault();
    void close().catch(() =>
      console.warn("Private session cleanup incomplete"),
    );
  });
  win.once("closed", () => {
    if (!closing)
      void close().catch(() =>
        console.warn("Private session cleanup incomplete"),
      );
  });
  tabs.create();
  void win
    .loadFile(file)
    .catch(() => close())
    .catch(() => console.warn("Private window could not open"));
  return { close };
}
