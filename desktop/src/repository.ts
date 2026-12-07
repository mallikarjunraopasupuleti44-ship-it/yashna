import { DatabaseSync } from "node:sqlite";
import {
  randomBytes,
  createCipheriv,
  createDecipheriv,
  createHmac,
} from "node:crypto";
import type { Entry, Kind, Preferences } from "./library-types";
import {
  bookmarkURL,
  locationForStorage,
  publicVisit,
} from "./history-policy.ts";
export interface KeyProtector {
  wrap(secret: string): Buffer;
  unwrap(data: Buffer): string;
}
function text(value: unknown, max: number) {
  if (
    typeof value !== "string" ||
    value.length > max ||
    /[\u0000-\u001f]/.test(value)
  )
    throw Error("Invalid field");
  return value.trim();
}
function category(kind: unknown): Kind {
  if (kind !== "history" && kind !== "bookmark")
    throw Error("Invalid collection");
  return kind;
}
function identifier(id: unknown): number {
  if (typeof id !== "number" || !Number.isSafeInteger(id) || id < 1)
    throw Error("Invalid item");
  return id;
}
const migrations = [
  `CREATE TABLE vault(key BLOB NOT NULL);
   CREATE TABLE prefs(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL,days INTEGER NOT NULL);
   INSERT INTO prefs VALUES(1,0,30);
   CREATE TABLE entries(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL, lookup BLOB NOT NULL,
     payload BLOB NOT NULL, time INTEGER NOT NULL,count INTEGER NOT NULL, UNIQUE(kind,lookup));`,
  "CREATE INDEX entries_recent ON entries(kind,time DESC);",
  "CREATE TABLE workspace(id INTEGER PRIMARY KEY CHECK(id=1),payload BLOB NOT NULL);",
];
export class Repository {
  private db: DatabaseSync;
  private key: Buffer;
  constructor(path: string, protector: KeyProtector) {
    this.db = new DatabaseSync(path);
    try {
      this.db.exec(
        "PRAGMA busy_timeout=5000; PRAGMA journal_mode=WAL; PRAGMA secure_delete=ON",
      );
      this.key = this.transaction(() => {
        const version = Number(
          this.db.prepare("PRAGMA user_version").get()!.user_version,
        );
        if (version > migrations.length)
          throw Error("Unsupported database version");
        for (let n = version; n < migrations.length; n++)
          this.db.exec(migrations[n] + "; PRAGMA user_version=" + (n + 1));
        const row = this.db.prepare("SELECT key FROM vault").get();
        if (row) {
          const key = Buffer.from(
            protector.unwrap(Buffer.from(row.key as Uint8Array)),
            "base64",
          );
          if (key.length !== 32) throw Error("Invalid storage key");
          return key;
        }
        const key = randomBytes(32);
        this.db
          .prepare("INSERT INTO vault VALUES(?)")
          .run(protector.wrap(key.toString("base64")));
        return key;
      });
      this.prune();
    } catch (e) {
      this.db.close();
      throw e;
    }
  }
  private transaction<T>(work: () => T): T {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const result = work();
      this.db.exec("COMMIT");
      return result;
    } catch (e) {
      this.db.exec("ROLLBACK");
      throw e;
    }
  }
  settings(): Preferences {
    const row = this.db
      .prepare("SELECT enabled,days FROM prefs WHERE id=1")
      .get()!;
    return { enabled: !!row.enabled, days: Number(row.days) };
  }
  configure(enabled: boolean, days: number) {
    if (typeof enabled !== "boolean" || ![1, 7, 30, 90, 365].includes(days))
      throw Error("Invalid settings");
    this.transaction(() => {
      this.db
        .prepare("UPDATE prefs SET enabled=?,days=? WHERE id=1")
        .run(Number(enabled), days);
      this.prune();
    });
  }
  prune() {
    this.db
      .prepare("DELETE FROM entries WHERE kind='history' AND time < ?")
      .run(Date.now() - this.settings().days * 86400000);
  }
  private lookup(kind: Kind, url: string) {
    return createHmac("sha256", this.key)
      .update(kind + "\0" + url)
      .digest();
  }
  private fields(kind: Kind, url: string, title: string, folder: string) {
    const index = this.lookup(kind, url);
    return [index, this.seal(index, { url, title, folder })] as const;
  }
  private seal(aad: Buffer, value: unknown) {
    const iv = randomBytes(12),
      cipher = createCipheriv("aes-256-gcm", this.key, iv);
    cipher.setAAD(aad);
    const bytes = Buffer.concat([
      cipher.update(JSON.stringify(value), "utf8"),
      cipher.final(),
    ]);
    return Buffer.concat([iv, cipher.getAuthTag(), bytes]);
  }
  private unseal(aad: Buffer, b: Buffer) {
    const cipher = createDecipheriv("aes-256-gcm", this.key, b.subarray(0, 12));
    cipher.setAuthTag(b.subarray(12, 28));
    cipher.setAAD(aad);
    return JSON.parse(
      Buffer.concat([cipher.update(b.subarray(28)), cipher.final()]).toString(
        "utf8",
      ),
    );
  }
  loadWorkspace(): unknown {
    const row = this.db
      .prepare("SELECT payload FROM workspace WHERE id=1")
      .get();
    return row
      ? this.unseal(
          Buffer.from("workspace-v1"),
          Buffer.from(row.payload as Uint8Array),
        )
      : null;
  }
  writeWorkspace(value: unknown) {
    this.db
      .prepare(
        "INSERT INTO workspace VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
      )
      .run(this.seal(Buffer.from("workspace-v1"), value));
  }
  record(normal: boolean, status: number, raw: string, title: string) {
    if (normal !== true || !((status >= 200 && status < 300) || status === 304))
      return;
    const item = publicVisit(raw, title);
    if (!item) return;
    this.transaction(() => {
      if (!this.settings().enabled) return;
      this.prune();
      // An explicitly saved public page can be revisited by exact address.
      // Its user-approved label replaces arbitrary site-provided titles.
      const exact = locationForStorage(raw).href;
      const bookmark = this.db
        .prepare("SELECT * FROM entries WHERE kind='bookmark' AND lookup=?")
        .get(this.lookup("bookmark", exact));
      if (bookmark) {
        item.url = exact;
        item.title = this.decode(bookmark).title;
      }
      const [lookup, payload] = this.fields(
        "history",
        item.url,
        item.title,
        "",
      );
      this.db
        .prepare(
          `INSERT INTO entries(kind,lookup,payload,time,count) VALUES('history',?,?,?,1)
       ON CONFLICT(kind,lookup) DO UPDATE SET payload=excluded.payload,time=excluded.time,count=count+1`,
        )
        .run(lookup, payload, Date.now());
    });
  }
  save(id: number | undefined, raw: string, name: string, group: string) {
    const url = bookmarkURL(raw);
    const title = text(name, 256) || new URL(url).hostname,
      folder = text(group, 100);
    const [lookup, payload] = this.fields("bookmark", url, title, folder);
    if (id !== undefined) {
      const result = this.db
        .prepare(
          "UPDATE entries SET lookup=?,payload=?,time=? WHERE id=? AND kind='bookmark'",
        )
        .run(lookup, payload, Date.now(), identifier(id));
      if (!result.changes) throw Error("Unknown bookmark");
    } else
      this.db
        .prepare(
          `INSERT INTO entries(kind,lookup,payload,time,count) VALUES('bookmark',?,?,?,1)
      ON CONFLICT(kind,lookup) DO UPDATE SET payload=excluded.payload,time=excluded.time`,
        )
        .run(lookup, payload, Date.now());
  }
  private decode(row: Record<string, unknown>): Entry {
    const b = Buffer.from(row.payload as Uint8Array);
    const data = this.unseal(Buffer.from(row.lookup as Uint8Array), b);
    return {
      ...data,
      id: Number(row.id),
      kind: category(row.kind),
      count: Number(row.count),
      time: Number(row.time),
    };
  }
  list(kind: Kind) {
    if (category(kind) === "history") this.prune();
    return this.db
      .prepare("SELECT * FROM entries WHERE kind=? ORDER BY time DESC,id DESC")
      .all(kind)
      .map((row) => this.decode(row));
  }
  item(kind: Kind, id: number) {
    const row = this.db
      .prepare("SELECT * FROM entries WHERE kind=? AND id=?")
      .get(category(kind), identifier(id));
    if (!row) throw Error("Unknown item");
    return this.decode(row);
  }
  remove(kind: Kind, id: number) {
    this.db
      .prepare("DELETE FROM entries WHERE kind=? AND id=?")
      .run(category(kind), identifier(id));
  }
  clear() {
    this.db.prepare("DELETE FROM entries WHERE kind='history'").run();
  }
  close() {
    this.db.close();
    this.key.fill(0);
  }
}
