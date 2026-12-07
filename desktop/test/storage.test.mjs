import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, readFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { Repository } from "../src/repository.ts";
import { authorize } from "../src/ipc-auth.ts";
import { findEntries } from "../src/library-search.ts";
const protector = { wrap: (s) => Buffer.from(s), unwrap: (b) => b.toString() }; // Only for temporary test databases.
function fixture(t) {
  const dir = mkdtempSync(path.join(tmpdir(), "yashna-db-")),
    file = path.join(dir, "browser.sqlite");
  t.after(() => rmSync(dir, { force: true, recursive: true }));
  return { file, open: () => new Repository(file, protector) };
}
test("history collection, private and failed visits, deduplication and redaction", (t) => {
  const f = fixture(t),
    db = f.open();
  const url =
    "https://chat.example.com/thread/private-message?password=secret#otp";
  db.record(true, 200, url, "Alice: secret");
  assert.deepEqual(db.list("history"), []);
  db.configure(true, 30);
  for (const [normal, status, raw] of [
    [false, 200, url],
    [undefined, 200, url],
    [true, 404, url],
    [true, 302, url],
    [true, 200, "https://name:password@example.com/"],
  ])
    db.record(normal, status, raw, "private");
  assert.equal(db.list("history").length, 0);
  db.record(true, 200, url, "Alice: secret");
  db.record(true, 200, url, "private message");
  const [r] = db.list("history");
  assert.equal(r.url, "https://chat.example.com/");
  assert.equal(r.title, "chat.example.com");
  assert.equal(r.count, 2);
  assert.ok(r.time > 0);
  db.record(
    true,
    200,
    "https://developer.mozilla.org/en-US/docs/Web/API?token=foo",
    "Web API",
  );
  db.configure(false, 30);
  db.record(true, 200, url, "private");
  assert.equal(db.list("history").length, 2);
  db.close();
  const restarted = f.open();
  assert.equal(restarted.item("history", r.id).count, 2);
  const recent = findEntries(
    restarted.list("history"),
    "docs/web/api",
    "",
    1,
    "count",
  );
  assert.equal(
    recent[0].url,
    "https://developer.mozilla.org/en-US/docs/Web/API",
  );
  restarted.remove("history", r.id);
  assert.equal(restarted.list("history").length, 1);
  restarted.clear();
  assert.equal(restarted.list("history").length, 0);
  restarted.close();
});
test("bookmark CRUD, folder assignment, approved page titles, encryption and rollback", (t) => {
  const f = fixture(t);
  let db = f.open();
  const url = "https://example.com/guides/browsers";
  db.save(undefined, url + "?api_key=secret", "Reference guide", "College");
  db.save(undefined, url, "Reference guide", "College");
  assert.equal(db.list("bookmark").length, 1);
  db.close();
  db = f.open();
  const [b] = db.list("bookmark");
  assert.equal(b.url, url);
  assert.equal(b.folder, "College");
  db.save(b.id, url, "Course notes", "Reading");
  db.save(undefined, "https://two.example/", "Other", "");
  assert.throws(() => db.save(b.id, "https://two.example/", "oops", ""));
  assert.equal(db.item("bookmark", b.id).title, "Course notes");
  assert.equal(
    findEntries(db.list("bookmark"), "course", "Reading", 0, "title").length,
    1,
  );
  assert.throws(() =>
    db.save(undefined, "https://example.com/reset/private", "Reset", ""),
  );
  db.configure(true, 30);
  db.record(true, 200, url, "Private inbox subject");
  assert.equal(db.list("history")[0].title, "Course notes");
  db.clear();
  assert.throws(() => db.remove("invalid", b.id));
  assert.equal(db.list("bookmark").length, 2);
  for (const file of [f.file, f.file + "-wal"])
    if (existsSync(file)) {
      const bytes = readFileSync(file);
      for (const secret of [
        "Course notes",
        "example.com",
        "Reading",
        "College",
      ])
        assert.equal(bytes.includes(secret), false);
    }
  db.remove("bookmark", b.id);
  assert.throws(() => db.item("bookmark", b.id));
  db.close();
});
test("migration, retention and future schema refusal preserve existing data", (t) => {
  const f = fixture(t);
  let db = f.open();
  db.save(undefined, "https://example.org/", "Keep", "");
  db.configure(true, 90);
  db.record(true, 200, "https://example.org/", "");
  db.close();
  const old = new DatabaseSync(f.file);
  old.exec(
    "DROP TABLE workspace; DROP INDEX entries_recent; PRAGMA user_version=1",
  );
  old
    .prepare("UPDATE entries SET time=? WHERE kind='history'")
    .run(Date.now() - 8 * 86400000);
  old.close();
  db = f.open();
  assert.equal(db.list("bookmark").length, 1);
  assert.equal(db.list("history").length, 1);
  db.configure(true, 7);
  assert.equal(db.list("history").length, 0);
  db.close();
  const future = new DatabaseSync(f.file);
  assert.equal(future.prepare("PRAGMA user_version").get().user_version, 3);
  future.exec("PRAGMA user_version=99");
  future.close();
  assert.throws(f.open, /Unsupported/);
});
test("independent processes atomically aggregate visits", async (t) => {
  const f = fixture(t),
    db = f.open();
  db.configure(true, 30);
  db.close();
  const script = `import {Repository} from './src/repository.ts';
 const r=new Repository(process.argv[1],{wrap:s=>Buffer.from(s),unwrap:b=>b.toString()});
 for(let i=0;i<50;i++)r.record(true,200,'https://example.com/','');
 r.close();`;
  await Promise.all(
    Array.from({ length: 4 }, async () => {
      const child = spawn(
        process.execPath,
        ["--input-type=module", "-e", script, f.file],
        { stdio: "inherit" },
      );
      assert.equal((await once(child, "exit"))[0], 0);
    }),
  );
  const reopened = f.open();
  assert.equal(reopened.list("history")[0].count, 200);
  reopened.close();
});
test("only the exact live privileged top frame can invoke its IPC", () => {
  const url = "file:///library.html",
    frame = { url },
    owner = { mainFrame: frame, isDestroyed: () => false };
  const e = { sender: owner, senderFrame: frame };
  assert.doesNotThrow(() => authorize(e, owner, url, false));
  for (const event of [
    { ...e, sender: {} },
    { ...e, senderFrame: { url } },
    { ...e, senderFrame: null },
  ])
    assert.throws(() => authorize(event, owner, url, false));
  assert.throws(() => authorize(e, owner, "file:///index.html", false));
  assert.throws(() => authorize(e, owner, url, true));
});
