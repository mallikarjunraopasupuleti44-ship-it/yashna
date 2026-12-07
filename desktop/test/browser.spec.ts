import { test, expect, _electron as electron } from "@playwright/test";
import { createServer } from "node:http";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { once } from "node:events";
import type { AddressInfo } from "node:net";

test("navigate, use history, retain a persistent login cookie after restart", async () => {
  test.setTimeout(60000);
  const profile = await mkdtemp(path.join(tmpdir(), "yashna-test-"));
  const server = createServer((req, res) => {
    if (req.url === "/sign-in")
      res.setHeader(
        "Set-Cookie",
        "fixture=present; Path=/; Max-Age=3600; HttpOnly; SameSite=Strict",
      );
    res.setHeader("Content-Type", "text/html");
    res.end(
      req.headers.cookie?.includes("fixture=present") ? "signed in" : "welcome",
    );
  }).listen(0, "127.0.0.1");
  await once(server, "listening");
  const origin = "http://127.0.0.1:" + (server.address() as AddressInfo).port;
  const launch = () =>
    electron.launch({
      args: [".", "--user-data-dir=" + profile],
      chromiumSandbox: true,
    });
  let app: Awaited<ReturnType<typeof launch>> | undefined;
  try {
    app = await launch();
    const shell = await app.firstWindow();
    await expect(shell.getByRole("status")).toContainText("Online");
    const address = shell.getByRole("textbox", { name: "Address" });
    for (const endpoint of ["/sign-in", "/second"]) {
      await address.fill(origin + endpoint);
      await address.press("Enter");
      await expect
        .poll(() =>
          app!.evaluate(({ webContents }) =>
            webContents.getAllWebContents().map((w) => w.getURL()),
          ),
        )
        .toContain(origin + endpoint);
    }
    await shell.getByRole("button", { name: "Back", exact: true }).click();
    await expect(address).toHaveValue(origin + "/sign-in");
    await shell.getByRole("button", { name: "Forward", exact: true }).click();
    await expect(address).toHaveValue(origin + "/second");
    await shell.getByRole("button", { name: "Reload" }).click();
    const isolation = await app.evaluate(async ({ webContents }, url) => {
      const guest = webContents
        .getAllWebContents()
        .find((w) => w.getURL() === url)!;
      return guest.executeJavaScript(
        "[typeof window.yashna,typeof require,typeof process]",
      );
    }, origin + "/second");
    expect(isolation).toEqual(["undefined", "undefined", "undefined"]);
    // Drive native shortcuts, then target the hidden tab through trusted chrome.
    const first = (await shell.evaluate(() => window.yashna.state())).active;
    await address.press("Control+t");
    await expect(shell.locator(".strip button")).toHaveCount(2);
    await expect(address).toHaveValue("");
    await shell.evaluate(
      async ({ id, url }) => window.yashna.navigate(id, url),
      { id: first, url: origin + "/background" },
    );
    await expect(address).toHaveValue("");
    await expect(
      shell.getByRole("button", { name: "Back", exact: true }),
    ).toBeDisabled();
    await shell.getByRole("button", { name: "Move tab left" }).click();
    await address.press("Control+Tab");
    await expect(address).toHaveValue(origin + "/background");
    await app.evaluate(
      ({ webContents }, url) =>
        webContents
          .getAllWebContents()
          .find((w) => w.getURL() === url)!
          .forcefullyCrashRenderer(),
      origin + "/background",
    );
    await expect(shell.getByRole("alert")).toContainText("Reload");
    await shell.getByRole("button", { name: "Reload" }).click();
    await expect(shell.getByRole("alert")).toBeEmpty();
    await address.press("Control+w");
    await expect(shell.locator(".strip button")).toHaveCount(1);
    await expect(address).toHaveValue("");
    expect(
      await shell.evaluate(async (id) => {
        try {
          await window.yashna.action(id, "reload");
          return false;
        } catch {
          return true;
        }
      }, first),
    ).toBe(true);
    await app.close();
    app = await launch();
    const reopened = await app.firstWindow();
    const field = reopened.getByRole("textbox", { name: "Address" });
    await field.fill(origin + "/check");
    await field.press("Enter");
    await expect
      .poll(() =>
        app!.evaluate(async ({ webContents }, url) => {
          const page = webContents
            .getAllWebContents()
            .find((w) => w.getURL() === url);
          return page?.executeJavaScript("document.body.innerText");
        }, origin + "/check"),
      )
      .toBe("signed in");
  } finally {
    await app?.close();
    server.close();
    await rm(profile, { recursive: true, force: true, maxRetries: 5 });
  }
});

test("manage a bookmark through the isolated storage window and reopen after restart", async () => {
  test.setTimeout(60000);
  const profile = await mkdtemp(path.join(tmpdir(), "yashna-library-"));
  const launch = () =>
    electron.launch({
      args: [".", "--user-data-dir=" + profile],
      chromiumSandbox: true,
    });
  let app: Awaited<ReturnType<typeof launch>> | undefined;
  async function show() {
    const shell = await app!.firstWindow();
    const opened = app!.waitForEvent("window");
    await shell.getByRole("button", { name: "History & bookmarks" }).click();
    const library = await opened;
    await library
      .getByRole("button", { name: "Bookmarks", exact: true })
      .click();
    return library;
  }
  try {
    app = await launch();
    let panel = await show();
    await panel.getByRole("button", { name: "Add bookmark" }).click();
    await panel
      .getByLabel("url", { exact: true })
      .fill("https://example.org/docs");
    await panel.getByLabel("title", { exact: true }).fill("Local reference");
    await panel.getByLabel("folder", { exact: true }).fill("Study");
    await panel.getByRole("button", { name: "Save bookmark" }).click();
    await expect(
      panel.getByRole("button", { name: "Local reference" }),
    ).toBeVisible();
    await panel.close();
    await app.close();
    app = await launch();
    panel = await show();
    await panel
      .getByRole("combobox", { name: "Bookmark folder" })
      .selectOption("Study");
    await expect(
      panel.getByRole("button", { name: "Local reference" }),
    ).toBeVisible();
    await panel.getByRole("button", { name: "Delete", exact: true }).click();
    await expect(
      panel.getByRole("button", { name: "Local reference" }),
    ).toHaveCount(0);
  } finally {
    await app?.close();
    await rm(profile, { recursive: true, force: true, maxRetries: 5 });
  }
});

test("a website attachment goes through native download authorization and the Downloads panel", async () => {
  test.setTimeout(60000);
  const profile = await mkdtemp(path.join(tmpdir(), "yashna-transfer-"));
  const dest = await mkdtemp(path.join(tmpdir(), "yashna-output-"));
  const server = createServer((req, res) => {
    if (req.url === "/attachment") {
      res.writeHead(200, {
        "Content-Disposition": 'attachment; filename="notes.txt"',
        "Content-Type": "application/octet-stream",
      });
      res.end("downloaded bytes");
    } else {
      res.setHeader("Content-Type", "text/html");
      res.end('<a href="/attachment" download>Download notes</a>');
    }
  }).listen(0, "127.0.0.1");
  await once(server, "listening");
  const origin = "http://127.0.0.1:" + (server.address() as AddressInfo).port;
  let app: Awaited<ReturnType<typeof electron.launch>> | undefined;
  try {
    app = await electron.launch({
      args: [".", "--user-data-dir=" + profile],
      chromiumSandbox: true,
    });
    const chrome = await app.firstWindow();
    await app.evaluate(({ dialog }, folder) => {
      dialog.showMessageBoxSync = () => 1;
      dialog.showOpenDialogSync = () => [folder];
    }, dest);
    const bar = chrome.getByRole("textbox", { name: "Address" });
    await bar.fill(origin);
    await bar.press("Enter");
    await expect(bar).toHaveValue(origin + "/");
    await app.evaluate(async ({ webContents }, url) => {
      const tab = webContents
        .getAllWebContents()
        .find((w) => w.getURL() === url);
      await tab!.executeJavaScript("document.querySelector('a').click()", true);
    }, origin + "/");
    const opened = app.waitForEvent("window");
    await chrome
      .getByRole("button", { name: "Downloads", exact: true })
      .click();
    const panel = await opened;
    await expect(panel.getByText(/· completed/)).toBeVisible();
    const { readFile } = await import("node:fs/promises");
    expect(await readFile(path.join(dest, "notes.txt"), "utf8")).toBe(
      "downloaded bytes",
    );
  } finally {
    await app?.close();
    server.close();
    for (const dir of [dest, profile])
      await rm(dir, { recursive: true, force: true, maxRetries: 5 });
  }
});

test("restart restores tab IDs and selection, loading the inactive site only on selection", async () => {
  test.setTimeout(60000);
  const profile = await mkdtemp(path.join(tmpdir(), "yashna-workspace-"));
  let visits = 0;
  const server = createServer((req, res) => {
    if (req.url === "/") visits++;
    res.end("Workspace fixture");
  }).listen(0, "127.0.0.1");
  await once(server, "listening");
  const site =
    "http://127.0.0.1:" + (server.address() as AddressInfo).port + "/";
  const launch = () =>
    electron.launch({
      args: [".", "--user-data-dir=" + profile],
      chromiumSandbox: true,
    });
  let app: Awaited<ReturnType<typeof launch>> | undefined;
  try {
    app = await launch();
    let chrome = await app.firstWindow();
    const addr = chrome.getByRole("textbox", { name: "Address" });
    await addr.fill(site);
    await addr.press("Enter");
    await expect(addr).toHaveValue(site);
    await chrome.getByRole("button", { name: "New tab", exact: true }).click();
    const popup = app.waitForEvent("window");
    await chrome.getByRole("button", { name: "History & bookmarks" }).click();
    const library = await popup;
    await library.getByRole("button", { name: "Startup settings" }).click();
    await library.getByRole("checkbox").check();
    await library.getByLabel("On startup").selectOption("continue");
    await library
      .getByRole("button", { name: "Save settings", exact: true })
      .click();
    await expect(library.getByRole("status")).toHaveText(
      "Startup settings saved.",
    );
    const before = await chrome.evaluate(() => window.yashna.state());
    await library.close();
    await app.close();
    const priorVisits = visits;
    app = await launch();
    chrome = await app.firstWindow();
    await expect(chrome.locator(".strip button")).toHaveCount(2);
    const after = await chrome.evaluate(() => window.yashna.state());
    expect(after.tabs.map((t) => t.id)).toEqual(before.tabs.map((t) => t.id));
    expect(after.active).toBe(before.active);
    expect(visits).toBe(priorVisits);
    await chrome.locator(".strip button").first().click();
    await expect.poll(() => visits).toBeGreaterThan(priorVisits);
  } finally {
    await app?.close();
    server.close();
    await rm(profile, { recursive: true, force: true, maxRetries: 5 });
  }
});
