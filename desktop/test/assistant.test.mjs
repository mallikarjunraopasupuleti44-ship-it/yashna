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
    step_id: "s1",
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

test("ActionBroker enforces normal session identity, read-only scope, URL/DOM sanitization and cancellations", async () => {
  const normal = { isPersistent: () => true };
  const priv = { isPersistent: () => false };
  const unknown = { isPersistent: () => true };
  const policy = new PrivacyPolicy(normal);
  policy.registerPrivate(priv);

  let closing = false;
  let currentTitle = "Hello\x00\u202e <script>x</script> " + "Z".repeat(300);
  let currentUrl = "https://example.org/guide?token=secret#otp";
  let currentText =
    "Visible line one.\x00\nLine two.\u202e " + "B".repeat(4200);
  let activeSession = normal;

  const tabs = new TabManager(
    (id) => ({
      state: {
        id,
        title: currentTitle,
        url: currentUrl,
        loading: false,
        back: true,
        forward: false,
        error: "",
      },
      show() {},
      dispose() {},
      readTitle(expected) {
        if (activeSession !== expected) throw Error("Session mismatch");
        return { session: activeSession, title: currentTitle };
      },
      readMetadata(expected) {
        if (activeSession !== expected) throw Error("Session mismatch");
        return {
          session: activeSession,
          title: currentTitle,
          url: currentUrl,
          loading: false,
          canGoBack: true,
          canGoForward: false,
          hasError: false,
        };
      },
      async readPageSnapshot(expected) {
        if (activeSession !== expected) throw Error("Session mismatch");
        return {
          session: activeSession,
          title: currentTitle,
          url: currentUrl,
          text: currentText,
          headings: [
            { level: 1, text: "Section\x00 One" },
            { level: 7, text: "Invalid level" },
          ],
          links: [
            {
              text: "Clean Doc",
              href: "https://example.org/docs?api_key=abc#top",
            },
            { text: "Bad JS", href: "javascript:alert(1)" },
            { text: "Cred Link", href: "https://u:p@example.org/secret" },
          ],
        };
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

  // 1. Read title
  const titleRes = await broker.execute(
    makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
  );
  assert.equal(titleRes.ok, true);
  assert.equal(titleRes.data.tab_id, tabId);
  assert.equal(titleRes.data.untrusted, true);
  assert.equal(titleRes.data.title.length, 256);
  assert.equal(titleRes.data.title.includes("\x00"), false);
  assert.equal(titleRes.data.title.includes("\u202e"), false);

  // 2. Read sanitized URL (strips query and fragment)
  const urlRes = await broker.execute(
    makeAction({
      capability: "tab.read_url",
      tab_id: tabId,
      authorized_tab_id: tabId,
    }),
  );
  assert.equal(urlRes.ok, true);
  assert.equal(urlRes.data.sanitized_url, "https://example.org/guide");
  assert.equal(urlRes.data.origin, "https://example.org");
  assert.equal(urlRes.data.pathname, "/guide");

  // 3. Read bounded visible text
  const textRes = await broker.execute(
    makeAction({
      capability: "tab.read_text",
      tab_id: tabId,
      authorized_tab_id: tabId,
    }),
  );
  assert.equal(textRes.ok, true);
  assert.equal(textRes.data.text.length, 4000);
  assert.equal(textRes.data.truncated, true);
  assert.equal(textRes.data.text.includes("\x00"), false);
  assert.equal(textRes.data.text.includes("\u202e"), false);

  // 4. Extract headings and sanitized links
  const outlineRes = await broker.execute(
    makeAction({
      capability: "tab.read_headings_links",
      tab_id: tabId,
      authorized_tab_id: tabId,
    }),
  );
  assert.equal(outlineRes.ok, true);
  assert.deepEqual(outlineRes.data.headings, [
    { level: 1, text: "Section One" },
  ]);
  assert.deepEqual(outlineRes.data.links, [
    { text: "Clean Doc", sanitized_url: "https://example.org/docs" },
  ]);

  // 5. Read permitted metadata
  const metaRes = await broker.execute(
    makeAction({
      capability: "tab.read_metadata",
      tab_id: tabId,
      authorized_tab_id: tabId,
    }),
  );
  assert.equal(metaRes.ok, true);
  assert.equal(metaRes.data.sanitized_url, "https://example.org/guide");
  assert.equal(metaRes.data.can_go_back, true);

  // Reject private/unknown scope, bad session, disallowed capability, mismatched tab, unknown/closed tab.
  assert.equal(
    (
      await broker.execute(
        makeAction({
          tab_id: tabId,
          authorized_tab_id: tabId,
          execution_scope: "private",
        }),
      )
    ).error_code,
    "PRIVATE_TAB_DENIED",
  );
  assert.equal(
    (
      await broker.execute(
        makeAction({
          tab_id: tabId,
          authorized_tab_id: tabId,
          execution_scope: "unknown",
        }),
      )
    ).error_code,
    "SCOPE_DENIED",
  );
  assert.equal(
    (
      await broker.execute(
        makeAction({
          tab_id: tabId,
          authorized_tab_id: tabId,
          session_id: "wrong-session",
        }),
      )
    ).error_code,
    "UNAUTHORIZED_SESSION",
  );
  assert.equal(
    (
      await broker.execute(
        makeAction({
          tab_id: tabId,
          authorized_tab_id: tabId,
          capability: "tab.execute_js",
        }),
      )
    ).error_code,
    "CAPABILITY_NOT_ALLOWED",
  );
  assert.equal(
    (
      await broker.execute(
        makeAction({
          tab_id: tabId,
          authorized_tab_id: "other-tab",
        }),
      )
    ).error_code,
    "UNAUTHORIZED_TAB",
  );
  assert.equal(
    (
      await broker.execute(
        makeAction({
          tab_id: "missing-tab",
          authorized_tab_id: "missing-tab",
        }),
      )
    ).error_code,
    "TAB_UNAVAILABLE",
  );

  // Reject if a tab returns a private or unknown session object.
  activeSession = priv;
  assert.equal(
    (
      await broker.execute(
        makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
      )
    ).ok,
    false,
  );
  activeSession = unknown;
  assert.equal(
    (
      await broker.execute(
        makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
      )
    ).ok,
    false,
  );
  activeSession = normal;

  // Reject aborted signal and closing window.
  const ac = new AbortController();
  ac.abort();
  assert.equal(
    (
      await broker.execute(
        makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
        ac.signal,
      )
    ).error_code,
    "CANCELLED",
  );
  closing = true;
  assert.equal(
    (
      await broker.execute(
        makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
      )
    ).error_code,
    "WINDOW_CLOSING",
  );
  closing = false;

  // Closing the tab rejects subsequent reads.
  tabs.close(tabId);
  assert.equal(
    (
      await broker.execute(
        makeAction({ tab_id: tabId, authorized_tab_id: tabId }),
      )
    ).error_code,
    "TAB_UNAVAILABLE",
  );

  // Deferred lazy tab must not materialize on read.
  let materialized = false;
  const deferred = lazyTab(randomUUID(), "https://example.org/", true, () => {
    materialized = true;
    throw Error("Should not materialize");
  });
  assert.throws(() => deferred.readTitle(normal), /not loaded/);
  assert.throws(() => deferred.readMetadata(normal), /not loaded/);
  await assert.rejects(() => deferred.readPageSnapshot(normal), /not loaded/);
  assert.equal(materialized, false);
});

test("authenticated Python channel executes multi-step plans, rejects private scope, cancels and times out", async () => {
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
          url: "https://example.org/docs?secret=1",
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
          readMetadata: () => ({
            session: normal,
            title: "Real Channel Title",
            url: "https://example.org/docs?secret=1",
            loading: false,
            canGoBack: false,
            canGoForward: false,
            hasError: false,
          }),
          readPageSnapshot: async () => ({
            session: normal,
            title: "Real Channel Title",
            url: "https://example.org/docs?secret=1",
            text: "Local browser data stays encrypted. Private tabs stay isolated.",
            headings: [{ level: 1, text: "Security" }],
            links: [],
          }),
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

    // 1. Single-step read title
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

    // 2. Multi-step deterministic summarization (read_text -> recheck -> summarize)
    const summary = await client.run(
      "Summarize this page",
      tabId,
      "normal",
      () => {},
    );
    assert.equal(summary.state, "COMPLETED");
    assert.equal(summary.steps.length, 2);
    assert.deepEqual(
      summary.steps.map((s) => [s.capability, s.state]),
      [
        ["tab.read_text", "COMPLETED"],
        ["tab.summarize", "COMPLETED"],
      ],
    );
    assert.match(summary.output.summary, /Local browser data stays encrypted/);

    // 3. Private tab rejection
    const rejected = await client.run(
      "What is the page title?",
      tabId,
      "private",
      () => {},
    );
    assert.equal(rejected.state, "REJECTED");
    assert.equal(rejected.error.code, "PRIVATE_TAB_DENIED");

    // 4. Timeout when broker does not reply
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

    // 5. Explicit cancellation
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

test("Assistant sidebar renders interpretation, step progress, model badge, clarification and untrusted content safely", async () => {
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
      localModel: {
        provider: "ollama",
        enabled: true,
        modelName: "llama3.2:latest",
      },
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
        capability: "tab.summarize",
        intent_source: "local_model",
        interpretation: "Read visible text and summarize the page",
        model_name: "llama3.2:latest",
        authorized_tab_id: tabId,
        execution_scope: "normal",
        steps: [
          {
            step_id: "s1",
            capability: "tab.read_text",
            depends_on: [],
            expected_output: "TabTextOutput",
            state: "COMPLETED",
            duration_ms: 12,
          },
          {
            step_id: "s2",
            capability: "tab.summarize",
            depends_on: ["s1"],
            expected_output: "TabSummaryOutput",
            state: "COMPLETED",
            duration_ms: 420,
          },
        ],
        output: {
          tab_id: tabId,
          title: "<script>alert(1)</script>",
          sanitized_url: "https://example.org/",
          summary: "Summary <img src=x onerror=alert(1)>",
          key_points: ["Point A"],
          summary_source: "local_model",
          model_name: "llama3.2:latest",
          untrusted: true,
          source: "normal_browser_tab",
        },
        started_at: "2026-12-07T00:00:00Z",
        duration_ms: 440,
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
    assert.match(
      doc.querySelector(".assistant-status").textContent,
      /Local AI \(llama3\.2:latest\)/,
    );
    const input = doc.querySelector("[aria-label='Assistant command']");
    const setNativeValue = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    ).set;
    setNativeValue.call(input, "Give me an overview");
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    doc
      .querySelector(".assistant-form")
      .dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true }),
      );
    await waitFor(() =>
      doc.querySelector(".assistant-output")?.textContent?.includes("Summary"),
    );
    assert.deepEqual(runs, [["Give me an overview", "tab-normal"]]);
    assert.match(
      doc.querySelector(".assistant-source").textContent,
      /Source: Local model \(llama3\.2:latest\)/,
    );
    assert.match(
      doc.querySelector(".assistant-interpretation").textContent,
      /Read visible text and summarize the page/,
    );
    assert.equal(doc.querySelectorAll(".assistant-steps li").length, 2);
    // Ensure untrusted page text is never interpreted as DOM scripts or elements.
    assert.equal(doc.querySelectorAll("script").length, 1);
    assert.equal(doc.querySelectorAll("img").length, 0);

    // Deterministic clarification path
    changed({
      tabs: [state],
      active: state.id,
      backend: "Online",
      assistantReady: true,
      assistant: {
        command_id: "cmd-clarify",
        state: "REJECTED",
        capability: null,
        intent_source: "deterministic",
        authorized_tab_id: state.id,
        execution_scope: "normal",
        error: { code: "AMBIGUOUS_INTENT", message: "Command is ambiguous." },
        clarification: "Specify whether to read the title or summarize.",
        started_at: "2026-12-07T00:00:00Z",
      },
    });
    await waitFor(() =>
      doc
        .querySelector(".assistant-clarification")
        ?.textContent?.includes("Specify whether"),
    );
    assert.match(
      doc.querySelector(".assistant-source").textContent,
      /Deterministic fast path/,
    );

    // In-flight Cancel button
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
