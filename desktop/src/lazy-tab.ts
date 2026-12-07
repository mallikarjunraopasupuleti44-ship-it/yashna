import type { TabState } from "./contract";
import { restoreAddress } from "./workspace.ts";
interface LiveTab {
  state: TabState;
  resize(): void;
  owns(contents: unknown): boolean;
  show(visible: boolean): void;
  navigate(url: unknown): Promise<void>;
  action(name: unknown): void;
  dispose(): void;
}
// Only the normal-profile factory supplies the persistence capability.
export function lazyTab(
  id: string,
  initial: string,
  normal: boolean,
  create: () => LiveTab,
) {
  let live: LiveTab | undefined,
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
