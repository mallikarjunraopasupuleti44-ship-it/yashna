export type Action = "back" | "forward" | "reload";
export interface TabState {
  id: string;
  title: string;
  url: string;
  loading: boolean;
  back: boolean;
  forward: boolean;
  error: string;
}
export interface Snapshot {
  tabs: TabState[];
  active: string;
  backend: string;
  storageProblem?: boolean;
  workspaceIssue?: boolean;
}
export type TabCommand = "create" | "close" | "select" | "left" | "right";
export interface Bridge {
  showDownloads(): Promise<void>;
  openPrivate(): Promise<void>;
  showLibrary(): Promise<void>;
  tab(command: TabCommand, id?: string): Promise<void>;
  navigate(id: string, url: string): Promise<void>;
  action(id: string, name: Action): Promise<void>;
  state(): Promise<Snapshot>;
  listen(handler: (state: Snapshot) => void): () => void;
}
declare global {
  interface Window {
    yashna: Bridge;
  }
}
