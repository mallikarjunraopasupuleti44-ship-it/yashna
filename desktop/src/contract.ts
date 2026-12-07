export type Action = "back" | "forward" | "reload";
export interface Snapshot {
  url: string;
  back: boolean;
  forward: boolean;
  error: string;
  backend: string;
}
export interface Bridge {
  navigate(url: string): Promise<void>;
  action(name: Action): Promise<void>;
  state(): Promise<Snapshot>;
  listen(handler: (state: Snapshot) => void): () => void;
}
declare global {
  interface Window {
    yashna: Bridge;
  }
}
