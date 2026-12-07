import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type {
  DownloadsBridge,
  DownloadRow,
  DownloadAction,
} from "./download-types";
declare global {
  interface Window {
    downloads: DownloadsBridge;
  }
}
function size(bytes: number) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + " KiB";
  return (bytes / 1048576).toFixed(1) + " MiB";
}
function Downloads() {
  const [rows, setRows] = useState<DownloadRow[]>([]),
    [issue, error] = useState("");
  useEffect(() => {
    let mounted = true;
    const off = window.downloads.listen((row) =>
      setRows((old) =>
        old.some((r) => r.id === row.id)
          ? old.map((r) => (r.id === row.id ? row : r))
          : [row, ...old],
      ),
    );
    window.downloads
      .list()
      .then((initial) => {
        if (mounted)
          setRows((old) => {
            const latest = new Map(old.map((r) => [r.id, r]));
            return [
              ...old.filter((r) => !initial.some((i) => i.id === r.id)),
              ...initial.map((r) => latest.get(r.id) ?? r),
            ];
          });
      })
      .catch(() => error("Downloads unavailable."));
    return () => {
      mounted = false;
      off();
    };
  }, []);
  function act(id: string, action: DownloadAction) {
    error("");
    window.downloads
      .act(id, action)
      .catch(() =>
        error("Action unavailable. The transfer or file may have changed."),
      );
  }
  return (
    <main className="library">
      <h1>
        {document.body.classList.contains("private")
          ? "Private downloads"
          : "Downloads"}
      </h1>
      {issue && <p role="alert">{issue}</p>}
      {!rows.length && <p>No downloads this session.</p>}
      {rows.map((r) => (
        <section key={r.id} className="transfer">
          <h2>{r.name}</h2>
          <small>
            {r.site} · {r.state}
          </small>
          {r.detail && <p>{r.detail}</p>}
          {r.warning && <p>Potentially dangerous file type</p>}
          <p>
            {size(r.received)} / {r.total > 0 ? size(r.total) : "unknown size"}
            {r.state === "active" &&
              ` · ${size(r.speed)}/s · ${r.eta === null ? "Time remaining unknown" : r.eta + " s remaining"}`}
          </p>
          <progress
            aria-label="Download progress"
            max={r.total || 1}
            value={r.total > 0 ? r.received : undefined}
          />
          <div className="tools">
            {r.state === "active" && (
              <button onClick={() => act(r.id, "pause")}>Pause</button>
            )}
            {r.resumable && (
              <button onClick={() => act(r.id, "resume")}>Resume</button>
            )}
            {["active", "paused", "interrupted"].includes(r.state) && (
              <button onClick={() => act(r.id, "cancel")}>Cancel</button>
            )}
            {r.state === "completed" && (
              <>
                <button onClick={() => act(r.id, "open")}>Open file</button>
                <button onClick={() => act(r.id, "reveal")}>
                  Show in folder
                </button>
              </>
            )}
          </div>
        </section>
      ))}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Downloads />);
