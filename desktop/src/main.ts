import {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  session,
  safeStorage,
  Menu,
} from "electron";
import type { IpcMainInvokeEvent, Event, Input, Session } from "electron";
import path from "node:path";
import { pathToFileURL } from "node:url";
import {
  ActionBroker,
  sanitizeHttpUrl,
  sanitizeUntrustedTitle,
} from "./action-broker";
import { AssistantClient } from "./assistant-client";
import { startBackend } from "./backend";
import type {
  AssistantCommandResult,
  BrowserContextSnapshot,
  TtsSynthesizePayload,
  VoiceAudioPayload,
  VoiceSettingsUpdatePayload,
  VoiceStatus,
  WakeChunkPayload,
} from "./contract";
import { ShellMicGate, VoiceClient } from "./voice-client";
import { installDownloads } from "./download-window";
import { Workspace } from "./workspace";
import { lazyTab } from "./lazy-tab";
import { TabManager } from "./tabs";
import { createGuest } from "./guest";

import { Repository } from "./repository";
import { libraryCommand } from "./library-service";
import { authorize } from "./ipc-auth";
import type { LibraryCommand } from "./library-types";

import { PrivacyPolicy } from "./privacy";
import { newPrivateWindow } from "./private-window";
import { tabShortcut, tabCommand } from "./tab-controls";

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
    const privacy = new PrivacyPolicy(profile);
    const privateWindows = new Set<ReturnType<typeof newPrivateWindow>>();
    function openPrivate() {
      if (closing) return;
      const handle = newPrivateWindow(privacy, openPrivate, () =>
        privateWindows.delete(handle),
      );
      privateWindows.add(handle);
    }
    profile.setPermissionRequestHandler((_contents, _perm, callback) =>
      callback(false),
    );
    profile.setPermissionCheckHandler(() => false);
    session.defaultSession.on("will-download", (event) =>
      event.preventDefault(),
    );
    let backend = "Starting",
      closing = false,
      shellReady = false,
      assistantState: AssistantCommandResult | null = null,
      voiceStatusState: VoiceStatus | null = null;
    const assistant = new AssistantClient();
    const voice = new VoiceClient();
    const micGate = new ShellMicGate({
      shellUrl: pathToFileURL(shellFile).href,
      ownerMatches: (contents) => contents === win.webContents,
      isClosing: () => closing || !privacy.permits(profile, "ai", true),
    });
    session.defaultSession.setPermissionCheckHandler(
      (webContents, permission, _requestingOrigin, details) =>
        micGate.canCheck(webContents, permission, details),
    );
    session.defaultSession.setPermissionRequestHandler(
      (webContents, permission, callback, details) =>
        callback(micGate.canRequest(webContents, permission, details)),
    );
    let repository: Repository | undefined;
    let storageProblem = false;
    try {
      if (
        safeStorage.isEncryptionAvailable() &&
        (process.platform !== "linux" ||
          ["gnome_libsecret", "kwallet", "kwallet5", "kwallet6"].includes(
            safeStorage.getSelectedStorageBackend(),
          ))
      ) {
        repository = new Repository(
          path.join(app.getPath("userData"), "browser.sqlite"),
          {
            wrap: (s) => safeStorage.encryptString(s),
            unwrap: (b) => safeStorage.decryptString(b),
          },
        );
      }
    } catch {
      storageProblem = true;
    }
    storageProblem ||= !repository;
    function recordVisit(
      source: Electron.Session,
      status: number,
      url: string,
      title: string,
    ) {
      if (!privacy.permits(source, "history", true) || closing || !repository)
        return;
      try {
        repository.record(true, status, url, title);
      } catch {
        storageProblem = true;
        publish();
      }
    }
    const retention = setInterval(() => {
      try {
        repository?.prune();
      } catch {
        storageProblem = true;
        publish();
      }
    }, 3600000);
    let library: BrowserWindow | undefined;
    const libraryFile = path.join(__dirname, "library.html");
    let workspace: Workspace | undefined;
    let starting = true,
      workspaceIssue = false,
      saveTimer: ReturnType<typeof setTimeout> | undefined;
    try {
      if (repository) workspace = new Workspace(repository);
    } catch {
      workspaceIssue = true;
    }
    const tabs = new TabManager(
      (id, initial = "") =>
        lazyTab(id, initial, privacy.permits(profile, "workspace", true), () =>
          createGuest(id, win, profile, recordVisit, publish, (e, input) => {
            if (tabs.active === id) shortcut(e, input);
          }),
        ),
      publish,
    );
    function capture() {
      const slots = workspace?.enabled
        ? tabs.states().flatMap((t) => tabs.get(t.id).checkpoint() ?? [])
        : [];
      return slots.length
        ? {
            tabs: slots,
            active: slots.some((t) => t.id === tabs.active)
              ? tabs.active
              : slots[0].id,
          }
        : null;
    }
    function checkpoint() {
      try {
        workspace?.save(capture());
      } catch {
        workspaceIssue = true;
      }
    }
    const downloads = installDownloads(
      win,
      profile,
      (contents) =>
        tabs.states().find((t) => tabs.get(t.id).owns(contents))?.id,
      () => closing,
    );
    ipcMain.handle("show-downloads", (e) => {
      trusted(e);
      return downloads.show();
    });
    function snapshot() {
      return {
        active: tabs.active,
        tabs: tabs.states(),
        backend,
        assistantReady: assistant.ready,
        localModel: assistant.localModel,
        assistant: assistantState,
        voiceReady: voice.ready,
        voiceStatus: voiceStatusState,
        storageProblem,
        workspaceIssue,
      };
    }
    function publish() {
      if (!starting && !closing && workspace?.enabled && !saveTimer)
        saveTimer = setTimeout(() => {
          saveTimer = undefined;
          checkpoint();
        }, 250);

      if (shellReady && !closing && !win.isDestroyed())
        win.webContents.send("changed", snapshot());
    }
    function shortcut(e: Event, input: Input) {
      if (!closing)
        tabShortcut(e, input, tabs, openPrivate, () => win.webContents.focus());
    }
    win.webContents.ipc.handle("new-private", (e) => {
      trusted(e);
      openPrivate();
    });
    function buildBrowserContext(targetId: string): BrowserContextSnapshot {
      let activeMeta:
        ReturnType<ReturnType<typeof tabs.get>["readMetadata"]> | undefined;
      try {
        activeMeta = tabs.get(targetId).readMetadata(profile);
      } catch {
        activeMeta = undefined;
      }
      const openTabs = tabs.states().map((t) => {
        let rev = 0;
        try {
          rev = tabs.get(t.id).readMetadata(profile).docRevision ?? 0;
        } catch {
          rev = 0;
        }
        let cleanUrl = "";
        try {
          cleanUrl = sanitizeHttpUrl(t.url || "", true).sanitizedUrl;
        } catch {
          cleanUrl = "";
        }
        return {
          tab_id: t.id,
          title: sanitizeUntrustedTitle(t.title || ""),
          sanitized_url: cleanUrl,
          is_active: t.id === targetId,
          is_blank: !cleanUrl,
          loading: Boolean(t.loading),
          can_go_back: Boolean(t.back),
          can_go_forward: Boolean(t.forward),
          doc_revision: rev,
        };
      });
      return {
        active_tab_id: targetId,
        doc_revision: activeMeta?.docRevision ?? 0,
        back_url: activeMeta?.backUrl
          ? sanitizeHttpUrl(activeMeta.backUrl, true).sanitizedUrl
          : "",
        back_title: sanitizeUntrustedTitle(activeMeta?.backTitle || ""),
        forward_url: activeMeta?.forwardUrl
          ? sanitizeHttpUrl(activeMeta.forwardUrl, true).sanitizedUrl
          : "",
        forward_title: sanitizeUntrustedTitle(activeMeta?.forwardTitle || ""),
        open_tabs: openTabs,
      };
    }
    win.webContents.ipc.handle(
      "assistant-run",
      async (e, instruction: unknown, tabId?: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (typeof instruction !== "string" || !instruction.trim())
          throw Error("Enter a command.");
        const targetId =
          typeof tabId === "string" && tabId ? tabId : tabs.active;
        tabs.get(targetId);
        return assistant.run(
          instruction,
          targetId,
          "normal",
          (res) => {
            assistantState = res;
            publish();
          },
          45000,
          buildBrowserContext(targetId),
        );
      },
    );
    win.webContents.ipc.handle(
      "assistant-approve",
      async (e, commandId: unknown, proposalId: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (
          typeof commandId !== "string" ||
          !commandId ||
          typeof proposalId !== "string" ||
          !proposalId
        )
          throw Error("Invalid approval request.");
        const res = await assistant.approve(commandId, proposalId);
        assistantState = res;
        publish();
        return res;
      },
    );
    win.webContents.ipc.handle(
      "assistant-reject",
      async (e, commandId: unknown, proposalId: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (
          typeof commandId !== "string" ||
          !commandId ||
          typeof proposalId !== "string" ||
          !proposalId
        )
          throw Error("Invalid rejection request.");
        const res = await assistant.reject(commandId, proposalId);
        assistantState = res;
        publish();
        return res;
      },
    );
    win.webContents.ipc.handle(
      "assistant-cancel",
      async (e, commandId: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (typeof commandId !== "string" || !commandId)
          throw Error("Invalid command ID.");
        const res = await assistant.cancel(commandId);
        assistantState = res;
        publish();
        return res;
      },
    );
    win.webContents.ipc.handle("assistant-emergency-stop", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      const res = await assistant.emergencyStop();
      if (
        assistantState &&
        res.stopped_command_ids.includes(assistantState.command_id)
      ) {
        assistantState = {
          ...assistantState,
          state: "CANCELLED",
          outcome_status: "cancelled",
          proposal: null,
          error: { code: "CANCELLED", message: "Halted by emergency stop." },
        };
      }
      publish();
      return res;
    });
    win.webContents.ipc.handle("assistant-reset", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      await assistant.resetConversation();
      assistantState = null;
      publish();
    });
    win.webContents.ipc.handle("voice-status", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true)) return null;
      const st = await voice.status();
      voiceStatusState = st;
      publish();
      return st;
    });
    win.webContents.ipc.handle("voice-settings", async (e, update: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("Voice settings are disabled for this session.");
      const st = await voice.updateSettings(
        (update || {}) as VoiceSettingsUpdatePayload,
        "normal",
      );
      if (st && st.wake_word_enabled === false) {
        micGate.armContinuous(false);
      }
      voiceStatusState = st;
      publish();
      return st;
    });
    win.webContents.ipc.handle(
      "voice-mic-arm",
      (e, arm: unknown, continuous?: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true)) return false;
        if (arm !== true) {
          micGate.disarm();
          return true;
        }
        if (continuous === true) return micGate.armContinuous(true);
        return micGate.arm(25000);
      },
    );
    win.webContents.ipc.handle(
      "voice-transcribe",
      async (e, payload: unknown, tabId?: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI voice access is disabled for this session.");
        const targetId =
          typeof tabId === "string" && tabId ? tabId : tabs.active;
        tabs.get(targetId);
        return voice.transcribe(
          payload as VoiceAudioPayload,
          targetId,
          "normal",
        );
      },
    );
    win.webContents.ipc.handle(
      "voice-cancel",
      async (e, requestId?: unknown) => {
        trusted(e);
        micGate.disarm();
        await voice.cancel(
          typeof requestId === "string" && requestId ? requestId : undefined,
        );
      },
    );
    win.webContents.ipc.handle(
      "voice-wake-chunk",
      async (e, payload: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("Wake listening is disabled for this session.");
        return voice.sendWakeChunk(payload as WakeChunkPayload, "normal");
      },
    );
    win.webContents.ipc.handle("voice-wake-reset", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true)) return;
      await voice.resetWakeListening();
    });
    win.webContents.ipc.handle(
      "voice-tts-synthesize",
      async (e, payload: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("Speech synthesis is disabled for this session.");
        return voice.synthesizeSpeech(
          payload as TtsSynthesizePayload,
          "normal",
        );
      },
    );
    win.webContents.ipc.handle(
      "voice-tts-cancel",
      async (e, requestId?: unknown) => {
        trusted(e);
        await voice.cancelSpeech(
          typeof requestId === "string" && requestId ? requestId : undefined,
        );
      },
    );
    win.webContents.ipc.handle(
      "voice-tts-playback",
      async (e, speaking: unknown, tailCooldownMs?: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true)) return;
        await voice.reportPlayback(
          speaking === true,
          typeof tailCooldownMs === "number" ? tailCooldownMs : 500,
          "normal",
        );
      },
    );
    win.webContents.ipc.handle(
      "voice-spoken",
      async (e, commandId: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("Voice access is disabled for this session.");
        if (typeof commandId !== "string" || !commandId)
          throw Error("Invalid command ID.");
        return voice.getSpokenText(commandId);
      },
    );
    win.webContents.on("before-input-event", shortcut);
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (e) => e.preventDefault());
    win.webContents.on("will-redirect", (e) => e.preventDefault());
    win.webContents.on("did-finish-load", () => {
      shellReady = true;
      publish();
    });
    let previous = null;
    try {
      previous = workspace?.start(
        () =>
          dialog.showMessageBoxSync(win, {
            type: "question",
            message: "YASHNA closed unexpectedly. Restore your saved tabs?",
            buttons: ["Start blank", "Restore tabs"],
            defaultId: 0,
            cancelId: 0,
          }) === 1,
      );
    } catch {
      workspaceIssue = true;
      workspace = undefined;
    }
    if (previous) tabs.restore(previous);
    else tabs.create();
    starting = false;
    publish();
    win.on("resize", () => {
      if (tabs.active) tabs.get(tabs.active).resize();
    });
    function trusted(e: IpcMainInvokeEvent) {
      authorize(e, win.webContents, pathToFileURL(shellFile).href, closing);
    }
    ipcMain.handle("show-library", async (e) => {
      trusted(e);
      if (library) {
        library.focus();
        return;
      }
      const panel = new BrowserWindow({
        parent: win,
        width: 850,
        height: 680,
        title: "History & bookmarks",
        webPreferences: {
          ...prefs,
          preload: path.join(__dirname, "library-preload.cjs"),
        },
      });
      library = panel;
      panel.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
      panel.webContents.on("will-navigate", (e) => e.preventDefault());
      panel.webContents.on("will-redirect", (e) => e.preventDefault());
      panel.once("closed", () => {
        library = undefined;
      });
      await panel.loadFile(libraryFile);
    });
    ipcMain.handle("library-command", async (e, c: LibraryCommand) => {
      authorize(
        e,
        library?.webContents,
        pathToFileURL(libraryFile).href,
        closing,
      );
      if (!repository) throw Error("Encrypted storage unavailable");
      switch (c?.op) {
        case "workspace-settings":
          if (!workspace) throw Error("Saved workspace unavailable");
          return workspace.settings;
        case "workspace-configure":
          if (!workspace) throw Error("Saved workspace unavailable");
          workspace.configure(c.prefs);
          checkpoint();
          return;
        case "workspace-clear":
          if (workspace) workspace.clear();
          else workspace = Workspace.reset(repository);
          workspaceIssue = false;
          publish();
          return;
      }
      return libraryCommand(
        repository,
        c,
        () => tabs.get(tabs.active).state,
        async (url) => {
          await tabs.get(tabs.active).navigate(url);
          win.focus();
        },
      );
    });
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
      tabCommand(tabs, command, id);
    });
    const root = path.resolve(__dirname, "../..");
    const python = path.join(
      root,
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
    );
    const stop = startBackend(
      python,
      (status) => {
        if (backend !== status) {
          backend = status;
          publish();
        }
      },
      (channel) => {
        if (channel) {
          const broker = new ActionBroker<Session>({
            privacy,
            normalSession: profile,
            tabs,
            sessionId: channel.sessionId,
            isClosing: () => closing,
          });
          assistant.setChannel(channel, broker);
          voice.setChannel(channel);
          void voice
            .status()
            .then((st) => {
              voiceStatusState = st;
              publish();
            })
            .catch(() => {});
        } else {
          assistant.setChannel(null, null);
          voice.setChannel(null);
          voiceStatusState = null;
        }
        publish();
      },
    );

    win.on("close", (e) => {
      if (closing) {
        e.preventDefault();
        return;
      }
      e.preventDefault();
      closing = true;
      clearInterval(retention);
      clearTimeout(saveTimer);
      micGate.disarm();
      assistant.dispose();
      voice.dispose();
      const finalLayout = capture();
      library?.destroy();
      const draining = downloads.close();
      tabs.dispose();

      void Promise.allSettled([
        ...Array.from(privateWindows, (w) => w.close()),
        draining,
        stop(),
        profile.cookies.flushStore(),
      ]).then(() => {
        try {
          workspace?.save(finalLayout, true);
        } catch {
          /* leave dirty on disk for recovery */
        }
        repository?.close();
        win.destroy();
      });
    });
    await win.loadFile(shellFile);
  });
app.on("window-all-closed", () => app.quit());
