import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type { Snapshot, Action, TabCommand, TabState } from "./contract";
const isPrivate = document.body.classList.contains("private");
function Shell() {
  const [state, set] = useState<Snapshot>({
    tabs: [],
    active: "",
    backend: "Starting",
  });
  const [shellError, report] = useState("");
  useEffect(() => {
    let received = false;
    const off = window.yashna.listen((snapshot) => {
      received = true;
      set(snapshot);
    });
    window.yashna
      .state()
      .then((snapshot) => {
        if (!received) set(snapshot);
      })
      .catch(() => report("Browser controls unavailable."));
    return off;
  }, []);
  function command(name: TabCommand, id?: string) {
    report("");
    window.yashna
      .tab(name, id)
      .catch(() => report("Tab is no longer available."));
  }
  const active = state.tabs.find((tab) => tab.id === state.active);
  const index = state.tabs.findIndex((tab) => tab.id === state.active);
  return (
    <>
      <header>
        <strong>{isPrivate ? "YASHNA · Private" : "YASHNA"}</strong>
        <button
          onClick={() =>
            window.yashna
              .openPrivate()
              .catch(() => report("Private window unavailable."))
          }
        >
          New private window
        </button>
        <button
          onClick={() =>
            window.yashna
              .showDownloads()
              .catch(() => report("Downloads unavailable."))
          }
        >
          Downloads
        </button>
        {!isPrivate && (
          <button
            onClick={() =>
              window.yashna
                .showLibrary()
                .catch(() => report("Library unavailable."))
            }
          >
            History &amp; bookmarks
          </button>
        )}
        {state.workspaceIssue && (
          <span>Saved workspace unavailable · see Startup settings</span>
        )}
        {state.storageProblem && <span>Browser storage unavailable</span>}
        {!isPrivate && <span role="status">Backend · {state.backend}</span>}
      </header>
      <nav aria-label="Browser tabs">
        <div className="strip">
          {state.tabs.map((tab) => (
            <button
              key={tab.id}
              aria-pressed={tab.id === state.active}
              title={tab.title || tab.url || "New tab"}
              onClick={() => command("select", tab.id)}
            >
              {tab.loading ? "… " : ""}
              {tab.title || tab.url || "New tab"}
            </button>
          ))}
        </div>
        <button aria-label="New tab" onClick={() => command("create")}>
          +
        </button>
        <button
          aria-label="Move tab left"
          disabled={index <= 0}
          onClick={() => command("left", state.active)}
        >
          ‹
        </button>
        <button
          aria-label="Move tab right"
          disabled={index < 0 || index === state.tabs.length - 1}
          onClick={() => command("right", state.active)}
        >
          ›
        </button>
        <button
          aria-label="Close tab"
          disabled={!active}
          onClick={() => command("close", state.active)}
        >
          ×
        </button>
      </nav>
      {active ? (
        <Toolbar key={active.id} state={active} shellError={shellError} />
      ) : (
        <p role="alert">{shellError}</p>
      )}
    </>
  );
}
function Toolbar({
  state,
  shellError,
}: {
  state: TabState;
  shellError: string;
}) {
  const [address, edit] = useState(""),
    [issue, fail] = useState("");
  useEffect(() => {
    edit(state.url === "about:blank" ? "" : state.url);
  }, [state.url]);
  function act(name: Action) {
    fail("");
    window.yashna
      .action(state.id, name)
      .catch(() => fail("Browser action failed."));
  }
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          fail("");
          window.yashna
            .navigate(state.id, address)
            .catch(() =>
              fail("Unable to open this address. Use HTTP or HTTPS."),
            );
        }}
      >
        <button
          type="button"
          aria-label="Back"
          disabled={!state.back}
          onClick={() => act("back")}
        >
          ←
        </button>
        <button
          type="button"
          aria-label="Forward"
          disabled={!state.forward}
          onClick={() => act("forward")}
        >
          →
        </button>
        <button type="button" aria-label="Reload" onClick={() => act("reload")}>
          ↻
        </button>
        <input
          autoFocus
          aria-label="Address"
          placeholder="Enter a website address"
          value={address}
          onChange={(e) => edit(e.target.value)}
        />
        <button>Go</button>
      </form>
      <aside>
        {isPrivate ? (
          <>
            <h2>Private browsing</h2>
            <p>
              Tabs share logins only inside this window. Closing it clears this
              session. Saved files remain on your device. Websites and network
              operators can still see your activity.
            </p>
          </>
        ) : (
          <>
            <h2>Assistant</h2>
            <p>Reserved for a future release</p>
          </>
        )}
        <p role="alert">{state.error || issue || shellError}</p>
      </aside>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Shell />);
