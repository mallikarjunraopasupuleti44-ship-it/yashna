import { randomUUID } from "node:crypto";
import type {
  ActionProposalSnapshot,
  AssistantCommandResult,
  BrowserContextSnapshot,
} from "./contract";
import type { BackendChannel } from "./backend";
import type { BrokerActionRequest, BrokerActionResult } from "./action-broker";

const TERMINAL = new Set([
  "COMPLETED",
  "FAILED",
  "REJECTED",
  "TIMED_OUT",
  "CANCELLED",
  "UNCERTAIN",
]);

interface CoordinatorState extends AssistantCommandResult {
  pending_action?: BrokerActionRequest | null;
}

export interface BrokerExecutor {
  execute(
    action: BrokerActionRequest,
    signal?: AbortSignal,
  ): BrokerActionResult | Promise<BrokerActionResult>;
  authorizeApproval?(proposal: ActionProposalSnapshot): void;
  revokeApproval?(proposalId: string): void;
  revokeAllApprovals?(): void;
}

export class AssistantClient {
  private channel: BackendChannel | null = null;
  private broker: BrokerExecutor | null = null;
  private conversationId: string = randomUUID();
  private activeControllers = new Map<string, AbortController>();
  private handledActions = new Set<string>();
  private pendingProposals = new Map<string, ActionProposalSnapshot>();
  private decidingProposals = new Set<string>();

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

  get currentConversationId() {
    return this.conversationId;
  }

  async resetConversation() {
    if (!this.channel) {
      this.conversationId = randomUUID();
      return;
    }
    const resp = await this.channel.request(
      `/v1/conversation/reset?conversation_id=${encodeURIComponent(this.conversationId)}`,
      { method: "POST" },
    );
    if (resp.ok) {
      const body = (await resp.json()) as { conversation_id?: string };
      this.conversationId = body.conversation_id || randomUUID();
    } else {
      this.conversationId = randomUUID();
    }
  }

  async run(
    instruction: string,
    authorizedTabId: string,
    executionScope: "normal" | "private" | "unknown",
    onUpdate: (result: AssistantCommandResult) => void,
    deadlineMs = 45000,
    browserContext?: BrowserContextSnapshot,
  ): Promise<AssistantCommandResult> {
    if (!this.channel || !this.broker)
      throw Error("Local AI backend channel is unavailable.");
    const channel = this.channel;
    const broker = this.broker;

    const createResp = await channel.request("/v1/commands", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation_id: this.conversationId,
        instruction,
        authorized_tab_id: authorizedTabId,
        execution_scope: executionScope,
        deadline_ms: deadlineMs,
        ...(browserContext ? { browser_context: browserContext } : {}),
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
    if (latest.conversation_id) this.conversationId = latest.conversation_id;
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
              if (snapshot.conversation_id) {
                this.conversationId = snapshot.conversation_id;
              }
              if (
                snapshot.state === "AWAITING_APPROVAL" &&
                snapshot.proposal &&
                snapshot.proposal.status === "pending"
              ) {
                this.pendingProposals.set(
                  snapshot.command_id,
                  snapshot.proposal,
                );
              } else if (TERMINAL.has(snapshot.state)) {
                this.pendingProposals.delete(snapshot.command_id);
              }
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
                        error_message: "Browser tab action failed.",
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
      this.pendingProposals.delete(latest.command_id);
      this.activeControllers.delete(latest.command_id);
    }
  }

  async approve(
    commandId: string,
    proposalId: string,
  ): Promise<AssistantCommandResult> {
    if (!this.channel || !this.broker)
      throw Error("Backend channel is unavailable.");
    const proposal = this.pendingProposals.get(commandId);
    if (
      !proposal ||
      proposal.proposal_id !== proposalId ||
      this.decidingProposals.has(proposalId)
    ) {
      throw Error("Action proposal is not pending or has expired.");
    }
    this.decidingProposals.add(proposalId);
    if (typeof this.broker.authorizeApproval === "function") {
      this.broker.authorizeApproval(proposal);
    }
    try {
      const resp = await this.channel.request(
        `/v1/commands/${encodeURIComponent(commandId)}/approve`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            proposal_id: proposalId,
            binding_digest: proposal.binding_digest,
          }),
        },
      );
      if (!resp.ok) {
        this.broker.revokeApproval?.(proposalId);
        let msg = "Could not approve action.";
        try {
          const detail = (await resp.json()) as {
            detail?: { message?: string } | string;
          };
          if (typeof detail?.detail === "string") msg = detail.detail;
          else if (detail?.detail?.message) msg = detail.detail.message;
        } catch {
          /* Ignore parse failure. */
        }
        throw Error(msg);
      }
      this.pendingProposals.delete(commandId);
      return stripInternal((await resp.json()) as CoordinatorState);
    } catch (err) {
      this.broker.revokeApproval?.(proposalId);
      throw err;
    } finally {
      this.decidingProposals.delete(proposalId);
    }
  }

  async reject(
    commandId: string,
    proposalId: string,
  ): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const proposal = this.pendingProposals.get(commandId);
    if (
      !proposal ||
      proposal.proposal_id !== proposalId ||
      this.decidingProposals.has(proposalId)
    ) {
      throw Error("Action proposal is not pending.");
    }
    this.decidingProposals.add(proposalId);
    this.broker?.revokeApproval?.(proposalId);
    this.pendingProposals.delete(commandId);
    try {
      const resp = await this.channel.request(
        `/v1/commands/${encodeURIComponent(commandId)}/reject`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            proposal_id: proposalId,
            binding_digest: proposal.binding_digest,
          }),
        },
      );
      if (!resp.ok) {
        let msg = "Could not reject action.";
        try {
          const detail = (await resp.json()) as {
            detail?: { message?: string } | string;
          };
          if (typeof detail?.detail === "string") msg = detail.detail;
          else if (detail?.detail?.message) msg = detail.detail.message;
        } catch {
          /* Ignore parse failure. */
        }
        throw Error(msg);
      }
      return stripInternal((await resp.json()) as CoordinatorState);
    } finally {
      this.decidingProposals.delete(proposalId);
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
    const proposal = this.pendingProposals.get(commandId);
    if (proposal) {
      this.broker?.revokeApproval?.(proposal.proposal_id);
      this.pendingProposals.delete(commandId);
    }
    this.activeControllers.get(commandId)?.abort();
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/commands/${encodeURIComponent(commandId)}/cancel`,
      { method: "POST" },
    );
    if (!resp.ok) throw Error("Could not cancel command.");
    return stripInternal((await resp.json()) as CoordinatorState);
  }

  async emergencyStop(): Promise<{
    stopped_command_ids: string[];
    uncertain_command_ids: string[];
  }> {
    this.broker?.revokeAllApprovals?.();
    for (const proposal of this.pendingProposals.values()) {
      this.broker?.revokeApproval?.(proposal.proposal_id);
    }
    this.pendingProposals.clear();
    for (const ctrl of this.activeControllers.values()) {
      ctrl.abort();
    }
    this.activeControllers.clear();
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request("/v1/emergency-stop", {
      method: "POST",
    });
    if (!resp.ok) throw Error("Could not execute emergency stop.");
    const data = (await resp.json()) as {
      stopped_command_ids?: string[];
      uncertain_command_ids?: string[];
    };
    return {
      stopped_command_ids: Array.isArray(data.stopped_command_ids)
        ? data.stopped_command_ids
        : [],
      uncertain_command_ids: Array.isArray(data.uncertain_command_ids)
        ? data.uncertain_command_ids
        : [],
    };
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
    this.pendingProposals.clear();
    this.activeControllers.clear();
  }
}

function stripInternal(state: CoordinatorState): AssistantCommandResult {
  const { pending_action: _ignored, ...rest } = state;
  return rest;
}
