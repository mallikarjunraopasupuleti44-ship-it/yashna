import { randomUUID } from "node:crypto";
import { webURL } from "./policy.ts";
import { bookmarkURL, publicVisit } from "./history-policy.ts";

export interface Slot {
  scope: "normal";
  id: string;
  url: string;
}
export interface Layout {
  tabs: Slot[];
  active: string;
}
export interface StartupPrefs {
  enabled: boolean;
  mode: "new" | "continue" | "sites";
  sites: string[];
}
interface RecordV1 {
  version: 1;
  id: string;
  prefs: StartupPrefs;
  layout: Layout | null;
  running: boolean;
  recoveryAttempted: boolean;
}
interface Store {
  loadWorkspace(): unknown;
  writeWorkspace(value: unknown): void;
}
const uuid =
  /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/i;
function fresh(): RecordV1 {
  return {
    version: 1,
    id: randomUUID(),
    prefs: { enabled: false, mode: "new", sites: [] },
    layout: null,
    running: false,
    recoveryAttempted: false,
  };
}
export function restoreAddress(raw: unknown) {
  if (!raw) return "";
  try {
    const url = webURL(raw);
    // Sensitive capability paths are excluded even on public reference sites.
    bookmarkURL(url);
    const parsed = new URL(url);
    if (
      [...parsed.searchParams.keys()].some((k) =>
        /^(?:access_token|id_token|refresh_token|code|ticket|password|otp|signature|x-amz-signature)$/i.test(
          k,
        ),
      )
    )
      return "";
    if (
      /(?:^|[/#])(?:checkout|payment|sign-in|signin|logout|signout|authorize|magic-link)(?:[/#?]|$)/i.test(
        parsed.pathname + parsed.hash,
      )
    )
      return "";
    const clean = publicVisit(url, "");
    return clean?.url ?? "";
  } catch {
    return "";
  }
}
function preferences(raw: StartupPrefs): StartupPrefs {
  if (
    !raw ||
    typeof raw.enabled !== "boolean" ||
    !["new", "continue", "sites"].includes(raw.mode) ||
    !Array.isArray(raw.sites) ||
    raw.sites.length > 32
  )
    throw Error("Invalid startup settings");
  if (raw.mode === "continue" && !raw.enabled)
    throw Error("Enable session saving first");
  const sites = raw.sites.map((s) => {
    let value: string;
    try {
      value = webURL(s);
    } catch {
      throw Error("Invalid startup address");
    }
    if (restoreAddress(value) !== value)
      throw Error("Use a site homepage or public reference address");
    return value;
  });
  if (raw.mode === "sites" && !sites.length)
    throw Error("Enter a startup website");
  return { enabled: raw.enabled, mode: raw.mode, sites: [...new Set(sites)] };
}
function checkedLayout(layout: Layout): Layout {
  if (
    !layout ||
    !Array.isArray(layout.tabs) ||
    !layout.tabs.length ||
    layout.tabs.length > 2000
  )
    throw Error("Invalid workspace");
  const seen = new Set<string>();
  const tabs = layout.tabs.map((t) => {
    if (
      !t ||
      t.scope !== "normal" ||
      typeof t.id !== "string" ||
      !uuid.test(t.id) ||
      seen.has(t.id) ||
      typeof t.url !== "string" ||
      restoreAddress(t.url) !== t.url
    )
      throw Error("Invalid saved tab");
    seen.add(t.id);
    return { id: t.id, url: t.url, scope: "normal" as const };
  });
  if (!seen.has(layout.active)) throw Error("Invalid tab selection");
  return { tabs, active: layout.active };
}
function read(store: Store): RecordV1 {
  const r = store.loadWorkspace() as RecordV1 | null;
  if (!r) return fresh();
  if (
    r.version !== 1 ||
    typeof r.id !== "string" ||
    !uuid.test(r.id) ||
    typeof r.running !== "boolean" ||
    typeof r.recoveryAttempted !== "boolean"
  )
    throw Error("Invalid workspace version");
  const prefs = preferences(r.prefs);
  return {
    version: 1,
    id: r.id,
    prefs,
    layout: prefs.enabled && r.layout ? checkedLayout(r.layout) : null,
    running: r.running,
    recoveryAttempted: r.recoveryAttempted,
  };
}
export class Workspace {
  private store: Store;
  private data: RecordV1;
  private generation = 0;
  constructor(store: Store) {
    this.store = store;
    this.data = read(store);
  }
  get enabled() {
    return this.data.prefs.enabled;
  }
  get settings() {
    return structuredClone(this.data.prefs);
  }
  get id() {
    return this.data.id;
  }
  private commit(next: RecordV1) {
    this.store.writeWorkspace(next);
    this.data = next;
    this.generation++;
  }
  // The approval callback belongs to the trusted caller. A grant is single-use
  // and expires when the saved workspace or its preferences change.
  grant(id: string, approved: (id: string) => boolean) {
    const revision = this.generation;
    if (
      id !== this.id ||
      !this.data.prefs.enabled ||
      !this.data.layout ||
      !approved(id)
    )
      throw Error("Restore not authorized");
    let used = false;
    return () => {
      if (used || revision !== this.generation)
        throw Error("Restore grant expired");
      used = true;
      return checkedLayout(this.data.layout!);
    };
  }
  start(restoreAfterCrash: () => boolean): Layout | null {
    const d = this.data,
      crash = d.running,
      p = d.prefs;
    const eligible =
      p.enabled &&
      !!d.layout &&
      (crash ? !d.recoveryAttempted : p.mode === "continue");
    let result: Layout | null = null;
    if (eligible && (!crash || restoreAfterCrash()))
      result = this.grant(d.id, () => true)();
    if (!crash && !result && p.mode === "sites") {
      const tabs = p.sites.map((url) => ({
        id: randomUUID(),
        url,
        scope: "normal" as const,
      }));
      result = { tabs, active: tabs[0].id };
    }
    // Commit BEFORE loading a page. A second crash during recovery starts blank.
    this.commit({
      ...d,
      running: true,
      recoveryAttempted: crash && !!result,
      layout: p.enabled ? result : null,
    });
    return result;
  }
  configure(p: StartupPrefs) {
    const prefs = preferences(p);
    this.commit({
      ...this.data,
      prefs,
      layout: prefs.enabled ? this.data.layout : null,
    });
  }
  static reset(store: Store) {
    const data = fresh();
    data.running = true;
    store.writeWorkspace(data);
    return new Workspace(store);
  }
  clear() {
    this.commit({ ...fresh(), running: true });
  }
  save(layout: Layout | null, clean = false) {
    const next =
      this.data.prefs.enabled && layout ? checkedLayout(layout) : null;
    if (!clean && JSON.stringify(next) === JSON.stringify(this.data.layout))
      return;
    this.commit({
      ...this.data,
      layout: next,
      running: !clean,
      recoveryAttempted: clean ? false : this.data.recoveryAttempted,
    });
  }
}
