import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import type { Snapshot, Action } from "./contract";
function Shell() {
  const [state, set] = useState<Snapshot>({
    url: "",
    error: "",
    backend: "Starting",
    back: false,
    forward: false,
  });
  const [address, edit] = useState(""),
    [issue, fail] = useState("");
  useEffect(() => {
    const off = window.yashna.listen(set);
    window.yashna
      .state()
      .then(set)
      .catch(() => fail("Browser controls unavailable."));
    return off;
  }, []);
  useEffect(() => {
    edit(state.url === "about:blank" ? "" : state.url);
  }, [state.url]);
  function act(name: Action) {
    fail("");
    window.yashna.action(name).catch(() => fail("Browser action failed."));
  }
  return (
    <>
      <header>
        <strong>YASHNA</strong>
        <span role="status">Backend · {state.backend}</span>
      </header>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          fail("");
          window.yashna
            .navigate(address)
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
          aria-label="Address"
          placeholder="Enter a website address"
          value={address}
          onChange={(e) => edit(e.target.value)}
        />
        <button>Go</button>
      </form>
      <aside>
        <h2>Assistant</h2>
        <p>Reserved for a future release</p>
        <p role="alert">{state.error || issue}</p>
      </aside>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Shell />);
