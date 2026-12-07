import type { AssistantCommandResult } from "./contract";
import type { BackendChannel } from "./backend";
import type { BrokerActionRequest, BrokerActionResult } from "./action-broker";

const TERMINAL = new Set([
  "COMPLETED",
  "FAILED",
  "REJECTED",
  "TIMED_OUT",
  "CANCELLED",
]);

interface CoordinatorState extends AssistantCommandResult {
  pending_action?: BrokerActionRequest | null;
}

export interface BrokerExecutor {
  execute(
    action: BrokerActionRequest,
    signal?: AbortSignal,
  ): BrokerActionResult | Promise<BrokerActionResult>;
}

export class AssistantClient {
  private channel: BackendChannel | null = null;
  private broker: BrokerExecutor | null = null;
  private activeControllers = new Map<string, AbortController>();
  private handledActions = new Set<string>();

  setChannel(channel: BackendChannel | null, broker: BrokerExecutor | null) {
    this.channel = channel;
    this.broker = broker;
  }

  get ready() {
    return Boolean(this.channel && this.broker);
  }

  get localModel() {
    return this.channel?.localModel;
  }

  async run(
    instruction: string,
    authorizedTabId: string,
    executionScope: "normal" | "private" | "unknown",
    onUpdate: (result: AssistantCommandResult) => void,
    deadlineMs = 25000,
  ): Promise<AssistantCommandResult> {
    if (!this.channel || !this.broker)
      throw Error("Local AI backend channel is unavailable.");
    const channel = this.channel;
    const broker = this.broker;

    const createResp = await channel.request("/v1/commands", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instruction,
        authorized_tab_id: authorizedTabId,
        execution_scope: executionScope,
        deadline_ms: deadlineMs,
      }),
    });
    if (!createResp.ok) {
      let message = "Command could not be started.";
      try {
        const detail = (await createResp.json()) as {
          detail?: { message?: string } | string;
        };
        if (typeof detail?.detail === "string") message = detail.detail;
        else if (detail?.detail?.message) message = detail.detail.message;
      } catch {
        /* Keep generic message. */
      }
      throw Error(message);
    }

    let latest = (await createResp.json()) as CoordinatorState;
    onUpdate(stripInternal(latest));
    if (TERMINAL.has(latest.state)) return stripInternal(latest);

    const controller = new AbortController();
    this.activeControllers.set(latest.command_id, controller);

    try {
      const streamResp = await channel.request(
        `/v1/commands/${encodeURIComponent(latest.command_id)}/events`,
        { signal: controller.signal },
      );
      if (streamResp.ok && streamResp.body) {
        const reader = streamResp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder
            .decode(value, { stream: true })
            .replaceAll("\r\n", "\n");
          let split = buffer.indexOf("\n\n");
          while (split !== -1) {
            const rawEvent = buffer.slice(0, split);
            buffer = buffer.slice(split + 2);
            const dataLines = rawEvent
              .split("\n")
              .filter((line) => line.startsWith("data: "))
              .map((line) => line.slice(6));
            if (dataLines.length) {
              const snapshot = JSON.parse(
                dataLines.join("\n"),
              ) as CoordinatorState;
              latest = snapshot;
              onUpdate(stripInternal(snapshot));
              if (
                snapshot.pending_action &&
                !this.handledActions.has(snapshot.pending_action.action_id)
              ) {
                const pending = snapshot.pending_action;
                this.handledActions.add(pending.action_id);
                void Promise.resolve(broker.execute(pending, controller.signal))
                  .then((actionResult) =>
                    this.submitActionResult(
                      channel,
                      snapshot.command_id,
                      pending.action_id,
                      actionResult,
                    ),
                  )
                  .catch(() =>
                    this.submitActionResult(
                      channel,
                      snapshot.command_id,
                      pending.action_id,
                      {
                        action_id: pending.action_id,
                        ok: false,
                        error_code: "BROKER_ERROR",
                        error_message: "Browser tab inspection failed.",
                      },
                    ),
                  );
              }
              if (TERMINAL.has(snapshot.state)) {
                return stripInternal(snapshot);
              }
            }
            split = buffer.indexOf("\n\n");
          }
        }
      }
      const fallbackResp = await channel.request(
        `/v1/commands/${encodeURIComponent(latest.command_id)}`,
      );
      if (fallbackResp.ok) {
        latest = (await fallbackResp.json()) as CoordinatorState;
        onUpdate(stripInternal(latest));
      }
      return stripInternal(latest);
    } catch (err) {
      if (controller.signal.aborted) {
        const cancelled = await this.fetchStatus(channel, latest.command_id);
        if (cancelled) {
          onUpdate(stripInternal(cancelled));
          return stripInternal(cancelled);
        }
      }
      throw err;
    } finally {
      this.activeControllers.delete(latest.command_id);
    }
  }

  private async submitActionResult(
    channel: BackendChannel,
    commandId: string,
    actionId: string,
    result: BrokerActionResult,
  ) {
    try {
      await channel.request(
        `/v1/commands/${encodeURIComponent(commandId)}/actions/${encodeURIComponent(actionId)}/result`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(result),
        },
      );
    } catch {
      /* Coordinator deadline or cancellation handles lost submissions. */
    }
  }

  private async fetchStatus(channel: BackendChannel, commandId: string) {
    try {
      const resp = await channel.request(
        `/v1/commands/${encodeURIComponent(commandId)}`,
      );
      if (resp.ok) return (await resp.json()) as CoordinatorState;
    } catch {
      /* Ignore during teardown. */
    }
    return null;
  }

  async cancel(commandId: string): Promise<AssistantCommandResult> {
    this.activeControllers.get(commandId)?.abort();
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/commands/${encodeURIComponent(commandId)}/cancel`,
      { method: "POST" },
    );
    if (!resp.ok) throw Error("Could not cancel command.");
    return stripInternal((await resp.json()) as CoordinatorState);
  }

  dispose() {
    for (const [id, ctrl] of this.activeControllers.entries()) {
      ctrl.abort();
      if (this.channel) {
        void this.channel
          .request(`/v1/commands/${encodeURIComponent(id)}/cancel`, {
            method: "POST",
          })
          .catch(() => {});
      }
    }
    this.activeControllers.clear();
  }
}

function stripInternal(state: CoordinatorState): AssistantCommandResult {
  const { pending_action: _ignored, ...rest } = state;
  return rest;
}
