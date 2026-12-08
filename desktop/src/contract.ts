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
  | "AWAITING_APPROVAL"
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
  requires_approval?: boolean;
  state: AssistantTaskState;
  duration_ms?: number | null;
  output?: Record<string, unknown> | null;
  error?: AssistantCommandError | null;
}
export interface ActionProposalSnapshot {
  proposal_id: string;
  command_id: string;
  step_id: string;
  capability: string;
  action_label: string;
  target_tab_id: string;
  target_tab_title: string;
  target_scope: "normal";
  destination: string;
  destination_tab_id?: string | null;
  expected_effect: string;
  parameters: Record<string, unknown>;
  document_revision: number;
  page_url: string;
  session_id: string;
  binding_digest: string;
  created_at: string;
  expires_at: string;
  single_use: true;
  status: "pending" | "approved" | "rejected" | "expired" | "consumed";
}
export interface TabSummaryContext {
  tab_id: string;
  title: string;
  sanitized_url: string;
  is_active: boolean;
  is_blank: boolean;
  loading: boolean;
  can_go_back: boolean;
  can_go_forward: boolean;
  doc_revision: number;
}
export interface BrowserContextSnapshot {
  active_tab_id: string;
  doc_revision: number;
  back_url: string;
  back_title: string;
  forward_url: string;
  forward_title: string;
  open_tabs: TabSummaryContext[];
}
export interface AssistantCommandResult {
  command_id: string;
  conversation_id?: string | null;
  state: AssistantTaskState;
  capability: string | null;
  intent_source?: "deterministic" | "local_model" | "explicit" | null;
  interpretation?: string | null;
  model_name?: string | null;
  model_latency_ms?: number | null;
  authorized_tab_id: string;
  execution_scope: string;
  steps?: AssistantPlanStepResult[];
  proposal?: ActionProposalSnapshot | null;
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
export interface VoiceStatus {
  enabled: boolean;
  mode: "auto" | "enabled" | "disabled";
  engine: string;
  model_name: string;
  model_cached: boolean;
  download_required: boolean;
  supported_language: "en";
  compute_type: string;
  max_duration_seconds: number;
  busy?: boolean;
  last_error?: string | null;
}
export interface VoiceAudioPayload {
  audio_base64: string;
  format: "pcm_f32le" | "pcm_s16le" | "wav";
  sample_rate: number;
  channels: number;
  request_id?: string;
}
export interface VoiceTranscriptionResult {
  ok: boolean;
  request_id: string;
  transcript: string;
  language: "en";
  confidence: "high" | "low" | "none";
  uncertain: boolean;
  clarification?: string | null;
  model_name: string;
  duration_ms: number;
  audio_duration_ms: number;
  vad_duration_ms: number;
  avg_logprob?: number | null;
  no_speech_prob?: number | null;
  error_code?: string | null;
  error_message?: string | null;
  persisted_audio?: false;
}
export interface Snapshot {
  tabs: TabState[];
  active: string;
  backend: string;
  assistantReady?: boolean;
  localModel?: LocalModelStatus;
  assistant?: AssistantCommandResult | null;
  voiceReady?: boolean;
  voiceStatus?: VoiceStatus | null;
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
  approveAssistant?(
    commandId: string,
    proposalId: string,
  ): Promise<AssistantCommandResult>;
  rejectAssistant?(
    commandId: string,
    proposalId: string,
  ): Promise<AssistantCommandResult>;
  cancelAssistant?(commandId: string): Promise<AssistantCommandResult>;
  resetAssistant?(): Promise<void>;
  voiceStatus?(): Promise<VoiceStatus | null>;
  armVoiceMic?(arm: boolean): Promise<boolean>;
  transcribeVoice?(
    payload: VoiceAudioPayload,
    tabId?: string,
  ): Promise<VoiceTranscriptionResult>;
  cancelVoice?(requestId?: string): Promise<void>;
  state(): Promise<Snapshot>;
  listen(handler: (state: Snapshot) => void): () => void;
}
declare global {
  interface Window {
    yashna: Bridge;
  }
}
