import { StartupSettings } from "./startup-settings";
import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type { Entry, Preferences, LibraryCommand, Kind } from "./library-types";
import { findEntries } from "./library-search";
declare global {
  interface Window {
    libraryCommand: (c: LibraryCommand) => Promise<unknown>;
  }
}
const send = window.libraryCommand;
function Panel({ kind }: { kind: Kind }) {
  const [rows, setRows] = useState<Entry[]>([]),
    [prefs, setPrefs] = useState<Preferences>(),
    [issue, error] = useState("");
  const [query, search] = useState(""),
    [sort, order] = useState("recent"),
    [days, range] = useState(0),
    [folder, filter] = useState("");
  const [draft, edit] = useState<{
    id?: number;
    url: string;
    title: string;
    folder: string;
  }>();
  const [clear, confirmClear] = useState(false);
  async function refresh() {
    const [r, p] = await Promise.all([
      send({ op: "list", kind }),
      send({ op: "settings" }),
    ]);
    setRows(r as Entry[]);
    setPrefs(p as Preferences);
  }
  async function run(work: () => Promise<unknown>) {
    error("");
    try {
      await work();
      await refresh();
    } catch {
      error(
        "Storage operation failed. Check the fields and OS key store, then retry.",
      );
    }
  }
  useEffect(() => {
    refresh().catch(() =>
      error("Encrypted browser storage unavailable. Check your OS key store."),
    );
  }, [kind]);
  const folders = [
    ...new Set(rows.map((r) => r.folder).filter(Boolean)),
  ].sort();
  const visible = findEntries(rows, query, folder, days, sort);
  return (
    <section className="collection">
      <div className="tools">
        <input
          aria-label="Search"
          placeholder={
            "Search " + (kind === "history" ? "history" : "bookmarks")
          }
          value={query}
          onChange={(e) => search(e.target.value)}
        />
        <select
          aria-label="Sort by"
          value={sort}
          onChange={(e) => order(e.target.value)}
        >
          <option value="recent">Newest first</option>
          <option value="title">Title A–Z</option>
          {kind === "history" && <option value="count">Most visited</option>}
        </select>
        {kind === "history" ? (
          <select
            aria-label="Visit period"
            value={days}
            onChange={(e) => range(+e.target.value)}
          >
            <option value={0}>All dates</option>
            <option value={1}>Last day</option>
            <option value={7}>Last week</option>
          </select>
        ) : (
          <select
            aria-label="Bookmark folder"
            value={folder}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">All folders</option>
            {folders.map((f) => (
              <option key={f}>{f}</option>
            ))}
          </select>
        )}
      </div>
      {kind === "history" && prefs && (
        <div className="tools">
          <label>
            <input
              type="checkbox"
              checked={prefs.enabled}
              onChange={(e) =>
                run(() =>
                  send({
                    op: "configure",
                    enabled: e.target.checked,
                    days: prefs.days,
                  }),
                )
              }
            />{" "}
            Save history
          </label>
          <label>
            Keep for{" "}
            <select
              value={prefs.days}
              onChange={(e) =>
                run(() =>
                  send({
                    op: "configure",
                    enabled: prefs.enabled,
                    days: +e.target.value,
                  }),
                )
              }
            >
              {[1, 7, 30, 90, 365].map((n) => (
                <option key={n} value={n}>
                  {n} days
                </option>
              ))}
            </select>
          </label>
          {clear ? (
            <>
              <button
                onClick={() =>
                  run(async () => {
                    await send({ op: "clear" });
                    confirmClear(false);
                  })
                }
              >
                Confirm clear history
              </button>
              <button onClick={() => confirmClear(false)}>Cancel</button>
            </>
          ) : (
            <button onClick={() => confirmClear(true)}>Clear history</button>
          )}
        </div>
      )}
      {kind === "bookmark" && (
        <button
          onClick={() =>
            run(async () => {
              const page = (await send({ op: "current" })) as {
                url: string;
                title: string;
              } | null;
              edit({
                url: page?.url || "",
                title: page?.title || "",
                folder: "",
              });
            })
          }
        >
          Add bookmark
        </button>
      )}
      {draft && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await send({ op: "save", ...draft });
              edit(undefined);
            });
          }}
        >
          {(["title", "url", "folder"] as const).map((k) => (
            <label key={k}>
              {k}
              <input
                value={draft[k]}
                required={k === "url"}
                list={k === "folder" ? "folder-list" : undefined}
                onChange={(e) => edit({ ...draft, [k]: e.target.value })}
              />
            </label>
          ))}
          <datalist id="folder-list">
            {folders.map((f) => (
              <option key={f}>{f}</option>
            ))}
          </datalist>
          <button>Save bookmark</button>
          <button type="button" onClick={() => edit(undefined)}>
            Cancel
          </button>
        </form>
      )}
      {issue && <p role="alert">{issue}</p>}
      {prefs && !visible.length && (
        <p>No matching {kind === "history" ? "visits" : "bookmarks"}.</p>
      )}
      {visible.map((r) => (
        <article key={r.id}>
          <button
            onClick={() => run(() => send({ op: "open", kind, id: r.id }))}
          >
            {r.title}
          </button>
          <small>{r.url}</small>
          <small>
            {kind === "history"
              ? new Date(r.time).toLocaleString() + " · " + r.count + " visits"
              : r.folder}
          </small>
          {kind === "bookmark" && (
            <button
              onClick={() =>
                edit({ id: r.id, title: r.title, url: r.url, folder: r.folder })
              }
            >
              Edit
            </button>
          )}
          <button
            onClick={() => run(() => send({ op: "remove", kind, id: r.id }))}
          >
            Delete
          </button>
        </article>
      ))}
    </section>
  );
}
function Library() {
  const [kind, select] = useState<Kind | "startup">("history");
  return (
    <main className="library">
      <h1>History &amp; bookmarks</h1>
      <div className="tools">
        {(["history", "bookmark", "startup"] as const).map((k) => (
          <button key={k} aria-pressed={kind === k} onClick={() => select(k)}>
            {k === "history"
              ? "History"
              : k === "startup"
                ? "Startup settings"
                : "Bookmarks"}
          </button>
        ))}
      </div>
      {kind === "startup" ? (
        <StartupSettings />
      ) : (
        <Panel key={kind} kind={kind} />
      )}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Library />);
