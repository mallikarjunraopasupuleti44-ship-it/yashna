import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { createInterface } from "node:readline";
import type { LocalModelStatus } from "./contract";

export interface BackendChannel {
  port: number;
  sessionId: string;
  localModel: LocalModelStatus;
  request(route: string, init?: RequestInit): Promise<Response>;
}

export function startBackend(
  python: string,
  update: (status: string) => void,
  onChannel?: (channel: BackendChannel | null) => void,
) {
  const token = randomBytes(32).toString("hex");
  const sessionId = randomUUID();
  const child = spawn(python, ["-I", "-m", "yashna.desktop"], {
    windowsHide: true,
    stdio: ["pipe", "pipe", "ignore"],
  });
  let port = 0,
    finished = false,
    probing = false,
    channelVerified = false;
  let localModel: LocalModelStatus = {
    provider: "disabled",
    enabled: false,
    modelName: null,
  };
  const lines = createInterface({ input: child.stdout });
  lines.once("line", (line) => {
    if (/^\d{1,5}$/.test(line) && Number(line) <= 65535) port = Number(line);
    void probe();
  });
  child.stdin.on("error", () => {}); // A failed launch can close the pipe first.
  try {
    child.stdin.write(
      JSON.stringify({ type: "desktop_auth", token, session_id: sessionId }) +
        "\n",
    );
  } catch {
    /* Handled by child close/error events. */
  }
  const channel: BackendChannel = {
    get port() {
      return port;
    },
    sessionId,
    get localModel() {
      return localModel;
    },
    request(route: string, init: RequestInit = {}) {
      if (!port || finished)
        return Promise.reject(Error("Backend channel unavailable"));
      const headers = new Headers(init.headers);
      headers.set("Authorization", "Bearer " + token);
      headers.set("X-Yashna-Session", sessionId);
      return fetch(`http://127.0.0.1:${port}${route}`, {
        ...init,
        headers,
        redirect: "error",
      });
    },
  };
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
      if (healthy && !channelVerified) {
        const authResp = await channel.request("/v1/channel/status", {
          signal: AbortSignal.timeout(1200),
        });
        if (authResp.ok) {
          const body = (await authResp.json()) as {
            authenticated?: boolean;
            session_id?: string;
            local_model_provider?: string;
            local_model_enabled?: boolean;
            local_model_name?: string | null;
          };
          if (body.authenticated === true && body.session_id === sessionId) {
            localModel = {
              provider: body.local_model_provider || "disabled",
              enabled: Boolean(body.local_model_enabled),
              modelName: body.local_model_name ?? null,
            };
            channelVerified = true;
            onChannel?.(channel);
          }
        }
      }
    } catch {
      /* The next interval retries transient failures. */
    }
    probing = false;
    if (!finished) update(healthy ? "Online" : "Unavailable");
  }
  const timer = setInterval(probe, 2000);
  const closed = new Promise<void>((resolve) => {
    child.once("error", () => {
      onChannel?.(null);
      update("Unavailable");
    });
    child.once("close", () => {
      finished = true;
      channelVerified = false;
      clearInterval(timer);
      onChannel?.(null);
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
