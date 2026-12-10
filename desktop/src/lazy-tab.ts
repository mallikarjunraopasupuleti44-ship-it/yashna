import type { TabState } from "./contract";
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
import { restoreAddress } from "./workspace.ts";
export interface TabMetadataSnapshot<TSession> {
  session: TSession;
  title: string;
  url: string;
  loading: boolean;
  canGoBack: boolean;
  canGoForward: boolean;
  hasError: boolean;
  docRevision?: number;
  backUrl?: string;
  backTitle?: string;
  forwardUrl?: string;
  forwardTitle?: string;
}
export interface TabPageSnapshot<TSession> {
  session: TSession;
  title: string;
  url: string;
  docRevision?: number;
  text: string;
  headings: { level: number; text: string }[];
  links: { text: string; href: string }[];
}
interface LiveTab<TSession = unknown> {
  state: TabState;
  resize(): void;
  owns(contents: unknown): boolean;
  readTitle?(expectedSession: TSession): { session: TSession; title: string };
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
  prepareBackground?(): void;
  show(visible: boolean): void;
  navigate(url: unknown): Promise<void>;
  action(name: unknown): void;
  dispose(): void;
}
// Only the normal-profile factory supplies the persistence capability.
export function lazyTab<TSession = unknown>(
  id: string,
  initial: string,
  normal: boolean,
  create: () => LiveTab<TSession>,
) {
  let live: LiveTab<TSession> | undefined,
    closed = false,
    pending = normal ? restoreAddress(initial) : "";
  const placeholder: TabState = {
    id,
    url: pending,
    title: "",
    back: false,
    forward: false,
    loading: false,
    error: "",
  };
  function materialize() {
    if (closed) throw Error("Tab closed");
    if (!live) live = create();
    return live;
  }
  function loadInitial() {
    const tab = materialize();
    if (pending) {
      const url = pending;
      pending = "";
      void tab.navigate(url).catch(() => {
        tab.state.error = "Restored page could not be opened.";
      });
    }
    return tab;
  }
  function requireLive(): LiveTab<TSession> {
    if (closed) throw Error("Tab closed");
    if (!normal) throw Error("Private tab is excluded from AI access");
    if (!live) throw Error("Tab has not loaded yet");
    return live;
  }
  return {
    get state() {
      return live?.state ?? placeholder;
    },
    checkpoint() {
      return normal
        ? {
            scope: "normal" as const,
            id,
            url: restoreAddress(live?.state.url || pending || placeholder.url),
          }
        : null;
    },
    resize() {
      live?.resize();
    },
    owns(contents: unknown) {
      return live?.owns(contents) ?? false;
    },
    readTitle(expectedSession: TSession) {
      const tab = requireLive();
      if (typeof tab.readTitle !== "function")
        throw Error("Tab inspection unavailable");
      return tab.readTitle(expectedSession);
    },
    readMetadata(expectedSession: TSession) {
      const tab = requireLive();
      if (typeof tab.readMetadata !== "function")
        throw Error("Tab metadata unavailable");
      return tab.readMetadata(expectedSession);
    },
    async readPageSnapshot(expectedSession: TSession) {
      const tab = requireLive();
      if (typeof tab.readPageSnapshot !== "function")
        throw Error("Tab content inspection unavailable");
      return tab.readPageSnapshot(expectedSession);
    },
    async inspectPageDom(expectedSession: TSession, epoch: string) {
      const tab = requireLive();
      if (typeof tab.inspectPageDom !== "function")
        throw Error("Structured DOM inspection unavailable");
      return tab.inspectPageDom(expectedSession, epoch);
    },
    async performElementAction(
      expectedSession: TSession,
      req: DomInteractionRequest,
    ) {
      const tab = requireLive();
      if (typeof tab.performElementAction !== "function")
        throw Error("Element interaction unavailable");
      return tab.performElementAction(expectedSession, req);
    },
    async scrollPageVerified(
      expectedSession: TSession,
      direction: "down" | "up" | "top" | "bottom",
      amountPx = 480,
      expectedOrigin = "",
    ) {
      const tab = requireLive();
      if (typeof tab.scrollPageVerified !== "function")
        throw Error("Page scroll unavailable");
      return tab.scrollPageVerified(
        expectedSession,
        direction,
        amountPx,
        expectedOrigin,
      );
    },
    async waitForDomConditionVerified(
      expectedSession: TSession,
      query: string,
      targetRole = "",
      timeoutMs = 5000,
      expectedOrigin = "",
      signal?: AbortSignal,
    ) {
      const tab = requireLive();
      if (typeof tab.waitForDomConditionVerified !== "function")
        throw Error("Condition wait unavailable");
      return tab.waitForDomConditionVerified(
        expectedSession,
        query,
        targetRole,
        timeoutMs,
        expectedOrigin,
        signal,
      );
    },
    async navigateVerified(expectedSession: TSession, url: unknown) {
      if (!normal) throw Error("Private tab is excluded from AI access");
      const tab = live ?? materialize();
      tab.prepareBackground?.();
      if (typeof tab.navigateVerified !== "function")
        throw Error("Verified navigation unavailable");
      return tab.navigateVerified(expectedSession, url);
    },
    async reloadVerified(expectedSession: TSession) {
      const tab = requireLive();
      if (typeof tab.reloadVerified !== "function")
        throw Error("Verified reload unavailable");
      return tab.reloadVerified(expectedSession);
    },
    async goHistoryVerified(
      expectedSession: TSession,
      direction: "back" | "forward",
    ) {
      const tab = requireLive();
      if (typeof tab.goHistoryVerified !== "function")
        throw Error("Verified history navigation unavailable");
      return tab.goHistoryVerified(expectedSession, direction);
    },
    async whatsappSessionStatus(expectedSession: TSession) {
      const tab = requireLive();
      if (typeof tab.whatsappSessionStatus !== "function")
        throw Error("WhatsApp session inspection unavailable");
      return tab.whatsappSessionStatus(expectedSession);
    },
    async whatsappResolveRecipient(
      expectedSession: TSession,
      req: { recipientQuery: string; selectedChatId?: string },
    ) {
      const tab = requireLive();
      if (typeof tab.whatsappResolveRecipient !== "function")
        throw Error("WhatsApp recipient resolution unavailable");
      return tab.whatsappResolveRecipient(expectedSession, req);
    },
    async whatsappSendMessage(
      expectedSession: TSession,
      req: WhatsAppSendRequest,
      signal?: AbortSignal,
    ) {
      const tab = requireLive();
      if (typeof tab.whatsappSendMessage !== "function")
        throw Error("WhatsApp message dispatch unavailable");
      return tab.whatsappSendMessage(expectedSession, req, signal);
    },
    prepareBackground() {
      if (!normal || closed) return;
      const tab = materialize();
      tab.prepareBackground?.();
    },
    show(visible: boolean) {
      if (visible) loadInitial().show(true);
      else live?.show(false);
    },
    navigate(url: unknown) {
      pending = "";
      placeholder.url = "";
      return materialize().navigate(url);
    },
    action(name: unknown) {
      if (name !== "back" && name !== "forward" && name !== "reload")
        throw Error("Unknown action");
      if (!live && pending) {
        if (name === "reload") loadInitial();
        return;
      }
      materialize().action(name);
    },
    dispose() {
      closed = true;
      live?.dispose();
      live = undefined;
    },
  };
}
