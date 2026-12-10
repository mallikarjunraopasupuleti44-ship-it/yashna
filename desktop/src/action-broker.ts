import { createHash, randomBytes } from "node:crypto";
import type { PrivacyPolicy } from "./privacy.ts";
import type {
  ActionProposalSnapshot,
  ApprovedActionStepSnapshot,
  MemoryProposalSnapshot,
  MessageProposalSnapshot,
  TabState,
} from "./contract";
import type { MemoryStoreRepository } from "./memory-store";
import type {
  DomInspectResult,
  DomInteractionRequest,
  DomInteractionResult,
  DomWaitResult,
  VerifiedNavigationResult,
  WhatsAppResolveRecipientResult,
  WhatsAppSendRequest,
  WhatsAppSendResult,
  WhatsAppSessionStatusResult,
} from "./guest";
import type { TabMetadataSnapshot, TabPageSnapshot } from "./lazy-tab";
import { webURL } from "./policy.ts";

export interface SessionIdentity {
  isPersistent(): boolean;
}

export interface BrokerReadableTab<TSession extends SessionIdentity> {
  state: TabState;
  readTitle(expectedSession: TSession): { session: TSession; title: string };
  readMetadata?(expectedSession: TSession): TabMetadataSnapshot<TSession>;
  readPageSnapshot?(
    expectedSession: TSession,
  ): Promise<TabPageSnapshot<TSession>>;
  inspectPageDom?(
    expectedSession: TSession,
    epoch: string,
  ): Promise<DomInspectResult<TSession>>;
  performElementAction?(
    expectedSession: TSession,
    req: DomInteractionRequest,
  ): Promise<DomInteractionResult>;
  scrollPageVerified?(
    expectedSession: TSession,
    direction: "down" | "up" | "top" | "bottom",
    amountPx?: number,
    expectedOrigin?: string,
  ): Promise<DomInteractionResult>;
  waitForDomConditionVerified?(
    expectedSession: TSession,
    query: string,
    targetRole?: string,
    timeoutMs?: number,
    expectedOrigin?: string,
    signal?: AbortSignal,
  ): Promise<DomWaitResult>;
  navigateVerified?(
    expectedSession: TSession,
    url: unknown,
  ): Promise<VerifiedNavigationResult>;
  reloadVerified?(expectedSession: TSession): Promise<VerifiedNavigationResult>;
  goHistoryVerified?(
    expectedSession: TSession,
    direction: "back" | "forward",
  ): Promise<VerifiedNavigationResult>;
  whatsappSessionStatus?(
    expectedSession: TSession,
  ): Promise<WhatsAppSessionStatusResult<TSession>>;
  whatsappResolveRecipient?(
    expectedSession: TSession,
    req: { recipientQuery: string; selectedChatId?: string },
  ): Promise<WhatsAppResolveRecipientResult<TSession>>;
  whatsappSendMessage?(
    expectedSession: TSession,
    req: WhatsAppSendRequest,
    signal?: AbortSignal,
  ): Promise<WhatsAppSendResult<TSession>>;
}

export interface BrokerTabRegistry<TSession extends SessionIdentity> {
  active?: string;
  get(id: unknown): BrokerReadableTab<TSession>;
  has?(id: unknown): boolean;
  states(): TabState[];
  create?(): string | void;
  createBackground?(initial?: string, explicitId?: string): string;
  select?(id: unknown): void;
  close?(id: unknown): void;
}

export interface BrokerActionRequest {
  action_id: string;
  command_id: string;
  step_id?: string;
  capability: string;
  tab_id: string;
  authorized_tab_id: string;
  execution_scope: string;
  session_id: string;
  deadline_ms: number;
  arguments: Record<string, unknown>;
  approval_token?: {
    proposal_id?: string;
    binding_digest?: string;
    document_revision?: number;
    page_url?: string;
    expires_at?: string;
    session_id?: string;
    step_id?: string;
    action_id?: string;
    message_proposal_id?: string;
    message_digest?: string;
    verified_chat_id?: string;
    verified_recipient_name?: string;
    exact_message_text?: string;
    replace_draft?: boolean;
    conversation_revision?: string;
    environment_mode?: string;
    emergency_generation?: number;
    memory_proposal_id?: string;
    memory_digest?: string;
    memory_operation?: string;
    memory_id?: string;
    consent_generation?: number;
    expected_revision?: number | null;
  } | null;
}

export interface BrokerActionResult {
  action_id: string;
  ok: boolean;
  data?: Record<string, unknown>;
  error_code?: string;
  error_message?: string;
}

interface MessageApprovalGrant {
  messageProposalId: string;
  messageDigest: string;
  origin: string;
  environmentMode: "live_whatsapp" | "local_acceptance_fixture";
  verifiedRecipientName: string;
  verifiedChatId: string;
  recipientKind: "individual";
  exactMessageText: string;
  replaceDraft: boolean;
  documentRevision: number;
  conversationRevision: string;
  emergencyGeneration: number;
}

interface MemoryApprovalGrant {
  memoryProposalId: string;
  memoryDigest: string;
  operation: "create" | "update" | "delete" | "clear";
  memoryId: string;
  consentGeneration: number;
  expectedRevision: number | null;
}

interface SingleUseApprovalGrant {
  proposalId: string;
  commandId: string;
  bindingDigest: string;
  capability: string;
  tabId: string;
  destinationTabId: string | null;
  destination: string;
  parametersJson: string;
  documentRevision: number;
  pageUrl: string;
  sessionId: string;
  expiresAtMs: number;
  emergencyGeneration: number;
  used: boolean;
  approvedSteps: Map<string, ApprovedActionStepSnapshot>;
  usedSteps: Set<string>;
  messageGrant?: MessageApprovalGrant;
  memoryGrant?: MemoryApprovalGrant;
}

interface BoundElementEntry {
  elementId: string;
  refKey: string;
  role: string;
  tag: string;
  accessibleName: string;
  enabled: boolean;
  inViewport: boolean;
  sensitive: boolean;
  sensitivityReason: string;
  checked: boolean | null;
  valuePreview: string;
  hasValue: boolean;
  selectedOption: string;
  options: Array<{
    value: string;
    label: string;
    selected: boolean;
    disabled: boolean;
  }>;
  headingContext: string;
}

interface TabElementBindingCache {
  origin: string;
  url: string;
  docRevision: number;
  epoch: string;
  elements: Map<string, BoundElementEntry>;
}

const READ_ONLY_CAPABILITIES = new Set([
  "tab.read_title",
  "tab.read_url",
  "tab.read_text",
  "tab.read_headings_links",
  "tab.read_metadata",
  "page.inspect",
  "page.wait_for",
  "whatsapp.session_status",
  "whatsapp.resolve_recipient",
]);

const EXTERNAL_MESSAGE_CAPABILITIES = new Set(["whatsapp.send_message"]);

const MEMORY_WRITE_CAPABILITIES = new Set([
  "memory.create",
  "memory.update",
  "memory.delete",
  "memory.clear",
]);

const USER_ACTION_CAPABILITIES = new Set([
  "tab.navigate",
  "tab.open_new",
  "tab.reload",
  "tab.go_back",
  "tab.go_forward",
  "tab.switch",
  "tab.activate_link",
  "page.click",
  "page.focus",
  "page.type",
  "page.clear",
  "page.select_option",
  "page.toggle_checkbox",
  "page.scroll",
  ...EXTERNAL_MESSAGE_CAPABILITIES,
  ...MEMORY_WRITE_CAPABILITIES,
]);

const PAGE_ELEMENT_CAPABILITIES = new Set([
  "page.click",
  "page.focus",
  "page.type",
  "page.clear",
  "page.select_option",
  "page.toggle_checkbox",
]);

const OPAQUE_ELEMENT_ID_RE = /^el_[A-Za-z0-9_-]{2,64}$/;
const SENSITIVE_FIELD_RE =
  /\b(password|passcode|otp|one[- ]?time|pin|cvv|cvc|card\s*number|credit\s*card|debit\s*card|iban|routing|ssn|token|secret|bearer|cookie|session\s*key)\b/i;
const BLOCKED_SUBMIT_RE =
  /\b(submit|pay\s*now|pay|purchase|checkout|buy\s*now|place\s+order|confirm\s+order|transfer\s+funds|send\s+money|send\s+message|delete\s+account|close\s+account|deactivate)\b/i;

const ALLOWED_BROKER_CAPABILITIES = new Set([
  ...READ_ONLY_CAPABILITIES,
  ...USER_ACTION_CAPABILITIES,
]);

export function sanitizeUntrustedTitle(raw: string, maxLen = 256): string {
  return raw
    .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, "")
    .trim()
    .slice(0, maxLen);
}

export function sanitizeUntrustedText(raw: string, maxLen = 4000): string {
  return raw
    .replace(
      /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g,
      "",
    )
    .replaceAll("\r\n", "\n")
    .trim()
    .slice(0, maxLen);
}

export function sanitizeHttpUrl(
  raw: string,
  allowBlank = true,
): {
  sanitizedUrl: string;
  origin: string;
  pathname: string;
  isBlank: boolean;
} {
  const cleaned = sanitizeUntrustedTitle(raw, 2048);
  const trimmed = cleaned.trim();
  if (!trimmed || trimmed === "about:blank") {
    if (allowBlank)
      return { sanitizedUrl: "", origin: "", pathname: "", isBlank: true };
    throw Error("Blank URL");
  }
  const u = new URL(trimmed);
  if (
    !["http:", "https:"].includes(u.protocol) ||
    !u.hostname ||
    u.username ||
    u.password
  )
    throw Error("Disallowed URL scheme");
  const pathname = u.pathname || "/";
  const sanitizedUrl = (u.origin + pathname).slice(0, 512);
  return {
    sanitizedUrl,
    origin: u.origin.slice(0, 256),
    pathname: pathname.slice(0, 256),
    isBlank: false,
  };
}

function canonicalParameters(
  args: Record<string, unknown> | undefined,
): string {
  const source = args && typeof args === "object" ? args : {};
  const sorted: Record<string, unknown> = {};
  for (const key of Object.keys(source).sort()) {
    sorted[key] = source[key];
  }
  return JSON.stringify(sorted);
}

const MAX_TASK_OWNED_TABS = 4;

function computeMessageProposalDigest(mp: MessageProposalSnapshot): string {
  const payload = {
    authorized_tab_id: mp.authorized_tab_id,
    command_id: mp.command_id,
    conversation_revision: mp.conversation_revision,
    document_revision: mp.document_revision,
    emergency_generation: mp.emergency_generation,
    environment_mode: mp.environment_mode,
    exact_message_text: mp.exact_message_text,
    expires_at: mp.expires_at,
    origin: mp.origin,
    proposal_id: mp.proposal_id,
    recipient_kind: mp.recipient_kind,
    replace_draft: Boolean(mp.replace_draft),
    session_id: mp.session_id,
    verified_chat_id: mp.verified_chat_id,
    verified_recipient_name: mp.verified_recipient_name,
  };
  const keys = Object.keys(payload).sort();
  const ordered: Record<string, unknown> = {};
  for (const k of keys) ordered[k] = payload[k as keyof typeof payload];
  const asciiJson = JSON.stringify(ordered).replace(
    /[\u007f-\uffff]/g,
    (ch) => `\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
  return createHash("sha256").update(asciiJson, "utf8").digest("hex");
}

function computeMemoryProposalDigest(mp: MemoryProposalSnapshot): string {
  const payload = {
    category: mp.category,
    command_id: mp.command_id,
    consent_generation: mp.consent_generation,
    expected_revision: mp.expected_revision ?? null,
    expires_at: mp.expires_at,
    key: mp.key,
    memory_id: mp.memory_id,
    operation: mp.operation,
    proposal_id: mp.proposal_id,
    session_id: mp.session_id,
    summary: mp.summary,
    value: mp.value,
  };
  const keys = Object.keys(payload).sort();
  const ordered: Record<string, unknown> = {};
  for (const k of keys) ordered[k] = payload[k as keyof typeof payload];
  const asciiJson = JSON.stringify(ordered).replace(
    /[\u007f-\uffff]/g,
    (ch) => `\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
  return createHash("sha256").update(asciiJson, "utf8").digest("hex");
}

function isAuthorizedWhatsAppOrigin(origin: string, title = ""): boolean {
  if (origin === "https://web.whatsapp.com") return true;
  if (
    (origin.startsWith("http://127.0.0.1") ||
      origin.startsWith("http://localhost")) &&
    title.toLowerCase().includes("whatsapp")
  ) {
    return true;
  }
  return false;
}

export class ActionBroker<TSession extends SessionIdentity> {
  private readonly privacy: PrivacyPolicy<TSession>;
  private readonly normalSession: TSession;
  private readonly tabs: BrokerTabRegistry<TSession>;
  private readonly sessionId: string;
  private readonly isClosing: () => boolean;
  private readonly grants = new Map<string, SingleUseApprovalGrant>();
  private readonly elementBindings = new Map<string, TabElementBindingCache>();
  private emergencyGeneration = 0;
  private whatsappEnabled = false;
  private readonly activeMessageDispatches = new Set<string>();
  private readonly recentMessageDispatches = new Map<string, number>();
  private readonly tabWriteQueues = new Map<string, Promise<void>>();
  private readonly memoryStore: MemoryStoreRepository | null;
  private readonly onMemoryChanged?: () => void;
  private readonly taskOwnedTabs = new Map<
    string,
    { taskId: string; sessionId: string; createdAtMs: number }
  >();

  getEmergencyGeneration() {
    return this.emergencyGeneration;
  }

  isWhatsAppEnabled() {
    return this.whatsappEnabled;
  }

  setWhatsAppEnabled(enabled: boolean) {
    const next = Boolean(enabled);
    this.whatsappEnabled = next;
    if (!next) {
      this.revokeWhatsAppApprovals();
    }
  }

  revokeWhatsAppApprovals() {
    for (const grant of this.grants.values()) {
      if (grant.capability.startsWith("whatsapp.") || grant.messageGrant) {
        grant.used = true;
      }
    }
    this.activeMessageDispatches.clear();
  }

  revokeMemoryApprovals() {
    for (const grant of this.grants.values()) {
      if (grant.capability.startsWith("memory.") || grant.memoryGrant) {
        grant.used = true;
      }
    }
  }

  listTaskOwnedTabs() {
    return Array.from(this.taskOwnedTabs.entries()).map(([tabId, meta]) => ({
      tab_id: tabId,
      ...meta,
    }));
  }

  private async withTabWriteLock<T>(
    tabId: string,
    fn: () => Promise<T>,
  ): Promise<T> {
    const prev = this.tabWriteQueues.get(tabId) ?? Promise.resolve();
    let release!: () => void;
    const next = new Promise<void>((res) => {
      release = res;
    });
    const tail = prev.catch(() => {}).then(() => next);
    this.tabWriteQueues.set(tabId, tail);
    await prev.catch(() => {});
    try {
      return await fn();
    } finally {
      release();
      if (this.tabWriteQueues.get(tabId) === tail) {
        this.tabWriteQueues.delete(tabId);
      }
    }
  }

  async allocateTaskTab(options: {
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
  }> {
    if (this.isClosing()) {
      return {
        ok: false,
        error_code: "WINDOW_CLOSING",
        error_message: "Browser window is closing.",
      };
    }
    if (options.sessionId !== this.sessionId || !this.sessionId) {
      return {
        ok: false,
        error_code: "UNAUTHORIZED_SESSION",
        error_message: "Browser session identity could not be verified.",
      };
    }
    if (options.executionScope === "private") {
      return {
        ok: false,
        error_code: "PRIVATE_TAB_DENIED",
        error_message: "Private tabs cannot host AI background tasks.",
      };
    }
    if (options.executionScope !== "normal") {
      return {
        ok: false,
        error_code: "SCOPE_DENIED",
        error_message: "Only normal browsing scope is permitted.",
      };
    }
    if (
      typeof options.emergencyGeneration === "number" &&
      options.emergencyGeneration !== this.emergencyGeneration
    ) {
      return {
        ok: false,
        error_code: "EMERGENCY_STOPPED",
        error_message: "Task was invalidated by emergency stop.",
      };
    }
    if (!this.privacy.permits(this.normalSession, "ai", true)) {
      return {
        ok: false,
        error_code: "POLICY_DENIED",
        error_message: "Privacy policy denied AI background tab allocation.",
      };
    }
    // Prune closed tabs before checking cap
    for (const tid of Array.from(this.taskOwnedTabs.keys())) {
      const alive =
        typeof this.tabs.has === "function"
          ? this.tabs.has(tid)
          : this.tabs.states().some((s) => s.id === tid);
      if (!alive) this.taskOwnedTabs.delete(tid);
    }
    if (this.taskOwnedTabs.size >= MAX_TASK_OWNED_TABS) {
      return {
        ok: false,
        error_code: "BACKGROUND_TAB_LIMIT_REACHED",
        error_message: `Background tab limit (${MAX_TASK_OWNED_TABS}) reached.`,
      };
    }
    if (typeof this.tabs.createBackground !== "function") {
      return {
        ok: false,
        error_code: "TAB_UNAVAILABLE",
        error_message: "Background tab allocation is unavailable.",
      };
    }
    let cleanUrl = "";
    if (options.initialUrl) {
      try {
        const parsed = sanitizeHttpUrl(options.initialUrl, false);
        const orig = parsed.origin.toLowerCase();
        if (
          !orig.startsWith("http://127.0.0.1") &&
          !orig.startsWith("http://localhost")
        ) {
          return {
            ok: false,
            error_code: "SCHEDULE_ORIGIN_RESTRICTED",
            error_message:
              "Automated background tab initialization is restricted to the controlled local acceptance portal.",
          };
        }
        if (
          Array.isArray(options.allowedOrigins) &&
          options.allowedOrigins.length > 0
        ) {
          const allowed = options.allowedOrigins.some((pat) => {
            const p = pat.replace(/\/$/, "").replace(/:\*$/, "").toLowerCase();
            return orig === p || orig.startsWith(p + ":");
          });
          if (!allowed) {
            return {
              ok: false,
              error_code: "ORIGIN_MISMATCH",
              error_message: "Initial URL origin is not allowed for this task.",
            };
          }
        }
        cleanUrl = options.initialUrl;
      } catch {
        return {
          ok: false,
          error_code: "INVALID_URL",
          error_message: "Invalid initial URL for background task tab.",
        };
      }
    }

    const tabId = this.tabs.createBackground(cleanUrl || undefined);
    this.taskOwnedTabs.set(tabId, {
      taskId: options.taskId,
      sessionId: options.sessionId,
      createdAtMs: Date.now(),
    });
    if (cleanUrl) {
      try {
        const bgTab = this.tabs.get(tabId);
        if (typeof bgTab.navigateVerified === "function") {
          const navRes = await bgTab.navigateVerified(
            this.normalSession,
            cleanUrl,
          );
          if (!navRes.ok) {
            this.releaseTaskTab(tabId, options.taskId, options.sessionId);
            return {
              ok: false,
              error_code: navRes.errorCode || "NAVIGATION_FAILED",
              error_message:
                navRes.errorMessage || "Background portal navigation failed.",
            };
          }
        }
      } catch {
        this.releaseTaskTab(tabId, options.taskId, options.sessionId);
        return {
          ok: false,
          error_code: "TAB_UNAVAILABLE",
          error_message: "Could not initialize background task tab.",
        };
      }
    }
    return { ok: true, tab_id: tabId };
  }

  releaseTaskTab(
    tabId: string,
    taskId: string,
    sessionId: string,
  ): {
    ok: boolean;
    closed: boolean;
    error_code?: string;
    error_message?: string;
  } {
    if (sessionId !== this.sessionId || !this.sessionId) {
      return {
        ok: false,
        closed: false,
        error_code: "UNAUTHORIZED_SESSION",
        error_message: "Session verification failed.",
      };
    }
    const owned = this.taskOwnedTabs.get(tabId);
    if (!owned) {
      return {
        ok: false,
        closed: false,
        error_code: "USER_TAB_PROTECTED",
        error_message:
          "User-created tabs cannot be closed automatically by tasks.",
      };
    }
    if (owned.taskId !== taskId || owned.sessionId !== sessionId) {
      return {
        ok: false,
        closed: false,
        error_code: "UNAUTHORIZED_TAB",
        error_message: "Task does not own this browser tab.",
      };
    }
    this.taskOwnedTabs.delete(tabId);
    this.elementBindings.delete(tabId);
    if (this.tabs.active === tabId) {
      // If user clicked into the tab intentionally to inspect it, preserve it safely
      return { ok: true, closed: false };
    }
    if (typeof this.tabs.close === "function") {
      try {
        this.tabs.close(tabId);
        return { ok: true, closed: true };
      } catch {
        return { ok: true, closed: false };
      }
    }
    return { ok: true, closed: false };
  }

  constructor(options: {
    privacy: PrivacyPolicy<TSession>;
    normalSession: TSession;
    tabs: BrokerTabRegistry<TSession>;
    sessionId: string;
    isClosing: () => boolean;
    memoryStore?: MemoryStoreRepository | null;
    onMemoryChanged?: () => void;
  }) {
    if (!options.privacy.permits(options.normalSession, "ai", true))
      throw Error(
        "ActionBroker requires the registered normal browser session",
      );
    this.privacy = options.privacy;
    this.normalSession = options.normalSession;
    this.tabs = options.tabs;
    this.sessionId = options.sessionId;
    this.isClosing = options.isClosing;
    this.memoryStore = options.memoryStore ?? null;
    this.onMemoryChanged = options.onMemoryChanged;
  }

  /** Register a single-use approval grant from trusted main-process UI confirmation only. */
  authorizeApproval(
    proposal: ActionProposalSnapshot,
    messageProposal?: MessageProposalSnapshot | null,
    memoryProposal?: MemoryProposalSnapshot | null,
  ) {
    if (
      !proposal ||
      typeof proposal !== "object" ||
      !proposal.proposal_id ||
      proposal.session_id !== this.sessionId ||
      proposal.target_scope !== "normal" ||
      !USER_ACTION_CAPABILITIES.has(proposal.capability)
    )
      throw Error("Invalid action proposal for authorization.");
    const expiresAtMs = Date.parse(proposal.expires_at);
    if (!Number.isFinite(expiresAtMs) || Date.now() > expiresAtMs)
      throw Error("Action proposal is already expired.");

    const existing = this.grants.get(proposal.proposal_id);
    if (existing)
      throw Error("Approval grant for this proposal was already registered.");

    let messageGrant: MessageApprovalGrant | undefined;
    if (EXTERNAL_MESSAGE_CAPABILITIES.has(proposal.capability)) {
      if (!this.whatsappEnabled) {
        throw Error("WhatsApp Web integration is disabled.");
      }
      if (
        !messageProposal ||
        messageProposal.proposal_id !== proposal.proposal_id ||
        messageProposal.command_id !== proposal.command_id ||
        messageProposal.session_id !== this.sessionId ||
        messageProposal.authorized_tab_id !== proposal.target_tab_id ||
        messageProposal.recipient_kind !== "individual" ||
        !messageProposal.verified_chat_id ||
        !messageProposal.verified_recipient_name ||
        !messageProposal.exact_message_text ||
        messageProposal.emergency_generation !== this.emergencyGeneration ||
        computeMessageProposalDigest(messageProposal) !==
          messageProposal.binding_digest
      ) {
        throw Error("Invalid external WhatsApp message proposal binding.");
      }
      messageGrant = {
        messageProposalId: messageProposal.proposal_id,
        messageDigest: messageProposal.binding_digest,
        origin: messageProposal.origin,
        environmentMode: messageProposal.environment_mode,
        verifiedRecipientName: messageProposal.verified_recipient_name,
        verifiedChatId: messageProposal.verified_chat_id,
        recipientKind: "individual",
        exactMessageText: messageProposal.exact_message_text,
        replaceDraft: Boolean(messageProposal.replace_draft),
        documentRevision: messageProposal.document_revision,
        conversationRevision: messageProposal.conversation_revision,
        emergencyGeneration: messageProposal.emergency_generation,
      };
    }

    let memoryGrant: MemoryApprovalGrant | undefined;
    if (MEMORY_WRITE_CAPABILITIES.has(proposal.capability)) {
      if (
        !memoryProposal ||
        memoryProposal.proposal_id !== proposal.proposal_id ||
        memoryProposal.command_id !== proposal.command_id ||
        memoryProposal.session_id !== this.sessionId ||
        computeMemoryProposalDigest(memoryProposal) !==
          memoryProposal.binding_digest
      ) {
        throw Error("Invalid personal memory proposal binding.");
      }
      if (this.memoryStore) {
        const consent = this.memoryStore.getConsent();
        if (!consent.explicit_memory_enabled || consent.paused) {
          throw Error("Personal memory is disabled or paused.");
        }
        if (consent.consent_generation !== memoryProposal.consent_generation) {
          throw Error(
            "Memory consent generation changed; proposal invalidated.",
          );
        }
      }
      memoryGrant = {
        memoryProposalId: memoryProposal.proposal_id,
        memoryDigest: memoryProposal.binding_digest,
        operation: memoryProposal.operation,
        memoryId: memoryProposal.memory_id || "",
        consentGeneration: memoryProposal.consent_generation,
        expectedRevision: memoryProposal.expected_revision ?? null,
      };
    }

    const approvedStepsMap = new Map<string, ApprovedActionStepSnapshot>();
    const rawSteps = Array.isArray(proposal.approved_steps)
      ? proposal.approved_steps
      : [];
    for (const step of rawSteps) {
      if (
        !step ||
        typeof step !== "object" ||
        !step.step_id ||
        !USER_ACTION_CAPABILITIES.has(step.capability) ||
        approvedStepsMap.has(step.step_id)
      ) {
        throw Error("Invalid multi-step action proposal for authorization.");
      }
      approvedStepsMap.set(step.step_id, step);
    }

    this.grants.set(proposal.proposal_id, {
      proposalId: proposal.proposal_id,
      commandId: proposal.command_id,
      bindingDigest: proposal.binding_digest,
      capability: proposal.capability,
      tabId: proposal.target_tab_id,
      destinationTabId: proposal.destination_tab_id ?? null,
      destination: proposal.destination,
      parametersJson: canonicalParameters(proposal.parameters),
      documentRevision: proposal.document_revision,
      pageUrl: proposal.page_url,
      sessionId: proposal.session_id,
      expiresAtMs,
      emergencyGeneration: this.emergencyGeneration,
      used: false,
      approvedSteps: approvedStepsMap,
      usedSteps: new Set<string>(),
      messageGrant,
      memoryGrant,
    });

    while (this.grants.size > 100) {
      const oldest = this.grants.keys().next().value;
      if (oldest && oldest !== proposal.proposal_id) {
        this.grants.delete(oldest);
      } else {
        break;
      }
    }
  }

  revokeApproval(proposalId: string) {
    const existing = this.grants.get(proposalId);
    if (existing) existing.used = true;
  }

  revokeAllApprovals(exactGeneration?: number) {
    if (
      typeof exactGeneration === "number" &&
      Number.isFinite(exactGeneration)
    ) {
      if (exactGeneration > this.emergencyGeneration) {
        this.emergencyGeneration = exactGeneration;
      }
    } else {
      this.emergencyGeneration += 1;
    }
    for (const grant of this.grants.values()) {
      grant.used = true;
    }
    this.activeMessageDispatches.clear();
  }

  async execute(
    action: BrokerActionRequest,
    signal?: AbortSignal,
  ): Promise<BrokerActionResult> {
    if (
      action &&
      typeof action === "object" &&
      typeof action.tab_id === "string" &&
      action.tab_id &&
      typeof action.capability === "string" &&
      USER_ACTION_CAPABILITIES.has(action.capability)
    ) {
      if (action.capability === "whatsapp.send_message") {
        const chatKey =
          typeof action.arguments?.verified_chat_id === "string" &&
          action.arguments.verified_chat_id
            ? `wa_chat:${action.arguments.verified_chat_id}`
            : "";
        return this.withTabWriteLock(action.tab_id, () =>
          chatKey
            ? this.withTabWriteLock(chatKey, () =>
                this.executeUnlocked(action, signal),
              )
            : this.executeUnlocked(action, signal),
        );
      }
      return this.withTabWriteLock(action.tab_id, () =>
        this.executeUnlocked(action, signal),
      );
    }
    return this.executeUnlocked(action, signal);
  }

  private async executeUnlocked(
    action: BrokerActionRequest,
    signal?: AbortSignal,
  ): Promise<BrokerActionResult> {
    const actionId =
      typeof action?.action_id === "string" ? action.action_id : "";
    const fail = (error_code: string, error_message: string) => ({
      action_id: actionId,
      ok: false,
      error_code,
      error_message,
    });

    if (this.isClosing())
      return fail("WINDOW_CLOSING", "Browser window is closing.");
    if (signal?.aborted)
      return fail("CANCELLED", "Command execution was cancelled.");
    if (!action || typeof action !== "object" || !actionId)
      return fail("INVALID_ACTION", "Invalid action request.");
    if (action.session_id !== this.sessionId || !this.sessionId)
      return fail(
        "UNAUTHORIZED_SESSION",
        "Browser session identity could not be verified.",
      );
    if (action.execution_scope === "private")
      return fail(
        "PRIVATE_TAB_DENIED",
        "Private tabs are isolated from AI access.",
      );
    if (action.execution_scope !== "normal")
      return fail(
        "SCOPE_DENIED",
        "Only authorized normal browser tabs are permitted.",
      );
    if (!ALLOWED_BROKER_CAPABILITIES.has(action.capability))
      return fail(
        "CAPABILITY_NOT_ALLOWED",
        "Requested capability is not enabled.",
      );
    if (
      (action.capability === "whatsapp.resolve_recipient" ||
        action.capability === "whatsapp.send_message") &&
      !this.whatsappEnabled
    ) {
      return fail(
        "CAPABILITY_NOT_ALLOWED",
        "WhatsApp Web integration is disabled.",
      );
    }
    if (
      typeof action.tab_id !== "string" ||
      !action.tab_id ||
      action.tab_id !== action.authorized_tab_id
    )
      return fail(
        "UNAUTHORIZED_TAB",
        "Target tab is not explicitly authorized.",
      );

    if (!this.privacy.permits(this.normalSession, "ai", true))
      return fail(
        "POLICY_DENIED",
        "Privacy policy denied AI access to this session.",
      );

    let grant: SingleUseApprovalGrant | undefined;
    let approvedStep: ApprovedActionStepSnapshot | undefined;
    if (USER_ACTION_CAPABILITIES.has(action.capability)) {
      const token = action.approval_token;
      const proposalId =
        token && typeof token.proposal_id === "string" ? token.proposal_id : "";
      if (!proposalId || typeof token?.binding_digest !== "string") {
        return fail(
          "APPROVAL_REQUIRED",
          "Explicit single-use user approval is required before executing browser actions.",
        );
      }
      grant = this.grants.get(proposalId);
      if (!grant) {
        return fail(
          "APPROVAL_REQUIRED",
          "No active user approval exists in the main process for this action.",
        );
      }
      if (grant.approvedSteps.size > 0) {
        if (grant.used) {
          return fail(
            "APPROVAL_REPLAYED",
            "Action approval is single-use and has already been consumed.",
          );
        }
        if (grant.emergencyGeneration !== this.emergencyGeneration) {
          grant.used = true;
          return fail(
            "EMERGENCY_STOPPED",
            "User approval was revoked by Emergency Stop.",
          );
        }
        if (grant.used) {
          return fail(
            "APPROVAL_REPLAYED",
            "Action approval is single-use and has already been consumed.",
          );
        }
        const stepId =
          typeof action.step_id === "string" && action.step_id
            ? action.step_id
            : typeof token.step_id === "string"
              ? token.step_id
              : "";
        if (!stepId) {
          grant.used = true;
          return fail(
            "APPROVAL_INVALIDATED",
            "Approved step identifier missing for multi-step action.",
          );
        }
        if (grant.usedSteps.has(stepId)) {
          return fail(
            "APPROVAL_REPLAYED",
            "Approved step is single-use and has already been executed.",
          );
        }
        approvedStep = grant.approvedSteps.get(stepId);
        // Consume immediately before revalidation/execution to prevent replay.
        grant.usedSteps.add(stepId);
        if (grant.usedSteps.size >= grant.approvedSteps.size) {
          grant.used = true;
        }
        if (Date.now() > grant.expiresAtMs) {
          grant.used = true;
          return fail(
            "APPROVAL_EXPIRED",
            "User approval expired before execution.",
          );
        }
        if (
          !approvedStep ||
          grant.bindingDigest !== token.binding_digest ||
          grant.commandId !== action.command_id ||
          grant.sessionId !== action.session_id ||
          grant.tabId !== action.tab_id ||
          approvedStep.capability !== action.capability ||
          (typeof token.action_id === "string" &&
            token.action_id &&
            approvedStep.action_id !== token.action_id) ||
          canonicalParameters(approvedStep.parameters) !==
            canonicalParameters(action.arguments)
        ) {
          grant.used = true;
          return fail(
            "APPROVAL_INVALIDATED",
            "Action parameters, capability, or target do not match user approval.",
          );
        }
      } else {
        if (grant.used) {
          return fail(
            "APPROVAL_REPLAYED",
            "Action approval is single-use and has already been consumed.",
          );
        }
        // Consume immediately before revalidation/execution to prevent replay.
        grant.used = true;
        if (grant.emergencyGeneration !== this.emergencyGeneration) {
          return fail(
            "EMERGENCY_STOPPED",
            "User approval was revoked by Emergency Stop.",
          );
        }
        if (Date.now() > grant.expiresAtMs) {
          return fail(
            "APPROVAL_EXPIRED",
            "User approval expired before execution.",
          );
        }
        if (
          grant.bindingDigest !== token.binding_digest ||
          grant.commandId !== action.command_id ||
          grant.capability !== action.capability ||
          grant.tabId !== action.tab_id ||
          grant.sessionId !== action.session_id ||
          grant.parametersJson !== canonicalParameters(action.arguments)
        ) {
          return fail(
            "APPROVAL_INVALIDATED",
            "Action parameters, capability, or target do not match user approval.",
          );
        }
        if (action.capability === "whatsapp.send_message") {
          if (!this.whatsappEnabled) {
            return fail(
              "CAPABILITY_NOT_ALLOWED",
              "WhatsApp Web integration is disabled.",
            );
          }
          const mg = grant.messageGrant;
          if (
            !mg ||
            mg.messageProposalId !== token.message_proposal_id ||
            mg.messageDigest !== token.message_digest ||
            mg.verifiedChatId !== action.arguments?.verified_chat_id ||
            mg.verifiedRecipientName !==
              action.arguments?.verified_recipient_name ||
            mg.exactMessageText !== action.arguments?.exact_message_text ||
            mg.conversationRevision !==
              action.arguments?.conversation_revision ||
            mg.origin !==
              (action.arguments?.target_origin ?? action.arguments?.origin) ||
            mg.emergencyGeneration !== this.emergencyGeneration
          ) {
            return fail(
              "APPROVAL_INVALIDATED",
              "External WhatsApp message parameters or identity do not match user confirmation.",
            );
          }
        }
        if (MEMORY_WRITE_CAPABILITIES.has(action.capability)) {
          const mm = grant.memoryGrant;
          const expectedOp = action.capability.split(".")[1];
          if (
            !mm ||
            mm.memoryProposalId !== token.memory_proposal_id ||
            mm.memoryDigest !== token.memory_digest ||
            mm.operation !== expectedOp ||
            (expectedOp !== "create" &&
              expectedOp !== "clear" &&
              mm.memoryId !== String(action.arguments?.memory_id || "")) ||
            (typeof token.consent_generation === "number" &&
              mm.consentGeneration !== token.consent_generation)
          ) {
            return fail(
              "APPROVAL_INVALIDATED",
              "Personal memory operation parameters do not match user confirmation.",
            );
          }
        }
      }
    }

    if (MEMORY_WRITE_CAPABILITIES.has(action.capability)) {
      if (!this.memoryStore) {
        return fail(
          "MEMORY_STORAGE_UNAVAILABLE",
          "Encrypted personal memory repository is unavailable.",
        );
      }
      const consent = this.memoryStore.getConsent();
      if (!consent.explicit_memory_enabled) {
        return fail(
          "MEMORY_DISABLED",
          "Personal memory is currently disabled.",
        );
      }
      if (consent.paused) {
        return fail("MEMORY_PAUSED", "Personal memory is currently paused.");
      }
      const mg = grant?.memoryGrant;
      if (mg && mg.consentGeneration !== consent.consent_generation) {
        return fail(
          "CONSENT_REVOKED",
          "Memory consent changed before execution; approval invalidated.",
        );
      }
      try {
        const args = action.arguments || {};
        const op = action.capability.split(".")[1];
        if (op === "create") {
          const rec = this.memoryStore.createRecord({
            executionScope: action.execution_scope,
            expectedConsentGeneration: mg?.consentGeneration,
            category: String(args.category || "preference") as
              | "preference"
              | "instruction"
              | "site_alias"
              | "fact"
              | "correction",
            key: String(args.key || ""),
            summary: String(args.summary || ""),
            value: String(args.value || args.summary || ""),
            site_url: args.site_url ? String(args.site_url) : undefined,
            source: String(args.source || "explicit_user_command") as
              | "explicit_user_command"
              | "voice_command"
              | "ui_memory_center"
              | "imported_future_inferred",
            provenance: String(args.provenance || "Explicit user confirmation"),
            retention_days:
              typeof args.retention_days === "number"
                ? args.retention_days
                : consent.retention_days,
          });
          this.onMemoryChanged?.();
          return {
            action_id: actionId,
            ok: true,
            data: {
              ok: true,
              operation: "create",
              memory_id: rec.memory_id,
              revision: rec.revision,
              consent_generation: consent.consent_generation,
              affected_count: 1,
              summary: `I've saved your preference: ${rec.summary}`,
              record: rec as unknown as Record<string, unknown>,
              persisted_in_electron: true,
            },
          };
        }
        if (op === "update") {
          const rec = this.memoryStore.updateRecord({
            executionScope: action.execution_scope,
            expectedConsentGeneration: mg?.consentGeneration,
            memory_id: String(args.memory_id || ""),
            expected_revision: Number(args.expected_revision || 1),
            category: args.category
              ? (String(args.category) as
                  | "preference"
                  | "instruction"
                  | "site_alias"
                  | "fact"
                  | "correction")
              : undefined,
            key: args.key ? String(args.key) : undefined,
            summary: args.summary ? String(args.summary) : undefined,
            value: args.value ? String(args.value) : undefined,
            site_url: args.site_url ? String(args.site_url) : undefined,
            source: args.source
              ? (String(args.source) as
                  | "explicit_user_command"
                  | "voice_command"
                  | "ui_memory_center"
                  | "imported_future_inferred")
              : undefined,
          });
          this.onMemoryChanged?.();
          return {
            action_id: actionId,
            ok: true,
            data: {
              ok: true,
              operation: "update",
              memory_id: rec.memory_id,
              revision: rec.revision,
              consent_generation: consent.consent_generation,
              affected_count: 1,
              summary: `Updated saved memory to: ${rec.summary}`,
              record: rec as unknown as Record<string, unknown>,
              persisted_in_electron: true,
            },
          };
        }
        if (op === "delete") {
          const memId = String(args.memory_id || "");
          const removed = this.memoryStore.deleteRecord(memId, {
            executionScope: action.execution_scope,
            expectedRevision:
              typeof args.expected_revision === "number"
                ? args.expected_revision
                : undefined,
          });
          if (!removed) {
            return fail("MEMORY_NOT_FOUND", "Target memory record not found.");
          }
          this.onMemoryChanged?.();
          return {
            action_id: actionId,
            ok: true,
            data: {
              ok: true,
              operation: "delete",
              memory_id: memId,
              consent_generation: consent.consent_generation,
              affected_count: 1,
              summary: "Deleted the selected saved memory.",
              persisted_in_electron: true,
            },
          };
        }
        const cleared = this.memoryStore.clearAll(action.execution_scope);
        this.onMemoryChanged?.();
        return {
          action_id: actionId,
          ok: true,
          data: {
            ok: true,
            operation: "clear",
            consent_generation: cleared.consent.consent_generation,
            affected_count: cleared.clearedCount,
            summary: `Cleared ${cleared.clearedCount} saved personal memory item(s).`,
            persisted_in_electron: true,
          },
        };
      } catch (err) {
        const errCode =
          err instanceof Error &&
          typeof (err as { code?: unknown }).code === "string"
            ? String((err as { code?: unknown }).code)
            : "MEMORY_OPERATION_FAILED";
        return fail(
          errCode,
          err instanceof Error
            ? err.message
            : "Personal memory operation failed.",
        );
      }
    }

    let tab: BrokerReadableTab<TSession>;
    try {
      tab = this.tabs.get(action.tab_id);
    } catch {
      return fail(
        "TAB_UNAVAILABLE",
        "Authorized tab is closed or does not belong to a normal window.",
      );
    }

    const verifySession = (actualSession: TSession) => {
      if (
        actualSession !== this.normalSession ||
        !this.privacy.permits(actualSession, "ai", true)
      ) {
        return fail(
          "PRIVATE_TAB_DENIED",
          "Target tab session failed normal-session verification.",
        );
      }
      return null;
    };

    const readLiveMeta = () =>
      tab.readMetadata
        ? tab.readMetadata(this.normalSession)
        : {
            ...tab.readTitle(this.normalSession),
            url: tab.state.url,
            loading: tab.state.loading,
            canGoBack: tab.state.back,
            canGoForward: tab.state.forward,
            hasError: Boolean(tab.state.error),
            docRevision: 0,
            backUrl: "",
            backTitle: "",
            forwardUrl: "",
            forwardTitle: "",
          };

    try {
      if (action.capability === "tab.read_title") {
        const inspected = tab.readTitle(this.normalSession);
        const denied = verifySession(inspected.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        const title = sanitizeUntrustedTitle(inspected.title);
        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            title,
            is_blank: title.length === 0,
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      if (
        action.capability === "tab.read_url" ||
        action.capability === "tab.read_metadata"
      ) {
        const meta = readLiveMeta();
        const denied = verifySession(meta.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        const parsed = sanitizeHttpUrl(meta.url, true);
        if (action.capability === "tab.read_url") {
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              sanitized_url: parsed.sanitizedUrl,
              origin: parsed.origin,
              pathname: parsed.pathname,
              is_blank: parsed.isBlank,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }
        const safeBackUrl = meta.backUrl
          ? sanitizeHttpUrl(meta.backUrl, true).sanitizedUrl
          : "";
        const safeForwardUrl = meta.forwardUrl
          ? sanitizeHttpUrl(meta.forwardUrl, true).sanitizedUrl
          : "";
        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            title: sanitizeUntrustedTitle(meta.title),
            sanitized_url: parsed.sanitizedUrl,
            loading: Boolean(meta.loading),
            can_go_back: Boolean(meta.canGoBack),
            can_go_forward: Boolean(meta.canGoForward),
            has_error: Boolean(meta.hasError),
            doc_revision: meta.docRevision ?? 0,
            back_url: safeBackUrl,
            back_title: sanitizeUntrustedTitle(meta.backTitle || ""),
            forward_url: safeForwardUrl,
            forward_title: sanitizeUntrustedTitle(meta.forwardTitle || ""),
            execution_scope: "normal",
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      if (action.capability === "whatsapp.session_status") {
        if (typeof tab.whatsappSessionStatus !== "function") {
          return fail(
            "TAB_UNAVAILABLE",
            "WhatsApp session status inspection is unavailable for this tab.",
          );
        }
        const st = await tab.whatsappSessionStatus(this.normalSession);
        const denied = verifySession(st.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        const validWa = isAuthorizedWhatsAppOrigin(st.origin, st.title);
        const effPageState = validWa ? st.pageState : "not_whatsapp";
        const effLoginState = validWa ? st.loginState : "unknown";
        const mappedKind =
          st.activeRecipientKind === "individual"
            ? "individual"
            : st.activeRecipientKind === "group" ||
                st.activeRecipientKind === "broadcast"
              ? "group"
              : "none";
        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            sanitized_url: st.sanitizedUrl,
            origin: st.origin,
            environment_mode: st.environmentMode,
            adapter_version: "1.0.0",
            page_state: effPageState,
            login_state: effLoginState,
            active_chat_id: st.activeChatId,
            active_recipient_name: sanitizeUntrustedTitle(
              st.activeChatName,
              120,
            ),
            active_recipient_kind: mappedKind,
            has_unsent_draft: st.hasUnsentDraft,
            draft_char_count: st.draftCharCount,
            document_revision: st.docRevision,
            conversation_revision: st.conversationRevision,
            pre_dispatch_out_count: st.preDispatchOutCount,
            blocked_reason: validWa
              ? null
              : "Not an authorized WhatsApp origin.",
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      if (action.capability === "whatsapp.resolve_recipient") {
        if (!this.whatsappEnabled) {
          return fail(
            "CAPABILITY_NOT_ALLOWED",
            "WhatsApp Web integration is disabled.",
          );
        }
        if (typeof tab.whatsappResolveRecipient !== "function") {
          return fail(
            "TAB_UNAVAILABLE",
            "WhatsApp recipient lookup is unavailable for this tab.",
          );
        }
        const qRec = sanitizeUntrustedTitle(
          String(action.arguments?.recipient_query || ""),
          160,
        );
        const selChatId =
          typeof action.arguments?.selected_chat_id === "string"
            ? sanitizeUntrustedTitle(action.arguments.selected_chat_id, 160)
            : undefined;
        const rr = await tab.whatsappResolveRecipient(this.normalSession, {
          recipientQuery: qRec,
          selectedChatId: selChatId,
        });
        const denied = verifySession(rr.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        if (!rr.ok) {
          return fail(
            rr.errorCode || "WHATSAPP_RESOLVE_FAILED",
            rr.errorMessage || "Recipient lookup failed.",
          );
        }
        if (!isAuthorizedWhatsAppOrigin(rr.origin, rr.title)) {
          return fail(
            "ORIGIN_MISMATCH",
            "Active tab is not an authorized WhatsApp Web origin.",
          );
        }
        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            origin: rr.origin,
            sanitized_url: rr.sanitizedUrl,
            title: sanitizeUntrustedTitle(rr.title),
            doc_revision: rr.docRevision,
            page_state: rr.pageState,
            candidates: (rr.candidates || []).slice(0, 10).map((c) => ({
              chat_id: sanitizeUntrustedTitle(String(c.chat_id || ""), 160),
              display_name: sanitizeUntrustedTitle(
                String(c.display_name || ""),
                140,
              ),
              recipient_kind: c.recipient_kind,
            })),
            active_chat_id: sanitizeUntrustedTitle(rr.activeChatId, 160),
            active_chat_name: sanitizeUntrustedTitle(rr.activeChatName, 140),
            active_recipient_kind: rr.activeRecipientKind,
            has_unsent_draft: Boolean(rr.hasUnsentDraft),
            draft_char_count: Number(rr.draftCharCount || 0),
            pre_dispatch_out_count: Number(rr.preDispatchOutCount || 0),
            last_outgoing_signature: sanitizeUntrustedTitle(
              rr.lastOutgoingSignature || "",
              120,
            ),
            conversation_revision: sanitizeUntrustedTitle(
              rr.conversationRevision,
              128,
            ),
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      if (action.capability === "whatsapp.send_message") {
        if (!this.whatsappEnabled) {
          return fail(
            "CAPABILITY_NOT_ALLOWED",
            "WhatsApp Web integration is disabled.",
          );
        }
        if (typeof tab.whatsappSendMessage !== "function") {
          return fail(
            "TAB_UNAVAILABLE",
            "WhatsApp message sending is unavailable for this tab.",
          );
        }
        const liveMeta = readLiveMeta();
        const sessionErr = verifySession(liveMeta.session);
        if (sessionErr) return sessionErr;
        const parsedLive = sanitizeHttpUrl(liveMeta.url, true);
        if (!isAuthorizedWhatsAppOrigin(parsedLive.origin, liveMeta.title)) {
          return fail(
            "ORIGIN_MISMATCH",
            "Active tab is no longer an authorized WhatsApp Web page.",
          );
        }
        const mg = grant?.messageGrant;
        if (!mg || parsedLive.origin !== mg.origin) {
          return fail(
            "APPROVAL_INVALIDATED",
            "Page origin does not match approved WhatsApp message target.",
          );
        }
        const dedupKey = `${this.sessionId}|${action.tab_id}|${mg.verifiedChatId}|${mg.exactMessageText}`;
        const prevSentAt = this.recentMessageDispatches.get(dedupKey);
        if (
          this.activeMessageDispatches.has(dedupKey) ||
          (typeof prevSentAt === "number" && Date.now() - prevSentAt < 4000)
        ) {
          return fail(
            "DUPLICATE_MESSAGE_PREVENTED",
            "Duplicate message dispatch prevented.",
          );
        }
        this.activeMessageDispatches.add(dedupKey);
        try {
          const sendRes = await tab.whatsappSendMessage(
            this.normalSession,
            {
              verifiedChatId: mg.verifiedChatId,
              verifiedRecipientName: mg.verifiedRecipientName,
              exactMessageText: mg.exactMessageText,
              replaceDraft: mg.replaceDraft,
              expectedOrigin: mg.origin,
              expectedDocRevision: mg.documentRevision,
              expectedConversationRevision: mg.conversationRevision,
              verifyTimeoutMs: 5000,
            },
            signal,
          );
          const afterDenied = verifySession(sendRes.session);
          if (afterDenied) return afterDenied;
          if (!sendRes.ok && !sendRes.uncertain) {
            return fail(
              sendRes.errorCode || "WHATSAPP_SEND_FAILED",
              sendRes.errorMessage || "Message could not be prepared or sent.",
            );
          }
          if (sendRes.ok) {
            this.recentMessageDispatches.set(dedupKey, Date.now());
          }
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              origin: sendRes.origin || mg.origin,
              environment_mode: mg.environmentMode,
              verified_chat_id: sendRes.verifiedChatId || mg.verifiedChatId,
              verified_recipient_name:
                sendRes.verifiedRecipientName || mg.verifiedRecipientName,
              recipient_kind: "individual",
              exact_message_length: mg.exactMessageText.length,
              dispatch_stage: sendRes.uncertain
                ? "UNCERTAIN"
                : sendRes.ok
                  ? "SENT"
                  : "FAILED",
              message_prepared: Boolean(sendRes.messagePrepared),
              message_submitted: Boolean(sendRes.messageSubmitted),
              message_observed: Boolean(sendRes.messageObserved),
              delivery_status: sendRes.deliveryStatus || "not_exposed",
              verified: Boolean(sendRes.verified),
              uncertain: Boolean(sendRes.uncertain),
              document_revision: sendRes.docRevision,
              conversation_revision:
                sendRes.conversationRevision || mg.conversationRevision,
              observed_detail: sanitizeUntrustedTitle(
                sendRes.observedDetail || "",
                256,
              ),
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        } finally {
          this.activeMessageDispatches.delete(dedupKey);
        }
      }

      if (action.capability === "page.inspect") {
        if (typeof tab.inspectPageDom !== "function") {
          return fail(
            "TAB_UNAVAILABLE",
            "Structured webpage inspection is unavailable for this tab.",
          );
        }
        const maxElementsRaw = Number(action.arguments?.max_elements ?? 80);
        const maxElements = Number.isFinite(maxElementsRaw)
          ? Math.max(10, Math.min(60, Math.trunc(maxElementsRaw)))
          : 60;
        const inspectStart = Date.now();
        const requestedEpoch = randomBytes(8).toString("hex");
        const inspected = await tab.inspectPageDom(
          this.normalSession,
          requestedEpoch,
        );
        const denied = verifySession(inspected.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        const parsed = sanitizeHttpUrl(inspected.url, true);
        const title = sanitizeUntrustedTitle(inspected.title);
        const elementMap = new Map<string, BoundElementEntry>();
        const serializedElements: Array<Record<string, unknown>> = [];

        for (const raw of (inspected.elements || []).slice(0, maxElements)) {
          if (!raw || typeof raw.refKey !== "string" || !raw.refKey) continue;
          const accessibleName = sanitizeUntrustedTitle(
            String(raw.accessibleName || ""),
            160,
          );
          const isSensitive = Boolean(
            raw.sensitive || SENSITIVE_FIELD_RE.test(accessibleName),
          );
          const sensitivityReason = isSensitive
            ? sanitizeUntrustedTitle(
                raw.sensitivityReason || "sensitive_input",
                64,
              )
            : "";
          const elementId = `el_${randomBytes(6).toString("hex")}`;
          const options = isSensitive
            ? []
            : (raw.options || []).slice(0, 40).map((opt) => ({
                value: sanitizeUntrustedTitle(String(opt.value || ""), 160),
                label: sanitizeUntrustedTitle(String(opt.label || ""), 160),
                selected: Boolean(opt.selected),
                disabled: Boolean((opt as { disabled?: boolean }).disabled),
              }));
          const valuePreview = isSensitive
            ? ""
            : raw.valuePreview
              ? sanitizeUntrustedTitle(String(raw.valuePreview), 160)
              : "";
          const selectedOption = isSensitive
            ? ""
            : raw.selectedOption
              ? sanitizeUntrustedTitle(String(raw.selectedOption), 160)
              : "";
          const headingContext = raw.headingContext
            ? sanitizeUntrustedTitle(String(raw.headingContext), 160)
            : "";
          const entry: BoundElementEntry = {
            elementId,
            refKey: raw.refKey,
            role: sanitizeUntrustedTitle(String(raw.role || "button"), 32),
            tag: sanitizeUntrustedTitle(String(raw.tag || "button"), 32),
            accessibleName,
            enabled: Boolean(raw.enabled),
            inViewport: Boolean(raw.inViewport),
            sensitive: isSensitive,
            sensitivityReason,
            checked: typeof raw.checked === "boolean" ? raw.checked : null,
            valuePreview,
            hasValue: isSensitive ? false : Boolean(raw.hasValue),
            selectedOption,
            options,
            headingContext,
          };
          elementMap.set(elementId, entry);
          serializedElements.push({
            element_id: entry.elementId,
            role: entry.role,
            tag: entry.tag,
            accessible_name: entry.accessibleName,
            enabled: entry.enabled,
            visible: true,
            in_viewport: entry.inViewport,
            sensitive: entry.sensitive,
            sensitivity_reason: entry.sensitivityReason,
            checked: entry.checked,
            value_preview: entry.valuePreview,
            has_value: entry.hasValue,
            selected_option: entry.selectedOption,
            options: entry.options,
            heading_context: entry.headingContext,
          });
        }

        this.elementBindings.set(action.tab_id, {
          origin: parsed.origin,
          url: parsed.sanitizedUrl,
          docRevision: inspected.docRevision ?? 0,
          epoch: inspected.epoch || requestedEpoch,
          elements: elementMap,
        });

        const headings = (inspected.headings || [])
          .filter(
            (h) =>
              h &&
              typeof h.level === "number" &&
              h.level >= 1 &&
              h.level <= 6 &&
              sanitizeUntrustedTitle(String(h.text || ""), 160).length > 0,
          )
          .slice(0, 25)
          .map((h) => ({
            level: h.level,
            text: sanitizeUntrustedTitle(String(h.text), 160),
          }));

        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            title,
            sanitized_url: parsed.sanitizedUrl,
            origin: parsed.origin,
            document_revision: inspected.docRevision ?? 0,
            loading: Boolean(inspected.loading),
            landmarks: (inspected.landmarks || [])
              .map((l) => sanitizeUntrustedTitle(String(l), 80))
              .filter(Boolean)
              .slice(0, 16),
            headings,
            visible_alert_text: inspected.visibleAlertText
              ? sanitizeUntrustedText(String(inspected.visibleAlertText), 512)
              : "",
            elements: serializedElements,
            inspect_latency_ms: Math.max(0, Date.now() - inspectStart),
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      if (action.capability === "page.wait_for") {
        if (typeof tab.waitForDomConditionVerified !== "function") {
          return fail(
            "TAB_UNAVAILABLE",
            "Condition waiting is unavailable for this tab.",
          );
        }
        const cond = String(
          action.arguments?.condition_type || "element_visible",
        );
        if (
          cond !== "element_visible" &&
          cond !== "text_present" &&
          cond !== "navigation_idle"
        ) {
          return fail("INVALID_ACTION", "Unsupported wait condition type.");
        }
        const rawTimeout = Number(action.arguments?.timeout_ms ?? 3000);
        const timeoutMs = Number.isFinite(rawTimeout)
          ? Math.max(100, Math.min(10000, Math.trunc(rawTimeout)))
          : 3000;
        const waitMeta = readLiveMeta();
        const waitDenied = verifySession(waitMeta.session);
        if (waitDenied) return waitDenied;
        const waitOrigin = sanitizeHttpUrl(waitMeta.url, true).origin;
        if (cond === "navigation_idle") {
          const startedAt = Date.now();
          let metaNow = waitMeta;
          while (metaNow.loading && Date.now() - startedAt < timeoutMs) {
            if (signal?.aborted)
              return fail("CANCELLED", "Command execution was cancelled.");
            await new Promise((r) => setTimeout(r, 100));
            metaNow = readLiveMeta();
            const d = verifySession(metaNow.session);
            if (d) return d;
          }
          if (metaNow.loading) {
            return fail(
              "WAIT_TIMEOUT",
              "Timed out waiting for page navigation to finish loading.",
            );
          }
          const matchedLabel = sanitizeUntrustedTitle(
            metaNow.title || "document",
            160,
          );
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              query: "navigation_idle",
              target_role: "document",
              origin: waitOrigin,
              document_revision: metaNow.docRevision ?? 0,
              found: true,
              matched_element_id: null,
              matched_label: matchedLabel,
              waited_ms: Date.now() - startedAt,
              verified: true,
              observed_detail: "Navigation settled cleanly.",
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        const waitQuery =
          typeof action.arguments?.target_name === "string" &&
          action.arguments.target_name.trim()
            ? action.arguments.target_name.trim()
            : typeof action.arguments?.expected_text === "string" &&
                action.arguments.expected_text.trim()
              ? action.arguments.expected_text.trim()
              : typeof action.arguments?.query === "string"
                ? action.arguments.query.trim()
                : "";
        const targetRole =
          typeof action.arguments?.target_role === "string"
            ? action.arguments.target_role
            : "";
        const waitRes = await tab.waitForDomConditionVerified(
          this.normalSession,
          waitQuery,
          targetRole,
          timeoutMs,
          waitOrigin,
          signal,
        );
        const afterMeta = readLiveMeta();
        const afterDenied = verifySession(afterMeta.session);
        if (afterDenied) return afterDenied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        if (!waitRes.ok) {
          return fail(
            waitRes.errorCode || "WAIT_TIMEOUT",
            waitRes.errorMessage || "Timed out waiting for webpage condition.",
          );
        }
        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            query: sanitizeUntrustedTitle(waitQuery, 160),
            target_role: sanitizeUntrustedTitle(
              waitRes.matchedRole || targetRole || "",
              32,
            ),
            origin: waitRes.origin || waitOrigin,
            document_revision: waitRes.docRevision,
            found: Boolean(waitRes.found),
            matched_element_id: null,
            matched_label: waitRes.matchedLabel
              ? sanitizeUntrustedTitle(waitRes.matchedLabel, 160)
              : "",
            waited_ms: Math.max(0, Math.trunc(waitRes.waitedMs)),
            verified: true,
            observed_detail: sanitizeUntrustedTitle(
              `Condition '${waitQuery || cond}' became visible in ${waitRes.waitedMs} ms.`,
              256,
            ),
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      if (USER_ACTION_CAPABILITIES.has(action.capability)) {
        assertDefined(grant);
        const liveMeta = readLiveMeta();
        const denied = verifySession(liveMeta.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        const liveParsed = sanitizeHttpUrl(liveMeta.url, true);
        const livePageUrl = liveParsed.sanitizedUrl;
        const expectedOrigin = approvedStep?.target_origin || "";
        const expectedDocRevision =
          approvedStep && typeof approvedStep.expected_doc_revision === "number"
            ? approvedStep.expected_doc_revision
            : grant.documentRevision;
        if (
          (liveMeta.docRevision ?? 0) !== expectedDocRevision ||
          livePageUrl !== grant.pageUrl ||
          (expectedOrigin && liveParsed.origin !== expectedOrigin)
        ) {
          return fail(
            "APPROVAL_INVALIDATED",
            "Tab document or origin changed after approval was granted; action aborted.",
          );
        }

        if (action.capability === "tab.switch") {
          const targetId =
            typeof action.arguments?.target_tab_id === "string"
              ? action.arguments.target_tab_id
              : "";
          if (!targetId || typeof this.tabs.select !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Target tab could not be resolved in normal browser window.",
            );
          }
          let targetTab: BrokerReadableTab<TSession>;
          try {
            targetTab = this.tabs.get(targetId);
          } catch {
            return fail(
              "TAB_UNAVAILABLE",
              "Target tab closed or does not belong to the normal window.",
            );
          }
          this.tabs.select(targetId);
          const targetTitle = sanitizeUntrustedTitle(targetTab.state.title);
          const targetUrl = sanitizeHttpUrl(
            targetTab.state.url,
            true,
          ).sanitizedUrl;
          return {
            action_id: actionId,
            ok: true,
            data: {
              previous_tab_id: action.tab_id,
              target_tab_id: targetId,
              target_title: targetTitle,
              sanitized_url: targetUrl,
              verified: true,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (action.capability === "tab.navigate") {
          const destUrl = webURL(action.arguments?.url, false);
          if (typeof tab.navigateVerified !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Verified navigation is unavailable for this tab.",
            );
          }
          const navRes = await tab.navigateVerified(
            this.normalSession,
            destUrl,
          );
          if (!navRes.ok) {
            return fail(
              navRes.errorCode || "NAVIGATION_FAILED",
              navRes.errorMessage || "Navigation failed.",
            );
          }
          const finalSanitized = sanitizeHttpUrl(
            navRes.actualUrl,
            false,
          ).sanitizedUrl;
          const reqSanitized = sanitizeHttpUrl(destUrl, false).sanitizedUrl;
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              created_tab_id: null,
              action: "navigate",
              requested_url: destUrl,
              sanitized_final_url: finalSanitized,
              title: sanitizeUntrustedTitle(navRes.title),
              redirected: finalSanitized !== reqSanitized,
              verified: true,
              document_revision: navRes.docRevision,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (action.capability === "tab.open_new") {
          const destUrl = webURL(action.arguments?.url, false);
          if (typeof this.tabs.create !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Normal window tab creation is unavailable.",
            );
          }
          const created = this.tabs.create();
          const newTabId =
            typeof created === "string" && created
              ? created
              : this.tabs.active || "";
          if (!newTabId) {
            return fail(
              "TAB_UNAVAILABLE",
              "Created tab identity was unavailable.",
            );
          }
          const newTab = this.tabs.get(newTabId);
          if (typeof newTab.navigateVerified !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Verified navigation is unavailable for the new tab.",
            );
          }
          const navRes = await newTab.navigateVerified(
            this.normalSession,
            destUrl,
          );
          if (!navRes.ok) {
            return fail(
              navRes.errorCode || "NAVIGATION_FAILED",
              navRes.errorMessage || "New tab navigation failed.",
            );
          }
          const finalSanitized = sanitizeHttpUrl(
            navRes.actualUrl,
            false,
          ).sanitizedUrl;
          const reqSanitized = sanitizeHttpUrl(destUrl, false).sanitizedUrl;
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              created_tab_id: newTabId,
              action: "open_new",
              requested_url: destUrl,
              sanitized_final_url: finalSanitized,
              title: sanitizeUntrustedTitle(navRes.title),
              redirected: finalSanitized !== reqSanitized,
              verified: true,
              document_revision: navRes.docRevision,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (action.capability === "tab.reload") {
          if (typeof tab.reloadVerified !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Verified reload is unavailable for this tab.",
            );
          }
          const navRes = await tab.reloadVerified(this.normalSession);
          if (!navRes.ok) {
            return fail(
              navRes.errorCode || "NAVIGATION_FAILED",
              navRes.errorMessage || "Tab reload failed.",
            );
          }
          const finalSanitized = sanitizeHttpUrl(
            navRes.actualUrl,
            true,
          ).sanitizedUrl;
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              created_tab_id: null,
              action: "reload",
              requested_url: grant.pageUrl || "",
              sanitized_final_url: finalSanitized,
              title: sanitizeUntrustedTitle(navRes.title),
              redirected: Boolean(
                grant.pageUrl &&
                finalSanitized &&
                finalSanitized !== grant.pageUrl,
              ),
              verified: true,
              document_revision: navRes.docRevision,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (
          action.capability === "tab.go_back" ||
          action.capability === "tab.go_forward"
        ) {
          const direction =
            action.capability === "tab.go_back" ? "back" : "forward";
          const expectedUrl =
            direction === "back" ? liveMeta.backUrl : liveMeta.forwardUrl;
          const allowedDir =
            direction === "back" ? liveMeta.canGoBack : liveMeta.canGoForward;
          if (
            !allowedDir ||
            !expectedUrl ||
            sanitizeHttpUrl(expectedUrl, true).sanitizedUrl !==
              String(action.arguments?.expected_url || "")
          ) {
            return fail(
              "APPROVAL_INVALIDATED",
              "History navigation target is no longer valid or changed before execution.",
            );
          }
          if (typeof tab.goHistoryVerified !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Verified history navigation is unavailable for this tab.",
            );
          }
          const navRes = await tab.goHistoryVerified(
            this.normalSession,
            direction,
          );
          if (!navRes.ok) {
            return fail(
              navRes.errorCode || "NAVIGATION_FAILED",
              navRes.errorMessage || "History navigation failed.",
            );
          }
          const finalSanitized = sanitizeHttpUrl(
            navRes.actualUrl,
            false,
          ).sanitizedUrl;
          const expectedSanitized = String(
            action.arguments?.expected_url || "",
          );
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              created_tab_id: null,
              action: direction === "back" ? "go_back" : "go_forward",
              requested_url: expectedSanitized,
              sanitized_final_url: finalSanitized,
              title: sanitizeUntrustedTitle(navRes.title),
              redirected: Boolean(
                expectedSanitized && finalSanitized !== expectedSanitized,
              ),
              verified: true,
              document_revision: navRes.docRevision,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (action.capability === "tab.activate_link") {
          // tab.activate_link: re-verify that approved visible link is still visible in the same DOM revision.
          const targetLinkUrl = webURL(action.arguments?.link_url, false);
          const sanitizedLinkTarget = sanitizeHttpUrl(
            targetLinkUrl,
            false,
          ).sanitizedUrl;
          if (
            typeof tab.readPageSnapshot !== "function" ||
            typeof tab.navigateVerified !== "function"
          ) {
            return fail(
              "TAB_UNAVAILABLE",
              "Visible link verification is unavailable for this tab.",
            );
          }
          const liveSnap = await tab.readPageSnapshot(this.normalSession);
          const snapDenied = verifySession(liveSnap.session);
          if (snapDenied) return snapDenied;
          if (
            typeof liveSnap.docRevision === "number" &&
            liveSnap.docRevision !== grant.documentRevision
          ) {
            return fail(
              "APPROVAL_INVALIDATED",
              "Page DOM changed before link navigation; approval invalidated.",
            );
          }
          const matchedLink = (liveSnap.links || []).find((lk) => {
            if (!lk || typeof lk.href !== "string") return false;
            try {
              return (
                sanitizeHttpUrl(lk.href, false).sanitizedUrl ===
                sanitizedLinkTarget
              );
            } catch {
              return false;
            }
          });
          if (!matchedLink) {
            return fail(
              "APPROVAL_INVALIDATED",
              "Approved link is no longer visible on the page.",
            );
          }
          const verifiedHref = webURL(matchedLink.href, false);
          const navRes = await tab.navigateVerified(
            this.normalSession,
            verifiedHref,
          );
          if (!navRes.ok) {
            return fail(
              navRes.errorCode || "NAVIGATION_FAILED",
              navRes.errorMessage || "Link navigation failed.",
            );
          }
          const finalSanitized = sanitizeHttpUrl(
            navRes.actualUrl,
            false,
          ).sanitizedUrl;
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              created_tab_id: null,
              action: "activate_link",
              requested_url: sanitizedLinkTarget,
              sanitized_final_url: finalSanitized,
              title: sanitizeUntrustedTitle(navRes.title),
              redirected: finalSanitized !== sanitizedLinkTarget,
              verified: true,
              document_revision: navRes.docRevision,
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (action.capability === "page.scroll") {
          if (typeof tab.scrollPageVerified !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Page scroll verification is unavailable for this tab.",
            );
          }
          const rawDir = String(action.arguments?.direction || "down");
          const direction =
            rawDir === "up" ||
            rawDir === "down" ||
            rawDir === "top" ||
            rawDir === "bottom"
              ? rawDir
              : "down";
          const rawAmount = Number(action.arguments?.amount_px ?? 480);
          const amountPx = Number.isFinite(rawAmount)
            ? Math.max(50, Math.min(3000, Math.trunc(rawAmount)))
            : 480;
          const scrollRes = await tab.scrollPageVerified(
            this.normalSession,
            direction,
            amountPx,
            liveParsed.origin,
          );
          const afterMeta = readLiveMeta();
          const afterDenied = verifySession(afterMeta.session);
          if (afterDenied) return afterDenied;
          if (signal?.aborted)
            return fail("CANCELLED", "Command execution was cancelled.");
          if (!scrollRes.ok) {
            return fail(
              scrollRes.uncertain
                ? "UNCERTAIN_OUTCOME"
                : scrollRes.errorCode || "SCROLL_FAILED",
              scrollRes.errorMessage || "Page scroll could not be verified.",
            );
          }
          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              action: "scroll",
              element_id: null,
              element_role: "viewport",
              element_name: `${direction} (${amountPx}px)`,
              origin: scrollRes.origin || liveParsed.origin,
              document_revision: scrollRes.docRevision,
              value_preview: "",
              checked: null,
              selected_option: "",
              scroll_y: Math.max(0, Math.trunc(scrollRes.scrollY ?? 0)),
              verified: true,
              uncertain: false,
              uncertain_reason: null,
              observed_detail: sanitizeUntrustedTitle(
                scrollRes.observedDetail || "Page scroll verified.",
                256,
              ),
              post_text_preview: scrollRes.postTextPreview
                ? sanitizeUntrustedText(scrollRes.postTextPreview, 600)
                : "",
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }

        if (PAGE_ELEMENT_CAPABILITIES.has(action.capability)) {
          const elementId =
            typeof action.arguments?.element_id === "string"
              ? action.arguments.element_id
              : "";
          if (!OPAQUE_ELEMENT_ID_RE.test(elementId)) {
            return fail(
              "INVALID_ACTION",
              "Opaque inspected element identifier is required.",
            );
          }
          if (
            approvedStep?.target_element_id &&
            approvedStep.target_element_id !== elementId
          ) {
            return fail(
              "APPROVAL_INVALIDATED",
              "Requested element does not match approved action element.",
            );
          }
          const cache = this.elementBindings.get(action.tab_id);
          const bound = cache?.elements.get(elementId);
          if (!cache || !bound) {
            return fail(
              "STALE_ELEMENT",
              "Target element is not bound to the latest webpage inspection.",
            );
          }
          if (
            cache.origin !== liveParsed.origin ||
            cache.docRevision !== (liveMeta.docRevision ?? 0)
          ) {
            return fail(
              "STALE_ELEMENT",
              "Element reference expired because the page navigation state changed.",
            );
          }
          if (
            bound.sensitive ||
            SENSITIVE_FIELD_RE.test(bound.accessibleName)
          ) {
            return fail(
              "SENSITIVE_FIELD_DENIED",
              "Sensitive password, OTP, payment, or authentication fields cannot be automated.",
            );
          }
          if (
            action.capability === "page.click" &&
            BLOCKED_SUBMIT_RE.test(bound.accessibleName)
          ) {
            return fail(
              "CAPABILITY_NOT_ALLOWED",
              "Form submission, messaging, payment, and account actions are disabled.",
            );
          }
          if (!bound.enabled) {
            return fail(
              "ELEMENT_DISABLED",
              `Control '${bound.accessibleName || bound.role}' is currently disabled.`,
            );
          }
          if (typeof tab.performElementAction !== "function") {
            return fail(
              "TAB_UNAVAILABLE",
              "Verified DOM interaction is unavailable for this tab.",
            );
          }

          let domAction: DomInteractionRequest["action"];
          if (action.capability === "page.click") domAction = "click";
          else if (action.capability === "page.focus") domAction = "focus";
          else if (action.capability === "page.type") domAction = "type";
          else if (action.capability === "page.clear") domAction = "clear";
          else if (action.capability === "page.select_option")
            domAction = "select_option";
          else domAction = "toggle_checkbox";

          let cleanText: string | undefined;
          if (domAction === "type") {
            const rawText =
              typeof action.arguments?.text === "string"
                ? action.arguments.text
                : "";
            cleanText = sanitizeUntrustedText(rawText, 500);
            if (!cleanText) {
              return fail("INVALID_ACTION", "Input text must be non-empty.");
            }
          }

          const domRes = await tab.performElementAction(this.normalSession, {
            action: domAction,
            refKey: bound.refKey,
            epoch: cache.epoch,
            expectedOrigin: cache.origin,
            expectedRole: bound.role,
            expectedName: bound.accessibleName,
            text: cleanText,
            clearFirst:
              domAction === "type"
                ? Boolean(action.arguments?.clear_first ?? true)
                : undefined,
            optionValue:
              typeof action.arguments?.option_value === "string"
                ? action.arguments.option_value
                : undefined,
            optionLabel:
              typeof action.arguments?.option_label === "string"
                ? action.arguments.option_label
                : undefined,
            targetChecked:
              typeof action.arguments?.target_checked === "boolean"
                ? action.arguments.target_checked
                : undefined,
          });
          const afterMeta = readLiveMeta();
          const afterDenied = verifySession(afterMeta.session);
          if (afterDenied) return afterDenied;
          if (signal?.aborted)
            return fail("CANCELLED", "Command execution was cancelled.");
          if (!domRes.ok) {
            if (domRes.uncertain) {
              return fail(
                "UNCERTAIN_OUTCOME",
                domRes.errorMessage ||
                  "Action was dispatched but postconditions could not be verified reliably.",
              );
            }
            return fail(
              domRes.errorCode || "ELEMENT_ACTION_FAILED",
              domRes.errorMessage ||
                "Browser could not complete the requested element interaction.",
            );
          }

          // Update cached docRevision/epoch when an authorized in-place interaction succeeded cleanly on same page or navigated
          if (domRes.docRevision === cache.docRevision) {
            bound.checked =
              typeof domRes.checked === "boolean"
                ? domRes.checked
                : bound.checked;
            bound.selectedOption =
              typeof domRes.selectedOption === "string"
                ? sanitizeUntrustedTitle(domRes.selectedOption, 120)
                : bound.selectedOption;
            bound.valuePreview =
              typeof domRes.valuePreview === "string" && !bound.sensitive
                ? sanitizeUntrustedTitle(domRes.valuePreview, 120)
                : bound.valuePreview;
          } else {
            this.elementBindings.delete(action.tab_id);
          }

          const verificationMethod =
            typeof approvedStep?.verification_method === "string" &&
            approvedStep.verification_method
              ? approvedStep.verification_method
              : "dom_postcondition";

          return {
            action_id: actionId,
            ok: true,
            data: {
              tab_id: action.tab_id,
              action: domAction,
              element_id: elementId,
              element_role: sanitizeUntrustedTitle(bound.role, 32),
              element_name: bound.accessibleName,
              origin: domRes.origin || cache.origin,
              document_revision: domRes.docRevision,
              value_preview:
                typeof domRes.valuePreview === "string" && !bound.sensitive
                  ? sanitizeUntrustedTitle(domRes.valuePreview, 160)
                  : "",
              checked:
                typeof domRes.checked === "boolean" ? domRes.checked : null,
              selected_option:
                typeof domRes.selectedOption === "string"
                  ? sanitizeUntrustedTitle(domRes.selectedOption, 160)
                  : "",
              scroll_y: Math.max(0, Math.trunc(domRes.scrollY ?? 0)),
              verified: true,
              uncertain: false,
              uncertain_reason: null,
              observed_detail: sanitizeUntrustedTitle(
                domRes.observedDetail ||
                  `Verified ${domAction} (${verificationMethod}).`,
                256,
              ),
              post_text_preview: domRes.postTextPreview
                ? sanitizeUntrustedText(domRes.postTextPreview, 600)
                : "",
              untrusted: true,
              source: "normal_browser_tab",
            },
          };
        }
      }

      if (typeof tab.readPageSnapshot !== "function")
        return fail(
          "TAB_UNAVAILABLE",
          "Content inspection is unavailable for this tab.",
        );
      const snap = await tab.readPageSnapshot(this.normalSession);
      const denied = verifySession(snap.session);
      if (denied) return denied;
      if (signal?.aborted)
        return fail("CANCELLED", "Command execution was cancelled.");
      const parsed = sanitizeHttpUrl(snap.url, true);
      const title = sanitizeUntrustedTitle(snap.title);

      if (action.capability === "tab.read_text") {
        const rawText = typeof snap.text === "string" ? snap.text : "";
        const text = sanitizeUntrustedText(rawText, 4000);
        return {
          action_id: actionId,
          ok: true,
          data: {
            tab_id: action.tab_id,
            title,
            sanitized_url: parsed.sanitizedUrl,
            text,
            char_count: text.length,
            truncated: rawText.trim().length > text.length,
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
      }

      const headings = (snap.headings || [])
        .filter(
          (h) =>
            h &&
            typeof h.level === "number" &&
            h.level >= 1 &&
            h.level <= 6 &&
            typeof h.text === "string" &&
            sanitizeUntrustedTitle(h.text, 160).length > 0,
        )
        .slice(0, 25)
        .map((h) => ({
          level: h.level,
          text: sanitizeUntrustedTitle(h.text, 160),
        }));

      const links = [];
      for (const link of (snap.links || []).slice(0, 40)) {
        if (links.length >= 30) break;
        if (!link || typeof link.href !== "string") continue;
        try {
          const clean = sanitizeHttpUrl(link.href, false);
          links.push({
            text: sanitizeUntrustedTitle(String(link.text || ""), 120),
            sanitized_url: clean.sanitizedUrl,
          });
        } catch {
          /* Skip disallowed or credential-bearing links. */
        }
      }
      return {
        action_id: actionId,
        ok: true,
        data: {
          tab_id: action.tab_id,
          headings,
          links,
          untrusted: true,
          source: "normal_browser_tab",
        },
      };
    } catch (err) {
      const msg =
        err instanceof Error && err.message.includes("not loaded")
          ? "Selected tab has not loaded yet."
          : "Authorized tab could not be accessed.";
      return fail("TAB_UNAVAILABLE", msg);
    }
  }
}

function assertDefined<T>(value: T | undefined): asserts value is T {
  if (value === undefined) throw Error("Approval grant missing");
}
