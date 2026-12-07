import { test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { webURL } from "../src/policy.ts";
import { startBackend } from "../src/backend.ts";

test("canonical addresses and safe schemes", () => {
  assert.equal(webURL("example.com", true), "https://example.com/");
  assert.equal(webURL("http://localhost:8020/"), "http://localhost:8020/");
  for (const value of [
    "javascript:alert(1)",
    "file:///test",
    "data:text/plain,test",
    "https://a:b@example.com",
    "about:blank",
    {},
    "",
  ])
    assert.throws(() => webURL(value, true));
});
for (const available of [true, false]) {
  test(
    available
      ? "launch and probe real FastAPI then stop"
      : "unavailable interpreter leaves shell usable",
    async () => {
      const interpreter = fileURLToPath(
        new URL(
          process.platform === "win32"
            ? "../../.venv/Scripts/python.exe"
            : "../../.venv/bin/python",
          import.meta.url,
        ),
      );
      const done = Promise.withResolvers();
      const stop = startBackend(
        available ? interpreter : interpreter + ".missing",
        done.resolve,
      );
      const timeout = setTimeout(
        () => done.reject(Error("Backend timeout")),
        12000,
      );
      try {
        assert.equal(await done.promise, available ? "Online" : "Unavailable");
      } finally {
        clearTimeout(timeout);
        await stop();
      }
    },
  );
}
