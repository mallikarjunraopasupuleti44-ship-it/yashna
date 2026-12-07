import React, { useEffect, useState } from "react";
import type { StartupPrefs } from "./workspace";
export function StartupSettings() {
  const [prefs, set] = useState<StartupPrefs>({
      enabled: false,
      mode: "new",
      sites: [],
    }),
    [sites, edit] = useState(""),
    [message, report] = useState(""),
    [ready, enable] = useState(false),
    [confirm, ask] = useState(false);
  async function load() {
    try {
      const p = (await window.libraryCommand({
        op: "workspace-settings",
      })) as StartupPrefs;
      set(p);
      edit(p.sites.join("\n"));
      enable(true);
    } catch {
      report(
        "Saved settings unavailable. Clear the workspace to reset its records.",
      );
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function save() {
    try {
      await window.libraryCommand({
        op: "workspace-configure",
        prefs: {
          ...prefs,
          sites: sites
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
        },
      });
      report("Startup settings saved.");
    } catch {
      report(
        "Could not save. Use full HTTP(S) homepages or supported public documentation URLs.",
      );
    }
  }
  async function clear() {
    try {
      await window.libraryCommand({ op: "workspace-clear" });
      ask(false);
      await load();
      report("Workspace cleared. Session saving is off.");
    } catch {
      report("Encrypted workspace storage unavailable.");
    }
  }
  return (
    <section>
      <h2>Startup settings</h2>
      <label>
        <input
          type="checkbox"
          disabled={!ready}
          checked={prefs.enabled}
          onChange={(e) =>
            set({
              ...prefs,
              enabled: e.target.checked,
              mode:
                !e.target.checked && prefs.mode === "continue"
                  ? "new"
                  : prefs.mode,
            })
          }
        />{" "}
        Save normal tabs for restoration and crash recovery
      </label>
      <p>
        <label>
          On startup{" "}
          <select
            disabled={!ready}
            value={prefs.mode}
            onChange={(e) =>
              set({ ...prefs, mode: e.target.value as StartupPrefs["mode"] })
            }
          >
            <option value="new">Open a new tab</option>
            <option value="continue" disabled={!prefs.enabled}>
              Continue previous session
            </option>
            <option value="sites">Open configured websites</option>
          </select>
        </label>
      </p>
      {prefs.mode === "sites" && (
        <label>
          Startup websites (one address per line)
          <textarea
            rows={4}
            value={sites}
            onChange={(e) => edit(e.target.value)}
          />
        </label>
      )}
      <p>
        <button disabled={!ready} onClick={save}>
          Save settings
        </button>{" "}
        {confirm ? (
          <>
            <button onClick={clear}>Confirm clear workspace</button>
            <button onClick={() => ask(false)}>Cancel</button>
          </>
        ) : (
          <button onClick={() => ask(true)}>Clear saved workspace</button>
        )}
      </p>
      <p role="status">{message}</p>
    </section>
  );
}
