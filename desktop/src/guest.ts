import { WebContentsView } from "electron";
import type { BrowserWindow, Session, Input, Event } from "electron";
import type { TabState } from "./contract";
import { webURL } from "./policy";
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
    }
  }
  void page.setVisualZoomLevelLimits(1, 1);
  page.setWindowOpenHandler(() => ({ action: "deny" }));
  page.on("will-frame-navigate", restrict);
  page.on("will-redirect", restrict);
  page.on("before-input-event", shortcut);
  page.on("did-start-navigation", (e) => {
    if (e.isMainFrame) {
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
  page.on("did-navigate-in-page", refresh);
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
  return {
    state,
    resize,
    owns: (contents: Electron.WebContents) => !disposed && page === contents,
    readTitle(expectedSession: Session) {
      if (disposed || page.isDestroyed() || page.isCrashed())
        throw Error("Tab is unavailable");
      if (page.session !== expectedSession)
        throw Error("Browser session mismatch");
      return {
        session: page.session,
        title: page.getTitle(),
      };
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
      if (!win.isDestroyed()) win.contentView.removeChildView(view);
      if (!page.isDestroyed()) page.close({ waitForBeforeUnload: false });
    },
  };
}
