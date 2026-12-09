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
  | "UNCERTAIN"
  | "FAILED"
  | "REJECTED"
  | "TIMED_OUT"
  | "CANCELLED";
export interface AssistantCommandError {
  code: string;
  message: string;
}
export interface ActionVerificationSnapshot {
  method: string;
  preconditions_met: boolean;
  postconditions_met: boolean;
  verified: boolean;
  uncertain: boolean;
  detail: string;
  verify_latency_ms: number;
}
export interface ExecutionMetricsSnapshot {
  inspect_latency_ms: number;
  resolution_latency_ms: number;
  planning_latency_ms: number;
  execution_latency_ms: number;
  verification_latency_ms: number;
  total_latency_ms: number;
}
export interface ApprovedActionStepSnapshot {
  step_id: string;
  action_id: string;
  capability: string;
  action_label: string;
  target_element_id?: string | null;
  target_origin?: string;
  expected_doc_revision?: number;
  parameters: Record<string, unknown>;
  expected_effect: string;
  verification_method?: string;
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
  action_id?: string;
  capability: string;
  depends_on: string[];
  target_element_id?: string | null;
  target_origin?: string;
  expected_doc_revision?: number;
  preconditions?: string[];
  expected_postconditions?: string[];
  verification_method?: string;
  expected_output: string;
  requires_approval?: boolean;
  state: AssistantTaskState;
  outcome_status?: "pending" | "verified" | "failed" | "uncertain";
  verification?: ActionVerificationSnapshot | null;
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
  approved_steps?: ApprovedActionStepSnapshot[];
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
  outcome_status?:
    | "pending"
    | "verified"
    | "failed"
    | "uncertain"
    | "rejected"
    | "cancelled"
    | "timed_out";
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
  metrics?: ExecutionMetricsSnapshot | null;
  started_at: string;
  finished_at?: string | null;
  duration_ms?: number | null;
}
export interface LocalModelStatus {
  provider: string;
  enabled: boolean;
  modelName: string | null;
}
export interface VoiceOption {
  id: string;
  label: string;
  engine: string;
  gender: string;
  language: string;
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
  wake_word_enabled?: boolean;
  wake_word_engine?: string;
  wake_word_phrase?: string;
  wake_word_cached?: boolean;
  wake_word_active?: boolean;
  tts_enabled?: boolean;
  tts_engine?: string;
  tts_voice?: string;
  tts_available_voices?: VoiceOption[];
  tts_rate?: number;
  tts_volume?: number;
  tts_muted?: boolean;
  speaking?: boolean;
}
export interface VoiceSettingsUpdatePayload {
  wake_word_enabled?: boolean;
  tts_voice?: string;
  tts_rate?: number;
  tts_volume?: number;
  tts_muted?: boolean;
}
export interface WakeChunkPayload {
  audio_base64: string;
  format: "pcm_f32le" | "pcm_s16le";
  sample_rate: number;
  channels: number;
  session_key?: string;
  force_listening?: boolean;
  reset_before?: boolean;
}
export interface WakeChunkResult {
  ok: boolean;
  detected: boolean;
  suppressed_echo: boolean;
  vad_speech: boolean;
  vad_probability: number;
  utterance_state:
    | "standby"
    | "wake_detected"
    | "listening"
    | "utterance_complete"
    | "utterance_timeout"
    | "suppressed";
  utterance_audio_base64?: string | null;
  utterance_duration_ms: number;
  eval_ms: number;
  error_code?: string | null;
  error_message?: string | null;
  persisted_audio?: false;
}
export interface TtsSynthesizePayload {
  text: string;
  voice?: string;
  rate?: number;
  volume?: number;
  request_id?: string;
}
export interface TtsSynthesizeResult {
  ok: boolean;
  request_id: string;
  audio_base64: string;
  format: "wav";
  sample_rate: number;
  duration_ms: number;
  ttfa_ms: number;
  synthesis_ms: number;
  voice_id: string;
  engine: string;
  error_code?: string | null;
  error_message?: string | null;
  persisted_audio?: false;
}
export interface SpokenTextResult {
  command_id: string;
  state: string;
  spoken_text: string;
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
  emergencyStopAssistant?(): Promise<{
    stopped_command_ids: string[];
    uncertain_command_ids: string[];
  }>;
  resetAssistant?(): Promise<void>;
  voiceStatus?(): Promise<VoiceStatus | null>;
  updateVoiceSettings?(
    update: VoiceSettingsUpdatePayload,
  ): Promise<VoiceStatus | null>;
  armVoiceMic?(arm: boolean, continuous?: boolean): Promise<boolean>;
  transcribeVoice?(
    payload: VoiceAudioPayload,
    tabId?: string,
  ): Promise<VoiceTranscriptionResult>;
  cancelVoice?(requestId?: string): Promise<void>;
  sendWakeChunk?(payload: WakeChunkPayload): Promise<WakeChunkResult>;
  resetWakeListening?(): Promise<void>;
  synthesizeSpeech?(
    payload: TtsSynthesizePayload,
  ): Promise<TtsSynthesizeResult>;
  cancelSpeech?(requestId?: string): Promise<void>;
  reportSpeechPlayback?(
    speaking: boolean,
    tailCooldownMs?: number,
  ): Promise<void>;
  getSpokenText?(commandId: string): Promise<SpokenTextResult>;
  state(): Promise<Snapshot>;
  listen(handler: (state: Snapshot) => void): () => void;
}
declare global {
  interface Window {
    yashna: Bridge;
  }
}
