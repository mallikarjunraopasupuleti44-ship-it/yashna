import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { JSDOM } from "jsdom";
import { Repository } from "../src/repository.ts";
import { libraryCommand } from "../src/library-service.ts";

test("production panel configures history and saves, opens and deletes a bookmark", async () => {
  const db = new Repository(":memory:", {
    wrap: (s) => Buffer.from(s),
    unwrap: (b) => b.toString(),
  });
  const dom = new JSDOM(await readFile("dist/library.html", "utf8"), {
    runScripts: "outside-only",
  });
  const { window } = dom,
    doc = window.document;
  const opened = [];
  window.libraryCommand = (c) =>
    libraryCommand(
      db,
      c,
      () => ({
        url: "https://example.org/guide?q=private",
        title: "Private subject",
      }),
      async (u) => {
        opened.push(u);
      },
    );
  const button = (name) =>
    Array.from(doc.querySelectorAll("button")).find(
      (b) => b.textContent === name,
    );
  async function until(fn) {
    const end = Date.now() + 2000;
    while (!fn()) {
      if (Date.now() > end) throw Error("Panel timeout");
      await new Promise((r) => setTimeout(r, 5));
    }
  }
  try {
    window.eval(await readFile("dist/library.js", "utf8"));
    await until(() => doc.querySelector("[type=checkbox]"));
    doc.querySelector("[type=checkbox]").click();
    await until(() => db.settings().enabled);
    button("Bookmarks").click();
    await until(() => button("Add bookmark"));
    button("Add bookmark").click();
    await until(() => button("Save bookmark"));
    button("Save bookmark").click();
    await until(() => button("example.org"));
    assert.equal(db.list("bookmark")[0].url, "https://example.org/guide");
    button("example.org").click();
    await until(() => opened.length === 1);
    assert.equal(opened[0], "https://example.org/guide");
    button("Delete").click();
    await until(() => !button("example.org"));
    assert.equal(db.list("bookmark").length, 0);
  } finally {
    window.close();
    db.close();
  }
});
