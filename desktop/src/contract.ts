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
  | "QUEUED"
  | "ROUTING"
  | "PLANNING"
  | "VALIDATING"
  | "AWAITING_APPROVAL"
  | "WAITING_FOR_USER"
  | "EXECUTING"
  | "RUNNING"
  | "VERIFYING"
  | "PAUSED"
  | "COMPLETED"
  | "INTERRUPTED"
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
export type MessageDispatchStage =
  | "PREPARED"
  | "AWAITING_APPROVAL"
  | "AUTHORIZED"
  | "DISPATCHING"
  | "VERIFYING"
  | "SENT"
  | "REJECTED"
  | "CANCELLED"
  | "FAILED"
  | "UNCERTAIN";
export interface MessageProposalSnapshot {
  proposal_id: string;
  command_id: string;
  session_id: string;
  authorized_tab_id: string;
  origin: string;
  environment_mode: "live_whatsapp" | "local_acceptance_fixture";
  verified_recipient_name: string;
  verified_chat_id: string;
  recipient_kind: "individual";
  exact_message_text: string;
  replace_draft: boolean;
  document_revision: number;
  conversation_revision: string;
  emergency_generation: number;
  created_at: string;
  expires_at: string;
  single_use: true;
  binding_digest: string;
  status: "pending" | "approved" | "rejected" | "expired" | "consumed";
}
export type MemoryCategory =
  "preference" | "instruction" | "site_alias" | "fact" | "correction";
export type MemorySource =
  | "explicit_user_command"
  | "voice_command"
  | "ui_memory_center"
  | "imported_future_inferred";
export interface MemoryConsentSnapshot {
  explicit_memory_enabled: boolean;
  paused: boolean;
  behavioral_observation_enabled: boolean;
  routine_learning_enabled: boolean;
  proactive_suggestions_enabled: boolean;
  retention_days: number;
  consent_generation: number;
  updated_at: string;
  disclosure: string;
}
export interface MemoryRecordSnapshot {
  memory_id: string;
  category: MemoryCategory;
  key: string;
  summary: string;
  value: string;
  metadata: Record<string, unknown>;
  source: MemorySource;
  confirmed: boolean;
  confidence: number;
  provenance: string;
  retention_days: number;
  revision: number;
  active: boolean;
  status: "active" | "inactive" | "expired" | "deleted";
  created_at: string;
  updated_at: string;
  expires_at?: string | null;
}
export interface MemoryProposalSnapshot {
  proposal_id: string;
  command_id: string;
  session_id: string;
  operation: "create" | "update" | "delete" | "clear";
  memory_id: string;
  category: MemoryCategory;
  key: string;
  summary: string;
  value: string;
  metadata: Record<string, unknown>;
  expected_revision?: number | null;
  consent_generation: number;
  source: MemorySource;
  provenance: string;
  conflict_detected: boolean;
  conflicting_summary?: string | null;
  created_at: string;
  expires_at: string;
  single_use: true;
  binding_digest: string;
  status: "pending" | "approved" | "rejected" | "expired" | "consumed";
}
export interface MemoryContextUsedItem {
  memory_id: string;
  category: string;
  provenance: string;
  summary: string;
}
export interface MemoryExportPayload {
  exported_at: string;
  encrypted: false;
  disclosure: string;
  count: number;
  records: MemoryRecordSnapshot[];
}
export interface WhatsAppSettingsSnapshot {
  enabled: boolean;
  allow_local_fixture?: boolean;
  max_message_chars?: number;
  approval_ttl_ms?: number;
  send_verify_timeout_ms?: number;
  default_background?: boolean;
  adapter_version?: string;
  supported_origins?: string[];
  session_readiness?: string;
  environment_mode?: string;
  open_tab_id?: string | null;
  open_environment?: string | null;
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
  task_id?: string | null;
  conversation_id?: string | null;
  state: AssistantTaskState;
  outcome_status?:
    | "pending"
    | "verified"
    | "failed"
    | "uncertain"
    | "rejected"
    | "cancelled"
    | "timed_out"
    | "interrupted";
  capability: string | null;
  intent_source?: "deterministic" | "local_model" | "explicit" | null;
  interpretation?: string | null;
  model_name?: string | null;
  model_latency_ms?: number | null;
  authorized_tab_id: string;
  execution_scope: string;
  execution_mode?: "foreground" | "background";
  priority?: number;
  workflow_id?: string | null;
  workflow_version?: string | null;
  schedule_id?: string | null;
  task_owned_tab_id?: string | null;
  emergency_generation?: number;
  paused_at_step_id?: string | null;
  completed_step_ids?: string[];
  dispatched_side_effect?: boolean;
  recoverable?: boolean;
  target_origin?: string;
  target_url?: string;
  target_title?: string;
  steps?: AssistantPlanStepResult[];
  proposal?: ActionProposalSnapshot | null;
  message_proposal?: MessageProposalSnapshot | null;
  memory_proposal?: MemoryProposalSnapshot | null;
  memory_context_used?: MemoryContextUsedItem[];
  dispatch_stage?: MessageDispatchStage | null;
  messaging_intent?: Record<string, unknown> | null;
  output?: AssistantTitleOutput | Record<string, unknown> | null;
  error?: AssistantCommandError | null;
  clarification?: string | null;
  metrics?: ExecutionMetricsSnapshot | null;
  started_at: string;
  finished_at?: string | null;
  duration_ms?: number | null;
}
export interface WorkflowSummarySnapshot {
  workflow_id: string;
  version: string;
  compatible_min_version: string;
  name: string;
  description: string;
  allowed_origins: string[];
  read_only: boolean;
  required_capabilities: string[];
  input_schema: Array<{
    name: string;
    param_type: "string" | "int" | "bool";
    required: boolean;
    default?: string | number | boolean | null;
    description?: string;
  }>;
}
export interface ScheduleSummarySnapshot {
  schedule_id: string;
  name: string;
  workflow_id: string;
  workflow_version: string;
  authorized_tab_id: string;
  allowed_origin: string;
  schedule_kind: "once" | "interval" | "daily";
  run_at?: string | null;
  interval_seconds?: number | null;
  daily_time?: string | null;
  timezone_name?: string;
  missed_run_policy: "skip" | "run_once";
  enabled: boolean;
  halted_by_emergency?: boolean;
  runtime_active_only: true;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_status?: string;
  run_count?: number;
  missed_skipped_count?: number;
  allocate_task_tab?: boolean;
  target_url?: string | null;
}
export interface TaskSubmitPayload {
  instruction?: string;
  workflow_id?: string;
  workflow_version?: string;
  inputs?: Record<string, unknown>;
  authorized_tab_id?: string;
  execution_mode?: "foreground" | "background";
  priority?: number;
  deadline_ms?: number;
  allocate_task_tab?: boolean;
  target_url?: string;
  depends_on_task_ids?: string[];
}
export interface ScheduleCreatePayload {
  name: string;
  workflow_id: string;
  authorized_tab_id?: string;
  allowed_origin: string;
  schedule_kind: "once" | "interval" | "daily";
  run_at?: string;
  interval_seconds?: number;
  daily_time?: string;
  missed_run_policy?: "skip" | "run_once";
  enabled?: boolean;
  allocate_task_tab?: boolean;
  target_url?: string;
}
export interface TaskPersistencePrefsSnapshot {
  enabled: boolean;
  retentionDays: number;
}
export interface RuntimeMetricsSnapshot {
  max_concurrent_tasks: number;
  active_tasks: number;
  active_readonly: number;
  active_ollama: number;
  queued_tasks: number;
  voice_stage: string;
  constrained: boolean;
  busy_tab_locks: number;
  process_rss_mb: number;
  emergency_generation?: number;
  scheduled_count?: number;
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
  tasks?: AssistantCommandResult[];
  workflows?: WorkflowSummarySnapshot[];
  schedules?: ScheduleSummarySnapshot[];
  runtimeMetrics?: RuntimeMetricsSnapshot | null;
  taskPrefs?: TaskPersistencePrefsSnapshot | null;
  voiceReady?: boolean;
  voiceStatus?: VoiceStatus | null;
  whatsapp?: WhatsAppSettingsSnapshot | null;
  memoryConsent?: MemoryConsentSnapshot | null;
  memoryRecords?: MemoryRecordSnapshot[];
  memoryStoredCount?: number;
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
    emergency_generation?: number;
  }>;
  resetAssistant?(): Promise<void>;
  listTasks?(): Promise<{
    tasks: AssistantCommandResult[];
    metrics: RuntimeMetricsSnapshot;
  }>;
  submitTask?(payload: TaskSubmitPayload): Promise<AssistantCommandResult>;
  pauseTask?(taskId: string): Promise<AssistantCommandResult>;
  resumeTask?(taskId: string): Promise<AssistantCommandResult>;
  cancelTask?(taskId: string): Promise<AssistantCommandResult>;
  deleteTask?(taskId: string): Promise<{ deleted: boolean }>;
  recoverTask?(taskId: string, tabId?: string): Promise<AssistantCommandResult>;
  listWorkflows?(): Promise<WorkflowSummarySnapshot[]>;
  runWorkflow?(payload: {
    workflow_id: string;
    version?: string;
    inputs?: Record<string, unknown>;
    authorized_tab_id?: string;
    execution_mode?: "foreground" | "background";
    task_owned_tab?: boolean;
    target_url?: string;
    opt_in_confirmed?: boolean;
  }): Promise<AssistantCommandResult>;
  listSchedules?(): Promise<ScheduleSummarySnapshot[]>;
  createSchedule?(
    payload: ScheduleCreatePayload,
  ): Promise<ScheduleSummarySnapshot>;
  updateSchedule?(
    scheduleId: string,
    patch: Record<string, unknown>,
  ): Promise<ScheduleSummarySnapshot>;
  deleteSchedule?(scheduleId: string): Promise<{ deleted: boolean }>;
  configureTaskPersistence?(
    enabled: boolean,
    retentionDays: number,
  ): Promise<TaskPersistencePrefsSnapshot>;
  clearTaskCheckpoints?(): Promise<void>;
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
  whatsappSettings?(): Promise<WhatsAppSettingsSnapshot | null>;
  setWhatsAppEnabled?(
    enabled: boolean,
  ): Promise<WhatsAppSettingsSnapshot | null>;
  openWhatsApp?(): Promise<{ ok: boolean; tab_id?: string }>;
  clearWhatsAppContext?(): Promise<void>;
  memoryState?(): Promise<{
    consent: MemoryConsentSnapshot;
    records: MemoryRecordSnapshot[];
    storedCount: number;
  }>;
  memoryConfigureConsent?(patch: {
    explicit_memory_enabled?: boolean;
    paused?: boolean;
    retention_days?: number;
    behavioral_observation_enabled?: boolean;
    routine_learning_enabled?: boolean;
    proactive_suggestions_enabled?: boolean;
  }): Promise<MemoryConsentSnapshot>;
  memorySearch?(
    query?: string,
    category?: MemoryCategory | "all",
  ): Promise<{
    allowed: boolean;
    blocked_reason?: string;
    items: MemoryRecordSnapshot[];
    storedCount: number;
  }>;
  memoryCreate?(input: {
    summary: string;
    value?: string;
    category: MemoryCategory;
    key?: string;
    site_url?: string;
  }): Promise<MemoryRecordSnapshot>;
  memoryUpdate?(input: {
    memory_id: string;
    expected_revision: number;
    summary?: string;
    value?: string;
    category?: MemoryCategory;
    key?: string;
    site_url?: string;
  }): Promise<MemoryRecordSnapshot>;
  memoryDelete?(memoryId: string): Promise<{ deleted: boolean }>;
  memoryClearAll?(confirmClearAll: boolean): Promise<{
    clearedCount: number;
    consent: MemoryConsentSnapshot;
  }>;
  memoryExport?(options: {
    memoryIds?: string[];
    acknowledgePlaintextExport: boolean;
  }): Promise<MemoryExportPayload & { savedPath?: string | null }>;
  state(): Promise<Snapshot>;
  listen(handler: (state: Snapshot) => void): () => void;
}
declare global {
  interface Window {
    yashna: Bridge;
  }
}
