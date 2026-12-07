import type { PrivacyPolicy } from "./privacy.ts";
import type { TabState } from "./contract";

export interface SessionIdentity {
  isPersistent(): boolean;
}

export interface BrokerReadableTab<TSession extends SessionIdentity> {
  state: TabState;
  readTitle(expectedSession: TSession): { session: TSession; title: string };
}

export interface BrokerTabRegistry<TSession extends SessionIdentity> {
  get(id: unknown): BrokerReadableTab<TSession>;
  states(): TabState[];
}

export interface BrokerActionRequest {
  action_id: string;
  command_id: string;
  capability: string;
  tab_id: string;
  authorized_tab_id: string;
  execution_scope: string;
  session_id: string;
  deadline_ms: number;
  arguments: Record<string, unknown>;
}

export interface BrokerActionResult {
  action_id: string;
  ok: boolean;
  data?: Record<string, unknown>;
  error_code?: string;
  error_message?: string;
}

export function sanitizeUntrustedTitle(raw: string): string {
  return raw
    .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, "")
    .trim()
    .slice(0, 256);
}

export class ActionBroker<TSession extends SessionIdentity> {
  private readonly privacy: PrivacyPolicy<TSession>;
  private readonly normalSession: TSession;
  private readonly tabs: BrokerTabRegistry<TSession>;
  private readonly sessionId: string;
  private readonly isClosing: () => boolean;

  constructor(options: {
    privacy: PrivacyPolicy<TSession>;
    normalSession: TSession;
    tabs: BrokerTabRegistry<TSession>;
    sessionId: string;
    isClosing: () => boolean;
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
  }

  execute(
    action: BrokerActionRequest,
    signal?: AbortSignal,
  ): BrokerActionResult {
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
    if (action.capability !== "tab.read_title")
      return fail(
        "CAPABILITY_NOT_ALLOWED",
        "Requested capability is not enabled in this milestone.",
      );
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

    let tab: BrokerReadableTab<TSession>;
    try {
      tab = this.tabs.get(action.tab_id);
    } catch {
      return fail(
        "TAB_UNAVAILABLE",
        "Authorized tab is closed or does not belong to a normal window.",
      );
    }

    try {
      const inspected = tab.readTitle(this.normalSession);
      if (
        inspected.session !== this.normalSession ||
        !this.privacy.permits(inspected.session, "ai", true)
      ) {
        return fail(
          "PRIVATE_TAB_DENIED",
          "Target tab session failed normal-session verification.",
        );
      }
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
    } catch (err) {
      const msg =
        err instanceof Error && err.message.includes("not loaded")
          ? "Selected tab has not loaded yet."
          : "Authorized tab could not be inspected.";
      return fail("TAB_UNAVAILABLE", msg);
    }
  }
}
