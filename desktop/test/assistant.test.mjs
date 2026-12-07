import test from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";
import { ActionBroker } from "../src/action-broker.ts";
import { AssistantClient } from "../src/assistant-client.ts";
import { startBackend } from "../src/backend.ts";
import { lazyTab } from "../src/lazy-tab.ts";
import { PrivacyPolicy } from "../src/privacy.ts";
import { TabManager } from "../src/tabs.ts";

function makeAction(overrides = {}) {
  return {
    action_id: randomUUID(),
    command_id: randomUUID(),
    capability: "tab.read_title",
    tab_id: "tab-1",
    authorized_tab_id: "tab-1",
    execution_scope: "normal",
    session_id: "session-1234",
    deadline_ms: 5000,
    arguments: {},
    ...overrides,
  };
}

test("ActionBroker enforces normal session identity, privacy policy, capability scope and sanitization", () => {
  const normal = { isPersistent: () => true };
  const priv = { isPersistent: () => false };
  const unknown = { isPersistent: () => true };
  const policy = new PrivacyPolicy(normal);
  policy.registerPrivate(priv);

  let closing = false;
  let currentTitle = "Hello\x00\u202e <script>x</script> " + "Z".repeat(300);
  let activeSession = normal;
  const tabs = new TabManager(
    (id) => ({
      state: {
        id,
        title: currentTitle,
        url: "https://example.org/",
        loading: false,
        back: false,
        forward: false,
        error: "",
      },
      show() {},
      dispose() {},
      readTitle(expected) {
        if (activeSession !== expected) throw Error("Session mismatch");
        return { session: activeSession, title: currentTitle };
      },
    }),
    () => {},
  );
  tabs.create();
  const tabId = tabs.active;
  const broker = new ActionBroker({
    privacy: policy,
    normalSession: normal,
    tabs,
    sessionId: "session-1234",
    isClosing: () => closing,
  });

  const ok = broker.execute(
    makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
  );
  assert.equal(ok.ok, true);
  assert.equal(ok.data.tab_id, tabId);
  assert.equal(ok.data.untrusted, true);
  assert.equal(ok.data.title.length, 256);
  assert.equal(ok.data.title.includes("\x00"), false);
  assert.equal(ok.data.title.includes("\u202e"), false);
  assert.ok(ok.data.title.startsWith("Hello <script>x</script>"));

  // Reject private/unknown scope, bad session, bad capability, mismatched tab, unknown/closed tab.
  assert.equal(
    broker.execute(
      makeAction({
        tab_id: tabId,
        authorized_tab_id: tabId,
        execution_scope: "private",
      }),
    ).error_code,
    "PRIVATE_TAB_DENIED",
  );
  assert.equal(
    broker.execute(
      makeAction({
        tab_id: tabId,
        authorized_tab_id: tabId,
        execution_scope: "unknown",
      }),
    ).error_code,
    "SCOPE_DENIED",
  );
  assert.equal(
    broker.execute(
      makeAction({
        tab_id: tabId,
        authorized_tab_id: tabId,
        session_id: "wrong-session",
      }),
    ).error_code,
    "UNAUTHORIZED_SESSION",
  );
  assert.equal(
    broker.execute(
      makeAction({
        tab_id: tabId,
        authorized_tab_id: tabId,
        capability: "tab.execute_js",
      }),
    ).error_code,
    "CAPABILITY_NOT_ALLOWED",
  );
  assert.equal(
    broker.execute(
      makeAction({
        tab_id: tabId,
        authorized_tab_id: "other-tab",
      }),
    ).error_code,
    "UNAUTHORIZED_TAB",
  );
  assert.equal(
    broker.execute(
      makeAction({
        tab_id: "missing-tab",
        authorized_tab_id: "missing-tab",
      }),
    ).error_code,
    "TAB_UNAVAILABLE",
  );

  // Reject if a tab returns a private or unknown session object.
  activeSession = priv;
  assert.equal(
    broker.execute(makeAction({ tab_id: tabId, authorized_tab_id: tabId })).ok,
    false,
  );
  activeSession = unknown;
  assert.equal(
    broker.execute(makeAction({ tab_id: tabId, authorized_tab_id: tabId })).ok,
    false,
  );
  activeSession = normal;

  // Reject aborted signal and closing window.
  const ac = new AbortController();
  ac.abort();
  assert.equal(
    broker.execute(
      makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
      ac.signal,
    ).error_code,
    "CANCELLED",
  );
  closing = true;
  assert.equal(
    broker.execute(makeAction({ tab_id: tabId, authorized_tab_id: tabId }))
      .error_code,
    "WINDOW_CLOSING",
  );
  closing = false;

  // Closing the tab rejects subsequent reads.
  tabs.close(tabId);
  assert.equal(
    broker.execute(makeAction({ tab_id: tabId, authorized_tab_id: tabId }))
      .error_code,
    "TAB_UNAVAILABLE",
  );

  // Deferred lazy tab must not materialize on readTitle.
  let materialized = false;
  const deferred = lazyTab(randomUUID(), "https://example.org/", true, () => {
    materialized = true;
    throw Error("Should not materialize");
  });
  assert.throws(() => deferred.readTitle(normal), /not loaded/);
  assert.equal(materialized, false);
});

test("authenticated Python channel executes, rejects private scope, cancels and times out", async () => {
  const interpreter = fileURLToPath(
    new URL(
      process.platform === "win32"
        ? "../../.venv/Scripts/python.exe"
        : "../../.venv/bin/python",
      import.meta.url,
    ),
  );
  const readyChannel = Promise.withResolvers();
  const stop = startBackend(
    interpreter,
    () => {},
    (ch) => {
      if (ch) readyChannel.resolve(ch);
    },
  );
  const timeout = setTimeout(
    () => readyChannel.reject(Error("Channel startup timeout")),
    12000,
  );

  try {
    const channel = await readyChannel.promise;

    // Unauthenticated and wrong-session calls are rejected by FastAPI.
    const unauth = await fetch(
      `http://127.0.0.1:${channel.port}/v1/channel/status`,
    );
    assert.equal(unauth.status, 401);
    const wrongSession = await fetch(
      `http://127.0.0.1:${channel.port}/v1/channel/status`,
      {
        headers: {
          Authorization: "Bearer wrong",
          "X-Yashna-Session": channel.sessionId,
        },
      },
    );
    assert.equal(wrongSession.status, 401);

    const normal = { isPersistent: () => true };
    const policy = new PrivacyPolicy(normal);
    const tabId = randomUUID();
    const tabs = {
      states: () => [
        {
          id: tabId,
          title: "Real Channel Title",
          url: "https://example.org/",
          loading: false,
          back: false,
          forward: false,
          error: "",
        },
      ],
      get: (id) => {
        if (id !== tabId) throw Error("Tab no longer exists");
        return {
          state: tabs.states()[0],
          readTitle: () => ({ session: normal, title: "Real Channel Title" }),
        };
      },
    };
    const broker = new ActionBroker({
      privacy: policy,
      normalSession: normal,
      tabs,
      sessionId: channel.sessionId,
      isClosing: () => false,
    });
    const client = new AssistantClient();
    client.setChannel(channel, broker);

    // 1. Happy path end-to-end
    const updates = [];
    const completed = await client.run(
      "What is the page title?",
      tabId,
      "normal",
      (u) => updates.push(u.state),
    );
    assert.equal(completed.state, "COMPLETED");
    assert.equal(completed.capability, "tab.read_title");
    assert.equal(completed.output.title, "Real Channel Title");
    assert.ok(updates.includes("PENDING"));

    // 2. Private tab rejection
    const rejected = await client.run(
      "What is the page title?",
      tabId,
      "private",
      () => {},
    );
    assert.equal(rejected.state, "REJECTED");
    assert.equal(rejected.error.code, "PRIVATE_TAB_DENIED");

    // 3. Timeout with stalled broker
    const stalledClient = new AssistantClient();
    stalledClient.setChannel(channel, {
      execute: (action) => {
        // Return error or simulate stall by never posting? Instead use direct API for stall test:
        return broker.execute(action);
      },
    });
    // Test direct coordinator timeout by creating command and not replying to pending action
    const slowCreate = await channel.request("/v1/commands", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instruction: "Get page title",
        authorized_tab_id: tabId,
        execution_scope: "normal",
        deadline_ms: 150,
      }),
    });
    const slowCmd = await slowCreate.json();
    await new Promise((r) => setTimeout(r, 260));
    const slowCheck = await (
      await channel.request(`/v1/commands/${slowCmd.command_id}`)
    ).json();
    assert.equal(slowCheck.state, "TIMED_OUT");

    // 4. Explicit cancellation
    const cancelCreate = await channel.request("/v1/commands", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instruction: "Get page title",
        authorized_tab_id: tabId,
        execution_scope: "normal",
        deadline_ms: 5000,
      }),
    });
    const cancelCmd = await cancelCreate.json();
    const cancelled = await client.cancel(cancelCmd.command_id);
    assert.equal(cancelled.state, "CANCELLED");
  } finally {
    clearTimeout(timeout);
    await stop();
  }
});

test("Assistant sidebar submits commands, renders untrusted title safely and cancels active tasks", async () => {
  const dom = new JSDOM(await readFile("dist/index.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom;
  const doc = window.document;
  let changed;
  const runs = [];
  const cancels = [];
  const state = {
    id: "tab-normal",
    title: "Fixture",
    loading: false,
    url: "https://example.org/",
    back: false,
    forward: false,
    error: "",
  };
  window.yashna = {
    state: async () => ({
      tabs: [state],
      active: state.id,
      backend: "Online",
      assistantReady: true,
      assistant: null,
    }),
    listen: (cb) => {
      changed = cb;
      return () => {};
    },
    action: async () => {},
    navigate: async () => {},
    runAssistant: async (instruction, tabId) => {
      runs.push([instruction, tabId]);
      return {
        command_id: "cmd-1",
        state: "COMPLETED",
        capability: "tab.read_title",
        authorized_tab_id: tabId,
        execution_scope: "normal",
        output: {
          tab_id: tabId,
          title: "<script>alert(1)</script>",
          is_blank: false,
          untrusted: true,
          source: "normal_browser_tab",
        },
        started_at: "2026-12-07T00:00:00Z",
        duration_ms: 5,
      };
    },
    cancelAssistant: async (commandId) => {
      cancels.push(commandId);
      return {
        command_id: commandId,
        state: "CANCELLED",
        capability: "tab.read_title",
        authorized_tab_id: state.id,
        execution_scope: "normal",
        error: { code: "CANCELLED", message: "Command was cancelled." },
        started_at: "2026-12-07T00:00:00Z",
        duration_ms: 4,
      };
    },
  };

  try {
    window.eval(await readFile("dist/ui.js", "utf8"));
    await waitFor(() => doc.querySelector("[aria-label='Assistant command']"));
    const input = doc.querySelector("[aria-label='Assistant command']");
    const setNativeValue = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    ).set;
    setNativeValue.call(input, "What is the page title?");
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    doc
      .querySelector(".assistant-form")
      .dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    await waitFor(() =>
      doc.querySelector(".assistant-output")?.textContent?.includes("<script>"),
    );
    assert.deepEqual(runs, [["What is the page title?", "tab-normal"]]);
    // Ensure untrusted page title is never interpreted as executable DOM elements.
    assert.equal(doc.querySelectorAll("script").length, 1);

    // Simulate in-flight state to verify Cancel button wiring.
    changed({
      tabs: [state],
      active: state.id,
      backend: "Online",
      assistantReady: true,
      assistant: {
        command_id: "cmd-running",
        state: "EXECUTING",
        capability: "tab.read_title",
        authorized_tab_id: state.id,
        execution_scope: "normal",
        started_at: "2026-12-07T00:00:00Z",
      },
    });
    await waitFor(() =>
      [...doc.querySelectorAll("button")].find(
        (b) => b.textContent === "Cancel",
      ),
    );
    [...doc.querySelectorAll("button")]
      .find((b) => b.textContent === "Cancel")
      .click();
    await waitFor(() => cancels.length === 1);
    assert.deepEqual(cancels, ["cmd-running"]);
  } finally {
    window.close();
  }
});

async function waitFor(check) {
  const end = Date.now() + 3000;
  while (!check()) {
    if (Date.now() > end) throw Error("Assistant UI wait timeout");
    await new Promise((r) => setTimeout(r, 10));
  }
}
