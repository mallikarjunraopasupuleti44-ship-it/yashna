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
    show(visible: boolean) {
      if (visible) resize();
      view.setVisible(visible);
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
  };
}
