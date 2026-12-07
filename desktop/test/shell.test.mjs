import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { JSDOM } from "jsdom";

test("shell renders state changes and dispatches navigation through its bridge", async () => {
  const dom = new JSDOM(await readFile("dist/index.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom;
  const document = window.document;
  let changed;
  const calls = [];
  const state = {
    url: "https://example.org/",
    back: false,
    forward: false,
    error: "",
    backend: "Starting",
  };
  window.yashna = {
    state: async () => state,
    listen: (cb) => {
      changed = cb;
      return () => {};
    },
    action: async (name) => {
      calls.push(name);
    },
    navigate: async (address) => {
      calls.push(address);
    },
  };
  try {
    window.eval(await readFile("dist/ui.js", "utf8"));
    await waitFor(() => document.querySelector("input")?.value === state.url);
    assert.ok(document.querySelector("[aria-label=Back]").disabled);
    changed({
      ...state,
      back: true,
      error: "Navigation failed",
      backend: "Unavailable",
    });
    await waitFor(
      () =>
        document.querySelector("[role=alert]").textContent ===
        "Navigation failed",
    );
    assert.match(
      document.querySelector("[role=status]").textContent,
      /Unavailable/,
    );
    document.querySelector("[aria-label=Back]").click();
    document
      .querySelector("form")
      .dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    assert.deepEqual(calls, ["back", state.url]);
  } finally {
    window.close();
  }
});

async function waitFor(check) {
  const end = Date.now() + 3000;
  while (!check()) {
    if (Date.now() > end) throw Error("Shell did not render expected state");
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}
