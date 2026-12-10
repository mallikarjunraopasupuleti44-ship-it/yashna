import { WebContentsView } from "electron";
import type { BrowserWindow, Session, Input, Event } from "electron";
import type { TabState } from "./contract";
import { webURL } from "./policy";

export interface VerifiedNavigationResult {
  ok: boolean;
  actualUrl: string;
  title: string;
  docRevision: number;
  errorCode?: string;
  errorMessage?: string;
}

export interface WhatsAppSessionStatusResult<TSession = Session> {
  session: TSession;
  ok: boolean;
  origin: string;
  sanitizedUrl: string;
  title: string;
  docRevision: number;
  environmentMode: "live_whatsapp" | "local_acceptance_fixture";
  pageState:
    | "ready"
    | "qr_login_required"
    | "expired"
    | "layout_changed"
    | "not_whatsapp";
  loginState: "authenticated" | "logged_out" | "expired" | "unknown";
  activeChatId: string;
  activeChatName: string;
  activeRecipientKind: "individual" | "group" | "broadcast" | "unknown";
  hasUnsentDraft: boolean;
  draftCharCount: number;
  preDispatchOutCount: number;
  conversationRevision: string;
  observedDetail: string;
  errorCode?: string;
  errorMessage?: string;
}

export interface WhatsAppCandidateRow {
  chat_id: string;
  display_name: string;
  recipient_kind: "individual" | "group" | "broadcast";
}

export interface WhatsAppResolveRecipientResult<TSession = Session> {
  session: TSession;
  ok: boolean;
  origin: string;
  sanitizedUrl: string;
  title: string;
  docRevision: number;
  pageState:
    | "ready"
    | "qr_login_required"
    | "expired"
    | "layout_changed"
    | "not_whatsapp";
  candidates: WhatsAppCandidateRow[];
  activeChatId: string;
  activeChatName: string;
  activeRecipientKind: "individual" | "group" | "broadcast" | "unknown";
  hasUnsentDraft: boolean;
  draftCharCount: number;
  preDispatchOutCount: number;
  lastOutgoingSignature: string;
  conversationRevision: string;
  errorCode?: string;
  errorMessage?: string;
}

export interface WhatsAppSendRequest {
  verifiedChatId: string;
  verifiedRecipientName: string;
  exactMessageText: string;
  replaceDraft: boolean;
  expectedOrigin: string;
  expectedDocRevision: number;
  expectedConversationRevision: string;
  verifyTimeoutMs?: number;
}

export interface WhatsAppSendResult<TSession = Session> {
  session: TSession;
  ok: boolean;
  uncertain?: boolean;
  origin: string;
  docRevision: number;
  verifiedChatId: string;
  verifiedRecipientName: string;
  conversationRevision: string;
  messagePrepared: boolean;
  messageSubmitted: boolean;
  messageObserved: boolean;
  verified: boolean;
  deliveryStatus:
    | "not_exposed"
    | "sent_single_check"
    | "delivered_double_check"
    | "read_blue_check"
    | "uncertain";
  observedDetail: string;
  errorCode?: string;
  errorMessage?: string;
}

export interface RawInspectedElement {
  refKey: string;
  role:
    | "button"
    | "link"
    | "textbox"
    | "searchbox"
    | "combobox"
    | "checkbox"
    | "radio";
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
  options: {
    value: string;
    label: string;
    selected: boolean;
    disabled: boolean;
  }[];
  headingContext: string;
}

export interface DomInspectResult<TSession = Session> {
  session: TSession;
  title: string;
  url: string;
  origin: string;
  docRevision: number;
  loading: boolean;
  epoch: string;
  landmarks: string[];
  headings: { level: number; text: string }[];
  visibleAlertText: string;
  elements: RawInspectedElement[];
}

export interface DomInteractionRequest {
  action:
    "click" | "focus" | "type" | "clear" | "select_option" | "toggle_checkbox";
  refKey: string;
  epoch: string;
  expectedOrigin: string;
  expectedRole: string;
  expectedName: string;
  text?: string;
  clearFirst?: boolean;
  optionValue?: string;
  optionLabel?: string;
  targetChecked?: boolean | null;
}

export interface DomInteractionResult {
  ok: boolean;
  uncertain?: boolean;
  errorCode?: string;
  errorMessage?: string;
  docRevision: number;
  origin: string;
  valuePreview?: string;
  checked?: boolean | null;
  selectedOption?: string;
  scrollY?: number;
  postTextPreview?: string;
  observedDetail?: string;
}

export interface DomWaitResult {
  ok: boolean;
  found: boolean;
  waitedMs: number;
  epoch: string;
  origin: string;
  docRevision: number;
  matchedRefKey?: string;
  matchedRole?: string;
  matchedLabel?: string;
  errorCode?: string;
  errorMessage?: string;
}

export interface WhatsAppSessionStatusResult<TSession = Session> {
  session: TSession;
  ok: boolean;
  origin: string;
  sanitizedUrl: string;
  title: string;
  docRevision: number;
  environmentMode: "live_whatsapp" | "local_acceptance_fixture";
  pageState:
    | "ready"
    | "qr_login_required"
    | "expired"
    | "layout_changed"
    | "not_whatsapp";
  loginState: "authenticated" | "logged_out" | "expired" | "unknown";
  activeChatId: string;
  activeChatName: string;
  activeRecipientKind: "individual" | "group" | "broadcast" | "unknown";
  hasUnsentDraft: boolean;
  draftCharCount: number;
  preDispatchOutCount: number;
  conversationRevision: string;
  observedDetail: string;
  errorCode?: string;
  errorMessage?: string;
}

export interface WhatsAppCandidateRow {
  chat_id: string;
  display_name: string;
  recipient_kind: "individual" | "group" | "broadcast";
}

export interface WhatsAppResolveRecipientResult<TSession = Session> {
  session: TSession;
  ok: boolean;
  origin: string;
  sanitizedUrl: string;
  title: string;
  docRevision: number;
  pageState:
    | "ready"
    | "qr_login_required"
    | "expired"
    | "layout_changed"
    | "not_whatsapp";
  candidates: WhatsAppCandidateRow[];
  activeChatId: string;
  activeChatName: string;
  activeRecipientKind: "individual" | "group" | "broadcast" | "unknown";
  hasUnsentDraft: boolean;
  draftCharCount: number;
  preDispatchOutCount: number;
  lastOutgoingSignature: string;
  conversationRevision: string;
  errorCode?: string;
  errorMessage?: string;
}

export interface WhatsAppSendRequest {
  verifiedChatId: string;
  verifiedRecipientName: string;
  exactMessageText: string;
  replaceDraft: boolean;
  expectedOrigin: string;
  expectedDocRevision: number;
  expectedConversationRevision: string;
  verifyTimeoutMs?: number;
}

export interface WhatsAppSendResult<TSession = Session> {
  session: TSession;
  ok: boolean;
  uncertain?: boolean;
  origin: string;
  docRevision: number;
  verifiedChatId: string;
  verifiedRecipientName: string;
  conversationRevision: string;
  messagePrepared: boolean;
  messageSubmitted: boolean;
  messageObserved: boolean;
  verified: boolean;
  deliveryStatus:
    | "not_exposed"
    | "sent_single_check"
    | "delivered_double_check"
    | "read_blue_check"
    | "uncertain";
  observedDetail: string;
  errorCode?: string;
  errorMessage?: string;
}

const YASHNA_ISOLATED_WORLD_ID = 9001;

// Audited, fixed WAI-ARIA + visible control inspection routine executed strictly
// inside Chromium Isolated World 9001 (inaccessible to untrusted page main-world JS).
function buildIsolatedInspectScript(epochToken: string): string {
  return `(() => {
    const EPOCH = ${JSON.stringify(epochToken)};
    const store = (globalThis.__yashnaDomStore = {
      epoch: EPOCH,
      refs: new Map(),
      counter: 0,
    });
    const SENSITIVE_RE = /\\b(?:password|passwd|passcode|pin|otp|one.?time|2fa|mfa|totp|verification\\s*code|secret|token|api.?key|cookie|cvv|cvc|card.?number|credit.?card|debit|iban|routing|ssn|tax.?id|payment|billing|bank)\\b/i;
    const SENSITIVE_AC_RE = /\\b(?:current-password|new-password|one-time-code|cc-)\\b/i;
    const isHidden = (el) => {
      if (!el || el.nodeType !== 1) return true;
      const tag = el.tagName;
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "TEMPLATE") return true;
      if (tag === "INPUT" && (el.type || "").toLowerCase() === "hidden") return true;
      if (el.hasAttribute("hidden") || el.getAttribute("aria-hidden") === "true") return true;
      let cur = el;
      while (cur && cur.nodeType === 1) {
        if (cur.hasAttribute("hidden") || cur.getAttribute("aria-hidden") === "true") return true;
        const st = getComputedStyle(cur);
        if (st.display === "none" || st.visibility === "hidden" || Number(st.opacity) === 0) return true;
        cur = cur.parentElement;
      }
      const rect = el.getBoundingClientRect();
      return rect.width < 2 || rect.height < 2;
    };
    const isDisabled = (el) => Boolean(el.disabled) || el.getAttribute("aria-disabled") === "true";
    const getAccessibleName = (el) => {
      const ariaLabel = (el.getAttribute("aria-label") || "").trim();
      if (ariaLabel) return ariaLabel;
      const labelledBy = (el.getAttribute("aria-labelledby") || "").trim();
      if (labelledBy) {
        const parts = labelledBy.split(/\\s+/).map((id) => document.getElementById(id)?.innerText?.trim() || "").filter(Boolean);
        if (parts.length) return parts.join(" ");
      }
      if (el.id) {
        try {
          const lbl = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
          const lblText = (lbl?.innerText || "").trim();
          if (lblText) return lblText;
        } catch {}
      }
      const wrapLabel = el.closest("label");
      if (wrapLabel) {
        const cloned = wrapLabel.cloneNode(true);
        cloned.querySelectorAll("input,select,textarea,button").forEach((n) => n.remove());
        const t = (cloned.textContent || "").trim();
        if (t) return t;
      }
      if (el.tagName === "INPUT") {
        const t = (el.type || "text").toLowerCase();
        if (t === "button" || t === "submit" || t === "reset") {
          return (el.value || el.getAttribute("title") || "").trim();
        }
        return (el.getAttribute("placeholder") || el.getAttribute("title") || el.getAttribute("name") || "").trim();
      }
      if (el.tagName === "TEXTAREA" || el.tagName === "SELECT") {
        return (el.getAttribute("placeholder") || el.getAttribute("title") || el.getAttribute("name") || "").trim();
      }
      return (el.innerText || el.textContent || el.getAttribute("title") || "").replace(/\\s+/g, " ").trim();
    };
    const classifyRole = (el) => {
      const ar = (el.getAttribute("role") || "").toLowerCase();
      const tag = el.tagName;
      if (ar === "searchbox") return "searchbox";
      if (ar === "textbox") return "textbox";
      if (ar === "combobox") return "combobox";
      if (ar === "checkbox") return "checkbox";
      if (ar === "radio") return "radio";
      if (ar === "link" || (tag === "A" && el.hasAttribute("href"))) return "link";
      if (ar === "button" || tag === "BUTTON") return "button";
      if (tag === "SELECT") return "combobox";
      if (tag === "TEXTAREA") return "textbox";
      if (tag === "INPUT") {
        const t = (el.type || "text").toLowerCase();
        if (t === "checkbox") return "checkbox";
        if (t === "radio") return "radio";
        if (t === "search") return "searchbox";
        if (t === "button" || t === "submit" || t === "reset") return "button";
        return "textbox";
      }
      return null;
    };
    const classifySensitive = (el, accessibleName) => {
      const tag = el.tagName;
      const type = tag === "INPUT" ? (el.type || "text").toLowerCase() : "";
      if (type === "password") return "password";
      const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
      if (SENSITIVE_AC_RE.test(ac)) return ac.includes("password") ? "password" : (ac.includes("one-time") ? "otp" : "payment");
      const probe = [accessibleName, el.getAttribute("name") || "", el.id || "", el.getAttribute("placeholder") || ""].join(" ");
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        if (SENSITIVE_RE.test(probe)) {
          if (/pass/i.test(probe)) return "password";
          if (/otp|2fa|mfa|totp|pin|verification/i.test(probe)) return "otp";
          if (/card|cvv|cvc|iban|payment|billing|bank|ssn|tax/i.test(probe)) return "payment";
          return "credential_or_secret";
        }
      }
      return "";
    };
    const nearestHeading = (el) => {
      const allH = Array.from(document.querySelectorAll("h1,h2,h3,h4,h5,h6")).filter((h) => !isHidden(h));
      let best = "";
      for (const h of allH) {
        if (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) {
          best = (h.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 120);
        }
      }
      return best;
    };
    const headings = [];
    for (const h of document.querySelectorAll("h1,h2,h3,h4,h5,h6")) {
      if (headings.length >= 25) break;
      if (isHidden(h)) continue;
      const t = (h.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 160);
      if (t) headings.push({ level: Number(h.tagName.slice(1)), text: t });
    }
    const landmarks = [];
    for (const lm of document.querySelectorAll("header,nav,main,aside,footer,section[aria-label],[role='banner'],[role='navigation'],[role='main'],[role='search']")) {
      if (landmarks.length >= 16) break;
      if (isHidden(lm)) continue;
      const lbl = (lm.getAttribute("aria-label") || lm.getAttribute("role") || lm.tagName.toLowerCase()).trim().slice(0, 60);
      if (lbl && !landmarks.includes(lbl)) landmarks.push(lbl);
    }
    const alertParts = [];
    for (const n of document.querySelectorAll('[role="alert"],[role="status"],.alert,.error,.status,[data-page-state]')) {
      if (isHidden(n)) continue;
      const t = (n.innerText || n.textContent || "").replace(/\\s+/g, " ").trim();
      if (t && alertParts.join(" ").length < 480) alertParts.push(t.slice(0, 160));
    }
    const visibleAlertText = (alertParts.join(" ") || (document.body?.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 320)).slice(0, 500);

    const selectors = 'button,[role="button"],input,textarea,select,[role="combobox"],[role="searchbox"],[role="checkbox"],[role="radio"],a[href],[role="link"]';
    const seen = new Set();
    const elements = [];
    for (const el of document.querySelectorAll(selectors)) {
      if (elements.length >= 60) break;
      if (seen.has(el) || isHidden(el)) continue;
      const role = classifyRole(el);
      if (!role) continue;
      if (role === "link" && el.tagName === "A" && !/^https?:\\/\\//i.test(el.href || "")) continue;
      seen.add(el);
      const rect = el.getBoundingClientRect();
      const inViewport = rect.bottom >= 0 && rect.right >= 0 && rect.top <= window.innerHeight && rect.left <= window.innerWidth;
      const accessibleName = getAccessibleName(el).slice(0, 160);
      const sensReason = classifySensitive(el, accessibleName);
      const sensitive = Boolean(sensReason);
      const refKey = "ref_" + (++store.counter);
      store.refs.set(refKey, el);

      let valuePreview = "";
      let hasValue = false;
      let checked = null;
      let selectedOption = "";
      const options = [];

      if (role === "checkbox" || role === "radio") {
        checked = el.tagName === "INPUT" ? Boolean(el.checked) : el.getAttribute("aria-checked") === "true";
      } else if (el.tagName === "SELECT") {
        const selIdx = el.selectedIndex;
        const optList = Array.from(el.options || []);
        for (const opt of optList.slice(0, 40)) {
          options.push({
            value: String(opt.value || "").slice(0, 160),
            label: String(opt.textContent || opt.label || "").trim().slice(0, 160),
            selected: Boolean(opt.selected),
            disabled: Boolean(opt.disabled),
          });
        }
        if (selIdx >= 0 && optList[selIdx]) {
          selectedOption = String(optList[selIdx].textContent || optList[selIdx].value || "").trim().slice(0, 160);
        }
      } else if (role === "textbox" || role === "searchbox") {
        const rawVal = typeof el.value === "string" ? el.value : "";
        hasValue = rawVal.length > 0;
        valuePreview = sensitive ? "" : rawVal.slice(0, 160);
      }

      elements.push({
        refKey,
        role,
        tag: el.tagName.toLowerCase(),
        accessibleName,
        enabled: !isDisabled(el),
        inViewport,
        sensitive,
        sensitivityReason: sensReason,
        checked,
        valuePreview,
        hasValue,
        selectedOption,
        options,
        headingContext: nearestHeading(el),
      });
    }
    return {
      origin: window.location.origin === "null" ? "" : window.location.origin,
      landmarks,
      headings,
      visibleAlertText,
      elements,
    };
  })()`;
}

// Fixed parameterless read-only DOM inspector executed only inside the sandboxed
// guest renderer. Excludes form inputs, passwords, hidden elements, cookies, and storage.
const SAFE_READ_ONLY_INSPECT_SCRIPT = `(() => {
  const hidden = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName;
    if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "TEMPLATE" ||
        tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "OPTION") return true;
    if (el.hasAttribute("hidden") || el.getAttribute("aria-hidden") === "true" || el.isContentEditable) return true;
    const s = getComputedStyle(el);
    return s.display === "none" || s.visibility === "hidden" || Number(s.opacity) === 0;
  };
  const chunks = [];
  let total = 0;
  const root = document.body;
  if (root && !hidden(root)) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (node.nodeType === 1) return hidden(node) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP;
        const parent = node.parentElement;
        if (!parent || hidden(parent)) return NodeFilter.FILTER_REJECT;
        return node.nodeValue && node.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
      }
    });
    let n;
    while ((n = walker.nextNode()) && total < 4500) {
      const part = n.nodeValue.replace(/\\s+/g, " ").trim();
      if (part) {
        chunks.push(part);
        total += part.length + 1;
      }
    }
  }
  const headings = [];
  if (root) {
    for (const h of root.querySelectorAll("h1,h2,h3,h4,h5,h6")) {
      if (headings.length >= 25) break;
      let cur = h, skip = false;
      while (cur) { if (hidden(cur)) { skip = true; break; } cur = cur.parentElement; }
      if (skip) continue;
      const t = (h.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 160);
      if (t) headings.push({ level: Number(h.tagName.slice(1)), text: t });
    }
  }
  const links = [];
  if (root) {
    for (const a of root.querySelectorAll("a[href]")) {
      if (links.length >= 30) break;
      let cur = a, skip = false;
      while (cur) { if (hidden(cur)) { skip = true; break; } cur = cur.parentElement; }
      if (skip) continue;
      const href = a.href || "";
      if (!/^https?:\\/\\//i.test(href)) continue;
      const label = (a.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 120);
      links.push({ text: label, href });
    }
  }
  return { text: chunks.join(" ").slice(0, 4500), headings, links };
})()`;

export function createGuest(
  id: string,
  win: BrowserWindow,
  session: Session,
  recordVisit:
    | null
    | ((session: Session, status: number, url: string, title: string) => void),
  changed: () => void,
  shortcut: (event: Event, input: Input) => void,
  track?: (page: Electron.WebContents) => void,
) {
  const view = new WebContentsView({
    webPreferences: {
      session,
      spellcheck: session.isPersistent(),
      sandbox: true,
      nodeIntegration: false,
      contextIsolation: true,
      devTools: false,
    },
  });
  const page = view.webContents;
  track?.(page);
  const state: TabState = {
    id,
    title: "",
    url: "",
    loading: false,
    back: false,
    forward: false,
    error: "",
  };
  let disposed = false;
  let docRevision = 0;
  let onRestrictedNavigation: ((blockedUrl: string) => void) | undefined;

  function safeEntrySummary(
    entry: Electron.NavigationEntry | null | undefined,
  ) {
    if (!entry || typeof entry.url !== "string") return { url: "", title: "" };
    try {
      const checked = webURL(entry.url, false);
      return {
        url: checked,
        title: typeof entry.title === "string" ? entry.title.slice(0, 256) : "",
      };
    } catch {
      return { url: "", title: "" };
    }
  }

  function refresh() {
    if (disposed || page.isDestroyed()) return;
    if (!page.isCrashed()) {
      state.url = page.getURL();
      state.title = page.getTitle().slice(0, 256);
      state.loading = page.isLoadingMainFrame();
      state.back = page.navigationHistory.canGoBack();
      state.forward = page.navigationHistory.canGoForward();
    }
    changed();
  }
  function restrict(event: { url: string; preventDefault(): void }) {
    try {
      webURL(event.url);
    } catch {
      event.preventDefault();
      onRestrictedNavigation?.(event.url);
    }
  }
  function assertAuthorized(expectedSession: Session) {
    if (disposed || page.isDestroyed() || page.isCrashed())
      throw Error("Tab is unavailable");
    if (page.session !== expectedSession)
      throw Error("Browser session mismatch");
  }
  void page.setVisualZoomLevelLimits(1, 1);
  page.setWindowOpenHandler(() => ({ action: "deny" }));
  page.on("will-frame-navigate", restrict);
  page.on("will-redirect", restrict);
  page.on("before-input-event", shortcut);
  page.on("did-start-navigation", (e) => {
    if (e.isMainFrame) {
      docRevision += 1;
      state.error = "";
      refresh();
    }
  });
  page.on("did-start-loading", refresh);
  page.on("did-stop-loading", refresh);
  if (recordVisit) {
    let committed: { url: string; status: number } | undefined;
    page.on("did-navigate", (_event, url, status) => {
      committed = { url, status };
      refresh();
    });
    page.on("did-finish-load", () => {
      const visit = committed;
      committed = undefined;
      if (!disposed && visit && visit.url === page.getURL())
        recordVisit(page.session, visit.status, visit.url, page.getTitle());
    });
  } else page.on("did-navigate", refresh);
  page.on("did-navigate-in-page", () => {
    docRevision += 1;
    refresh();
  });
  page.on("page-title-updated", (_event, title) => {
    state.title = title.slice(0, 256);
    changed();
  });
  page.on("did-fail-load", (_event, code, _desc, _url, main) => {
    if (main && code !== -3) {
      state.error = "Page could not be loaded (" + code + ").";
      refresh();
    }
  });
  page.on("render-process-gone", () => {
    state.error = "Page stopped. Reload to recover.";
    state.loading = false;
    changed();
  });
  let foregroundVisible = false,
    backgroundPinned = false;
  view.setBackgroundColor("#ffffffff");
  view.setVisible(false);
  win.contentView.addChildView(view);
  function resize() {
    const [w, h] = win.getContentSize();
    view.setBounds({
      x: 0,
      y: 138,
      width: Math.max(0, w - 260),
      height: Math.max(0, h - 138),
    });
  }
  function ensureBackgroundLayout() {
    if (
      foregroundVisible ||
      disposed ||
      win.isDestroyed() ||
      page.isDestroyed()
    )
      return;
    backgroundPinned = true;
    resize();
    if (
      win.contentView.children.length > 1 &&
      win.contentView.children[0] !== view
    ) {
      win.contentView.addChildView(view, 0);
    }
    if (!view.getVisible()) {
      view.setVisible(true);
    }
  }
  async function ensureViewportLayout() {
    if (disposed || win.isDestroyed() || page.isDestroyed()) return;
    if (!foregroundVisible) ensureBackgroundLayout();
    else if (view.getBounds().width < 50 || view.getBounds().height < 50) {
      resize();
    }
    const deadline = Date.now() + 500;
    while (!disposed && !page.isDestroyed() && Date.now() < deadline) {
      const ready = await page
        .executeJavaScriptInIsolatedWorld(YASHNA_ISOLATED_WORLD_ID, [
          {
            code: "(() => window.innerWidth > 10 && window.innerHeight > 10)()",
          },
        ])
        .catch(() => true);
      if (ready) return;
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  }
  resize();

  async function runVerifiedNavigation(
    expectedSession: Session,
    trigger: () => Promise<void> | void,
    timeoutMs = 15000,
    settleOnTriggerResolve = false,
  ): Promise<VerifiedNavigationResult> {
    assertAuthorized(expectedSession);
    let blockedUrl = "";
    let failedCode: number | null = null;
    let httpStatus = 0;
    let gone = false;

    return new Promise<VerifiedNavigationResult>((resolve) => {
      let settled = false;
      const cleanup = () => {
        clearTimeout(timer);
        if (onRestrictedNavigation === handleRestricted) {
          onRestrictedNavigation = undefined;
        }
        page.removeListener("did-fail-load", onFail);
        page.removeListener("did-navigate", onNavigate);
        page.removeListener("did-finish-load", onFinish);
        page.removeListener("did-navigate-in-page", onInPage);
        page.removeListener("render-process-gone", onGone);
        page.removeListener("destroyed", onGone);
      };
      const finish = (res: VerifiedNavigationResult) => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve(res);
      };
      const handleRestricted = (url: string) => {
        blockedUrl = url;
        finish({
          ok: false,
          actualUrl: page.isDestroyed() ? "" : page.getURL(),
          title: page.isDestroyed() ? "" : page.getTitle(),
          docRevision,
          errorCode: "BLOCKED_REDIRECT",
          errorMessage: "Navigation redirect to a disallowed URL was blocked.",
        });
      };
      const onFail = (
        _e: unknown,
        code: number,
        _desc: string,
        _url: string,
        main: boolean,
      ) => {
        if (!main) return;
        if (blockedUrl) {
          handleRestricted(blockedUrl);
          return;
        }
        if (code !== -3) {
          failedCode = code;
          finish({
            ok: false,
            actualUrl: page.isDestroyed() ? "" : page.getURL(),
            title: page.isDestroyed() ? "" : page.getTitle(),
            docRevision,
            errorCode: "NAVIGATION_FAILED",
            errorMessage: "Page load failed (" + code + ").",
          });
        }
      };
      const onNavigate = (_e: unknown, _url: string, status: number) => {
        httpStatus = status;
      };
      const settleSuccess = () => {
        if (disposed || page.isDestroyed() || page.isCrashed() || gone) {
          finish({
            ok: false,
            actualUrl: "",
            title: "",
            docRevision,
            errorCode: "TAB_UNAVAILABLE",
            errorMessage: "Tab closed or stopped during navigation.",
          });
          return;
        }
        if (blockedUrl) {
          finish({
            ok: false,
            actualUrl: page.getURL(),
            title: page.getTitle(),
            docRevision,
            errorCode: "BLOCKED_REDIRECT",
            errorMessage:
              "Navigation redirect to a disallowed URL was blocked.",
          });
          return;
        }
        if (failedCode !== null) {
          finish({
            ok: false,
            actualUrl: page.getURL(),
            title: page.getTitle(),
            docRevision,
            errorCode: "NAVIGATION_FAILED",
            errorMessage: "Page load failed (" + failedCode + ").",
          });
          return;
        }
        if (httpStatus >= 400) {
          finish({
            ok: false,
            actualUrl: page.getURL(),
            title: page.getTitle(),
            docRevision,
            errorCode: "NAVIGATION_FAILED",
            errorMessage:
              "Destination returned HTTP error status " + httpStatus + ".",
          });
          return;
        }
        const finalUrl = page.getURL();
        try {
          const valid = webURL(finalUrl, false);
          finish({
            ok: true,
            actualUrl: valid,
            title: page.getTitle(),
            docRevision,
          });
        } catch {
          finish({
            ok: false,
            actualUrl: finalUrl,
            title: page.getTitle(),
            docRevision,
            errorCode: "NAVIGATION_FAILED",
            errorMessage: "Tab did not reach a valid HTTP(S) destination.",
          });
        }
      };
      const onFinish = () => settleSuccess();
      const onInPage = () => settleSuccess();
      const onGone = () => {
        gone = true;
        finish({
          ok: false,
          actualUrl: "",
          title: "",
          docRevision,
          errorCode: "TAB_UNAVAILABLE",
          errorMessage: "Tab closed or renderer stopped during navigation.",
        });
      };

      const timer = setTimeout(() => {
        finish({
          ok: false,
          actualUrl: page.isDestroyed() ? "" : page.getURL(),
          title: page.isDestroyed() ? "" : page.getTitle(),
          docRevision,
          errorCode: "NAVIGATION_TIMEOUT",
          errorMessage: "Navigation timed out before completing.",
        });
      }, timeoutMs);

      onRestrictedNavigation = handleRestricted;
      page.on("did-fail-load", onFail);
      page.on("did-navigate", onNavigate);
      page.on("did-finish-load", onFinish);
      page.on("did-navigate-in-page", onInPage);
      page.once("render-process-gone", onGone);
      page.once("destroyed", onGone);

      Promise.resolve()
        .then(() => trigger())
        .then(() => {
          if (
            settleOnTriggerResolve &&
            !settled &&
            !page.isDestroyed() &&
            !page.isLoadingMainFrame()
          ) {
            settleSuccess();
          }
        })
        .catch(() => {
          if (blockedUrl) handleRestricted(blockedUrl);
          else if (!settled) {
            finish({
              ok: false,
              actualUrl: page.isDestroyed() ? "" : page.getURL(),
              title: page.isDestroyed() ? "" : page.getTitle(),
              docRevision,
              errorCode: "NAVIGATION_FAILED",
              errorMessage: "Navigation failed before completing.",
            });
          }
        });
    });
  }

  return {
    state,
    resize,
    owns: (contents: Electron.WebContents) => !disposed && page === contents,
    readTitle(expectedSession: Session) {
      assertAuthorized(expectedSession);
      return {
        session: page.session,
        title: page.getTitle(),
      };
    },
    readMetadata(expectedSession: Session) {
      assertAuthorized(expectedSession);
      const history = page.navigationHistory;
      const idx = history.getActiveIndex();
      const back = history.canGoBack()
        ? safeEntrySummary(history.getEntryAtIndex(idx - 1))
        : { url: "", title: "" };
      const forward = history.canGoForward()
        ? safeEntrySummary(history.getEntryAtIndex(idx + 1))
        : { url: "", title: "" };
      return {
        session: page.session,
        title: page.getTitle(),
        url: page.getURL(),
        loading: page.isLoadingMainFrame(),
        canGoBack: Boolean(history.canGoBack() && back.url),
        canGoForward: Boolean(history.canGoForward() && forward.url),
        hasError: Boolean(state.error),
        docRevision,
        backUrl: back.url,
        backTitle: back.title,
        forwardUrl: forward.url,
        forwardTitle: forward.title,
      };
    },
    async readPageSnapshot(expectedSession: Session) {
      assertAuthorized(expectedSession);
      const url = page.getURL();
      const title = page.getTitle();
      if (!url || url === "about:blank") {
        return {
          session: page.session,
          title,
          url,
          docRevision,
          text: "",
          headings: [] as { level: number; text: string }[],
          links: [] as { text: string; href: string }[],
        };
      }
      const raw = (await page.executeJavaScript(
        SAFE_READ_ONLY_INSPECT_SCRIPT,
        false,
      )) as {
        text?: string;
        headings?: { level: number; text: string }[];
        links?: { text: string; href: string }[];
      };
      assertAuthorized(expectedSession);
      return {
        session: page.session,
        title,
        url,
        docRevision,
        text: typeof raw?.text === "string" ? raw.text : "",
        headings: Array.isArray(raw?.headings) ? raw.headings : [],
        links: Array.isArray(raw?.links) ? raw.links : [],
      };
    },
    async inspectPageDom(expectedSession: Session, epoch: string) {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const url = page.getURL();
      const title = page.getTitle();
      const loading = page.isLoadingMainFrame();
      if (!url || url === "about:blank") {
        return {
          session: page.session,
          title,
          url,
          origin: "",
          docRevision,
          loading,
          epoch,
          landmarks: [],
          headings: [],
          visibleAlertText: "",
          elements: [],
        };
      }
      const raw = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [{ code: buildIsolatedInspectScript(epoch) }],
      )) as {
        origin?: string;
        landmarks?: string[];
        headings?: { level: number; text: string }[];
        visibleAlertText?: string;
        elements?: RawInspectedElement[];
      };
      assertAuthorized(expectedSession);
      return {
        session: page.session,
        title,
        url,
        origin: typeof raw?.origin === "string" ? raw.origin : "",
        docRevision,
        loading: page.isLoadingMainFrame(),
        epoch,
        landmarks: Array.isArray(raw?.landmarks) ? raw.landmarks : [],
        headings: Array.isArray(raw?.headings) ? raw.headings : [],
        visibleAlertText:
          typeof raw?.visibleAlertText === "string" ? raw.visibleAlertText : "",
        elements: Array.isArray(raw?.elements) ? raw.elements : [],
      };
    },
    async performElementAction(
      expectedSession: Session,
      req: DomInteractionRequest,
    ): Promise<DomInteractionResult> {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const curUrl = page.getURL();
      const startRev = docRevision;
      const curOrigin =
        curUrl && curUrl !== "about:blank" ? new URL(curUrl).origin : "";
      if (req.expectedOrigin && curOrigin !== req.expectedOrigin) {
        return {
          ok: false,
          errorCode: "ORIGIN_MISMATCH",
          errorMessage: "Webpage origin changed before action execution.",
          docRevision: startRev,
          origin: curOrigin,
        };
      }

      const prepCode = `(() => {
        const req = ${JSON.stringify(req)};
        const store = globalThis.__yashnaDomStore;
        if (!store || store.epoch !== req.epoch) {
          return { ok: false, errorCode: "STALE_ELEMENT", errorMessage: "Page element snapshot expired or reloaded." };
        }
        const el = store.refs.get(req.refKey);
        if (!el || !el.isConnected) {
          return { ok: false, errorCode: "STALE_ELEMENT", errorMessage: "Approved webpage element disappeared or detached." };
        }
        if (window.location.origin !== req.expectedOrigin && req.expectedOrigin) {
          return { ok: false, errorCode: "ORIGIN_MISMATCH", errorMessage: "Origin mismatch inside document." };
        }
        const SENSITIVE_RE = /\\b(?:password|passwd|passcode|pin|otp|one.?time|2fa|mfa|totp|verification\\s*code|secret|token|api.?key|cookie|cvv|cvc|card.?number|credit.?card|debit|iban|routing|ssn|tax.?id|payment|billing|bank)\\b/i;
        const typeAttr = (el.getAttribute("type") || "").toLowerCase();
        const acAttr = (el.getAttribute("autocomplete") || "").toLowerCase();
        const probe = [req.expectedName || "", el.getAttribute("aria-label") || "", el.getAttribute("name") || "", el.id || "", el.getAttribute("placeholder") || ""].join(" ");
        if (typeAttr === "password" || /\\b(?:current-password|new-password|one-time-code|cc-)\\b/.test(acAttr) || (el.tagName !== "BUTTON" && SENSITIVE_RE.test(probe))) {
          return { ok: false, errorCode: "SENSITIVE_FIELD_BLOCKED", errorMessage: "Interaction with sensitive credential, OTP, or payment field is blocked." };
        }
        if (Boolean(el.disabled) || el.getAttribute("aria-disabled") === "true" || el.readOnly) {
          if (req.action === "type" || req.action === "clear" || req.action === "select_option" || el.disabled || el.getAttribute("aria-disabled") === "true") {
            return { ok: false, errorCode: "ELEMENT_DISABLED", errorMessage: "Approved element is disabled or read-only." };
          }
        }
        if (req.action === "click") {
          const btnText = (el.innerText || el.value || req.expectedName || "").trim();
          const BLOCKED_BTN_RE = /\\b(?:submit|pay\\s*now|buy\\s*now|purchase|checkout|place\\s*order|confirm\\s*payment|send\\s*message|send\\s*email|transfer|wire|delete\\s*account|close\\s*account)\\b/i;
          const form = el.closest("form");
          const isPostSubmit = form && (form.getAttribute("method") || "get").toLowerCase() === "post" && (el.type || "").toLowerCase() === "submit";
          if (BLOCKED_BTN_RE.test(btnText) || isPostSubmit) {
            return { ok: false, errorCode: "CAPABILITY_NOT_ALLOWED", errorMessage: "Blocked submit, payment, messaging, or destructive button click." };
          }
        }
        let cur = el;
        while (cur && cur.nodeType === 1) {
          const st = getComputedStyle(cur);
          if (cur.hasAttribute("hidden") || cur.getAttribute("aria-hidden") === "true" || st.display === "none" || st.visibility === "hidden" || Number(st.opacity) === 0) {
            return { ok: false, errorCode: "STALE_ELEMENT", errorMessage: "Approved element is no longer visible." };
          }
          cur = cur.parentElement;
        }
        el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
        const rect = el.getBoundingClientRect();
        if (rect.width < 1 || rect.height < 1 || window.innerWidth <= 0 || window.innerHeight <= 0) {
          return { ok: false, errorCode: "ELEMENT_NOT_VISIBLE", errorMessage: "Approved element has no visible viewport bounds." };
        }
        const x = Math.max(1, Math.min(window.innerWidth - 2, Math.round(rect.left + rect.width / 2)));
        const y = Math.max(1, Math.min(window.innerHeight - 2, Math.round(rect.top + rect.height / 2)));
        const hit = document.elementFromPoint(x, y);
        const insideEl = hit && (hit === el || el.contains(hit) || (el.labels && Array.from(el.labels).some((l) => l === hit || l.contains(hit))));
        if (!insideEl) {
          return { ok: false, errorCode: "ELEMENT_OBSCURED", errorMessage: "Approved element is covered by an overlapping overlay or deceptive element." };
        }
        const beforeText = (document.body?.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 600);
        if (req.action === "focus") {
          el.focus({ preventScroll: true });
          return {
            ok: true,
            focused: document.activeElement === el,
            x,
            y,
            beforeText,
          };
        }
        if (req.action === "type") {
          el.focus({ preventScroll: true });
          if (req.clearFirst && typeof el.value === "string" && el.value.length > 0) {
            const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
            if (setter) setter.call(el, "");
            else el.value = "";
            el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContentBackward" }));
          }
          return { ok: true, x, y, beforeText };
        }
        if (req.action === "clear") {
          el.focus({ preventScroll: true });
          if (typeof el.select === "function") el.select();
          const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
          if (setter) setter.call(el, "");
          else el.value = "";
          el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContentBackward" }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
          return { ok: true, x, y, beforeText };
        }
        if (req.action === "select_option") {
          if (el.tagName !== "SELECT") {
            return { ok: false, errorCode: "INVALID_ELEMENT_TYPE", errorMessage: "Target element is not a dropdown select." };
          }
          const qVal = (req.optionValue || "").toLowerCase();
          const qLbl = (req.optionLabel || "").toLowerCase();
          const opts = Array.from(el.options || []);
          const targetOpt = opts.find((o) => !o.disabled && ((qVal && o.value.toLowerCase() === qVal) || (qLbl && (o.textContent || o.label || "").trim().toLowerCase() === qLbl)))
            || opts.find((o) => !o.disabled && ((qLbl && (o.textContent || o.label || "").trim().toLowerCase().includes(qLbl)) || (qVal && o.value.toLowerCase().includes(qVal))));
          if (!targetOpt) {
            return { ok: false, errorCode: "OPTION_NOT_FOUND", errorMessage: "Requested dropdown option was not found or is disabled." };
          }
          el.focus({ preventScroll: true });
          const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
          if (setter) setter.call(el, targetOpt.value);
          else el.value = targetOpt.value;
          el.dispatchEvent(new Event("input", { bubbles: true }));
          el.dispatchEvent(new Event("change", { bubbles: true }));
          const chosenLbl = (el.selectedOptions?.[0]?.textContent || targetOpt.value || "").trim();
          return {
            ok: true,
            x,
            y,
            beforeText,
            selectedValue: String(el.value || ""),
            selectedLabel: chosenLbl.slice(0, 160),
          };
        }
        if (req.action === "toggle_checkbox") {
          const alreadyMatches = typeof req.targetChecked === "boolean" && Boolean(el.checked) === req.targetChecked;
          return {
            ok: true,
            x,
            y,
            beforeText,
            beforeChecked: Boolean(el.checked),
            skipClick: alreadyMatches,
          };
        }
        return { ok: true, x, y, beforeText };
      })()`;

      const prep = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [{ code: prepCode }],
      )) as {
        ok: boolean;
        errorCode?: string;
        errorMessage?: string;
        focused?: boolean;
        x?: number;
        y?: number;
        beforeText?: string;
        selectedValue?: string;
        selectedLabel?: string;
        beforeChecked?: boolean;
        skipClick?: boolean;
      };

      if (!prep || !prep.ok) {
        return {
          ok: false,
          errorCode: prep?.errorCode || "ELEMENT_UNAVAILABLE",
          errorMessage:
            prep?.errorMessage || "Approved element could not be prepared.",
          docRevision,
          origin: curOrigin,
        };
      }

      const x = Math.round(prep.x ?? 10);
      const y = Math.round(prep.y ?? 10);
      const isBackgroundView = !foregroundVisible;

      try {
        if (
          req.action === "click" ||
          (req.action === "toggle_checkbox" && !prep.skipClick)
        ) {
          if (isBackgroundView) {
            await page.executeJavaScriptInIsolatedWorld(
              YASHNA_ISOLATED_WORLD_ID,
              [
                {
                  code: `(() => {
                    const el = globalThis.__yashnaDomStore?.refs?.get(${JSON.stringify(req.refKey)});
                    if (el && el.isConnected) {
                      el.scrollIntoView({ block: "center", inline: "nearest" });
                      el.click();
                    }
                  })()`,
                },
              ],
            );
          } else {
            page.focus();
            page.sendInputEvent({ type: "mouseMove", x, y });
            page.sendInputEvent({
              type: "mouseDown",
              x,
              y,
              button: "left",
              clickCount: 1,
            });
            page.sendInputEvent({
              type: "mouseUp",
              x,
              y,
              button: "left",
              clickCount: 1,
            });
          }
          await new Promise((r) => setTimeout(r, 140));
          const loadWaitDeadline = Date.now() + 2500;
          while (
            !disposed &&
            !page.isDestroyed() &&
            !page.isCrashed() &&
            page.isLoadingMainFrame() &&
            Date.now() < loadWaitDeadline
          ) {
            await new Promise((r) => setTimeout(r, 60));
          }
        } else if (req.action === "type") {
          if (isBackgroundView) {
            await page.executeJavaScriptInIsolatedWorld(
              YASHNA_ISOLATED_WORLD_ID,
              [
                {
                  code: `(() => {
                    const el = globalThis.__yashnaDomStore?.refs?.get(${JSON.stringify(req.refKey)});
                    if (!el || !el.isConnected) return;
                    const text = ${JSON.stringify(String(req.text || ""))};
                    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
                    if (setter) setter.call(el, text);
                    else el.value = text;
                    el.dispatchEvent(new Event("input", { bubbles: true }));
                    el.dispatchEvent(new Event("change", { bubbles: true }));
                  })()`,
                },
              ],
            );
          } else {
            page.focus();
            page.sendInputEvent({ type: "mouseMove", x, y });
            page.sendInputEvent({
              type: "mouseDown",
              x,
              y,
              button: "left",
              clickCount: 1,
            });
            page.sendInputEvent({
              type: "mouseUp",
              x,
              y,
              button: "left",
              clickCount: 1,
            });
            await page.executeJavaScriptInIsolatedWorld(
              YASHNA_ISOLATED_WORLD_ID,
              [
                {
                  code: `(() => {
                    const el = globalThis.__yashnaDomStore?.refs?.get(${JSON.stringify(req.refKey)});
                    if (el && el.isConnected) el.focus({ preventScroll: true });
                  })()`,
                },
              ],
            );
            await page.insertText(String(req.text || ""));
            await new Promise((r) => setTimeout(r, 40));
          }
        } else if (req.action === "focus") {
          if (isBackgroundView) {
            await page.executeJavaScriptInIsolatedWorld(
              YASHNA_ISOLATED_WORLD_ID,
              [
                {
                  code: `(() => {
                    const el = globalThis.__yashnaDomStore?.refs?.get(${JSON.stringify(req.refKey)});
                    if (el && el.isConnected) el.focus({ preventScroll: true });
                  })()`,
                },
              ],
            );
          } else {
            page.focus();
          }
        }
      } catch {
        return {
          ok: false,
          uncertain: true,
          errorCode: "UNCERTAIN_OUTCOME",
          errorMessage:
            "Chromium interaction interrupted after dispatch; webpage outcome is uncertain.",
          docRevision,
          origin: page.isDestroyed()
            ? curOrigin
            : new URL(page.getURL()).origin,
        };
      }

      if (disposed || page.isDestroyed() || page.isCrashed()) {
        return {
          ok: false,
          uncertain: true,
          errorCode: "UNCERTAIN_OUTCOME",
          errorMessage:
            "Tab closed or renderer stopped after action dispatch; outcome is uncertain.",
          docRevision,
          origin: curOrigin,
        };
      }

      const afterUrl = page.getURL();
      if (!afterUrl || afterUrl === "about:blank") {
        return {
          ok: false,
          uncertain: true,
          errorCode: "UNCERTAIN_OUTCOME",
          errorMessage:
            "Webpage became blank after interaction; outcome uncertain.",
          docRevision,
          origin: curOrigin,
        };
      }
      const afterOrigin = new URL(afterUrl).origin;
      if (
        req.expectedOrigin &&
        afterOrigin !== req.expectedOrigin &&
        req.action !== "click"
      ) {
        return {
          ok: false,
          uncertain: true,
          errorCode: "UNCERTAIN_OUTCOME",
          errorMessage:
            "Unexpected cross-origin navigation occurred during interaction.",
          docRevision,
          origin: afterOrigin,
        };
      }

      const verifyCode = `(() => {
        const req = ${JSON.stringify(req)};
        const store = globalThis.__yashnaDomStore;
        const el = store?.refs?.get(req.refKey);
        const bodyText = (document.body?.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 600);
        if (!el || !el.isConnected) {
          return { connected: false, bodyText };
        }
        return {
          connected: true,
          activeMatches: document.activeElement === el,
          value: typeof el.value === "string" ? el.value : "",
          checked: typeof el.checked === "boolean" ? Boolean(el.checked) : null,
          selectedValue: el.tagName === "SELECT" ? String(el.value || "") : "",
          selectedLabel: el.tagName === "SELECT" ? String(el.selectedOptions?.[0]?.textContent || el.value || "").trim().slice(0, 160) : "",
          bodyText,
        };
      })()`;

      const post = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [{ code: verifyCode }],
      )) as {
        connected: boolean;
        activeMatches?: boolean;
        value?: string;
        checked?: boolean | null;
        selectedValue?: string;
        selectedLabel?: string;
        bodyText?: string;
      };
      assertAuthorized(expectedSession);

      if (req.action === "focus") {
        if (!post.connected || !post.activeMatches) {
          return {
            ok: false,
            errorCode: "POSTCONDITION_FAILED",
            errorMessage: "Target control did not retain focus.",
            docRevision,
            origin: afterOrigin,
          };
        }
        return {
          ok: true,
          docRevision,
          origin: afterOrigin,
          observedDetail: `Focused '${req.expectedName || req.expectedRole}'.`,
          postTextPreview: post.bodyText || "",
        };
      }

      if (req.action === "type") {
        if (!post.connected || post.value !== String(req.text || "")) {
          return {
            ok: false,
            errorCode: "POSTCONDITION_FAILED",
            errorMessage:
              "Entered text did not match live input value after typing.",
            docRevision,
            origin: afterOrigin,
          };
        }
        return {
          ok: true,
          docRevision,
          origin: afterOrigin,
          valuePreview: post.value.slice(0, 160),
          observedDetail: `Verified text entered into '${req.expectedName || "input"}'.`,
          postTextPreview: post.bodyText || "",
        };
      }

      if (req.action === "clear") {
        if (!post.connected || (post.value ?? "") !== "") {
          return {
            ok: false,
            errorCode: "POSTCONDITION_FAILED",
            errorMessage: "Field was not empty after clear.",
            docRevision,
            origin: afterOrigin,
          };
        }
        return {
          ok: true,
          docRevision,
          origin: afterOrigin,
          valuePreview: "",
          observedDetail: `Verified '${req.expectedName || "input"}' is now empty.`,
          postTextPreview: post.bodyText || "",
        };
      }

      if (req.action === "select_option") {
        const expectedV = (prep.selectedValue || "").toLowerCase();
        if (
          !post.connected ||
          (post.selectedValue || "").toLowerCase() !== expectedV
        ) {
          return {
            ok: false,
            errorCode: "POSTCONDITION_FAILED",
            errorMessage: "Dropdown value did not update to selected option.",
            docRevision,
            origin: afterOrigin,
          };
        }
        return {
          ok: true,
          docRevision,
          origin: afterOrigin,
          selectedOption: post.selectedLabel || post.selectedValue || "",
          observedDetail: `Selected '${post.selectedLabel || post.selectedValue}' in '${req.expectedName || "dropdown"}'.`,
          postTextPreview: post.bodyText || "",
        };
      }

      if (req.action === "toggle_checkbox") {
        const want =
          typeof req.targetChecked === "boolean"
            ? req.targetChecked
            : !(prep.beforeChecked ?? false);
        if (!post.connected || post.checked !== want) {
          return {
            ok: false,
            errorCode: "POSTCONDITION_FAILED",
            errorMessage:
              "Checkbox or radio state did not match expected checked status.",
            docRevision,
            origin: afterOrigin,
          };
        }
        return {
          ok: true,
          docRevision,
          origin: afterOrigin,
          checked: post.checked,
          observedDetail: `${want ? "Checked" : "Unchecked"} '${req.expectedName || "control"}'.`,
          postTextPreview: post.bodyText || "",
        };
      }

      const domChanged =
        docRevision !== startRev ||
        (post.bodyText || "") !== (prep.beforeText || "");
      return {
        ok: true,
        docRevision,
        origin: afterOrigin,
        observedDetail: domChanged
          ? `Clicked '${req.expectedName || "button"}'; verified live webpage update.`
          : `Clicked '${req.expectedName || "button"}' on stable live page.`,
        postTextPreview: post.bodyText || "",
      };
    },
    async scrollPageVerified(
      expectedSession: Session,
      direction: "down" | "up" | "top" | "bottom",
      amountPx = 480,
      expectedOrigin = "",
    ): Promise<DomInteractionResult> {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const url = page.getURL();
      const origin = url && url !== "about:blank" ? new URL(url).origin : "";
      if (expectedOrigin && origin !== expectedOrigin) {
        return {
          ok: false,
          errorCode: "ORIGIN_MISMATCH",
          errorMessage: "Page origin changed before scrolling.",
          docRevision,
          origin,
        };
      }
      const res = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [
          {
            code: `(() => {
              const dir = ${JSON.stringify(direction)};
              const amt = ${JSON.stringify(amountPx)};
              const beforeY = Math.round(window.scrollY || 0);
              const maxY = Math.max(0, (document.documentElement?.scrollHeight || 0) - window.innerHeight);
              if (dir === "top") window.scrollTo({ top: 0, behavior: "instant" });
              else if (dir === "bottom") window.scrollTo({ top: maxY, behavior: "instant" });
              else if (dir === "up") window.scrollBy({ top: -amt, behavior: "instant" });
              else window.scrollBy({ top: amt, behavior: "instant" });
              const afterY = Math.round(window.scrollY || 0);
              const text = (document.body?.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 400);
              return { beforeY, afterY, maxY, text };
            })()`,
          },
        ],
      )) as { beforeY: number; afterY: number; maxY: number; text: string };
      assertAuthorized(expectedSession);
      return {
        ok: true,
        docRevision,
        origin,
        scrollY: res.afterY,
        observedDetail: `Scrolled ${direction} (scrollY ${res.beforeY}px -> ${res.afterY}px).`,
        postTextPreview: res.text,
      };
    },
    async waitForDomConditionVerified(
      expectedSession: Session,
      query: string,
      targetRole = "",
      timeoutMs = 5000,
      expectedOrigin = "",
      signal?: AbortSignal,
    ): Promise<DomWaitResult> {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const url = page.getURL();
      const origin = url && url !== "about:blank" ? new URL(url).origin : "";
      if (expectedOrigin && origin !== expectedOrigin) {
        return {
          ok: false,
          found: false,
          waitedMs: 0,
          epoch: "",
          origin,
          docRevision,
          errorCode: "ORIGIN_MISMATCH",
          errorMessage: "Webpage origin changed while waiting.",
        };
      }
      const start = Date.now();
      const end = start + Math.max(200, Math.min(15000, timeoutMs));
      const checkCode = `(() => {
        const q = ${JSON.stringify(query.trim().toLowerCase())};
        const r = ${JSON.stringify(targetRole.trim().toLowerCase())};
        const isVis = (el) => {
          if (!el || el.nodeType !== 1) return false;
          let cur = el;
          while (cur && cur.nodeType === 1) {
            const st = getComputedStyle(cur);
            if (cur.hasAttribute("hidden") || cur.getAttribute("aria-hidden") === "true" || st.display === "none" || st.visibility === "hidden" || Number(st.opacity) === 0) return false;
            cur = cur.parentElement;
          }
          const rect = el.getBoundingClientRect();
          return rect.width >= 2 && rect.height >= 2;
        };
        for (const el of document.querySelectorAll('button,[role="button"],a[href],input,select,textarea,[role="status"],[role="alert"]')) {
          if (!isVis(el)) continue;
          const lbl = (el.getAttribute("aria-label") || el.innerText || el.textContent || el.getAttribute("placeholder") || el.value || "").replace(/\\s+/g, " ").trim();
          if (q && lbl.toLowerCase().includes(q)) {
            if (!r || (el.getAttribute("role") || el.tagName).toLowerCase().includes(r)) {
              return { matched: true, label: lbl.slice(0, 160), role: (el.getAttribute("role") || el.tagName).toLowerCase() };
            }
          }
        }
        const bodyTxt = (document.body?.innerText || "").replace(/\\s+/g, " ").trim();
        if (q && bodyTxt.toLowerCase().includes(q)) {
          return { matched: true, label: q, role: "text" };
        }
        return { matched: false };
      })()`;

      while (Date.now() <= end) {
        if (signal?.aborted) {
          return {
            ok: false,
            found: false,
            waitedMs: Date.now() - start,
            epoch: "",
            origin,
            docRevision,
            errorCode: "CANCELLED",
            errorMessage: "Wait cancelled by user.",
          };
        }
        if (disposed || page.isDestroyed() || page.isCrashed()) {
          return {
            ok: false,
            found: false,
            waitedMs: Date.now() - start,
            epoch: "",
            origin,
            docRevision,
            errorCode: "TAB_UNAVAILABLE",
            errorMessage: "Tab became unavailable while waiting.",
          };
        }
        const hit = (await page.executeJavaScriptInIsolatedWorld(
          YASHNA_ISOLATED_WORLD_ID,
          [{ code: checkCode }],
        )) as { matched: boolean; label?: string; role?: string };
        if (hit?.matched) {
          return {
            ok: true,
            found: true,
            waitedMs: Date.now() - start,
            epoch: "",
            origin,
            docRevision,
            matchedLabel: hit.label || query,
            matchedRole: hit.role || "text",
          };
        }
        await new Promise((r) => setTimeout(r, 110));
      }
      return {
        ok: false,
        found: false,
        waitedMs: Date.now() - start,
        epoch: "",
        origin,
        docRevision,
        errorCode: "WAIT_TIMEOUT",
        errorMessage: `Timed out waiting for visible condition '${query}'.`,
      };
    },
    async navigateVerified(expectedSession: Session, value: unknown) {
      assertAuthorized(expectedSession);
      const target = webURL(value, false);
      return runVerifiedNavigation(
        expectedSession,
        () => page.loadURL(target),
        15000,
        true,
      );
    },
    async reloadVerified(expectedSession: Session) {
      assertAuthorized(expectedSession);
      const curUrl = page.getURL();
      if (!curUrl || curUrl === "about:blank") {
        return {
          ok: true,
          actualUrl: "",
          title: page.getTitle(),
          docRevision,
        };
      }
      return runVerifiedNavigation(expectedSession, () => page.reload());
    },
    async goHistoryVerified(
      expectedSession: Session,
      direction: "back" | "forward",
    ) {
      assertAuthorized(expectedSession);
      const history = page.navigationHistory;
      const idx = history.getActiveIndex();
      if (direction === "back") {
        if (!history.canGoBack()) {
          return {
            ok: false,
            actualUrl: page.getURL(),
            title: page.getTitle(),
            docRevision,
            errorCode: "NAVIGATION_UNAVAILABLE",
            errorMessage: "No previous history entry is available.",
          };
        }
        const entry = safeEntrySummary(history.getEntryAtIndex(idx - 1));
        if (!entry.url) {
          return {
            ok: false,
            actualUrl: page.getURL(),
            title: page.getTitle(),
            docRevision,
            errorCode: "NAVIGATION_UNAVAILABLE",
            errorMessage: "Previous history destination is unsafe or unknown.",
          };
        }
        return runVerifiedNavigation(
          expectedSession,
          () => history.goBack(),
          15000,
        );
      }
      if (!history.canGoForward()) {
        return {
          ok: false,
          actualUrl: page.getURL(),
          title: page.getTitle(),
          docRevision,
          errorCode: "NAVIGATION_UNAVAILABLE",
          errorMessage: "No forward history entry is available.",
        };
      }
      const entry = safeEntrySummary(history.getEntryAtIndex(idx + 1));
      if (!entry.url) {
        return {
          ok: false,
          actualUrl: page.getURL(),
          title: page.getTitle(),
          docRevision,
          errorCode: "NAVIGATION_UNAVAILABLE",
          errorMessage: "Forward history destination is unsafe or unknown.",
        };
      }
      return runVerifiedNavigation(
        expectedSession,
        () => history.goForward(),
        15000,
      );
    },
    prepareBackground() {
      ensureBackgroundLayout();
    },
    show(visible: boolean) {
      foregroundVisible = visible;
      if (visible) {
        backgroundPinned = false;
        resize();
        win.contentView.addChildView(view);
        view.setVisible(true);
      } else if (backgroundPinned) {
        ensureBackgroundLayout();
      } else {
        view.setVisible(false);
      }
    },
    async navigate(value: unknown) {
      const url = webURL(value, true);
      try {
        await page.loadURL(url);
      } catch (err) {
        if ((err as { code?: string }).code !== "ERR_ABORTED")
          throw Error("Navigation failed.");
      }
    },
    action(name: unknown) {
      const history = page.navigationHistory;
      switch (name) {
        case "back":
          if (history.canGoBack()) history.goBack();
          break;
        case "forward":
          if (history.canGoForward()) history.goForward();
          break;
        case "reload":
          page.reload();
          break;
        default:
          throw Error("Unknown action");
      }
    },
    dispose() {
      disposed = true;
      onRestrictedNavigation = undefined;
      if (!win.isDestroyed()) win.contentView.removeChildView(view);
      if (!page.isDestroyed()) page.close({ waitForBeforeUnload: false });
    },
    async whatsappSessionStatus(
      expectedSession: Session,
    ): Promise<WhatsAppSessionStatusResult> {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const rawUrl = page.getURL();
      const title = page.getTitle();
      if (!rawUrl || rawUrl === "about:blank") {
        return {
          session: page.session,
          ok: true,
          origin: "",
          sanitizedUrl: "",
          title,
          docRevision,
          environmentMode: "live_whatsapp",
          pageState: "not_whatsapp",
          loginState: "unknown",
          activeChatId: "",
          activeChatName: "",
          activeRecipientKind: "unknown",
          hasUnsentDraft: false,
          draftCharCount: 0,
          preDispatchOutCount: 0,
          conversationRevision: "",
          observedDetail: "Tab is blank.",
        };
      }
      const parsed = new URL(rawUrl);
      const origin = parsed.origin;
      const sanitizedUrl = parsed.origin + (parsed.pathname || "/");
      const raw = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [
          {
            code: `(() => {
              const titleText = (document.title || "").trim();
              const isFixture = document.documentElement?.dataset?.yashnaWhatsappFixture === "true" ||
                (location.hostname === "127.0.0.1" || location.hostname === "localhost") && /whatsapp/i.test(titleText);
              const isLiveWa = location.origin === "https://web.whatsapp.com";
              if (!isLiveWa && !isFixture) {
                return { pageState: "not_whatsapp", loginState: "unknown", observedDetail: "Not an authorized WhatsApp Web origin." };
              }
              const envMode = isLiveWa ? "live_whatsapp" : "local_acceptance_fixture";
              const bodyTxt = (document.body?.innerText || "").slice(0, 4000);
              const explicitState = document.querySelector("[data-wa-state]")?.getAttribute("data-wa-state") || "";
              const layoutEl = document.querySelector('[data-wa-layout="changed"], [data-wa-state="layout_changed"]');
              if (explicitState === "layout_changed" || layoutEl || /layout_changed|whatsapp_layout_v2/i.test(bodyTxt)) {
                return { envMode, pageState: "layout_changed", loginState: "unknown", observedDetail: "WhatsApp Web layout changed; expected controls missing." };
              }
              if (isLiveWa && /(?:whatsapp works with google chrome|update (?:google )?chrome|browser is not supported)/i.test(bodyTxt)) {
                return { envMode, pageState: "layout_changed", loginState: "unknown", observedDetail: "WhatsApp Web rejected the embedded Electron browser user agent ('WhatsApp works with Google Chrome 100+')." };
              }
              const expiredBanner = document.querySelector('[data-wa-state="expired"]');
              if (
                explicitState === "expired" ||
                expiredBanner ||
                /(?:session expired|logged out|phone not connected|computer not connected|whatsapp is open in another window|use here)/i.test(bodyTxt)
              ) {
                return { envMode, pageState: "expired", loginState: "expired", observedDetail: "WhatsApp Web session expired or opened elsewhere." };
              }
              const qrEl = document.querySelector('[data-wa-state="qr"], canvas[aria-label*="QR" i], [data-testid="qrcode"], [data-ref]');
              if (
                explicitState === "qr" ||
                (qrEl && /(?:scan|qr|link with phone|steps to log in)/i.test(bodyTxt))
              ) {
                return { envMode, pageState: "qr_login_required", loginState: "logged_out", observedDetail: "WhatsApp Web requires QR or phone login." };
              }
              const searchEl = document.querySelector(
                '[data-testid="chat-list-search"], #wa-search-input, [role="textbox"][aria-label*="Search" i], [role="searchbox"], [contenteditable="true"][data-tab="3"]',
              );
              if (!searchEl) {
                return { envMode, pageState: "layout_changed", loginState: "unknown", observedDetail: "WhatsApp Web chat search control not found." };
              }
              const mainEl = document.querySelector("#main") || document;
              const headerEl = mainEl.querySelector('header, [data-testid="conversation-header"]');
              const activeChatEl = mainEl.querySelector("[data-active-chat-id]") || document.querySelector("[data-active-chat-id]");
              const activeChatId = (
                activeChatEl?.getAttribute("data-active-chat-id") ||
                headerEl?.getAttribute("data-chat-id") ||
                ""
              ).trim();
              const titleNode = headerEl?.querySelector("[data-chat-title], span[dir='auto'], span[title]") || headerEl;
              const activeChatName = (
                headerEl?.getAttribute("data-chat-name") ||
                titleNode?.getAttribute?.("title") ||
                (titleNode?.textContent || "")
              ).replace(/\\s+/g, " ").trim().slice(0, 120);
              const kindAttr = (
                headerEl?.getAttribute("data-recipient-kind") ||
                activeChatEl?.getAttribute("data-recipient-kind") ||
                ""
              ).toLowerCase();
              const headerFull = ((headerEl?.textContent || "") + " " + (headerEl?.getAttribute("aria-label") || "")).toLowerCase();
              const activeRecipientKind = kindAttr === "group" || kindAttr === "broadcast" || /\\bgroup\\b|@\\s*group|\\bparticipants\\b|\\bmembers\\b/i.test(headerFull)
                ? (kindAttr === "broadcast" ? "broadcast" : "group")
                : (activeChatName ? "individual" : "unknown");
              const comp = mainEl.querySelector('#wa-composer, [data-testid="conversation-compose-box-input"], footer [contenteditable="true"]');
              const compText = comp ? (comp.tagName === "TEXTAREA" || comp.tagName === "INPUT" ? String(comp.value || "") : String(comp.innerText || comp.textContent || "")).trim() : "";
              const outNodes = Array.from(mainEl.querySelectorAll('.message-out, [data-message-direction="out"]'));
              const outCount = outNodes.length;
              const revAttr = activeChatEl?.getAttribute("data-conversation-revision") || headerEl?.getAttribute("data-conversation-revision") || "";
              return {
                envMode,
                pageState: "ready",
                loginState: "authenticated",
                activeChatId: activeChatId || (activeChatName ? "header:" + activeChatName : ""),
                activeChatName,
                activeRecipientKind,
                hasUnsentDraft: compText.length > 0,
                draftCharCount: compText.length,
                preDispatchOutCount: outCount,
                revAttr,
                observedDetail: activeChatName ? "WhatsApp Web ready (" + activeChatName + ")." : "WhatsApp Web ready.",
              };
            })()`,
          },
        ],
      )) as Record<string, unknown>;
      assertAuthorized(expectedSession);
      const chatId = String(raw?.activeChatId || "");
      const outCount = Number(raw?.preDispatchOutCount || 0);
      const revAttr = String(raw?.revAttr || "");
      return {
        session: page.session,
        ok: true,
        origin,
        sanitizedUrl,
        title,
        docRevision,
        environmentMode:
          raw?.envMode === "live_whatsapp"
            ? "live_whatsapp"
            : "local_acceptance_fixture",
        pageState:
          (raw?.pageState as WhatsAppSessionStatusResult["pageState"]) ||
          "not_whatsapp",
        loginState:
          (raw?.loginState as WhatsAppSessionStatusResult["loginState"]) ||
          "unknown",
        activeChatId: chatId,
        activeChatName: String(raw?.activeChatName || ""),
        activeRecipientKind:
          (raw?.activeRecipientKind as WhatsAppSessionStatusResult["activeRecipientKind"]) ||
          "unknown",
        hasUnsentDraft: Boolean(raw?.hasUnsentDraft),
        draftCharCount: Number(raw?.draftCharCount || 0),
        preDispatchOutCount: outCount,
        conversationRevision:
          revAttr || `${docRevision}:${chatId}:out:${outCount}`,
        observedDetail: String(
          raw?.observedDetail || "Checked WhatsApp status.",
        ),
      };
    },
    async whatsappResolveRecipient(
      expectedSession: Session,
      req: { recipientQuery: string; selectedChatId?: string },
    ): Promise<WhatsAppResolveRecipientResult> {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const rawUrl = page.getURL();
      const title = page.getTitle();
      if (!rawUrl || rawUrl === "about:blank") {
        return {
          session: page.session,
          ok: false,
          origin: "",
          sanitizedUrl: "",
          title,
          docRevision,
          pageState: "not_whatsapp",
          candidates: [],
          activeChatId: "",
          activeChatName: "",
          activeRecipientKind: "unknown",
          hasUnsentDraft: false,
          draftCharCount: 0,
          preDispatchOutCount: 0,
          lastOutgoingSignature: "",
          conversationRevision: "",
          errorCode: "ORIGIN_MISMATCH",
          errorMessage: "Tab is blank.",
        };
      }
      const parsed = new URL(rawUrl);
      const origin = parsed.origin;
      const sanitizedUrl = parsed.origin + (parsed.pathname || "/");
      const q = String(req.recipientQuery || "").trim();
      if (!q && !req.selectedChatId) {
        return {
          session: page.session,
          ok: false,
          origin,
          sanitizedUrl,
          title,
          docRevision,
          pageState: "ready",
          candidates: [],
          activeChatId: "",
          activeChatName: "",
          activeRecipientKind: "unknown",
          hasUnsentDraft: false,
          draftCharCount: 0,
          preDispatchOutCount: 0,
          lastOutgoingSignature: "",
          conversationRevision: "",
          errorCode: "INVALID_RECIPIENT_QUERY",
          errorMessage: "Recipient query cannot be empty.",
        };
      }

      const normJs = `
        const normTxt = (s) => String(s || "").replace(/[^\\w\\s]/g, " ").replace(/\\s+/g, " ").trim().toLowerCase();
        const findSearchBox = () => document.querySelector(
          '[data-testid="chat-list-search"], #wa-search-input, [role="textbox"][aria-label*="Search" i], [role="searchbox"], [contenteditable="true"][data-tab="3"]',
        );
        const setBoxValue = (el, val) => {
          if (!el) return;
          el.focus({ preventScroll: true });
          if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
            const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
            if (setter) setter.call(el, val);
            else el.value = val;
            el.dispatchEvent(new Event("input", { bubbles: true }));
          } else {
            el.textContent = val;
            el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: val }));
          }
        };
        const collectRows = (queryText) => {
          const ql = normTxt(queryText);
          const rows = Array.from(document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"], [data-testid="cell-frame-container"], [data-wa-contact-list] [data-chat-id]'));
          const out = [];
          const seen = new Set();
          for (const row of rows) {
            const st = getComputedStyle(row);
            if (st.display === "none" || st.visibility === "hidden" || row.hasAttribute("hidden")) continue;
            const cid = (row.getAttribute("data-chat-id") || row.querySelector("[data-chat-id]")?.getAttribute("data-chat-id") || "").trim();
            const titleEl = row.querySelector('[data-contact-name], [data-testid="cell-frame-title"] span[title], [data-testid="cell-frame-title"], span[title], span[dir="auto"]');
            const rawName = (row.getAttribute("data-display-name") || titleEl?.getAttribute?.("title") || titleEl?.textContent || "").replace(/\\s+/g, " ").trim();
            if (!rawName) continue;
            const nl = normTxt(rawName);
            if (ql && !nl.includes(ql) && !ql.includes(nl)) continue;
            const stableId = cid || ("chat:" + nl);
            if (seen.has(stableId)) continue;
            seen.add(stableId);
            const rawKind = (row.getAttribute("data-recipient-kind") || "").toLowerCase();
            const isGrp = rawKind === "group" || Boolean(row.querySelector('[data-icon*="group" i], [data-testid*="group" i]')) || /\\bgroup\\b/i.test(rawName);
            const kind = rawKind === "broadcast" ? "broadcast" : (isGrp ? "group" : "individual");
            out.push({ chat_id: stableId, display_name: rawName.slice(0, 140), recipient_kind: kind, _row: row });
            if (out.length >= 10) break;
          }
          return out;
        };
        const readActiveThread = () => {
          const mainEl = document.querySelector("#main") || document;
          const headerEl = mainEl.querySelector('header, [data-testid="conversation-header"]');
          const activeChatEl = mainEl.querySelector("[data-active-chat-id]") || document.querySelector("[data-active-chat-id]");
          const activeChatId = (
            activeChatEl?.getAttribute("data-active-chat-id") ||
            headerEl?.getAttribute("data-chat-id") ||
            ""
          ).trim();
          const titleNode = headerEl?.querySelector("[data-chat-title], span[dir='auto'], span[title]") || headerEl;
          const activeChatName = (
            headerEl?.getAttribute("data-chat-name") ||
            titleNode?.getAttribute?.("title") ||
            (titleNode?.textContent || "")
          ).replace(/\\s+/g, " ").trim().slice(0, 120);
          const kindAttr = (headerEl?.getAttribute("data-recipient-kind") || activeChatEl?.getAttribute("data-recipient-kind") || "").toLowerCase();
          const headerFull = ((headerEl?.textContent || "") + " " + (headerEl?.getAttribute("aria-label") || "")).toLowerCase();
          const activeRecipientKind = kindAttr === "group" || kindAttr === "broadcast" || /\\bgroup\\b|@\\s*group|\\bparticipants\\b|\\bmembers\\b/i.test(headerFull)
            ? (kindAttr === "broadcast" ? "broadcast" : "group")
            : (activeChatName ? "individual" : "unknown");
          const comp = mainEl.querySelector('#wa-composer, [data-testid="conversation-compose-box-input"], footer [contenteditable="true"]');
          const compText = comp ? (comp.tagName === "TEXTAREA" || comp.tagName === "INPUT" ? String(comp.value || "") : String(comp.innerText || comp.textContent || "")).trim() : "";
          const outNodes = Array.from(mainEl.querySelectorAll('.message-out, [data-message-direction="out"]'));
          const lastOut = outNodes.length ? outNodes[outNodes.length - 1] : null;
          const lastOutId = lastOut ? String(lastOut.getAttribute("data-id") || outNodes.length) : "";
          const revAttr = activeChatEl?.getAttribute("data-conversation-revision") || headerEl?.getAttribute("data-conversation-revision") || "";
          return {
            activeChatId: activeChatId || (activeChatName ? "chat:" + normTxt(activeChatName) : ""),
            activeChatName,
            activeRecipientKind,
            hasUnsentDraft: compText.length > 0,
            draftCharCount: compText.length,
            preDispatchOutCount: outNodes.length,
            lastOutgoingSignature: lastOutId,
            revAttr,
          };
        };
      `;

      const step1 = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [
          {
            code: `(() => {
              ${normJs}
              const titleText = (document.title || "").trim();
              const isFixture = document.documentElement?.dataset?.yashnaWhatsappFixture === "true" ||
                (location.hostname === "127.0.0.1" || location.hostname === "localhost") && /whatsapp/i.test(titleText);
              const isLiveWa = location.origin === "https://web.whatsapp.com";
              if (!isLiveWa && !isFixture) return { pageState: "not_whatsapp" };
              const bodyTxt = (document.body?.innerText || "").slice(0, 4000);
              const explicitState = document.querySelector("[data-wa-state]")?.getAttribute("data-wa-state") || "";
              if (explicitState === "layout_changed" || /layout_changed|whatsapp_layout_v2/i.test(bodyTxt)) return { pageState: "layout_changed" };
              if (explicitState === "expired" || /(?:session expired|logged out|phone not connected|whatsapp is open in another window)/i.test(bodyTxt)) return { pageState: "expired" };
              if (explicitState === "qr" || (document.querySelector('[data-wa-state="qr"], canvas[aria-label*="QR" i], [data-testid="qrcode"]') && /(?:scan|qr|link with phone)/i.test(bodyTxt))) return { pageState: "qr_login_required" };
              const box = findSearchBox();
              if (!box) return { pageState: "layout_changed" };

              const selId = ${JSON.stringify(req.selectedChatId || "")};
              const cur = readActiveThread();
              if (selId && cur.activeChatId === selId && cur.activeRecipientKind === "individual") {
                return {
                  pageState: "ready",
                  fastMatch: true,
                  candidates: [{ chat_id: cur.activeChatId, display_name: cur.activeChatName, recipient_kind: cur.activeRecipientKind }],
                  thread: cur,
                };
              }
              setBoxValue(box, ${JSON.stringify(q)});
              return { pageState: "ready", fastMatch: false };
            })()`,
          },
        ],
      )) as Record<string, unknown>;
      assertAuthorized(expectedSession);
      const pState = String(
        step1?.pageState || "not_whatsapp",
      ) as WhatsAppResolveRecipientResult["pageState"];
      if (pState !== "ready") {
        return {
          session: page.session,
          ok: true,
          origin,
          sanitizedUrl,
          title,
          docRevision,
          pageState: pState,
          candidates: [],
          activeChatId: "",
          activeChatName: "",
          activeRecipientKind: "unknown",
          hasUnsentDraft: false,
          draftCharCount: 0,
          preDispatchOutCount: 0,
          lastOutgoingSignature: "",
          conversationRevision: "",
        };
      }

      if (
        step1?.fastMatch &&
        step1.thread &&
        typeof step1.thread === "object"
      ) {
        const t = step1.thread as Record<string, unknown>;
        const cid = String(t.activeChatId || "");
        const outCount = Number(t.preDispatchOutCount || 0);
        const revAttr = String(t.revAttr || "");
        return {
          session: page.session,
          ok: true,
          origin,
          sanitizedUrl,
          title,
          docRevision,
          pageState: "ready",
          candidates: (step1.candidates as WhatsAppCandidateRow[]) || [],
          activeChatId: cid,
          activeChatName: String(t.activeChatName || ""),
          activeRecipientKind:
            (t.activeRecipientKind as WhatsAppResolveRecipientResult["activeRecipientKind"]) ||
            "individual",
          hasUnsentDraft: Boolean(t.hasUnsentDraft),
          draftCharCount: Number(t.draftCharCount || 0),
          preDispatchOutCount: outCount,
          lastOutgoingSignature: String(t.lastOutgoingSignature || ""),
          conversationRevision:
            revAttr || `${docRevision}:${cid}:out:${outCount}`,
        };
      }

      await new Promise((r) => setTimeout(r, 150));

      const step2 = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [
          {
            code: `(() => {
              ${normJs}
              const qStr = ${JSON.stringify(q)};
              const selId = ${JSON.stringify(req.selectedChatId || "")};
              const matches = collectRows(selId ? "" : qStr);
              const candidates = matches.map(({ chat_id, display_name, recipient_kind }) => ({ chat_id, display_name, recipient_kind }));
              let targetRow = null;
              if (selId) {
                const hit = matches.find((m) => m.chat_id === selId);
                if (hit && hit.recipient_kind === "individual") targetRow = hit;
              } else {
                const inds = matches.filter((m) => m.recipient_kind === "individual");
                const ql = normTxt(qStr);
                const exact = inds.filter((m) => normTxt(m.display_name) === ql);
                if (exact.length === 1 && inds.length === 1) targetRow = exact[0];
              }
              if (targetRow && targetRow._row) {
                targetRow._row.click();
              }
              const box = findSearchBox();
              if (box) setBoxValue(box, "");
              return { candidates, clickedId: targetRow ? targetRow.chat_id : "" };
            })()`,
          },
        ],
      )) as { candidates?: WhatsAppCandidateRow[]; clickedId?: string };

      if (step2?.clickedId) {
        await new Promise((r) => setTimeout(r, 120));
      }

      const step3 = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [
          {
            code: `(() => {
              ${normJs}
              return readActiveThread();
            })()`,
          },
        ],
      )) as Record<string, unknown>;
      assertAuthorized(expectedSession);
      const cid = String(step3?.activeChatId || "");
      const outCount = Number(step3?.preDispatchOutCount || 0);
      const revAttr = String(step3?.revAttr || "");
      return {
        session: page.session,
        ok: true,
        origin,
        sanitizedUrl,
        title,
        docRevision,
        pageState: "ready",
        candidates: Array.isArray(step2?.candidates) ? step2.candidates : [],
        activeChatId: cid,
        activeChatName: String(step3?.activeChatName || ""),
        activeRecipientKind:
          (step3?.activeRecipientKind as WhatsAppResolveRecipientResult["activeRecipientKind"]) ||
          "unknown",
        hasUnsentDraft: Boolean(step3?.hasUnsentDraft),
        draftCharCount: Number(step3?.draftCharCount || 0),
        preDispatchOutCount: outCount,
        lastOutgoingSignature: String(step3?.lastOutgoingSignature || ""),
        conversationRevision:
          revAttr || `${docRevision}:${cid}:out:${outCount}`,
      };
    },
    async whatsappSendMessage(
      expectedSession: Session,
      req: WhatsAppSendRequest,
      signal?: AbortSignal,
    ): Promise<WhatsAppSendResult> {
      assertAuthorized(expectedSession);
      await ensureViewportLayout();
      const rawUrl = page.getURL();
      const curOrigin =
        rawUrl && rawUrl !== "about:blank" ? new URL(rawUrl).origin : "";
      if (!rawUrl || curOrigin !== req.expectedOrigin) {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision: req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail: "Page origin changed before dispatch.",
          errorCode: "APPROVAL_INVALIDATED",
          errorMessage: "Page origin changed before message dispatch.",
        };
      }
      if (docRevision !== req.expectedDocRevision) {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision: req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail: "Document reloaded before dispatch.",
          errorCode: "APPROVAL_INVALIDATED",
          errorMessage: "Tab document changed before message dispatch.",
        };
      }
      if (signal?.aborted) {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision: req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail: "Cancelled before dispatch.",
          errorCode: "CANCELLED",
          errorMessage: "Message send cancelled before dispatch.",
        };
      }

      const prepCode = `(() => {
        const expectedChat = ${JSON.stringify(req.verifiedChatId)};
        const expectedConvRev = ${JSON.stringify(req.expectedConversationRevision)};
        const expectedDocRev = ${JSON.stringify(req.expectedDocRevision)};
        const replaceDraft = ${JSON.stringify(req.replaceDraft)};
        const bodyTxt = (document.body?.innerText || "").slice(0, 4000);
        const explicitState = document.querySelector("[data-wa-state]")?.getAttribute("data-wa-state") || "";
        if (explicitState === "layout_changed" || /layout_changed|whatsapp_layout_v2/i.test(bodyTxt)) {
          return { ok: false, errorCode: "WHATSAPP_LAYOUT_CHANGED", errorMessage: "WhatsApp Web layout changed before sending." };
        }
        if (explicitState === "expired" || /(?:session expired|logged out|phone not connected|whatsapp is open in another window)/i.test(bodyTxt)) {
          return { ok: false, errorCode: "WHATSAPP_SESSION_EXPIRED", errorMessage: "WhatsApp session expired before sending." };
        }
        if (explicitState === "qr" || (document.querySelector('[data-wa-state="qr"], canvas[aria-label*="QR" i], [data-testid="qrcode"]') && /(?:scan|qr|link with phone)/i.test(bodyTxt))) {
          return { ok: false, errorCode: "WHATSAPP_NOT_LOGGED_IN", errorMessage: "WhatsApp is not logged in." };
        }
        const mainEl = document.querySelector("#main") || document;
        const headerEl = mainEl.querySelector('header, [data-testid="conversation-header"]');
        const activeChatEl = mainEl.querySelector("[data-active-chat-id]") || document.querySelector("[data-active-chat-id]");
        const normTxt = (s) => String(s || "").replace(/[^\\w\\s]/g, " ").replace(/\\s+/g, " ").trim().toLowerCase();
        const titleNode = headerEl?.querySelector("[data-chat-title], span[dir='auto'], span[title]") || headerEl;
        const chatName = (headerEl?.getAttribute("data-chat-name") || titleNode?.getAttribute?.("title") || (titleNode?.textContent || "")).replace(/\\s+/g, " ").trim();
        const cid = (activeChatEl?.getAttribute("data-active-chat-id") || headerEl?.getAttribute("data-chat-id") || (chatName ? "chat:" + normTxt(chatName) : "")).trim();
        const kindAttr = (headerEl?.getAttribute("data-recipient-kind") || activeChatEl?.getAttribute("data-recipient-kind") || "").toLowerCase();
        const headerFull = ((headerEl?.textContent || "") + " " + (headerEl?.getAttribute("aria-label") || "")).toLowerCase();
        const kind = kindAttr === "group" || kindAttr === "broadcast" || /\\bgroup\\b|@\\s*group|\\bparticipants\\b|\\bmembers\\b/i.test(headerFull)
          ? (kindAttr === "broadcast" ? "broadcast" : "group")
          : (chatName ? "individual" : "unknown");
        if (cid !== expectedChat) {
          return { ok: false, errorCode: "CONVERSATION_CHANGED", errorMessage: "Selected conversation changed before dispatch." };
        }
        if (kind !== "individual") {
          return { ok: false, errorCode: "WHATSAPP_GROUP_REJECTED", errorMessage: "Group conversations cannot receive automated messages." };
        }
        const outNodes = Array.from(mainEl.querySelectorAll('.message-out, [data-message-direction="out"]'));
        const revAttr = activeChatEl?.getAttribute("data-conversation-revision") || headerEl?.getAttribute("data-conversation-revision") || "";
        const convRev = revAttr || (expectedDocRev + ":" + cid + ":out:" + outNodes.length);
        if (expectedConvRev && convRev !== expectedConvRev) {
          return { ok: false, errorCode: "CONVERSATION_CHANGED", errorMessage: "Conversation state changed before dispatch." };
        }
        const comp = mainEl.querySelector('#wa-composer, [data-testid="conversation-compose-box-input"], footer [contenteditable="true"]');
        if (!comp) {
          return { ok: false, errorCode: "WHATSAPP_LAYOUT_CHANGED", errorMessage: "Message composer control is unavailable." };
        }
        const curDraft = (comp.tagName === "TEXTAREA" || comp.tagName === "INPUT" ? String(comp.value || "") : String(comp.innerText || comp.textContent || "")).trim();
        if (curDraft.length > 0 && !replaceDraft) {
          return { ok: false, errorCode: "DRAFT_CONFLICT", errorMessage: "Existing unsent draft blocks overwrite without permission." };
        }
        comp.focus({ preventScroll: true });
        if (comp.tagName === "TEXTAREA" || comp.tagName === "INPUT") {
          const proto = comp.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
          if (setter) setter.call(comp, "");
          else comp.value = "";
        } else {
          comp.textContent = "";
        }
        comp.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "deleteContentBackward" }));
        const rect = comp.getBoundingClientRect();
        return {
          ok: true,
          chatId: cid,
          chatName,
          convRev,
          preOutCount: outNodes.length,
          cx: Math.max(2, Math.round(rect.left + rect.width / 2)),
          cy: Math.max(2, Math.round(rect.top + rect.height / 2)),
        };
      })()`;

      const prep = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [{ code: prepCode }],
      )) as {
        ok: boolean;
        errorCode?: string;
        errorMessage?: string;
        chatId?: string;
        chatName?: string;
        convRev?: string;
        preOutCount?: number;
        cx?: number;
        cy?: number;
      };
      assertAuthorized(expectedSession);
      if (!prep || !prep.ok) {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision: req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail:
            prep?.errorMessage || "WhatsApp pre-send check failed.",
          errorCode: prep?.errorCode || "APPROVAL_INVALIDATED",
          errorMessage: prep?.errorMessage || "WhatsApp pre-send check failed.",
        };
      }

      const preOutCount = Number(prep.preOutCount || 0);
      const isBg = !foregroundVisible;
      try {
        if (isBg) {
          await page.executeJavaScriptInIsolatedWorld(
            YASHNA_ISOLATED_WORLD_ID,
            [
              {
                code: `(() => {
                  const mainEl = document.querySelector("#main") || document;
                  const comp = mainEl.querySelector('#wa-composer, [data-testid="conversation-compose-box-input"], footer [contenteditable="true"]');
                  if (!comp) return;
                  const msg = ${JSON.stringify(req.exactMessageText)};
                  comp.focus({ preventScroll: true });
                  if (comp.tagName === "TEXTAREA" || comp.tagName === "INPUT") {
                    const proto = comp.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
                    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
                    if (setter) setter.call(comp, msg);
                    else comp.value = msg;
                  } else {
                    comp.textContent = msg;
                  }
                  comp.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: msg }));
                })()`,
              },
            ],
          );
        } else {
          page.focus();
          const cx = Math.round(prep.cx ?? 10);
          const cy = Math.round(prep.cy ?? 10);
          page.sendInputEvent({ type: "mouseMove", x: cx, y: cy });
          page.sendInputEvent({
            type: "mouseDown",
            x: cx,
            y: cy,
            button: "left",
            clickCount: 1,
          });
          page.sendInputEvent({
            type: "mouseUp",
            x: cx,
            y: cy,
            button: "left",
            clickCount: 1,
          });
          await page.executeJavaScriptInIsolatedWorld(
            YASHNA_ISOLATED_WORLD_ID,
            [
              {
                code: `(() => {
                  const mainEl = document.querySelector("#main") || document;
                  const comp = mainEl.querySelector('#wa-composer, [data-testid="conversation-compose-box-input"], footer [contenteditable="true"]');
                  if (comp) comp.focus({ preventScroll: true });
                })()`,
              },
            ],
          );
          await page.insertText(req.exactMessageText);
        }
        await new Promise((r) => setTimeout(r, 40));
      } catch {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision:
            prep.convRev || req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail: "Failed to prepare exact message text in composer.",
          errorCode: "MESSAGE_PREPARATION_FAILED",
          errorMessage: "Could not enter approved message into composer.",
        };
      }

      if (signal?.aborted) {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision:
            prep.convRev || req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail: "Cancelled before clicking Send.",
          errorCode: "CANCELLED",
          errorMessage: "Message send cancelled before submission.",
        };
      }

      const dispatchCheck = (await page.executeJavaScriptInIsolatedWorld(
        YASHNA_ISOLATED_WORLD_ID,
        [
          {
            code: `(() => {
              const expectedChat = ${JSON.stringify(req.verifiedChatId)};
              const expectedMsg = ${JSON.stringify(req.exactMessageText)};
              const mainEl = document.querySelector("#main") || document;
              const headerEl = mainEl.querySelector('header, [data-testid="conversation-header"]');
              const activeChatEl = mainEl.querySelector("[data-active-chat-id]") || document.querySelector("[data-active-chat-id]");
              const normTxt = (s) => String(s || "").replace(/[^\\w\\s]/g, " ").replace(/\\s+/g, " ").trim().toLowerCase();
              const titleNode = headerEl?.querySelector("[data-chat-title], span[dir='auto'], span[title]") || headerEl;
              const chatName = (headerEl?.getAttribute("data-chat-name") || titleNode?.getAttribute?.("title") || (titleNode?.textContent || "")).replace(/\\s+/g, " ").trim();
              const cid = (activeChatEl?.getAttribute("data-active-chat-id") || headerEl?.getAttribute("data-chat-id") || (chatName ? "chat:" + normTxt(chatName) : "")).trim();
              if (cid !== expectedChat) {
                return { ok: false, errorCode: "CONVERSATION_CHANGED", errorMessage: "Active chat changed before Send click." };
              }
              const comp = mainEl.querySelector('#wa-composer, [data-testid="conversation-compose-box-input"], footer [contenteditable="true"]');
              const liveText = comp ? (comp.tagName === "TEXTAREA" || comp.tagName === "INPUT" ? String(comp.value || "") : String(comp.innerText || comp.textContent || "")).replace(/\\r\\n/g, "\\n").trim() : "";
              if (liveText !== expectedMsg.trim()) {
                return { ok: false, errorCode: "MESSAGE_MODIFIED", errorMessage: "Composer content did not match exact approved message text." };
              }
              const sendBtn = mainEl.querySelector('#wa-send-btn, button[data-testid="send"], [data-testid="compose-btn-send"], button[aria-label="Send"], [role="button"][aria-label="Send"]');
              if (!sendBtn || sendBtn.disabled || sendBtn.getAttribute("aria-disabled") === "true") {
                return { ok: false, errorCode: "WHATSAPP_LAYOUT_CHANGED", errorMessage: "Send button not available or disabled." };
              }
              const sRect = sendBtn.getBoundingClientRect();
              return {
                ok: true,
                sx: Math.max(2, Math.round(sRect.left + sRect.width / 2)),
                sy: Math.max(2, Math.round(sRect.top + sRect.height / 2)),
              };
            })()`,
          },
        ],
      )) as {
        ok: boolean;
        errorCode?: string;
        errorMessage?: string;
        sx?: number;
        sy?: number;
      };
      assertAuthorized(expectedSession);
      if (!dispatchCheck || !dispatchCheck.ok) {
        return {
          session: page.session,
          ok: false,
          uncertain: false,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision:
            prep.convRev || req.expectedConversationRevision,
          messagePrepared: false,
          messageSubmitted: false,
          messageObserved: false,
          verified: false,
          deliveryStatus: "not_exposed",
          observedDetail:
            dispatchCheck?.errorMessage || "Pre-submit verification failed.",
          errorCode: dispatchCheck?.errorCode || "APPROVAL_INVALIDATED",
          errorMessage:
            dispatchCheck?.errorMessage || "Pre-submit verification failed.",
        };
      }

      try {
        if (isBg) {
          await page.executeJavaScriptInIsolatedWorld(
            YASHNA_ISOLATED_WORLD_ID,
            [
              {
                code: `(() => {
                  const mainEl = document.querySelector("#main") || document;
                  const sendBtn = mainEl.querySelector('#wa-send-btn, button[data-testid="send"], [data-testid="compose-btn-send"], button[aria-label="Send"], [role="button"][aria-label="Send"]');
                  if (sendBtn) sendBtn.click();
                })()`,
              },
            ],
          );
        } else {
          page.focus();
          const sx = Math.round(dispatchCheck.sx ?? 10);
          const sy = Math.round(dispatchCheck.sy ?? 10);
          page.sendInputEvent({ type: "mouseMove", x: sx, y: sy });
          page.sendInputEvent({
            type: "mouseDown",
            x: sx,
            y: sy,
            button: "left",
            clickCount: 1,
          });
          page.sendInputEvent({
            type: "mouseUp",
            x: sx,
            y: sy,
            button: "left",
            clickCount: 1,
          });
        }
      } catch {
        return {
          session: page.session,
          ok: false,
          uncertain: true,
          origin: curOrigin,
          docRevision,
          verifiedChatId: req.verifiedChatId,
          verifiedRecipientName: req.verifiedRecipientName,
          conversationRevision:
            prep.convRev || req.expectedConversationRevision,
          messagePrepared: true,
          messageSubmitted: true,
          messageObserved: false,
          verified: false,
          deliveryStatus: "uncertain",
          observedDetail:
            "Submit event interrupted after dispatch; automatic retry disabled.",
          errorCode: "UNCERTAIN_SEND_OUTCOME",
          errorMessage:
            "Send click interrupted after dispatch; message delivery status is uncertain.",
        };
      }

      const verifyDeadline =
        Date.now() +
        Math.max(1000, Math.min(15000, req.verifyTimeoutMs ?? 5000));
      while (Date.now() <= verifyDeadline) {
        if (disposed || page.isDestroyed() || page.isCrashed()) {
          return {
            session: page.session,
            ok: false,
            uncertain: true,
            origin: curOrigin,
            docRevision,
            verifiedChatId: req.verifiedChatId,
            verifiedRecipientName: req.verifiedRecipientName,
            conversationRevision:
              prep.convRev || req.expectedConversationRevision,
            messagePrepared: true,
            messageSubmitted: true,
            messageObserved: false,
            verified: false,
            deliveryStatus: "uncertain",
            observedDetail:
              "Tab closed or renderer stopped after submit dispatch; automatic retry disabled.",
            errorCode: "UNCERTAIN_SEND_OUTCOME",
            errorMessage:
              "Message was submitted, then renderer stopped before verification.",
          };
        }
        const poll = (await page.executeJavaScriptInIsolatedWorld(
          YASHNA_ISOLATED_WORLD_ID,
          [
            {
              code: `(() => {
                const expectedChat = ${JSON.stringify(req.verifiedChatId)};
                const expectedMsg = ${JSON.stringify(req.exactMessageText.trim())};
                const baseCount = ${JSON.stringify(preOutCount)};
                const mainEl = document.querySelector("#main") || document;
                const headerEl = mainEl.querySelector('header, [data-testid="conversation-header"]');
                const activeChatEl = mainEl.querySelector("[data-active-chat-id]") || document.querySelector("[data-active-chat-id]");
                const normTxt = (s) => String(s || "").replace(/[^\\w\\s]/g, " ").replace(/\\s+/g, " ").trim().toLowerCase();
                const titleNode = headerEl?.querySelector("[data-chat-title], span[dir='auto'], span[title]") || headerEl;
                const chatName = (headerEl?.getAttribute("data-chat-name") || titleNode?.getAttribute?.("title") || (titleNode?.textContent || "")).replace(/\\s+/g, " ").trim();
                const cid = (activeChatEl?.getAttribute("data-active-chat-id") || headerEl?.getAttribute("data-chat-id") || (chatName ? "chat:" + normTxt(chatName) : "")).trim();
                if (cid && cid !== expectedChat) {
                  return { status: "switched", cid, chatName };
                }
                const sendErr = mainEl.querySelector('[data-wa-send-error], [data-send-state="failed"], [data-testid="msg-error"]');
                if (sendErr) {
                  return { status: "uncertain_error", detail: (sendErr.textContent || "").trim().slice(0, 120) };
                }
                const outNodes = Array.from(mainEl.querySelectorAll('.message-out, [data-message-direction="out"]'));
                if (outNodes.length > baseCount) {
                  const fresh = outNodes.slice(baseCount);
                  for (let i = fresh.length - 1; i >= 0; i--) {
                    const node = fresh[i];
                    const stateAttr = (node.getAttribute("data-send-state") || "").toLowerCase();
                    if (stateAttr === "failed") {
                      return { status: "uncertain_error", detail: "Message marked failed by client." };
                    }
                    const txtEl = node.querySelector('[data-testid="selectable-text"], .copyable-text, .wa-msg-text') || node;
                    const txt = (txtEl.textContent || "").replace(/\\s+/g, " ").trim();
                    if (txt.includes(expectedMsg) || txt === expectedMsg) {
                      let delivery = "not_exposed";
                      const st = (node.getAttribute("data-delivery-status") || "").toLowerCase();
                      if (st === "read" || node.querySelector('[data-icon="msg-dblcheck-ack"], .wa-check-read')) delivery = "read_blue_check";
                      else if (st === "delivered" || node.querySelector('[data-icon="msg-dblcheck"], .wa-check-delivered')) delivery = "delivered_double_check";
                      else if (st === "sent" || node.querySelector('[data-icon="msg-check"], .wa-check-sent')) delivery = "sent_single_check";
                      return { status: "observed", delivery, count: outNodes.length };
                    }
                  }
                }
                return { status: "pending" };
              })()`,
            },
          ],
        )) as {
          status?: string;
          cid?: string;
          chatName?: string;
          detail?: string;
          delivery?: WhatsAppSendResult["deliveryStatus"];
          count?: number;
        };
        assertAuthorized(expectedSession);
        if (poll?.status === "switched") {
          return {
            session: page.session,
            ok: false,
            uncertain: true,
            origin: curOrigin,
            docRevision,
            verifiedChatId: String(poll.cid || req.verifiedChatId),
            verifiedRecipientName: String(
              poll.chatName || req.verifiedRecipientName,
            ),
            conversationRevision:
              prep.convRev || req.expectedConversationRevision,
            messagePrepared: true,
            messageSubmitted: true,
            messageObserved: false,
            verified: false,
            deliveryStatus: "uncertain",
            observedDetail: `Conversation switched to '${poll.chatName || poll.cid}' after dispatch; automatic retry disabled.`,
            errorCode: "CONVERSATION_CHANGED",
            errorMessage:
              "Active conversation changed after Send dispatch; delivery outcome uncertain.",
          };
        }
        if (poll?.status === "uncertain_error") {
          return {
            session: page.session,
            ok: false,
            uncertain: true,
            origin: curOrigin,
            docRevision,
            verifiedChatId: req.verifiedChatId,
            verifiedRecipientName: req.verifiedRecipientName,
            conversationRevision:
              prep.convRev || req.expectedConversationRevision,
            messagePrepared: true,
            messageSubmitted: true,
            messageObserved: false,
            verified: false,
            deliveryStatus: "uncertain",
            observedDetail:
              poll.detail ||
              "Network or client error reported after send dispatch; automatic retry disabled.",
            errorCode: "UNCERTAIN_SEND_OUTCOME",
            errorMessage:
              "Submission failed or timed out after dispatch; outcome is uncertain.",
          };
        }
        if (poll?.status === "observed") {
          return {
            session: page.session,
            ok: true,
            uncertain: false,
            origin: curOrigin,
            docRevision,
            verifiedChatId: req.verifiedChatId,
            verifiedRecipientName: req.verifiedRecipientName,
            conversationRevision: `${docRevision}:${req.verifiedChatId}:out:${poll.count ?? preOutCount + 1}`,
            messagePrepared: true,
            messageSubmitted: true,
            messageObserved: true,
            verified: true,
            deliveryStatus: poll.delivery || "not_exposed",
            observedDetail: `Outgoing message observed in ${req.verifiedRecipientName}'s chat.`,
          };
        }
        await new Promise((r) => setTimeout(r, 90));
      }

      return {
        session: page.session,
        ok: false,
        uncertain: true,
        origin: curOrigin,
        docRevision,
        verifiedChatId: req.verifiedChatId,
        verifiedRecipientName: req.verifiedRecipientName,
        conversationRevision: prep.convRev || req.expectedConversationRevision,
        messagePrepared: true,
        messageSubmitted: true,
        messageObserved: false,
        verified: false,
        deliveryStatus: "uncertain",
        observedDetail:
          "Timed out waiting for outgoing message confirmation in conversation; automatic retry disabled.",
        errorCode: "UNCERTAIN_SEND_OUTCOME",
        errorMessage:
          "Message was submitted, but outgoing appearance could not be confirmed within timeout.",
      };
    },
  };
}
