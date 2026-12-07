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
