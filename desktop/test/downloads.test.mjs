import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import {
  mkdtempSync,
  writeFileSync,
  readFileSync,
  readdirSync,
  rmSync,
  symlinkSync,
  unlinkSync,
} from "node:fs";
import path from "node:path";
import { tmpdir } from "node:os";
import { DownloadManager } from "../src/download-manager.ts";
import { filename, caution, stageDownload } from "../src/download-files.ts";
import { authorize } from "../src/ipc-auth.ts";

class Item extends EventEmitter {
  constructor(name = "report.pdf") {
    super();
    this.name = name;
    this.received = 0;
    this.paused = false;
    this.resumable = true;
  }
  getMimeType() {
    return "application/octet-stream";
  }
  getFilename() {
    return this.name;
  }
  getURL() {
    return "https://cdn.example.org/document";
  }
  getTotalBytes() {
    return 100;
  }
  getReceivedBytes() {
    return this.received;
  }
  getCurrentBytesPerSecond() {
    return 10;
  }
  setSavePath(file) {
    this.file = file;
  }
  isPaused() {
    return this.paused;
  }
  canResume() {
    return this.resumable;
  }
  pause() {
    this.paused = true;
  }
  resume() {
    this.paused = false;
    this.emit("updated", {}, "progressing");
  }
  cancel() {
    this.emit("done", {}, "cancelled");
  }
  complete(data) {
    writeFileSync(this.file, data);
    this.received = data.length;
    this.emit("done", {}, "completed");
  }
}
const source = {
  tabId: "test-tab",
  origin: "https://example.org",
  normal: true,
};
function folder(t) {
  const dir = mkdtempSync(path.join(tmpdir(), "yashna-dl-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}
test("native event adapter requires approval and a known HTTP website tab", (t) => {
  const root = folder(t),
    manager = new DownloadManager(),
    item = new Item();
  let asked = 0;
  const approve = () => {
    asked++;
    return root;
  };
  for (const invalid of [
    undefined,
    { ...source, normal: false },
    { ...source, origin: "file:///" },
    { ...source, origin: "null" },
    { ...source, tabId: "" },
  ])
    assert.equal(manager.accept(item, invalid, approve), false);
  assert.equal(asked, 0);
  assert.equal(
    manager.accept(item, source, () => undefined),
    false,
  );
  assert.equal(manager.list()[0].state, "cancelled");
  assert.equal(item.file, undefined);
  assert.deepEqual(readdirSync(root), []);
});
test("simultaneous completed transfers retain separate identity and never overwrite", (t) => {
  const dir = folder(t),
    m = new DownloadManager();
  writeFileSync(path.join(dir, "report.pdf"), "original");
  const a = new Item(),
    b = new Item();
  m.accept(a, source, () => dir);
  m.accept(b, { ...source, tabId: "other" }, () => dir);
  const [second, first] = m.list();
  assert.notEqual(first.id, second.id);
  assert.throws(() => m.capability(first.id, "other", source.origin));
  assert.throws(() =>
    m.capability(first.id, source.tabId, "https://wrong.example"),
  );
  const cap = m.capability(first.id, source.tabId, source.origin),
    events = [];
  const off = cap.observe((row) => events.push(row));
  b.complete("SECOND");
  a.received = 40;
  a.emit("updated", {}, "progressing");
  assert.equal(events.length, 1);
  assert.equal(events[0].eta, 6);
  cap.control("pause");
  assert.equal(m.list()[1].state, "paused");
  cap.control("resume");
  assert.equal(m.list()[1].state, "active");
  a.complete("FIRST");
  off();
  assert.equal(events.at(-1).state, "completed");
  assert.throws(() => cap.control("resume"));
  assert.equal(readFileSync(path.join(dir, "report.pdf"), "utf8"), "original");
  assert.equal(readFileSync(m.completed(first.id).path, "utf8"), "FIRST");
  assert.equal(readFileSync(m.completed(second.id).path, "utf8"), "SECOND");
  assert.deepEqual(readdirSync(dir).sort(), [
    "report (1).pdf",
    "report (2).pdf",
    "report.pdf",
  ]);
  assert.ok(!JSON.stringify(events).includes(dir));
  writeFileSync(m.completed(first.id).path, "replacement content");
  assert.throws(() => m.completed(first.id));
});
test("interruption, unsupported resume, cancellation and shutdown release partials", async (t) => {
  const dir = folder(t),
    m = new DownloadManager(),
    a = new Item();
  m.accept(a, source, () => dir);
  const id = m.list()[0].id;
  writeFileSync(a.file + ".crdownload", "part");
  a.emit("updated", {}, "interrupted");
  assert.equal(m.list()[0].resumable, true);
  m.control(id, "resume");
  a.resumable = false;
  a.emit("updated", {}, "interrupted");
  assert.throws(() => m.control(id, "resume"));
  a.emit("done", {}, "interrupted");
  assert.equal(m.list()[0].state, "failed");
  assert.throws(() => m.completed(id));
  assert.deepEqual(readdirSync(dir), []);
  const b = new Item();
  m.accept(b, source, () => dir);
  m.control(m.list()[0].id, "cancel");
  const c = new Item();
  m.accept(c, source, () => dir);
  await m.shutdown();
  assert.equal(m.list()[0].state, "cancelled");
  assert.deepEqual(readdirSync(dir), []);
  assert.equal(
    m.accept(new Item(), source, () => dir),
    false,
  );
});
test("path normalization, link rejection and file type warnings", (t) => {
  const dir = folder(t);
  for (const [name, wanted] of [
    ["../report.pdf", "report.pdf"],
    ["C:\\dir\\CON.txt", "_CON.txt"],
    [".hidden", "hidden"],
    ["x\u202Efdp.exe", "x_fdp.exe"],
    ["file.txt:stream", "file.txt_stream"],
    ["...", "download"],
  ])
    assert.equal(filename(name), wanted);
  assert.ok(caution("photo.jpg.exe"));
  assert.equal(caution("notes.txt"), false);
  assert.throws(() => stageDownload("relative", "notes.txt"));
  assert.throws(() => stageDownload("//remote/share", "notes.txt"));
  const target = stageDownload(dir, "../safe.txt");
  assert.ok(target.file.startsWith(dir + path.sep));
  // An unexpected object must never be published as the download.
  if (process.platform !== "win32") {
    symlinkSync(path.join(dir, "outside"), target.file);
    assert.throws(() => target.finish());
    unlinkSync(target.file);
  }
  target.cleanup();
  assert.deepEqual(readdirSync(dir), []);
});
test("download IPC rejects another renderer, subframe, wrong document and closing window", () => {
  const url = "file:///downloads.html",
    frame = { url },
    panel = { mainFrame: frame, isDestroyed: () => false };
  const valid = { sender: panel, senderFrame: frame };
  authorize(valid, panel, url, false);
  for (const bad of [
    { ...valid, sender: {} },
    { ...valid, senderFrame: { url } },
    { ...valid, senderFrame: null },
  ])
    assert.throws(() => authorize(bad, panel, url, false));
  assert.throws(() => authorize(valid, panel, "file:///library.html", false));
  assert.throws(() => authorize(valid, panel, url, true));
});

test("built panel renders transfer events and dispatches explicit ID-only commands", async () => {
  const { JSDOM } = await import("jsdom");
  const dom = new JSDOM(readFileSync("dist/downloads.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom,
    doc = window.document;
  let update;
  const calls = [],
    row = {
      id: "d",
      tabId: "t",
      site: source.origin,
      name: "report.pdf",
      warning: false,
      state: "active",
      received: 10,
      total: 100,
      speed: 5,
      eta: 18,
      resumable: false,
    };
  window.downloads = {
    list: async () => [row],
    listen: (cb) => {
      update = cb;
      return () => {};
    },
    act: async (...args) => {
      calls.push(args);
    },
  };
  async function button(label) {
    for (let n = 0; n < 100; n++) {
      const b = [...doc.querySelectorAll("button")].find(
        (b) => b.textContent === label,
      );
      if (b) return b;
      await new Promise((r) => setTimeout(r, 10));
    }
    throw Error("Missing control");
  }
  try {
    window.eval(readFileSync("dist/downloads.js", "utf8"));
    (await button("Pause")).click();
    assert.match(doc.body.textContent, /18 s remaining/);
    update({ ...row, state: "completed", received: 100, speed: 0, eta: null });
    (await button("Show in folder")).click();
    (await button("Open file")).click();
    assert.deepEqual(calls, [
      ["d", "pause"],
      ["d", "reveal"],
      ["d", "open"],
    ]);
  } finally {
    window.close();
  }
});

test("approved private downloads belong only to their window and leave only the saved file", async (t) => {
  const dir = folder(t),
    privateSource = { ...source, normal: false };
  const privateManager = new DownloadManager("private"),
    normalManager = new DownloadManager();
  const item = new Item();
  assert.equal(
    privateManager.accept(item, source, () => dir),
    false,
  );
  assert.equal(
    normalManager.accept(item, privateSource, () => dir),
    false,
  );
  assert.equal(
    privateManager.accept(item, privateSource, () => undefined),
    false,
  );
  assert.equal(
    privateManager.accept(item, privateSource, () => dir),
    true,
  );
  const id = privateManager.list()[0].id;
  assert.deepEqual(normalManager.list(), []);
  assert.throws(() => normalManager.control(id, "cancel"));
  assert.throws(() =>
    privateManager.capability(id, source.tabId, source.origin),
  );
  item.complete("retained");
  const saved = privateManager.completed(id).path;
  assert.throws(() => normalManager.completed(id));
  privateManager.accept(new Item("unfinished.txt"), privateSource, () => dir);
  await privateManager.shutdown();
  assert.deepEqual(privateManager.list(), []);
  assert.throws(() => privateManager.completed(id));
  assert.deepEqual(readdirSync(dir), ["report.pdf"]);
  assert.equal(readFileSync(saved, "utf8"), "retained");
});
