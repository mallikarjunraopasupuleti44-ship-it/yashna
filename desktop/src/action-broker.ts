import type { PrivacyPolicy } from "./privacy.ts";
import type { ActionProposalSnapshot, TabState } from "./contract";
import type { VerifiedNavigationResult } from "./guest";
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
  navigateVerified?(
    expectedSession: TSession,
    url: unknown,
  ): Promise<VerifiedNavigationResult>;
  reloadVerified?(expectedSession: TSession): Promise<VerifiedNavigationResult>;
  goHistoryVerified?(
    expectedSession: TSession,
    direction: "back" | "forward",
  ): Promise<VerifiedNavigationResult>;
}

export interface BrokerTabRegistry<TSession extends SessionIdentity> {
  active?: string;
  get(id: unknown): BrokerReadableTab<TSession>;
  states(): TabState[];
  create?(): string | void;
  select?(id: unknown): void;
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
  } | null;
}

export interface BrokerActionResult {
  action_id: string;
  ok: boolean;
  data?: Record<string, unknown>;
  error_code?: string;
  error_message?: string;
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
  used: boolean;
}

const READ_ONLY_CAPABILITIES = new Set([
  "tab.read_title",
  "tab.read_url",
  "tab.read_text",
  "tab.read_headings_links",
  "tab.read_metadata",
]);

const USER_ACTION_CAPABILITIES = new Set([
  "tab.navigate",
  "tab.open_new",
  "tab.reload",
  "tab.go_back",
  "tab.go_forward",
  "tab.switch",
  "tab.activate_link",
]);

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

export class ActionBroker<TSession extends SessionIdentity> {
  private readonly privacy: PrivacyPolicy<TSession>;
  private readonly normalSession: TSession;
  private readonly tabs: BrokerTabRegistry<TSession>;
  private readonly sessionId: string;
  private readonly isClosing: () => boolean;
  private readonly grants = new Map<string, SingleUseApprovalGrant>();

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

  /** Register a single-use approval grant from trusted main-process UI confirmation only. */
  authorizeApproval(proposal: ActionProposalSnapshot) {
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
      used: false,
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

    let grant: SingleUseApprovalGrant | undefined;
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
      if (grant.used) {
        return fail(
          "APPROVAL_REPLAYED",
          "Action approval is single-use and has already been consumed.",
        );
      }
      // Consume immediately before revalidation/execution to prevent replay.
      grant.used = true;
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

      if (USER_ACTION_CAPABILITIES.has(action.capability)) {
        assertDefined(grant);
        const liveMeta = readLiveMeta();
        const denied = verifySession(liveMeta.session);
        if (denied) return denied;
        if (signal?.aborted)
          return fail("CANCELLED", "Command execution was cancelled.");
        const livePageUrl = sanitizeHttpUrl(liveMeta.url, true).sanitizedUrl;
        if (
          (liveMeta.docRevision ?? 0) !== grant.documentRevision ||
          livePageUrl !== grant.pageUrl
        ) {
          return fail(
            "APPROVAL_INVALIDATED",
            "Tab document changed after approval was granted; action aborted.",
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
