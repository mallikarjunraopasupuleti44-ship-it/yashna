import { randomUUID } from "node:crypto";
import { EventEmitter } from "node:events";
import type { DownloadItem } from "electron";
import { filename, caution, stageDownload } from "./download-files.ts";
import type { DownloadRow, TransferAction } from "./download-types";
type Target = ReturnType<typeof stageDownload>;
type RecordEntry = {
  row: DownloadRow;
  item?: DownloadItem;
  file?: ReturnType<Target["finish"]>;
};
export interface DownloadSource {
  tabId: string;
  origin: string;
  normal: boolean;
}
export class DownloadManager {
  private records = new Map<string, RecordEntry>();
  private events = new EventEmitter();
  private stopped = false;
  private readonly scope: "normal" | "private";
  constructor(scope: "normal" | "private" = "normal") {
    this.scope = scope;
  }
  subscribe(cb: (row: DownloadRow) => void) {
    this.events.on("change", cb);
    return () => this.events.off("change", cb);
  }
  list() {
    return Array.from(this.records.values(), (r) => ({ ...r.row })).reverse();
  }
  private emit(r: RecordEntry) {
    this.events.emit("change", { ...r.row });
  }
  // Called synchronously during will-download. Only main supplies the native
  // user approval callback. A rejected request must be prevented by the caller.
  accept(
    item: DownloadItem,
    source: DownloadSource | undefined,
    approve: (row: Readonly<DownloadRow>) => string | undefined,
  ) {
    if (
      this.stopped ||
      !source ||
      source.normal !== (this.scope === "normal") ||
      !source.tabId
    )
      return false;
    let origin: URL;
    try {
      origin = new URL(source.origin);
      const resource = new URL(item.getURL());
      if (
        !["http:", "https:"].includes(origin.protocol) ||
        origin.origin !== source.origin ||
        !(
          ["http:", "https:"].includes(resource.protocol) ||
          (resource.protocol === "blob:" && resource.origin === origin.origin)
        )
      )
        return false;
    } catch {
      return false;
    }
    const name = filename(item.getFilename());
    const row: DownloadRow = {
      id: randomUUID(),
      tabId: source.tabId,
      site: origin.origin,
      name,
      warning: caution(name, item.getMimeType()),
      state: "active",
      received: 0,
      total: item.getTotalBytes(),
      speed: 0,
      eta: null,
      resumable: false,
    };
    const r: RecordEntry = { row };
    const folder = approve({ ...row });
    this.records.set(row.id, r);
    if (!folder || this.stopped) {
      row.state = "cancelled";
      this.emit(r);
      return false;
    }
    let stage: Target | undefined;
    try {
      stage = stageDownload(folder, name);
      item.setSavePath(stage.file);
    } catch {
      stage?.cleanup();
      row.detail = "Could not prepare the selected folder.";
      row.state = "failed";
      this.emit(r);
      return false;
    }
    const target = stage;
    r.item = item;
    function metrics() {
      row.received = item.getReceivedBytes();
      row.total = item.getTotalBytes();
      row.speed = row.state === "active" ? item.getCurrentBytesPerSecond() : 0;
      row.eta =
        row.total > 0 && row.speed > 0
          ? Math.ceil(Math.max(0, row.total - row.received) / row.speed)
          : null;
    }
    const update = (_e: unknown, state: string) => {
      row.state =
        state === "interrupted"
          ? "interrupted"
          : item.isPaused()
            ? "paused"
            : "active";
      row.resumable =
        (row.state === "paused" || row.state === "interrupted") &&
        item.canResume();
      metrics();
      this.emit(r);
    };
    item.on("updated", update);
    item.once("done", (_event, state) => {
      item.removeListener("updated", update);
      row.state =
        state === "completed"
          ? "completed"
          : state === "cancelled"
            ? "cancelled"
            : "failed";
      if (row.state === "failed")
        row.detail =
          "Transfer interrupted. Start the download again from the website.";
      try {
        metrics();
        if (row.state === "completed") {
          r.file = target.finish();
          row.name = r.file.name;
        }
      } catch {
        row.detail =
          "Could not finalize the file. Check free space and choose a local folder with hard-link support.";
        row.state = "failed";
      } finally {
        r.item = undefined;
        row.resumable = false;
        target.cleanup();
        this.emit(r);
      }
    });
    this.emit(r);
    return true;
  }
  control(id: string, action: TransferAction) {
    const r = this.records.get(id),
      item = r?.item;
    if (this.stopped || !r || !item) throw Error("Transfer unavailable");
    switch (action) {
      case "cancel":
        item.cancel();
        return;
      case "pause":
        if (r.row.state !== "active") break;
        item.pause();
        if (item.isPaused()) {
          r.row.state = "paused";
          r.row.speed = 0;
          r.row.eta = null;
          r.row.resumable = item.canResume();
        }
        this.emit(r);
        return;
      case "resume":
        if (
          !["paused", "interrupted"].includes(r.row.state) ||
          !item.canResume()
        )
          break;
        item.resume();
        return;
    }
    throw Error("Action unavailable");
  }
  // A broker may grant these closures for ONE already-approved transfer.
  // They cannot choose a path, authorize a new transfer or open a file.
  capability(id: string, tabId: string, origin: string) {
    const r = this.records.get(id);
    if (
      this.scope === "private" ||
      !r?.item ||
      r.row.tabId !== tabId ||
      r.row.site !== origin
    )
      throw Error("Transfer unavailable");
    return Object.freeze({
      control: (action: TransferAction) => this.control(id, action),
      observe: (cb: (row: DownloadRow) => void) =>
        this.subscribe((row) => {
          if (row.id === id) cb(row);
        }),
    });
  }
  completed(id: string) {
    const r = this.records.get(id);
    if (r?.row.state !== "completed" || !r.file)
      throw Error("File unavailable");
    return { path: r.file.resolve(), name: r.row.name, warning: r.row.warning };
  }
  async shutdown() {
    this.stopped = true;
    const active = Array.from(this.records.values()).filter((r) => r.item);
    await Promise.all(
      active.map(
        (r) =>
          new Promise<void>((resolve) => {
            const item = r.item!;
            const timeout = setTimeout(resolve, 2500);
            item.once("done", () => {
              clearTimeout(timeout);
              resolve();
            });
            item.cancel();
          }),
      ),
    );
    if (this.scope === "private") {
      this.records.clear();
      this.events.removeAllListeners();
    }
  }
}
