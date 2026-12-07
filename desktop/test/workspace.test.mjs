import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { Repository } from "../src/repository.ts";
import { Workspace, restoreAddress } from "../src/workspace.ts";
import { lazyTab } from "../src/lazy-tab.ts";
import { TabManager } from "../src/tabs.ts";
import { authorize } from "../src/ipc-auth.ts";
const protector = { wrap: (s) => Buffer.from(s), unwrap: (b) => b.toString() };
const prefs = { enabled: true, mode: "continue", sites: [] };
function fixture(t) {
  const dir = mkdtempSync(path.join(tmpdir(), "yashna-workspace-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, "browser.sqlite");
  return { file, open: () => new Repository(file, protector) };
}
function layout() {
  const tabs = [
    "https://example.test/",
    "https://en.wikipedia.org/wiki/Chromium",
    "",
  ].map((url) => ({ id: randomUUID(), url, scope: "normal" }));
  return { tabs, active: tabs[1].id };
}
test("clean and abrupt process exits preserve encrypted order, selected tab and workspace identity", (t) => {
  for (const clean of [false, true]) {
    const f = fixture(t),
      snapshot = layout();
    const script = `import {Repository} from './src/repository.ts';import {Workspace} from './src/workspace.ts';
 const repo=new Repository(process.argv[1],{wrap:s=>Buffer.from(s),unwrap:b=>b.toString()});
 const ws=new Workspace(repo);ws.start(()=>false);ws.configure(${JSON.stringify(prefs)});
 ws.save(JSON.parse(process.argv[2]),${clean});process.stdout.write(ws.id);
 ${clean ? "repo.close()" : "process.exit(13)"};`;
    const child = spawnSync(
      process.execPath,
      ["--input-type=module", "-e", script, f.file, JSON.stringify(snapshot)],
      { encoding: "utf8" },
    );
    assert.equal(child.status, clean ? 0 : 13, child.stderr);
    const db = f.open(),
      ws = new Workspace(db);
    let prompts = 0;
    assert.equal(ws.id, child.stdout);
    assert.deepEqual(
      ws.start(() => {
        prompts++;
        return true;
      }),
      snapshot,
    );
    assert.equal(prompts, clean ? 0 : 1);
    db.close();
    assert.equal(readFileSync(f.file).includes("en.wikipedia.org"), false);
  }
});
test("crash approval is required and a second failed recovery starts blank", (t) => {
  for (const accept of [false, true]) {
    const db = fixture(t).open(),
      w = new Workspace(db),
      saved = layout();
    w.start(() => false);
    w.configure(prefs);
    w.save(saved);
    const recovery = new Workspace(db);
    assert.deepEqual(
      recovery.start(() => accept),
      accept ? saved : null,
    );
    // Simulate failure after the durable recovery marker, before normal shutdown.
    assert.equal(
      new Workspace(db).start(() => assert.fail("Repeated crash prompt")),
      null,
    );
    db.close();
  }
});
test("defaults, configured sites, disabling, clear and scoped grants", (t) => {
  const db = fixture(t).open(),
    w = new Workspace(db);
  const saved = layout();
  assert.equal(
    w.start(() => false),
    null,
  );
  w.save(saved, true);
  assert.equal(db.loadWorkspace().layout, null);
  w.configure({
    enabled: false,
    mode: "sites",
    sites: ["https://example.test/"],
  });
  assert.equal(
    new Workspace(db).start(() => false).tabs[0].url,
    "https://example.test/",
  );
  w.configure(prefs);
  w.save(saved);
  assert.throws(() => w.grant(randomUUID(), () => true));
  assert.throws(() => w.grant(w.id, () => false));
  const once = w.grant(w.id, () => true);
  assert.deepEqual(once(), saved);
  assert.throws(once);
  const expired = w.grant(w.id, () => true);
  w.configure({ enabled: false, mode: "new", sites: [] });
  assert.throws(expired);
  assert.equal(db.loadWorkspace().layout, null);
  const reset = Workspace.reset(db);
  assert.notEqual(reset.id, w.id);
  assert.equal(reset.settings.enabled, false);
  db.close();
});
test("corrupt, unknown-version and invalid layouts fail closed without damaging bookmarks", (t) => {
  const f = fixture(t);
  let db = f.open(),
    w = new Workspace(db);
  w.start(() => false);
  w.configure(prefs);
  w.save(layout(), true);
  db.save(undefined, "https://example.test/", "Keep", "");
  const valid = db.loadWorkspace();
  for (const patch of [
    { version: 77 },
    { layout: { tabs: [] } },
    { layout: { ...valid.layout, active: randomUUID() } },
    {
      layout: {
        ...valid.layout,
        tabs: [valid.layout.tabs[0], valid.layout.tabs[0]],
      },
    },
    {
      layout: {
        ...valid.layout,
        tabs: valid.layout.tabs.map((t) => ({ ...t, url: "file:///bad" })),
      },
    },
    {
      layout: {
        ...valid.layout,
        tabs: valid.layout.tabs.map((t) => ({ ...t, scope: "private" })),
      },
    },
  ]) {
    db.writeWorkspace({ ...valid, ...patch });
    assert.throws(() => new Workspace(db));
  }
  db.close();
  const raw = new DatabaseSync(f.file);
  raw.exec("UPDATE workspace SET payload=x'0001'");
  raw.close();
  db = f.open();
  assert.throws(() => new Workspace(db));
  assert.equal(db.list("bookmark")[0].title, "Keep");
  assert.equal(Workspace.reset(db).settings.mode, "new");
  db.close();
});
test("lazy restoration materializes only selected or explicitly targeted tabs", () => {
  const loaded = [],
    views = [];
  const saved = layout();
  const factory = (id, initial) =>
    lazyTab(id, initial, true, () => {
      views.push(id);
      const state = {
        id,
        url: "",
        title: "",
        back: false,
        forward: false,
        loading: false,
        error: "",
      };
      return {
        state,
        resize() {},
        owns() {
          return false;
        },
        show() {},
        dispose() {},
        action() {},
        async navigate(url) {
          loaded.push([id, url]);
          state.url = url;
        },
      };
    });
  const tabs = new TabManager(factory, () => {});
  tabs.restore(saved);
  assert.deepEqual(views, [saved.active]);
  assert.deepEqual(loaded, [[saved.active, saved.tabs[1].url]]);
  assert.deepEqual(
    tabs.states().map((t) => tabs.get(t.id).checkpoint()),
    saved.tabs,
  );
  tabs.select(saved.tabs[0].id);
  tabs.select(saved.active);
  assert.equal(views.length, 2);
  assert.equal(loaded.length, 2);
  tabs.close(saved.tabs[2].id);
  assert.equal(views.length, 2);
  assert.equal(
    lazyTab(randomUUID(), "https://private.test/", false, () =>
      assert.fail(),
    ).checkpoint(),
    null,
  );
});
test("session URL and settings boundaries remove secrets and reject non-shell IPC", () => {
  for (const raw of [
    "file:///private",
    "javascript:alert(1)",
    "https://x:y@example.org/",
    "https://example.org/reset/abc",
    "https://example.org/oauth/callback#secret",
  ])
    assert.equal(restoreAddress(raw), "");
  assert.equal(restoreAddress("https://example.org/pay/confirm?otp=123#x"), "");
  assert.equal(
    restoreAddress("https://en.wikipedia.org/wiki/Chromium?token=abc#stuff"),
    "https://en.wikipedia.org/wiki/Chromium",
  );
  const frame = { url: "file:///library.html" },
    owner = { mainFrame: frame, isDestroyed: () => false };
  for (const sender of [
    { sender: owner, senderFrame: { ...frame } },
    { sender: {}, senderFrame: frame },
  ])
    assert.throws(() => authorize(sender, owner, frame.url, false));
});
