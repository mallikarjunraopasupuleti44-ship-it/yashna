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
  MemoryCategory,
  RuntimeMetricsSnapshot,
  ScheduleCreatePayload,
  ScheduleSummarySnapshot,
  TaskPersistencePrefsSnapshot,
  TaskSubmitPayload,
  TtsSynthesizePayload,
  VoiceAudioPayload,
  VoiceSettingsUpdatePayload,
  VoiceStatus,
  WakeChunkPayload,
  WhatsAppSettingsSnapshot,
  WorkflowSummarySnapshot,
} from "./contract";
import { ShellMicGate, VoiceClient } from "./voice-client";
import { installDownloads } from "./download-window";
import { Workspace } from "./workspace";
import { lazyTab } from "./lazy-tab";
import { TabManager } from "./tabs";
import { createGuest } from "./guest";
import { MemoryStoreRepository } from "./memory-store";
import { TaskStoreRepository } from "./task-store";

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
    const isolatedTestWindow = process.env.YASHNA_TEST_WINDOW_ISOLATED === "1";
    const win = new BrowserWindow({
      title: "YASHNA",
      width: 1180,
      height: 780,
      minWidth: 760,
      minHeight: 460,
      ...(isolatedTestWindow ? { x: -3200, y: 0, skipTaskbar: true } : {}),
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
      tasksState: AssistantCommandResult[] = [],
      workflowsState: WorkflowSummarySnapshot[] = [],
      schedulesState: ScheduleSummarySnapshot[] = [],
      runtimeMetricsState: RuntimeMetricsSnapshot | null = null,
      taskPrefsState: TaskPersistencePrefsSnapshot | null = null,
      voiceStatusState: VoiceStatus | null = null,
      whatsappState: WhatsAppSettingsSnapshot | null = { enabled: false },
      activeBroker: ActionBroker<Session> | null = null;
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
    let taskStore: TaskStoreRepository | undefined;
    let memoryStore: MemoryStoreRepository | undefined;
    let storageProblem = false;
    try {
      if (
        safeStorage.isEncryptionAvailable() &&
        (process.platform !== "linux" ||
          ["gnome_libsecret", "kwallet", "kwallet5", "kwallet6"].includes(
            safeStorage.getSelectedStorageBackend(),
          ))
      ) {
        const protector = {
          wrap: (s: string) => safeStorage.encryptString(s),
          unwrap: (b: Buffer) => safeStorage.decryptString(b),
        };
        repository = new Repository(
          path.join(app.getPath("userData"), "browser.sqlite"),
          protector,
        );
        taskStore = new TaskStoreRepository(
          path.join(app.getPath("userData"), "tasks.sqlite"),
          protector,
        );
        memoryStore = new MemoryStoreRepository(
          path.join(app.getPath("userData"), "memory.sqlite"),
          protector,
        );
      }
    } catch {
      storageProblem = true;
    }
    storageProblem ||= !repository || !memoryStore;
    taskPrefsState = taskStore
      ? taskStore.taskPrefs()
      : { enabled: false, retentionDays: 7 };
    assistant.setTaskCallbacks({
      onTasksUpdated: (nextTasks, nextMetrics) => {
        tasksState = nextTasks;
        if (assistantState) {
          const match = nextTasks.find(
            (t) => t.command_id === assistantState!.command_id,
          );
          if (
            match &&
            (match.execution_mode !== "background" ||
              assistantState?.command_id === match.command_id)
          ) {
            assistantState = match;
          }
        }
        if (nextMetrics) runtimeMetricsState = nextMetrics;
        if (nextTasks.some((t) => Boolean(t.schedule_id))) {
          void assistant
            .listSchedules()
            .then((scheds) => {
              schedulesState = scheds;
              publish();
            })
            .catch(() => {});
        }
        publish();
      },
      onCheckpoint: (cp) => {
        if (closing || !taskStore) return;
        try {
          if (taskStore.taskPrefs().enabled) {
            taskStore.saveTaskCheckpoint(cp);
          }
        } catch {
          /* Ignore invalid transient checkpoint writes. */
        }
      },
    });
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
        memoryStore?.pruneExpired();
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
    function buildWhatsAppStatusSnapshot(): WhatsAppSettingsSnapshot {
      const base: WhatsAppSettingsSnapshot = whatsappState ?? {
        enabled: false,
      };
      const waTab = tabs.states().find((t) => {
        const u = (t.url || "").toLowerCase();
        const title = (t.title || "").toLowerCase();
        return (
          u.startsWith("https://web.whatsapp.com") ||
          ((u.startsWith("http://127.0.0.1") ||
            u.startsWith("http://localhost")) &&
            title.includes("whatsapp"))
        );
      });
      const openEnv = waTab
        ? waTab.url.toLowerCase().startsWith("https://web.whatsapp.com")
          ? "live_whatsapp"
          : "local_acceptance_fixture"
        : null;
      const readiness = !base.enabled
        ? "disabled"
        : waTab
          ? openEnv === "local_acceptance_fixture"
            ? "fixture_open"
            : "open"
          : "not_open";
      return {
        ...base,
        open_tab_id: waTab?.id ?? null,
        open_environment: openEnv,
        session_readiness: readiness,
      };
    }
    function snapshot() {
      const memConsent = memoryStore ? memoryStore.getConsent() : null;
      const memRecords =
        memoryStore && memConsent?.explicit_memory_enabled && !memConsent.paused
          ? memoryStore.listRecords({ executionScope: "normal" })
          : [];
      const memStoredCount = memoryStore ? memoryStore.countAllStored() : 0;
      return {
        active: tabs.active,
        tabs: tabs.states(),
        backend,
        assistantReady: assistant.ready,
        localModel: assistant.localModel,
        assistant: assistantState,
        tasks: tasksState,
        workflows: workflowsState,
        schedules: schedulesState,
        runtimeMetrics: runtimeMetricsState,
        taskPrefs: taskPrefsState,
        voiceReady: voice.ready,
        voiceStatus: voiceStatusState,
        whatsapp: buildWhatsAppStatusSnapshot(),
        memoryConsent: memConsent,
        memoryRecords: memRecords,
        memoryStoredCount: memStoredCount,
        storageProblem,
        workspaceIssue,
      };
    }
    async function syncMemoryToBackend() {
      if (!memoryStore || closing) return;
      try {
        const consent = memoryStore.getConsent();
        const records = memoryStore.listRecords({ executionScope: "normal" });
        await assistant.syncMemorySnapshot(consent, records);
      } catch {
        /* Ignore sync race if backend channel is still booting or restarting. */
      }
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
        const runOut = await assistant.run(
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
        if (
          runOut.state === "COMPLETED" &&
          runOut.output &&
          typeof runOut.output === "object" &&
          (runOut.output as Record<string, unknown>).action ===
            "memory_consent" &&
          memoryStore
        ) {
          const rawConsent = (
            runOut.output as {
              consent?: {
                explicit_memory_enabled?: boolean;
                paused?: boolean;
              };
            }
          ).consent;
          if (rawConsent) {
            const nextConsent = memoryStore.configureConsent({
              execution_scope: "normal",
              explicit_memory_enabled: rawConsent.explicit_memory_enabled,
              paused: rawConsent.paused,
            });
            if (!nextConsent.explicit_memory_enabled || nextConsent.paused) {
              activeBroker?.revokeMemoryApprovals();
            }
            await syncMemoryToBackend();
            publish();
          }
        }
        return runOut;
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
        if (
          res.execution_mode !== "background" ||
          assistantState?.command_id === res.command_id
        ) {
          assistantState = res;
        }
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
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
        if (
          res.execution_mode !== "background" ||
          assistantState?.command_id === res.command_id
        ) {
          assistantState = res;
        }
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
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
          message_proposal: null,
          memory_proposal: null,
          dispatch_stage: "CANCELLED",
          error: { code: "CANCELLED", message: "Halted by emergency stop." },
        };
      }
      void assistant
        .listTasks()
        .then((resTasks) => {
          tasksState = resTasks.tasks;
          runtimeMetricsState = resTasks.metrics;
          publish();
        })
        .catch(() => {});
      void assistant
        .listSchedules()
        .then((scheds) => {
          schedulesState = scheds;
          if (taskStore?.taskPrefs().enabled) {
            for (const s of scheds) {
              try {
                taskStore.saveTaskSchedule(s);
              } catch {
                /* Skip invalid rows. */
              }
            }
          }
          publish();
        })
        .catch(() => {});
      publish();
      return res;
    });
    win.webContents.ipc.handle("tasks-list", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      const data = await assistant.listTasks();
      tasksState = data.tasks;
      runtimeMetricsState = data.metrics;
      publish();
      return data;
    });
    win.webContents.ipc.handle(
      "task-submit",
      async (e, payload: TaskSubmitPayload) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        const targetId =
          payload?.authorized_tab_id && tabs.has(payload.authorized_tab_id)
            ? payload.authorized_tab_id
            : tabs.active;
        const ctx = targetId ? buildBrowserContext(targetId) : undefined;
        const task = await assistant.submitTask(
          {
            ...payload,
            authorized_tab_id: targetId,
          },
          ctx,
        );
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
        publish();
        return task;
      },
    );
    win.webContents.ipc.handle("task-pause", async (e, taskId: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      if (typeof taskId !== "string" || !taskId)
        throw Error("Invalid task ID.");
      const task = await assistant.pauseTask(taskId);
      const listed = await assistant.listTasks().catch(() => null);
      if (listed) {
        tasksState = listed.tasks;
        runtimeMetricsState = listed.metrics;
      }
      publish();
      return task;
    });
    win.webContents.ipc.handle("task-resume", async (e, taskId: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      if (typeof taskId !== "string" || !taskId)
        throw Error("Invalid task ID.");
      const task = await assistant.resumeTask(taskId);
      const listed = await assistant.listTasks().catch(() => null);
      if (listed) {
        tasksState = listed.tasks;
        runtimeMetricsState = listed.metrics;
      }
      publish();
      return task;
    });
    win.webContents.ipc.handle("task-cancel", async (e, taskId: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      if (typeof taskId !== "string" || !taskId)
        throw Error("Invalid task ID.");
      const task = await assistant.cancelTask(taskId);
      const listed = await assistant.listTasks().catch(() => null);
      if (listed) {
        tasksState = listed.tasks;
        runtimeMetricsState = listed.metrics;
      }
      publish();
      return task;
    });
    win.webContents.ipc.handle("task-delete", async (e, taskId: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      if (typeof taskId !== "string" || !taskId)
        throw Error("Invalid task ID.");
      const res = await assistant.deleteTask(taskId);
      taskStore?.deleteTaskCheckpoint(taskId);
      const listed = await assistant.listTasks().catch(() => null);
      if (listed) {
        tasksState = listed.tasks;
        runtimeMetricsState = listed.metrics;
      }
      publish();
      return res;
    });
    win.webContents.ipc.handle(
      "task-recover",
      async (e, taskId: unknown, tabId?: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (typeof taskId !== "string" || !taskId)
          throw Error("Invalid task ID.");
        const targetTab =
          typeof tabId === "string" && tabId && tabs.has(tabId)
            ? tabId
            : tabs.active;
        const recovered = await assistant.recoverTask(taskId, targetTab);
        taskStore?.deleteTaskCheckpoint(taskId);
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
        publish();
        return recovered;
      },
    );
    win.webContents.ipc.handle("workflows-list", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true)) return [];
      workflowsState = await assistant.listWorkflows();
      publish();
      return workflowsState;
    });
    win.webContents.ipc.handle(
      "workflow-run",
      async (
        e,
        payload: {
          workflow_id: string;
          version?: string;
          inputs?: Record<string, unknown>;
          authorized_tab_id?: string;
          execution_mode?: "foreground" | "background";
          task_owned_tab?: boolean;
          target_url?: string;
          opt_in_confirmed?: boolean;
        },
      ) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        const targetId =
          payload?.authorized_tab_id && tabs.has(payload.authorized_tab_id)
            ? payload.authorized_tab_id
            : tabs.active;
        const res = await assistant.runWorkflow({
          ...payload,
          authorized_tab_id: payload?.task_owned_tab ? "" : targetId,
          execution_mode: payload?.execution_mode ?? "background",
          opt_in_confirmed: payload?.opt_in_confirmed !== false,
        });
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
        publish();
        return res;
      },
    );
    win.webContents.ipc.handle("schedules-list", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true)) return [];
      schedulesState = await assistant.listSchedules();
      publish();
      return schedulesState;
    });
    win.webContents.ipc.handle(
      "schedule-create",
      async (e, payload: ScheduleCreatePayload) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        const targetId =
          payload?.authorized_tab_id && tabs.has(payload.authorized_tab_id)
            ? payload.authorized_tab_id
            : tabs.active;
        const created = await assistant.createSchedule({
          ...payload,
          authorized_tab_id: payload?.allocate_task_tab ? "" : targetId,
        });
        try {
          taskStore?.saveTaskSchedule(created);
        } catch {
          /* Non-persisted unless opt-in is enabled. */
        }
        schedulesState = await assistant.listSchedules();
        publish();
        return created;
      },
    );
    win.webContents.ipc.handle(
      "schedule-update",
      async (e, scheduleId: unknown, patch: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (typeof scheduleId !== "string" || !scheduleId)
          throw Error("Invalid schedule ID.");
        const updated = await assistant.updateSchedule(
          scheduleId,
          (patch || {}) as Record<string, unknown>,
        );
        try {
          taskStore?.saveTaskSchedule(updated);
        } catch {
          /* Skip unless opt-in enabled. */
        }
        schedulesState = await assistant.listSchedules();
        publish();
        return updated;
      },
    );
    win.webContents.ipc.handle(
      "schedule-delete",
      async (e, scheduleId: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (typeof scheduleId !== "string" || !scheduleId)
          throw Error("Invalid schedule ID.");
        const res = await assistant.deleteSchedule(scheduleId);
        taskStore?.deleteTaskSchedule(scheduleId);
        schedulesState = await assistant.listSchedules();
        publish();
        return res;
      },
    );
    win.webContents.ipc.handle(
      "task-persistence-configure",
      (e, enabled: unknown, retentionDays: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("AI access is disabled for this session.");
        if (!taskStore) throw Error("Encrypted task repository unavailable.");
        taskPrefsState = taskStore.configureTaskPersistence(
          enabled,
          retentionDays,
        );
        if (taskPrefsState.enabled) {
          for (const sched of schedulesState) {
            try {
              taskStore.saveTaskSchedule(sched);
            } catch {
              /* Ignore non-local schedules. */
            }
          }
        }
        publish();
        return taskPrefsState;
      },
    );
    win.webContents.ipc.handle("task-checkpoints-clear", (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("AI access is disabled for this session.");
      taskStore?.clearTaskCheckpoints();
      publish();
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
    win.webContents.ipc.handle("whatsapp-settings", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true)) return null;
      const cfg = await assistant.whatsappSettings();
      if (cfg) {
        whatsappState = cfg;
        activeBroker?.setWhatsAppEnabled(Boolean(cfg.enabled));
      }
      publish();
      return buildWhatsAppStatusSnapshot();
    });
    win.webContents.ipc.handle(
      "whatsapp-configure",
      async (e, enabled: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("WhatsApp integration is disabled for this session.");
        const want = Boolean(enabled);
        const cfg = await assistant.configureWhatsApp(want);
        if (cfg) whatsappState = cfg;
        activeBroker?.setWhatsAppEnabled(want);
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
        publish();
        return buildWhatsAppStatusSnapshot();
      },
    );
    win.webContents.ipc.handle("whatsapp-open", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("WhatsApp integration is disabled for this session.");
      const existing = tabs
        .states()
        .find((t) =>
          t.url.toLowerCase().startsWith("https://web.whatsapp.com"),
        );
      if (existing) {
        tabs.select(existing.id);
        publish();
        return { ok: true, tab_id: existing.id };
      }
      const id = tabs.create();
      tabs.select(id);
      await tabs.get(id).navigate("https://web.whatsapp.com/");
      publish();
      return { ok: true, tab_id: id };
    });
    win.webContents.ipc.handle("whatsapp-reset-context", async (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true)) return;
      await assistant.resetConversation();
      if (
        assistantState?.capability?.startsWith("whatsapp.") ||
        assistantState?.message_proposal
      ) {
        assistantState = null;
      }
      publish();
    });
    win.webContents.ipc.handle("memory-state", (e) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("Personal memory is disabled in Private windows.");
      if (!memoryStore)
        throw Error("Encrypted personal memory store unavailable.");
      const consent = memoryStore.getConsent();
      const records = memoryStore.listRecords({ executionScope: "normal" });
      return {
        consent,
        records,
        storedCount: memoryStore.countAllStored(),
      };
    });
    win.webContents.ipc.handle(
      "memory-configure-consent",
      async (e, patch: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error(
            "Personal memory settings are unavailable in Private windows.",
          );
        if (!memoryStore)
          throw Error("Encrypted personal memory store unavailable.");
        const obj = (patch && typeof patch === "object" ? patch : {}) as Record<
          string,
          unknown
        >;
        const updated = memoryStore.configureConsent({
          execution_scope: "normal",
          explicit_memory_enabled:
            typeof obj.explicit_memory_enabled === "boolean"
              ? obj.explicit_memory_enabled
              : undefined,
          paused: typeof obj.paused === "boolean" ? obj.paused : undefined,
          retention_days:
            typeof obj.retention_days === "number"
              ? obj.retention_days
              : undefined,
          behavioral_observation_enabled:
            typeof obj.behavioral_observation_enabled === "boolean"
              ? obj.behavioral_observation_enabled
              : undefined,
          routine_learning_enabled:
            typeof obj.routine_learning_enabled === "boolean"
              ? obj.routine_learning_enabled
              : undefined,
          proactive_suggestions_enabled:
            typeof obj.proactive_suggestions_enabled === "boolean"
              ? obj.proactive_suggestions_enabled
              : undefined,
        });
        if (!updated.explicit_memory_enabled || updated.paused) {
          activeBroker?.revokeMemoryApprovals();
        }
        await syncMemoryToBackend();
        const listed = await assistant.listTasks().catch(() => null);
        if (listed) {
          tasksState = listed.tasks;
          runtimeMetricsState = listed.metrics;
        }
        publish();
        return updated;
      },
    );
    win.webContents.ipc.handle(
      "memory-search",
      (e, query?: unknown, category?: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("Personal memory cannot be searched in Private windows.");
        if (!memoryStore)
          throw Error("Encrypted personal memory store unavailable.");
        const consent = memoryStore.getConsent();
        const storedCount = memoryStore.countAllStored();
        if (!consent.explicit_memory_enabled || consent.paused) {
          return {
            allowed: false,
            blocked_reason: !consent.explicit_memory_enabled
              ? "MEMORY_DISABLED"
              : "MEMORY_PAUSED",
            items: [],
            storedCount,
          };
        }
        const q = typeof query === "string" ? query.trim().toLowerCase() : "";
        const cat =
          typeof category === "string" && category !== "all" ? category : null;
        let recs = memoryStore.listRecords({ executionScope: "normal" });
        if (cat) recs = recs.filter((r) => r.category === cat);
        if (q) {
          recs = recs.filter(
            (r) =>
              r.summary.toLowerCase().includes(q) ||
              r.value.toLowerCase().includes(q) ||
              r.key.toLowerCase().includes(q),
          );
        }
        return {
          allowed: true,
          items: recs,
          storedCount,
        };
      },
    );
    win.webContents.ipc.handle("memory-create", async (e, input: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("Personal memory cannot be modified in Private windows.");
      if (!memoryStore)
        throw Error("Encrypted personal memory store unavailable.");
      const obj = (input && typeof input === "object" ? input : {}) as Record<
        string,
        unknown
      >;
      const cat = String(obj.category || "preference") as MemoryCategory;
      const summary = String(obj.summary || "").trim();
      const value = String(obj.value || summary).trim();
      const rec = memoryStore.createRecord({
        executionScope: "normal",
        category: cat,
        key: String(obj.key || ""),
        summary,
        value,
        site_url: typeof obj.site_url === "string" ? obj.site_url : undefined,
        source: "ui_memory_center",
        confirmed: true,
        provenance: "Explicit Memory Center entry",
      });
      await syncMemoryToBackend();
      publish();
      return rec;
    });
    win.webContents.ipc.handle("memory-update", async (e, input: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("Personal memory cannot be modified in Private windows.");
      if (!memoryStore)
        throw Error("Encrypted personal memory store unavailable.");
      const obj = (input && typeof input === "object" ? input : {}) as Record<
        string,
        unknown
      >;
      const rec = memoryStore.updateRecord({
        executionScope: "normal",
        memory_id: String(obj.memory_id || ""),
        expected_revision: Number(obj.expected_revision || 1),
        category: obj.category
          ? (String(obj.category) as MemoryCategory)
          : undefined,
        key: typeof obj.key === "string" ? obj.key : undefined,
        summary: typeof obj.summary === "string" ? obj.summary : undefined,
        value: typeof obj.value === "string" ? obj.value : undefined,
        site_url: typeof obj.site_url === "string" ? obj.site_url : undefined,
        source: "ui_memory_center",
      });
      await syncMemoryToBackend();
      publish();
      return rec;
    });
    win.webContents.ipc.handle(
      "memory-delete",
      async (e, memoryId: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("Personal memory cannot be deleted in Private windows.");
        if (!memoryStore)
          throw Error("Encrypted personal memory store unavailable.");
        if (typeof memoryId !== "string" || !memoryId)
          throw Error("Invalid memory record identifier.");
        const deleted = memoryStore.deleteRecord(memoryId, {
          executionScope: "normal",
        });
        await syncMemoryToBackend();
        publish();
        return { deleted };
      },
    );
    win.webContents.ipc.handle(
      "memory-clear-all",
      async (e, confirmClearAll: unknown) => {
        trusted(e);
        if (!privacy.permits(profile, "ai", true))
          throw Error("Personal memory cannot be cleared in Private windows.");
        if (!memoryStore)
          throw Error("Encrypted personal memory store unavailable.");
        if (confirmClearAll !== true) {
          throw Error(
            "Explicit confirmation is required before permanently erasing all personal memories.",
          );
        }
        const res = memoryStore.clearAll("normal");
        activeBroker?.revokeMemoryApprovals();
        await syncMemoryToBackend();
        publish();
        return res;
      },
    );
    win.webContents.ipc.handle("memory-export", (e, options?: unknown) => {
      trusted(e);
      if (!privacy.permits(profile, "ai", true))
        throw Error("Personal memory cannot be exported in Private windows.");
      if (!memoryStore)
        throw Error("Encrypted personal memory store unavailable.");
      const obj = (
        options && typeof options === "object" ? options : {}
      ) as Record<string, unknown>;
      return memoryStore.exportRecords({
        executionScope: "normal",
        memoryIds: Array.isArray(obj.memoryIds)
          ? obj.memoryIds.map((x) => String(x))
          : undefined,
        acknowledgePlaintextExport: obj.acknowledgePlaintextExport === true,
      });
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
        ...(isolatedTestWindow ? { x: -3200, y: 0, skipTaskbar: true } : {}),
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
            memoryStore: memoryStore ?? null,
            onMemoryChanged: () => {
              publish();
            },
          });
          activeBroker = broker;
          assistant.setChannel(channel, broker);
          voice.setChannel(channel);
          void syncMemoryToBackend();
          void assistant
            .whatsappSettings()
            .then((cfg) => {
              if (cfg) {
                whatsappState = cfg;
                broker.setWhatsAppEnabled(Boolean(cfg.enabled));
                publish();
              }
            })
            .catch(() => {});
          void (async () => {
            try {
              if (taskStore && taskStore.taskPrefs().enabled) {
                const savedCheckpoints = taskStore.listTaskCheckpoints(
                  Date.now(),
                  true,
                );
                if (savedCheckpoints.length) {
                  await assistant.restoreCheckpoints(
                    savedCheckpoints as unknown as Array<
                      Record<string, unknown>
                    >,
                  );
                }
                const savedSchedules = taskStore.listTaskSchedules();
                if (savedSchedules.length) {
                  schedulesState = await assistant.restoreSchedules(
                    savedSchedules as unknown as Array<Record<string, unknown>>,
                  );
                }
              }
              const [wfs, listed, scheds] = await Promise.all([
                assistant.listWorkflows().catch(() => []),
                assistant.listTasks().catch(() => null),
                assistant.listSchedules().catch(() => []),
              ]);
              workflowsState = wfs;
              if (listed) {
                tasksState = listed.tasks;
                runtimeMetricsState = listed.metrics;
              }
              if (scheds.length) schedulesState = scheds;
              publish();
            } catch {
              /* Ignore startup sync cancellation on shutdown. */
            }
          })();
          void voice
            .status()
            .then((st) => {
              voiceStatusState = st;
              publish();
            })
            .catch(() => {});
        } else {
          activeBroker = null;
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
        taskStore?.close();
        memoryStore?.close();
        win.destroy();
      });
    });
    await win.loadFile(shellFile);
  });
app.on("window-all-closed", () => app.quit());
