import { BrowserWindow, dialog, shell } from "electron";
import type { Session, WebContents, IpcMainInvokeEvent } from "electron";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { DownloadManager } from "./download-manager";
import { authorize } from "./ipc-auth";
import type { DownloadAction } from "./download-types";

function denyDownload(event: Electron.Event) {
  event.preventDefault();
}

export function installDownloads(
  win: BrowserWindow,
  profile: Session,
  tabFor: (contents: WebContents) => string | undefined,
  isClosing: () => boolean,
  scope: "normal" | "private" = "normal",
) {
  if (profile.isPersistent() !== (scope === "normal"))
    throw Error("Unexpected download profile");
  const manager = new DownloadManager(scope),
    file = path.join(
      __dirname,
      scope === "private" ? "private-downloads.html" : "downloads.html",
    );
  let panel: BrowserWindow | undefined,
    prompting = false;
  const unsubscribe = manager.subscribe((row) => {
    if (
      panel &&
      !panel.isDestroyed() &&
      panel.webContents.getURL() === pathToFileURL(file).href
    )
      panel.webContents.send("download-updated", row);
  });
  function guard(e: IpcMainInvokeEvent) {
    authorize(e, panel?.webContents, pathToFileURL(file).href, isClosing());
  }
  function willDownload(
    event: Electron.Event,
    item: Electron.DownloadItem,
    contents: WebContents,
  ) {
    try {
      const id =
        contents && !contents.isDestroyed() && contents.session === profile
          ? tabFor(contents)
          : undefined;
      if (!id || prompting || isClosing()) {
        event.preventDefault();
        return;
      }
      prompting = true;
      try {
        const accepted = manager.accept(
          item,
          {
            tabId: id,
            origin: item.getInitiatorOrigin(),
            normal: profile.isPersistent(),
          },
          (row) => {
            const approved = dialog.showMessageBoxSync(win, {
              type: row.warning ? "warning" : "question",
              message: row.warning
                ? "Download a potentially dangerous file?"
                : "Download this file?",
              detail: [
                ...(scope === "private"
                  ? ["Private download: saved files remain on your device."]
                  : []),
                row.site,
                row.name,
                row.total > 0 ? row.total + " bytes" : "Size unknown",
              ].join("\n"),
              buttons: ["Cancel", "Choose folder…"],
              defaultId: 0,
              cancelId: 0,
            });
            if (approved !== 1 || isClosing()) return;
            const folder = dialog.showOpenDialogSync(win, {
              title: "Choose download destination",
              buttonLabel: "Save here",
              properties: ["openDirectory", "createDirectory"],
            })?.[0];
            if (!isClosing()) return folder;
          },
        );
        if (!accepted) event.preventDefault();
      } finally {
        prompting = false;
      }
    } catch {
      event.preventDefault();
    }
  }
  profile.on("will-download", willDownload);
  return {
    async show() {
      if (panel) {
        panel.focus();
        return;
      }
      const isolatedWindow = process.env.YASHNA_TEST_WINDOW_ISOLATED === "1";
      panel = new BrowserWindow({
        parent: win,
        width: 820,
        height: 570,
        ...(isolatedWindow ? { x: -3200, y: 0, skipTaskbar: true } : {}),
        title: scope === "private" ? "Private downloads" : "Downloads",
        webPreferences: {
          session: win.webContents.session,
          sandbox: true,
          contextIsolation: true,
          nodeIntegration: false,
          devTools: false,
          preload: path.join(__dirname, "downloads-preload.cjs"),
        },
      });
      panel.webContents.ipc.handle("download-list", (e) => {
        guard(e);
        return manager.list();
      });
      panel.webContents.ipc.handle(
        "download-action",
        async (e, id: unknown, action: DownloadAction) => {
          guard(e);
          if (typeof id !== "string") throw Error("Invalid download");
          try {
            if (action === "open" || action === "reveal") {
              const target = manager.completed(id);
              if (action === "reveal") {
                shell.showItemInFolder(target.path);
                return;
              }
              if (
                target.warning &&
                dialog.showMessageBoxSync(panel!, {
                  type: "warning",
                  message: "Open this potentially dangerous file?",
                  detail: target.name,
                  buttons: ["Cancel", "Open file"],
                  defaultId: 0,
                  cancelId: 0,
                }) !== 1
              )
                return;
              if (await shell.openPath(manager.completed(id).path))
                throw Error();
            } else manager.control(id, action);
          } catch {
            throw Error("Download action unavailable");
          }
        },
      );

      panel.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
      panel.webContents.on("will-navigate", (e) => e.preventDefault());
      panel.webContents.on("will-redirect", (e) => e.preventDefault());
      panel.once("closed", () => {
        panel = undefined;
      });
      await panel.loadFile(file);
    },
    async close() {
      profile.off("will-download", willDownload);
      profile.on("will-download", denyDownload);
      unsubscribe();
      panel?.destroy();
      await manager.shutdown();
    },
  };
}
