import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

export function startBackend(python: string, update: (status: string) => void) {
  const child = spawn(python, ["-I", "-m", "yashna.desktop"], {
    windowsHide: true,
    stdio: ["pipe", "pipe", "ignore"],
  });
  let port = 0,
    finished = false,
    probing = false;
  const lines = createInterface({ input: child.stdout });
  lines.once("line", (line) => {
    if (/^\d{1,5}$/.test(line) && Number(line) <= 65535) port = Number(line);
    void probe();
  });
  const started = Date.now();
  async function probe() {
    if (finished || probing) return;
    if (!port) {
      if (Date.now() - started > 8000) update("Unavailable");
      return;
    }
    probing = true;
    let healthy = false;
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`, {
        signal: AbortSignal.timeout(1200),
        redirect: "error",
      });
      healthy = response.ok && (await response.json()).status === "ok";
    } catch {
      /* The next interval retries transient failures. */
    }
    probing = false;
    if (!finished) update(healthy ? "Online" : "Unavailable");
  }
  const timer = setInterval(probe, 2000);
  child.stdin.on("error", () => {}); // A failed launch can close the pipe first.
  const closed = new Promise<void>((resolve) => {
    child.once("error", () => update("Unavailable"));
    child.once("close", () => {
      finished = true;
      clearInterval(timer);
      update("Unavailable");
      resolve();
    });
  });
  return async () => {
    if (finished) return;
    child.stdin.end();
    const fallback = setTimeout(() => child.kill(), 5000);
    try {
      await closed;
    } finally {
      clearTimeout(fallback);
    }
  };
}
