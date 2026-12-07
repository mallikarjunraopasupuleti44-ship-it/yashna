import test from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import { ActionBroker } from "../src/action-broker.ts";
import { AssistantClient } from "../src/assistant-client.ts";
import { startBackend } from "../src/backend.ts";
import { PrivacyPolicy } from "../src/privacy.ts";

async function checkRealOllama() {
  try {
    const resp = await fetch("http://127.0.0.1:11434/api/tags", {
      signal: AbortSignal.timeout(400),
    });
    if (!resp.ok) return null;
    const data = await resp.json();
    const models = Array.isArray(data?.models) ? data.models : [];
    const suitable = models.find(
      (m) =>
        typeof m?.name === "string" &&
        !/moondream|llava|embed|nomic|bge/i.test(m.name),
    );
    return suitable?.name ?? null;
  } catch {
    return null;
  }
}

test("REAL OLLAMA E2E: Desktop AssistantClient -> FastAPI -> real local Ollama model", async (t) => {
  const modelName = await checkRealOllama();
  if (!modelName) {
    if (process.env.YASHNA_REQUIRE_REAL_OLLAMA === "1")
      assert.fail("YASHNA_REQUIRE_REAL_OLLAMA=1 but Ollama is unavailable.");
    t.skip("Real local Ollama daemon is not running on 127.0.0.1:11434");
    return;
  }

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
    const aiStatus = await (await channel.request("/v1/ai/status")).json();
    assert.equal(aiStatus.daemon_running, true);
    assert.ok(aiStatus.selected_model);

    const normal = { isPersistent: () => true };
    const policy = new PrivacyPolicy(normal);
    const tabId = randomUUID();
    let docRevision = 1;
    const tabs = {
      states: () => [
        {
          id: tabId,
          title: "YASHNA Real Ollama Fixture",
          url: "https://example.org/architecture?token=hidden",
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
          readTitle: () => ({
            session: normal,
            title: "YASHNA Real Ollama Fixture",
          }),
          readMetadata: () => ({
            session: normal,
            title: "YASHNA Real Ollama Fixture",
            url: "https://example.org/architecture?token=hidden",
            loading: false,
            canGoBack: false,
            canGoForward: false,
            hasError: false,
            docRevision,
            backUrl: "",
            backTitle: "",
            forwardUrl: "",
            forwardTitle: "",
          }),
          readPageSnapshot: async () => ({
            session: normal,
            title: "YASHNA Real Ollama Fixture",
            url: "https://example.org/architecture?token=hidden",
            docRevision,
            text: "YASHNA runs locally on Windows with isolated Chromium sessions.",
            headings: [{ level: 1, text: "Local Browser Architecture" }],
            links: [
              {
                text: "Docs",
                href: "https://example.org/docs?secret=abc",
              },
            ],
          }),
          reloadVerified: async () => {
            docRevision += 1;
            return {
              ok: true,
              actualUrl: "https://example.org/architecture?token=hidden",
              title: "YASHNA Real Ollama Fixture",
              docRevision,
            };
          },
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

    // 1. Multi-step read-only planning via real Ollama
    const res = await client.run(
      "Tell me the address and headline structure of this page",
      tabId,
      "normal",
      () => {},
      35000,
    );
    assert.equal(res.state, "COMPLETED");
    assert.equal(res.intent_source, "local_model");
    assert.equal(res.model_name, aiStatus.selected_model);
    assert.deepEqual(
      res.steps.map((s) => [s.capability, s.state]),
      [
        ["tab.read_url", "COMPLETED"],
        ["tab.read_headings_links", "COMPLETED"],
      ],
    );

    // 2. Unfamiliar natural-language action command via real Ollama -> ActionProposal -> Approve -> verified reload
    const acted = new Set();
    const reloadRes = await client.run(
      "Refresh what is currently loaded here",
      tabId,
      "normal",
      (snap) => {
        if (
          snap.state === "AWAITING_APPROVAL" &&
          snap.proposal?.status === "pending" &&
          !acted.has(snap.proposal.proposal_id)
        ) {
          acted.add(snap.proposal.proposal_id);
          void client.approve(snap.command_id, snap.proposal.proposal_id);
        }
      },
      35000,
    );
    assert.equal(reloadRes.state, "COMPLETED");
    assert.equal(reloadRes.intent_source, "local_model");
    assert.equal(reloadRes.capability, "tab.reload");
    assert.equal(reloadRes.output.verified, true);
  } finally {
    clearTimeout(timeout);
    await stop();
  }
});
