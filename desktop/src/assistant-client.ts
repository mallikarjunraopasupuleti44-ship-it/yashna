import { randomUUID } from "node:crypto";
import type {
  ActionProposalSnapshot,
  AssistantCommandResult,
  BrowserContextSnapshot,
  MemoryConsentSnapshot,
  MemoryProposalSnapshot,
  MemoryRecordSnapshot,
  MessageProposalSnapshot,
  RuntimeMetricsSnapshot,
  ScheduleCreatePayload,
  ScheduleSummarySnapshot,
  TaskSubmitPayload,
  WhatsAppSettingsSnapshot,
  WorkflowSummarySnapshot,
} from "./contract";
import type { BackendChannel } from "./backend";
import type { BrokerActionRequest, BrokerActionResult } from "./action-broker";

const TERMINAL = new Set([
  "COMPLETED",
  "INTERRUPTED",
  "FAILED",
  "REJECTED",
  "TIMED_OUT",
  "CANCELLED",
  "UNCERTAIN",
]);

interface CoordinatorState extends AssistantCommandResult {
  pending_action?: BrokerActionRequest | null;
}

interface TaskStreamEvent {
  type: string;
  task?: CoordinatorState;
  tasks?: CoordinatorState[];
  task_id?: string;
  session_id?: string;
  tab_id?: string;
  emergency_generation?: number;
  target_url?: string;
  allowed_origins?: string[];
  checkpoint?: Record<string, unknown> | null;
  metrics?: RuntimeMetricsSnapshot;
}

export interface BrokerExecutor {
  execute(
    action: BrokerActionRequest,
    signal?: AbortSignal,
  ): BrokerActionResult | Promise<BrokerActionResult>;
  authorizeApproval?(
    proposal: ActionProposalSnapshot,
    messageProposal?: MessageProposalSnapshot | null,
    memoryProposal?: MemoryProposalSnapshot | null,
  ): void;
  revokeApproval?(proposalId: string): void;
  revokeAllApprovals?(exactGeneration?: number): void;
  setWhatsAppEnabled?(enabled: boolean): void;
  revokeMemoryApprovals?(): void;
  allocateTaskTab?(options: {
    taskId: string;
    sessionId: string;
    executionScope: string;
    emergencyGeneration?: number;
    initialUrl?: string;
    allowedOrigins?: string[];
  }): Promise<{
    ok: boolean;
    tab_id?: string;
    error_code?: string;
    error_message?: string;
  }>;
  releaseTaskTab?(
    tabId: string,
    taskId: string,
    sessionId: string,
  ): {
    ok: boolean;
    closed: boolean;
    error_code?: string;
    error_message?: string;
  };
  getEmergencyGeneration?(): number;
}

export class AssistantClient {
  private channel: BackendChannel | null = null;
  private broker: BrokerExecutor | null = null;
  private conversationId: string = randomUUID();
  private activeControllers = new Map<string, AbortController>();
  private handledActions = new Set<string>();
  private pendingProposals = new Map<string, ActionProposalSnapshot>();
  private pendingMessageProposals = new Map<string, MessageProposalSnapshot>();
  private pendingMemoryProposals = new Map<string, MemoryProposalSnapshot>();
  private decidingProposals = new Set<string>();
  private tasksMap = new Map<string, AssistantCommandResult>();
  private runtimeMetricsState: RuntimeMetricsSnapshot | null = null;
  private taskStreamAbort: AbortController | null = null;
  private onTasksUpdated:
    | ((
        tasks: AssistantCommandResult[],
        metrics: RuntimeMetricsSnapshot | null,
      ) => void)
    | null = null;
  private onCheckpointReceived:
    ((checkpoint: Record<string, unknown>) => void) | null = null;

  setTaskCallbacks(options: {
    onTasksUpdated?: (
      tasks: AssistantCommandResult[],
      metrics: RuntimeMetricsSnapshot | null,
    ) => void;
    onCheckpoint?: (checkpoint: Record<string, unknown>) => void;
  }) {
    this.onTasksUpdated = options.onTasksUpdated ?? null;
    this.onCheckpointReceived = options.onCheckpoint ?? null;
  }

  setChannel(channel: BackendChannel | null, broker: BrokerExecutor | null) {
    this.taskStreamAbort?.abort();
    this.taskStreamAbort = null;
    this.channel = channel;
    this.broker = broker;
    if (channel && broker) {
      void this.startTaskStream(channel, broker);
    }
  }

  snapshotTasks(): AssistantCommandResult[] {
    return Array.from(this.tasksMap.values());
  }

  snapshotMetrics(): RuntimeMetricsSnapshot | null {
    return this.runtimeMetricsState;
  }

  private async startTaskStream(
    channel: BackendChannel,
    broker: BrokerExecutor,
  ) {
    const ctrl = new AbortController();
    this.taskStreamAbort = ctrl;
    try {
      const resp = await channel.request("/v1/tasks/stream", {
        signal: ctrl.signal,
      });
      if (!resp.ok || !resp.body) return;
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (!ctrl.signal.aborted) {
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
            try {
              const ev = JSON.parse(dataLines.join("\n")) as TaskStreamEvent;
              this.handleTaskStreamEvent(channel, broker, ev, ctrl.signal);
            } catch {
              /* Ignore malformed event frame. */
            }
          }
          split = buffer.indexOf("\n\n");
        }
      }
    } catch {
      /* Stream stopped cleanly on channel teardown or unit-test mock. */
    }
  }

  private handleTaskStreamEvent(
    channel: BackendChannel,
    broker: BrokerExecutor,
    ev: TaskStreamEvent,
    signal: AbortSignal,
  ) {
    if (ev.metrics) this.runtimeMetricsState = ev.metrics;
    if (ev.type === "snapshot" && Array.isArray(ev.tasks)) {
      this.tasksMap.clear();
      for (const item of ev.tasks) {
        const key = String(item.task_id || item.command_id);
        this.tasksMap.set(key, stripInternal(item));
      }
      this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
      return;
    }
    if (ev.type === "task_update" && ev.task) {
      const task = ev.task;
      const key = String(task.task_id || task.command_id);
      this.tasksMap.set(key, stripInternal(task));
      if (
        task.state === "AWAITING_APPROVAL" &&
        task.proposal &&
        task.proposal.status === "pending"
      ) {
        this.pendingProposals.set(task.command_id, task.proposal);
        if (task.message_proposal) {
          this.pendingMessageProposals.set(
            task.command_id,
            task.message_proposal,
          );
        }
        if (task.memory_proposal) {
          this.pendingMemoryProposals.set(
            task.command_id,
            task.memory_proposal,
          );
        }
      } else if (TERMINAL.has(task.state)) {
        this.pendingProposals.delete(task.command_id);
        this.pendingMessageProposals.delete(task.command_id);
        this.pendingMemoryProposals.delete(task.command_id);
      }
      if (ev.checkpoint && this.onCheckpointReceived) {
        this.onCheckpointReceived(ev.checkpoint);
      }
      if (
        task.pending_action &&
        (task.execution_mode === "background" ||
          Boolean(task.workflow_id) ||
          Boolean(task.schedule_id)) &&
        !this.handledActions.has(task.pending_action.action_id)
      ) {
        const pending = task.pending_action;
        this.handledActions.add(pending.action_id);
        void Promise.resolve(broker.execute(pending, signal))
          .then((actionResult) =>
            this.submitActionResult(
              channel,
              task.command_id,
              pending.action_id,
              actionResult,
            ),
          )
          .catch(() =>
            this.submitActionResult(
              channel,
              task.command_id,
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
      this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
      return;
    }
    if (ev.type === "task_deleted" && ev.task_id) {
      this.tasksMap.delete(ev.task_id);
      this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
      return;
    }
    if (
      ev.type === "allocate_task_tab" &&
      ev.task_id &&
      typeof broker.allocateTaskTab === "function"
    ) {
      const tid = ev.task_id;
      void broker
        .allocateTaskTab({
          taskId: tid,
          sessionId: String(ev.session_id || channel.sessionId),
          executionScope: "normal",
          emergencyGeneration: ev.emergency_generation,
          initialUrl: ev.target_url || undefined,
          allowedOrigins: ev.allowed_origins,
        })
        .then(async (alloc) => {
          const sid = String(ev.session_id || channel.sessionId);
          if (alloc.ok && alloc.tab_id) {
            try {
              const attachResp = await channel.request(
                `/v1/tasks/${encodeURIComponent(tid)}/attach-tab`,
                {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ tab_id: alloc.tab_id }),
                },
              );
              if (!attachResp.ok) {
                broker.releaseTaskTab?.(alloc.tab_id, tid, sid);
              }
            } catch {
              broker.releaseTaskTab?.(alloc.tab_id, tid, sid);
            }
          } else {
            await channel.request(
              `/v1/tasks/${encodeURIComponent(tid)}/cancel`,
              { method: "POST" },
            );
          }
        })
        .catch(() => {});
      return;
    }
    if (
      ev.type === "release_task_tab" &&
      ev.tab_id &&
      ev.task_id &&
      typeof broker.releaseTaskTab === "function"
    ) {
      broker.releaseTaskTab(
        ev.tab_id,
        ev.task_id,
        String(ev.session_id || channel.sessionId),
      );
      return;
    }
    if (ev.type === "emergency_stop") {
      broker.revokeAllApprovals?.(
        typeof ev.emergency_generation === "number"
          ? ev.emergency_generation
          : undefined,
      );
      this.pendingProposals.clear();
      this.pendingMessageProposals.clear();
      this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    }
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
                if (snapshot.message_proposal) {
                  this.pendingMessageProposals.set(
                    snapshot.command_id,
                    snapshot.message_proposal,
                  );
                }
                if (snapshot.memory_proposal) {
                  this.pendingMemoryProposals.set(
                    snapshot.command_id,
                    snapshot.memory_proposal,
                  );
                }
              } else if (TERMINAL.has(snapshot.state)) {
                this.pendingProposals.delete(snapshot.command_id);
                this.pendingMessageProposals.delete(snapshot.command_id);
                this.pendingMemoryProposals.delete(snapshot.command_id);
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
      this.pendingMessageProposals.delete(latest.command_id);
      this.pendingMemoryProposals.delete(latest.command_id);
      this.activeControllers.delete(latest.command_id);
    }
  }

  async whatsappSettings(): Promise<WhatsAppSettingsSnapshot | null> {
    if (!this.channel) return null;
    try {
      const resp = await this.channel.request("/v1/whatsapp/settings");
      if (!resp.ok) return null;
      const cfg = (await resp.json()) as WhatsAppSettingsSnapshot;
      this.broker?.setWhatsAppEnabled?.(Boolean(cfg.enabled));
      return cfg;
    } catch {
      return null;
    }
  }

  async syncMemorySnapshot(
    consent: MemoryConsentSnapshot,
    records: MemoryRecordSnapshot[],
  ): Promise<void> {
    if (!this.channel) return;
    await this.channel.request("/v1/memory/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        consent,
        records,
        execution_scope: "normal",
      }),
    });
  }

  async configureMemoryConsent(
    patch: Record<string, unknown>,
  ): Promise<MemoryConsentSnapshot | null> {
    if (!this.channel) return null;
    const resp = await this.channel.request("/v1/memory/consent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...patch, execution_scope: "normal" }),
    });
    if (!resp.ok) return null;
    return (await resp.json()) as MemoryConsentSnapshot;
  }

  async configureWhatsApp(
    enabled: boolean,
  ): Promise<WhatsAppSettingsSnapshot | null> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request("/v1/whatsapp/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled, execution_scope: "normal" }),
    });
    if (!resp.ok) throw Error("Could not update WhatsApp integration setting.");
    const cfg = (await resp.json()) as WhatsAppSettingsSnapshot;
    this.broker?.setWhatsAppEnabled?.(Boolean(cfg.enabled));
    return cfg;
  }

  async approve(
    commandId: string,
    proposalId: string,
  ): Promise<AssistantCommandResult> {
    if (!this.channel || !this.broker)
      throw Error("Backend channel is unavailable.");
    const proposal = this.pendingProposals.get(commandId);
    const msgProposal = this.pendingMessageProposals.get(commandId) ?? null;
    const memProposal = this.pendingMemoryProposals.get(commandId) ?? null;
    if (
      !proposal ||
      proposal.proposal_id !== proposalId ||
      this.decidingProposals.has(proposalId)
    ) {
      throw Error("Action proposal is not pending or has expired.");
    }
    this.decidingProposals.add(proposalId);
    if (typeof this.broker.authorizeApproval === "function") {
      this.broker.authorizeApproval(proposal, msgProposal, memProposal);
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
      this.pendingMessageProposals.delete(commandId);
      this.pendingMemoryProposals.delete(commandId);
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
    this.pendingMessageProposals.delete(commandId);
    this.pendingMemoryProposals.delete(commandId);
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
    emergency_generation?: number;
  }> {
    this.broker?.revokeAllApprovals?.();
    for (const proposal of this.pendingProposals.values()) {
      this.broker?.revokeApproval?.(proposal.proposal_id);
    }
    this.pendingProposals.clear();
    this.pendingMessageProposals.clear();
    this.pendingMemoryProposals.clear();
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
      emergency_generation?: number;
    };
    if (typeof data.emergency_generation === "number") {
      this.broker?.revokeAllApprovals?.(data.emergency_generation);
    }
    return {
      stopped_command_ids: Array.isArray(data.stopped_command_ids)
        ? data.stopped_command_ids
        : [],
      uncertain_command_ids: Array.isArray(data.uncertain_command_ids)
        ? data.uncertain_command_ids
        : [],
      emergency_generation: data.emergency_generation,
    };
  }

  private async extractError(
    resp: Response,
    fallback: string,
  ): Promise<string> {
    try {
      const detail = (await resp.json()) as {
        detail?: { message?: string } | string;
      };
      if (typeof detail?.detail === "string") return detail.detail;
      if (detail?.detail?.message) return detail.detail.message;
    } catch {
      /* Ignore parse failure. */
    }
    return fallback;
  }

  async listTasks(): Promise<{
    tasks: AssistantCommandResult[];
    metrics: RuntimeMetricsSnapshot;
  }> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request("/v1/tasks");
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not list tasks."));
    const body = (await resp.json()) as {
      tasks: CoordinatorState[];
      metrics: RuntimeMetricsSnapshot;
    };
    this.tasksMap.clear();
    for (const t of body.tasks) {
      this.tasksMap.set(String(t.task_id || t.command_id), stripInternal(t));
    }
    this.runtimeMetricsState = body.metrics;
    return { tasks: this.snapshotTasks(), metrics: body.metrics };
  }

  async submitTask(
    payload: TaskSubmitPayload,
    browserContext?: BrowserContextSnapshot,
  ): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request("/v1/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...payload,
        execution_scope: "normal",
        ...(browserContext ? { browser_context: browserContext } : {}),
      }),
    });
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not queue task."));
    const task = stripInternal((await resp.json()) as CoordinatorState);
    this.tasksMap.set(String(task.task_id || task.command_id), task);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return task;
  }

  async pauseTask(taskId: string): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/tasks/${encodeURIComponent(taskId)}/pause`,
      { method: "POST" },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not pause task."));
    const task = stripInternal((await resp.json()) as CoordinatorState);
    this.tasksMap.set(String(task.task_id || task.command_id), task);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return task;
  }

  async resumeTask(taskId: string): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/tasks/${encodeURIComponent(taskId)}/resume`,
      { method: "POST" },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not resume task."));
    const task = stripInternal((await resp.json()) as CoordinatorState);
    this.tasksMap.set(String(task.task_id || task.command_id), task);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return task;
  }

  async cancelTask(taskId: string): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/tasks/${encodeURIComponent(taskId)}/cancel`,
      { method: "POST" },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not cancel task."));
    const task = stripInternal((await resp.json()) as CoordinatorState);
    this.tasksMap.set(String(task.task_id || task.command_id), task);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return task;
  }

  async deleteTask(taskId: string): Promise<{ deleted: boolean }> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/tasks/${encodeURIComponent(taskId)}`,
      { method: "DELETE" },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not delete task."));
    this.tasksMap.delete(taskId);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return (await resp.json()) as { deleted: boolean };
  }

  async recoverTask(
    taskId: string,
    authorizedTabId?: string,
  ): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/tasks/${encodeURIComponent(taskId)}/recover`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          authorizedTabId ? { authorized_tab_id: authorizedTabId } : {},
        ),
      },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not recover task."));
    const task = stripInternal((await resp.json()) as CoordinatorState);
    this.tasksMap.set(String(task.task_id || task.command_id), task);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return task;
  }

  async listWorkflows(): Promise<WorkflowSummarySnapshot[]> {
    if (!this.channel) return [];
    const resp = await this.channel.request("/v1/workflows");
    if (!resp.ok) return [];
    const data = (await resp.json()) as {
      workflows?: WorkflowSummarySnapshot[];
    };
    return Array.isArray(data.workflows) ? data.workflows : [];
  }

  async runWorkflow(payload: {
    workflow_id: string;
    version?: string;
    inputs?: Record<string, unknown>;
    authorized_tab_id: string;
    execution_mode?: "foreground" | "background";
    task_owned_tab?: boolean;
    target_url?: string;
    opt_in_confirmed?: boolean;
  }): Promise<AssistantCommandResult> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request("/v1/workflows/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...payload,
        execution_scope: "normal",
        opt_in_confirmed: payload.opt_in_confirmed !== false,
      }),
    });
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not run workflow."));
    const task = stripInternal((await resp.json()) as CoordinatorState);
    this.tasksMap.set(String(task.task_id || task.command_id), task);
    this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    return task;
  }

  async listSchedules(): Promise<ScheduleSummarySnapshot[]> {
    if (!this.channel) return [];
    const resp = await this.channel.request("/v1/schedules");
    if (!resp.ok) return [];
    const data = (await resp.json()) as {
      schedules?: ScheduleSummarySnapshot[];
    };
    return Array.isArray(data.schedules) ? data.schedules : [];
  }

  async createSchedule(
    payload: ScheduleCreatePayload,
  ): Promise<ScheduleSummarySnapshot> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request("/v1/schedules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, execution_scope: "normal" }),
    });
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not create schedule."));
    return (await resp.json()) as ScheduleSummarySnapshot;
  }

  async updateSchedule(
    scheduleId: string,
    patch: Record<string, unknown>,
  ): Promise<ScheduleSummarySnapshot> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/schedules/${encodeURIComponent(scheduleId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not update schedule."));
    return (await resp.json()) as ScheduleSummarySnapshot;
  }

  async deleteSchedule(scheduleId: string): Promise<{ deleted: boolean }> {
    if (!this.channel) throw Error("Backend channel is unavailable.");
    const resp = await this.channel.request(
      `/v1/schedules/${encodeURIComponent(scheduleId)}`,
      { method: "DELETE" },
    );
    if (!resp.ok)
      throw Error(await this.extractError(resp, "Could not delete schedule."));
    return (await resp.json()) as { deleted: boolean };
  }

  async restoreCheckpoints(
    checkpoints: Array<Record<string, unknown>>,
  ): Promise<AssistantCommandResult[]> {
    if (!this.channel || !checkpoints.length) return [];
    const resp = await this.channel.request("/v1/tasks/checkpoints/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ checkpoints }),
    });
    if (!resp.ok) return [];
    const body = (await resp.json()) as { tasks?: CoordinatorState[] };
    if (Array.isArray(body.tasks)) {
      for (const t of body.tasks) {
        this.tasksMap.set(String(t.task_id || t.command_id), stripInternal(t));
      }
      this.onTasksUpdated?.(this.snapshotTasks(), this.runtimeMetricsState);
    }
    return this.snapshotTasks();
  }

  async restoreSchedules(
    schedules: Array<Record<string, unknown>>,
  ): Promise<ScheduleSummarySnapshot[]> {
    if (!this.channel || !schedules.length) return [];
    const resp = await this.channel.request("/v1/schedules/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ schedules }),
    });
    if (!resp.ok) return [];
    const body = (await resp.json()) as {
      schedules?: ScheduleSummarySnapshot[];
    };
    return Array.isArray(body.schedules) ? body.schedules : [];
  }

  dispose() {
    this.taskStreamAbort?.abort();
    this.taskStreamAbort = null;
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
    this.pendingMessageProposals.clear();
    this.pendingMemoryProposals.clear();
    this.activeControllers.clear();
  }
}

function stripInternal(state: CoordinatorState): AssistantCommandResult {
  const { pending_action: _ignored, ...rest } = state;
  return rest;
}
