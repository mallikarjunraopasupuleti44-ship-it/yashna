import type { StartupPrefs } from "./workspace";
export type Kind = "history" | "bookmark";
export interface Entry {
  id: number;
  kind: Kind;
  url: string;
  title: string;
  folder: string;
  time: number;
  count: number;
}
export interface Preferences {
  enabled: boolean;
  days: number;
}
export type LibraryCommand =
  | { op: "workspace-settings" | "workspace-clear" }
  | { op: "workspace-configure"; prefs: StartupPrefs }
  | { op: "list"; kind: Kind }
  | { op: "settings" }
  | { op: "configure"; enabled: boolean; days: number }
  | { op: "remove" | "open"; kind: Kind; id: number }
  | { op: "clear" }
  | { op: "current" }
  | { op: "save"; id?: number; title: string; url: string; folder: string };
