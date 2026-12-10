import { randomUUID } from "node:crypto";
import type { Layout } from "./workspace";
import type { TabState } from "./contract";
interface Tab {
  state: TabState;
  show(visible: boolean): void;
  prepareBackground?(): void;
  dispose(): void;
}
export class TabManager<T extends Tab> {
  private ordered: T[] = [];
  active = "";
  private stopped = false;
  private readonly factory: (id: string, initial?: string) => T;
  private readonly changed: () => void;
  private readonly empty: () => void;
  constructor(
    factory: (id: string, initial?: string) => T,
    changed: () => void,
    empty: () => void = () => this.create(),
  ) {
    this.empty = empty;
    this.factory = factory;
    this.changed = changed;
  }
  states() {
    return this.ordered.map((tab) => ({ ...tab.state }));
  }
  has(id: unknown): boolean {
    return this.ordered.some((item) => item.state.id === id);
  }
  get(id: unknown) {
    const tab = this.ordered.find((item) => item.state.id === id);
    if (!tab) throw Error("Tab no longer exists");
    return tab;
  }
  create(): string {
    if (this.stopped) throw Error("Window is closing");
    const tab = this.factory(randomUUID());
    this.ordered.push(tab);
    this.select(tab.state.id);
    return tab.state.id;
  }
  createBackground(initial?: string, explicitId?: string): string {
    if (this.stopped) throw Error("Window is closing");
    const id = explicitId && !this.has(explicitId) ? explicitId : randomUUID();
    const tab = this.factory(id, initial);
    this.ordered.push(tab);
    tab.prepareBackground?.();
    tab.show(false);
    this.changed();
    return tab.state.id;
  }
  restore(layout: Layout) {
    if (this.stopped || this.ordered.length)
      throw Error("Restore requires an empty window");
    for (const tab of layout.tabs)
      this.ordered.push(this.factory(tab.id, tab.url));
    this.select(layout.active);
  }
  select(id: unknown) {
    const next = this.get(id);
    if (this.active && this.active !== id) this.get(this.active).show(false);
    this.active = next.state.id;
    next.show(true);
    this.changed();
  }
  cycle() {
    const index = this.ordered.indexOf(this.get(this.active));
    this.select(this.ordered[(index + 1) % this.ordered.length].state.id);
  }
  move(id: unknown, offset: -1 | 1) {
    const tab = this.get(id),
      index = this.ordered.indexOf(tab),
      target = index + offset;
    if (target < 0 || target >= this.ordered.length) return;
    this.ordered.splice(index, 1);
    this.ordered.splice(target, 0, tab);
    this.changed();
  }
  close(id: unknown) {
    const tab = this.get(id),
      index = this.ordered.indexOf(tab);
    this.ordered.splice(index, 1);
    const wasActive = this.active === id;
    if (wasActive) this.active = "";
    tab.dispose();
    if (!this.ordered.length) this.empty();
    else if (wasActive)
      this.select(
        this.ordered[Math.min(index, this.ordered.length - 1)].state.id,
      );
    else this.changed();
  }
  dispose() {
    this.stopped = true;
    this.active = "";
    for (const tab of this.ordered.splice(0)) tab.dispose();
  }
}
