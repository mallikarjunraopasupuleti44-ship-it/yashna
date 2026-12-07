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
    id: "first",
    title: "First",
    loading: false,
    url: "https://example.org/",
    back: false,
    forward: false,
    error: "",
    backend: "Starting",
  };
  window.yashna = {
    state: async () => ({
      tabs: [state],
      active: state.id,
      backend: "Starting",
    }),
    listen: (cb) => {
      changed = cb;
      return () => {};
    },
    action: async (id, name) => {
      calls.push([id, name]);
    },
    navigate: async (id, address) => {
      calls.push([id, address]);
    },
  };
  try {
    window.eval(await readFile("dist/ui.js", "utf8"));
    await waitFor(() => document.querySelector("input")?.value === state.url);
    assert.ok(document.querySelector("[aria-label=Back]").disabled);
    changed({
      tabs: [{ ...state, back: true, error: "Navigation failed" }],
      active: state.id,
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
    assert.deepEqual(calls, [
      [state.id, "back"],
      [state.id, state.url],
    ]);
    changed({
      tabs: [state, { ...state, id: "second", url: "https://second.test/" }],
      active: "second",
      backend: "Online",
    });
    await waitFor(
      () => document.querySelector("input")?.value === "https://second.test/",
    );
    assert.ok(document.querySelector("[aria-label=Back]").disabled);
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

test("private shell labels the session and explains download and network limits", async () => {
  const dom = new JSDOM(await readFile("dist/private.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom;
  window.yashna = {
    listen: () => () => {},
    state: async () => ({
      active: "private-tab",
      tabs: [{ id: "private-tab", url: "", title: "" }],
    }),
  };
  try {
    window.eval(await readFile("dist/ui.js", "utf8"));
    const doc = window.document;
    await waitFor(() => doc.querySelector("aside"));
    assert.match(doc.querySelector("header").textContent, /YASHNA · Private/);
    assert.match(doc.querySelector("aside").textContent, /Saved files remain/);
    assert.match(doc.querySelector("aside").textContent, /network operators/);
    assert.doesNotMatch(doc.body.textContent, /History & bookmarks|Assistant/);
  } finally {
    window.close();
  }
});
