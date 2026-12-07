export type TransferState =
  "active" | "paused" | "interrupted" | "completed" | "cancelled" | "failed";
export interface DownloadRow {
  id: string;
  tabId: string;
  site: string;
  name: string;
  warning: boolean;
  state: TransferState;
  received: number;
  total: number;
  speed: number;
  eta: number | null;
  resumable: boolean;
  detail?: string;
}
export type TransferAction = "pause" | "resume" | "cancel";
export type DownloadAction = TransferAction | "open" | "reveal";
export interface DownloadsBridge {
  list(): Promise<DownloadRow[]>;
  listen(cb: (row: DownloadRow) => void): () => void;
  act(id: string, action: DownloadAction): Promise<void>;
}
