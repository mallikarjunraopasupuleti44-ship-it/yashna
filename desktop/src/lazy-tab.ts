import type { TabState } from "./contract";
import type { VerifiedNavigationResult } from "./guest";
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
  navigateVerified?(
    expectedSession: TSession,
    url: unknown,
  ): Promise<VerifiedNavigationResult>;
  reloadVerified?(expectedSession: TSession): Promise<VerifiedNavigationResult>;
  goHistoryVerified?(
    expectedSession: TSession,
    direction: "back" | "forward",
  ): Promise<VerifiedNavigationResult>;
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
    async navigateVerified(expectedSession: TSession, url: unknown) {
      const tab = requireLive();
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
