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
export type AssistantTaskState =
  | "PENDING"
  | "ROUTING"
  | "PLANNING"
  | "VALIDATING"
  | "EXECUTING"
  | "COMPLETED"
  | "FAILED"
  | "REJECTED"
  | "TIMED_OUT"
  | "CANCELLED";
export interface AssistantCommandError {
  code: string;
  message: string;
}
export interface AssistantTitleOutput {
  tab_id: string;
  title: string;
  is_blank: boolean;
  untrusted: true;
  source: "normal_browser_tab";
}
export interface AssistantPlanStepResult {
  step_id: string;
  capability: string;
  depends_on: string[];
  expected_output: string;
  state: AssistantTaskState;
  duration_ms?: number | null;
  output?: Record<string, unknown> | null;
  error?: AssistantCommandError | null;
}
export interface AssistantCommandResult {
  command_id: string;
  state: AssistantTaskState;
  capability: string | null;
  intent_source?: "deterministic" | "local_model" | "explicit" | null;
  interpretation?: string | null;
  model_name?: string | null;
  model_latency_ms?: number | null;
  authorized_tab_id: string;
  execution_scope: string;
  steps?: AssistantPlanStepResult[];
  output?: AssistantTitleOutput | Record<string, unknown> | null;
  error?: AssistantCommandError | null;
  clarification?: string | null;
  started_at: string;
  finished_at?: string | null;
  duration_ms?: number | null;
}
export interface LocalModelStatus {
  provider: string;
  enabled: boolean;
  modelName: string | null;
}
export interface Snapshot {
  tabs: TabState[];
  active: string;
  backend: string;
  assistantReady?: boolean;
  localModel?: LocalModelStatus;
  assistant?: AssistantCommandResult | null;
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
  runAssistant?(
    instruction: string,
    tabId?: string,
  ): Promise<AssistantCommandResult>;
  cancelAssistant?(commandId: string): Promise<AssistantCommandResult>;
  state(): Promise<Snapshot>;
  listen(handler: (state: Snapshot) => void): () => void;
}
declare global {
  interface Window {
    yashna: Bridge;
  }
}
