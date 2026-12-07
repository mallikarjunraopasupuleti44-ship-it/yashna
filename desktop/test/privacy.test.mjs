import test from "node:test";
import assert from "node:assert/strict";
import { PrivacyPolicy, privatePartition } from "../src/privacy.ts";
import { authorize } from "../src/ipc-auth.ts";
import { TabManager } from "../src/tabs.ts";
import { tabShortcut } from "../src/tab-controls.ts";

const normal = { isPersistent: () => true };
const purposes = [
  "history",
  "workspace",
  "ai",
  "learning",
  "memory",
  "observation",
];

test("only the registered normal session can receive history, workspace or AI access", () => {
  const policy = new PrivacyPolicy(normal);
  const profile = { isPersistent: () => false };
  policy.registerPrivate(profile);
  for (const purpose of purposes) {
    assert.equal(policy.permits(profile, purpose, true), false);
    assert.equal(policy.permits({ ...normal }, purpose, true), false);
    assert.equal(policy.permits(normal, purpose, false), false);
    assert.equal(
      policy.permits(normal, purpose, true),
      ["history", "workspace", "ai"].includes(purpose),
    );
  }
  policy.revoke(profile);
  assert.equal(policy.scope(profile), "unknown");
  assert.throws(() => policy.registerPrivate(normal));
});
test("fresh memory partitions on creation and restart; teardown revokes and clears once even after failure", async () => {
  const names = new Set(),
    operations = [];
  const factory = (name, options) => {
    assert.equal(name.startsWith("persist:"), false);
    assert.deepEqual(options, { cache: false });
    assert.ok(!names.has(name));
    names.add(name);
    return {
      isPersistent: () => false,
      clearCache: async () => operations.push("cache"),
      clearData: async () => operations.push("data"),
      clearAuthCache: async () => {
        operations.push("auth");
        throw Error("fixture");
      },
      closeAllConnections: async () => operations.push("connections"),
      clearHostResolverCache: async () => operations.push("dns"),
    };
  };
  const policy = new PrivacyPolicy(normal);
  const first = privatePartition(factory, policy);
  const other = privatePartition(factory, policy);
  const pending = first.clear();
  assert.equal(policy.scope(first.profile), "unknown");
  assert.equal(first.clear(), pending);
  await assert.rejects(pending, /cleanup incomplete/);
  assert.deepEqual(operations.sort(), [
    "auth",
    "cache",
    "connections",
    "data",
    "dns",
  ]);
  assert.equal(policy.scope(other.profile), "private");
  const restarted = new PrivacyPolicy(normal);
  privatePartition(factory, restarted);
  assert.equal(restarted.scope(other.profile), "unknown");
  assert.equal(names.size, 3);
});
test("only the owning private document's top frame can invoke its IPC", () => {
  for (const doc of ["private.html", "private-downloads.html"]) {
    const url = "file:///" + doc;
    const owner = { mainFrame: { url }, isDestroyed: () => false };
    const event = { sender: owner, senderFrame: owner.mainFrame };
    authorize(event, owner, url, false);
    for (const other of [
      { ...event, sender: {} },
      { ...event, senderFrame: { url } },
    ])
      assert.throws(() => authorize(other, owner, url, false));
    assert.throws(() => authorize(event, owner, "file:///index.html", false));
    assert.throws(() => authorize(event, owner, url, true));
  }
});
test("closing the last private tab ends that window and its IDs cannot route in another window", () => {
  let closed = 0,
    disposed = 0,
    opened = 0;
  const tabs = () =>
    new TabManager(
      (id) => ({
        state: { id },
        show() {},
        dispose() {
          disposed++;
        },
      }),
      () => {},
      () => closed++,
    );
  const a = tabs(),
    b = tabs();
  a.create();
  b.create();
  a.create();
  assert.throws(() => b.get(a.active));
  a.close(a.active);
  assert.equal(closed, 0);
  a.close(a.active);
  assert.equal(closed, 1);
  assert.equal(disposed, 2);
  assert.deepEqual(a.states(), []);
  assert.equal(b.states().length, 1);
  const input = { type: "keyDown", control: true, shift: true, key: "N" };
  for (const event of [
    input,
    { ...input, isAutoRepeat: true },
    { ...input, alt: true },
    { ...input, shift: false },
  ])
    tabShortcut(
      { preventDefault() {} },
      event,
      b,
      () => opened++,
      () => {},
    );
  assert.equal(opened, 1);
});
