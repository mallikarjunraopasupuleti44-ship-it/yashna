import type { PrivacyPolicy } from "./privacy.ts";
import type { TabState } from "./contract";
import type { TabMetadataSnapshot, TabPageSnapshot } from "./lazy-tab";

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
}

export interface BrokerTabRegistry<TSession extends SessionIdentity> {
  get(id: unknown): BrokerReadableTab<TSession>;
  states(): TabState[];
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
}

export interface BrokerActionResult {
  action_id: string;
  ok: boolean;
  data?: Record<string, unknown>;
  error_code?: string;
  error_message?: string;
}

const ALLOWED_BROKER_CAPABILITIES = new Set([
  "tab.read_title",
  "tab.read_url",
  "tab.read_text",
  "tab.read_headings_links",
  "tab.read_metadata",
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
  const trimmed = raw.trim();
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

  async execute(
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
        const meta = tab.readMetadata
          ? tab.readMetadata(this.normalSession)
          : {
              ...tab.readTitle(this.normalSession),
              url: tab.state.url,
              loading: tab.state.loading,
              canGoBack: tab.state.back,
              canGoForward: tab.state.forward,
              hasError: Boolean(tab.state.error),
            };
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
            execution_scope: "normal",
            untrusted: true,
            source: "normal_browser_tab",
          },
        };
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
          : "Authorized tab could not be inspected.";
      return fail("TAB_UNAVAILABLE", msg);
    }
  }
}
