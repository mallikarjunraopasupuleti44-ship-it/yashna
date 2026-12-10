import { DatabaseSync } from "node:sqlite";
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import type { KeyProtector } from "./repository.ts";
import { sanitizeHttpUrl, sanitizeUntrustedTitle } from "./action-broker.ts";

export interface TaskPersistencePrefs {
  enabled: boolean;
  retentionDays: number;
}

export interface PersistedTaskCheckpoint {
  checkpoint_version: 1;
  task_id: string;
  command_id: string;
  workflow_id?: string | null;
  workflow_version?: string | null;
  schedule_id?: string | null;
  title: string;
  sanitized_instruction: string;
  execution_mode: "foreground" | "background";
  execution_scope: "normal";
  authorized_tab_id: string;
  target_origin: string;
  target_url: string;
  last_known_title: string;
  state: string;
  outcome_status: string;
  completed_step_ids: string[];
  total_steps: number;
  next_step_index: number;
  paused_at_step_id?: string | null;
  step_summaries: Array<{
    step_id: string;
    capability: string;
    state: string;
    outcome_status: string;
    requires_approval?: boolean;
  }>;
  dispatched_side_effect: boolean;
  was_uncertain: boolean;
  recoverable: boolean;
  created_at: string;
  updated_at: string;
  duration_ms?: number | null;
}

export interface PersistedScheduleRecord {
  schedule_id: string;
  session_id?: string;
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
  emergency_generation?: number;
  priority?: number;
  deadline_ms?: number;
  inputs?: Record<string, unknown>;
  allocate_task_tab?: boolean;
  target_url?: string | null;
  runtime_active_only: true;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_run_slot?: string | null;
  active_task_id?: string | null;
  last_status?: string;
  run_count?: number;
  missed_skipped_count?: number;
  created_at: string;
  updated_at: string;
}

const BANNED_SECRET_KEYS = new Set([
  "password",
  "passwd",
  "otp",
  "cookie",
  "cookies",
  "token",
  "approval_token",
  "binding_digest",
  "audio_base64",
  "pcm_base64",
  "raw_audio",
  "secret",
  "auth",
  "authorization",
  "credit_card",
  "cvv",
  "headers",
  "exact_message_text",
  "message_text",
  "verified_chat_id",
  "verified_recipient_name",
  "phone_number",
  "phone",
  "message_proposal",
  "messaging_intent",
  "contact_list",
  "contacts",
  "draft_text",
]);

function assertNoBannedKeys(value: unknown, depth = 0): void {
  if (depth > 8 || value === null || typeof value !== "object") return;
  if (Array.isArray(value)) {
    for (const item of value) assertNoBannedKeys(item, depth + 1);
    return;
  }
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (BANNED_SECRET_KEYS.has(k.toLowerCase())) {
      throw Error(`Disallowed secret or private key '${k}' in task store`);
    }
    assertNoBannedKeys(v, depth + 1);
  }
}

export function validateCheckpointPayload(
  raw: unknown,
): PersistedTaskCheckpoint {
  if (!raw || typeof raw !== "object") throw Error("Invalid checkpoint object");
  assertNoBannedKeys(raw);
  const obj = raw as Record<string, unknown>;
  if (obj.checkpoint_version !== 1)
    throw Error("Unsupported checkpoint schema version");
  if (obj.execution_scope !== "normal")
    throw Error("Only normal browsing checkpoints may be persisted");
  if (typeof obj.task_id !== "string" || !obj.task_id.trim())
    throw Error("Missing task_id");
  if (typeof obj.command_id !== "string" || !obj.command_id.trim())
    throw Error("Missing command_id");
  if (
    typeof obj.authorized_tab_id !== "string" ||
    !obj.authorized_tab_id.trim()
  )
    throw Error("Missing authorized_tab_id");

  let safeUrl = "";
  if (typeof obj.target_url === "string" && obj.target_url.trim()) {
    try {
      safeUrl = sanitizeHttpUrl(obj.target_url, true).sanitizedUrl;
    } catch {
      safeUrl = "";
    }
  }
  let safeOrigin = "";
  if (typeof obj.target_origin === "string" && obj.target_origin.trim()) {
    try {
      safeOrigin = sanitizeHttpUrl(obj.target_origin, true).origin;
    } catch {
      safeOrigin = "";
    }
  } else if (safeUrl) {
    safeOrigin = safeUrl.split("/").slice(0, 3).join("/");
  }

  const completed = Array.isArray(obj.completed_step_ids)
    ? obj.completed_step_ids
        .filter((s): s is string => typeof s === "string")
        .slice(0, 12)
    : [];

  const summaries = Array.isArray(obj.step_summaries)
    ? obj.step_summaries
        .filter((s): s is Record<string, unknown> =>
          Boolean(s && typeof s === "object"),
        )
        .slice(0, 12)
        .map((s) => ({
          step_id: sanitizeUntrustedTitle(String(s.step_id || ""), 32),
          capability: sanitizeUntrustedTitle(String(s.capability || ""), 64),
          state: sanitizeUntrustedTitle(String(s.state || ""), 32),
          outcome_status: sanitizeUntrustedTitle(
            String(s.outcome_status || ""),
            32,
          ),
          requires_approval: Boolean(s.requires_approval),
        }))
    : [];

  const dispatched = Boolean(obj.dispatched_side_effect);
  const wasUncertain =
    Boolean(obj.was_uncertain) || obj.state === "UNCERTAIN" || dispatched;

  return {
    checkpoint_version: 1,
    task_id: sanitizeUntrustedTitle(obj.task_id, 128),
    command_id: sanitizeUntrustedTitle(obj.command_id, 128),
    workflow_id:
      typeof obj.workflow_id === "string"
        ? sanitizeUntrustedTitle(obj.workflow_id, 96)
        : null,
    workflow_version:
      typeof obj.workflow_version === "string"
        ? sanitizeUntrustedTitle(obj.workflow_version, 24)
        : null,
    schedule_id:
      typeof obj.schedule_id === "string"
        ? sanitizeUntrustedTitle(obj.schedule_id, 96)
        : null,
    title: sanitizeUntrustedTitle(String(obj.title || "Task"), 120),
    sanitized_instruction: sanitizeUntrustedTitle(
      String(obj.sanitized_instruction || ""),
      256,
    ),
    execution_mode:
      obj.execution_mode === "foreground" ? "foreground" : "background",
    execution_scope: "normal",
    authorized_tab_id: sanitizeUntrustedTitle(obj.authorized_tab_id, 128),
    target_origin: safeOrigin,
    target_url: safeUrl,
    last_known_title: sanitizeUntrustedTitle(
      String(obj.last_known_title || ""),
      160,
    ),
    state: sanitizeUntrustedTitle(String(obj.state || "INTERRUPTED"), 32),
    outcome_status: sanitizeUntrustedTitle(
      String(obj.outcome_status || "interrupted"),
      32,
    ),
    completed_step_ids: completed,
    total_steps: Number.isFinite(Number(obj.total_steps))
      ? Math.max(0, Math.min(24, Number(obj.total_steps)))
      : 0,
    next_step_index: Number.isFinite(Number(obj.next_step_index))
      ? Math.max(0, Math.min(24, Number(obj.next_step_index)))
      : completed.length,
    paused_at_step_id:
      typeof obj.paused_at_step_id === "string"
        ? sanitizeUntrustedTitle(obj.paused_at_step_id, 32)
        : null,
    step_summaries: summaries,
    dispatched_side_effect: dispatched,
    was_uncertain: wasUncertain,
    recoverable: Boolean(obj.recoverable) && !wasUncertain,
    created_at: sanitizeUntrustedTitle(String(obj.created_at || ""), 64),
    updated_at: sanitizeUntrustedTitle(String(obj.updated_at || ""), 64),
    duration_ms:
      typeof obj.duration_ms === "number" && Number.isFinite(obj.duration_ms)
        ? Math.max(0, obj.duration_ms)
        : null,
  };
}

export function classifyCheckpointOnRestart(
  cp: PersistedTaskCheckpoint,
): PersistedTaskCheckpoint {
  const nonTerminalStates = new Set([
    "PENDING",
    "QUEUED",
    "ROUTING",
    "PLANNING",
    "VALIDATING",
    "AWAITING_APPROVAL",
    "WAITING_FOR_USER",
    "EXECUTING",
    "RUNNING",
    "VERIFYING",
    "PAUSED",
  ]);
  const isExternalMessage = cp.step_summaries.some(
    (s) => s.capability === "whatsapp.send_message",
  );
  if (
    cp.dispatched_side_effect ||
    cp.was_uncertain ||
    cp.state === "UNCERTAIN"
  ) {
    return {
      ...cp,
      state: "UNCERTAIN",
      outcome_status: "uncertain",
      was_uncertain: true,
      recoverable: false,
    };
  }
  if (isExternalMessage) {
    return {
      ...cp,
      state: nonTerminalStates.has(cp.state) ? "INTERRUPTED" : cp.state,
      outcome_status: nonTerminalStates.has(cp.state)
        ? "interrupted"
        : cp.outcome_status,
      recoverable: false,
    };
  }
  if (nonTerminalStates.has(cp.state) || cp.state === "INTERRUPTED") {
    return {
      ...cp,
      state: "INTERRUPTED",
      outcome_status: "interrupted",
      recoverable: true,
    };
  }
  return { ...cp, recoverable: false };
}

export function validateSchedulePayload(raw: unknown): PersistedScheduleRecord {
  if (!raw || typeof raw !== "object") throw Error("Invalid schedule object");
  assertNoBannedKeys(raw);
  const obj = raw as Record<string, unknown>;
  if (typeof obj.schedule_id !== "string" || !obj.schedule_id.trim())
    throw Error("Missing schedule_id");
  const origin = String(obj.allowed_origin || "")
    .trim()
    .toLowerCase();
  if (
    !origin.startsWith("http://127.0.0.1") &&
    !origin.startsWith("http://localhost")
  ) {
    throw Error(
      "Scheduled persistence is restricted to local acceptance origins",
    );
  }
  return {
    ...(obj as unknown as PersistedScheduleRecord),
    runtime_active_only: true,
  };
}

const taskMigrations = [
  `CREATE TABLE task_vault(key BLOB NOT NULL);
   CREATE TABLE task_prefs(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL,retention_days INTEGER NOT NULL);
   INSERT INTO task_prefs VALUES(1,0,7);
   CREATE TABLE task_checkpoints(task_id TEXT PRIMARY KEY,state TEXT NOT NULL,updated_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,payload BLOB NOT NULL);
   CREATE TABLE task_schedules(schedule_id TEXT PRIMARY KEY,updated_at INTEGER NOT NULL,payload BLOB NOT NULL);`,
];

export class TaskStoreRepository {
  private db: DatabaseSync;
  private key: Buffer;

  constructor(path: string, protector: KeyProtector) {
    this.db = new DatabaseSync(path);
    try {
      this.db.exec(
        "PRAGMA busy_timeout=5000; PRAGMA journal_mode=WAL; PRAGMA secure_delete=ON",
      );
      this.key = this.transaction(() => {
        const version = Number(
          this.db.prepare("PRAGMA user_version").get()!.user_version,
        );
        if (version > taskMigrations.length)
          throw Error("Unsupported task store database version");
        for (let n = version; n < taskMigrations.length; n++)
          this.db.exec(taskMigrations[n] + "; PRAGMA user_version=" + (n + 1));
        const row = this.db.prepare("SELECT key FROM task_vault").get();
        if (row) {
          const key = Buffer.from(
            protector.unwrap(Buffer.from(row.key as Uint8Array)),
            "base64",
          );
          if (key.length !== 32) throw Error("Invalid task storage key");
          return key;
        }
        const key = randomBytes(32);
        this.db
          .prepare("INSERT INTO task_vault VALUES(?)")
          .run(protector.wrap(key.toString("base64")));
        return key;
      });
      this.pruneTaskCheckpoints();
    } catch (e) {
      this.db.close();
      throw e;
    }
  }

  private transaction<T>(work: () => T): T {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const result = work();
      this.db.exec("COMMIT");
      return result;
    } catch (e) {
      this.db.exec("ROLLBACK");
      throw e;
    }
  }

  private seal(aad: Buffer, value: unknown): Buffer {
    const iv = randomBytes(12);
    const cipher = createCipheriv("aes-256-gcm", this.key, iv);
    cipher.setAAD(aad);
    const body = cipher.update(JSON.stringify(value), "utf8");
    const tail = cipher.final();
    return Buffer.concat([iv, cipher.getAuthTag(), body, tail]);
  }

  private unseal(aad: Buffer, b: Buffer): unknown {
    if (b.length < 28) throw Error("Corrupted task record");
    const decipher = createDecipheriv(
      "aes-256-gcm",
      this.key,
      b.subarray(0, 12),
    );
    decipher.setAAD(aad);
    decipher.setAuthTag(b.subarray(12, 28));
    return JSON.parse(
      Buffer.concat([
        decipher.update(b.subarray(28)),
        decipher.final(),
      ]).toString("utf8"),
    );
  }

  taskPrefs(): TaskPersistencePrefs {
    const row = this.db
      .prepare("SELECT enabled,retention_days FROM task_prefs WHERE id=1")
      .get();
    return {
      enabled: Boolean(row?.enabled),
      retentionDays: Number(row?.retention_days ?? 7),
    };
  }

  configureTaskPersistence(
    enabled: unknown,
    retentionDays: unknown,
  ): TaskPersistencePrefs {
    if (typeof enabled !== "boolean") throw Error("Invalid opt-in toggle");
    const days = Number(retentionDays);
    if (!Number.isInteger(days) || days < 1 || days > 90)
      throw Error("Retention window must be 1 to 90 days");
    return this.transaction(() => {
      this.db
        .prepare("UPDATE task_prefs SET enabled=?,retention_days=? WHERE id=1")
        .run(enabled ? 1 : 0, days);
      if (!enabled) {
        this.db.exec("DELETE FROM task_checkpoints");
        this.db.exec("DELETE FROM task_schedules");
      } else {
        this.pruneTaskCheckpoints();
      }
      return this.taskPrefs();
    });
  }

  saveTaskCheckpoint(
    raw: unknown,
    now = Date.now(),
  ): PersistedTaskCheckpoint | null {
    const prefs = this.taskPrefs();
    if (!prefs.enabled) return null;
    const cp = validateCheckpointPayload(raw);
    const expiresAt = now + prefs.retentionDays * 86400000;
    const blob = this.seal(Buffer.from(`task-checkpoint-v1:${cp.task_id}`), cp);
    this.transaction(() => {
      this.db
        .prepare(
          "INSERT INTO task_checkpoints(task_id,state,updated_at,expires_at,payload) VALUES(?,?,?,?,?) " +
            "ON CONFLICT(task_id) DO UPDATE SET state=excluded.state,updated_at=excluded.updated_at,expires_at=excluded.expires_at,payload=excluded.payload",
        )
        .run(cp.task_id, cp.state, now, expiresAt, blob);
      this.pruneTaskCheckpoints(now);
    });
    return cp;
  }

  listTaskCheckpoints(
    now = Date.now(),
    forRecovery = false,
  ): PersistedTaskCheckpoint[] {
    if (!this.taskPrefs().enabled) return [];
    const rows = this.db
      .prepare(
        "SELECT task_id,payload,expires_at FROM task_checkpoints WHERE expires_at > ? ORDER BY updated_at DESC LIMIT 100",
      )
      .all(now);
    const out: PersistedTaskCheckpoint[] = [];
    for (const r of rows) {
      try {
        const raw = this.unseal(
          Buffer.from(`task-checkpoint-v1:${String(r.task_id)}`),
          Buffer.from(r.payload as Uint8Array),
        );
        const cp = validateCheckpointPayload(raw);
        out.push(forRecovery ? classifyCheckpointOnRestart(cp) : cp);
      } catch {
        /* Reject corrupt, tampered, or incompatible checkpoint rows fail-closed. */
      }
    }
    return out;
  }

  deleteTaskCheckpoint(taskId: unknown): boolean {
    if (typeof taskId !== "string" || !taskId.trim()) return false;
    const res = this.db
      .prepare("DELETE FROM task_checkpoints WHERE task_id=?")
      .run(taskId.trim());
    return Number(res.changes ?? 0) > 0;
  }

  clearTaskCheckpoints(): void {
    this.db.exec("DELETE FROM task_checkpoints");
  }

  pruneTaskCheckpoints(now = Date.now()): void {
    this.db
      .prepare("DELETE FROM task_checkpoints WHERE expires_at <= ?")
      .run(now);
    const rows = this.db
      .prepare(
        "SELECT task_id FROM task_checkpoints ORDER BY updated_at DESC LIMIT -1 OFFSET 100",
      )
      .all();
    for (const r of rows) {
      this.db
        .prepare("DELETE FROM task_checkpoints WHERE task_id=?")
        .run(String(r.task_id));
    }
  }

  saveTaskSchedule(
    raw: unknown,
    now = Date.now(),
  ): PersistedScheduleRecord | null {
    if (!this.taskPrefs().enabled) return null;
    const sched = validateSchedulePayload(raw);
    const blob = this.seal(
      Buffer.from(`task-schedule-v1:${sched.schedule_id}`),
      sched,
    );
    this.db
      .prepare(
        "INSERT INTO task_schedules(schedule_id,updated_at,payload) VALUES(?,?,?) " +
          "ON CONFLICT(schedule_id) DO UPDATE SET updated_at=excluded.updated_at,payload=excluded.payload",
      )
      .run(sched.schedule_id, now, blob);
    return sched;
  }

  listTaskSchedules(): PersistedScheduleRecord[] {
    if (!this.taskPrefs().enabled) return [];
    const rows = this.db
      .prepare(
        "SELECT schedule_id,payload FROM task_schedules ORDER BY updated_at DESC LIMIT 50",
      )
      .all();
    const out: PersistedScheduleRecord[] = [];
    for (const r of rows) {
      try {
        const raw = this.unseal(
          Buffer.from(`task-schedule-v1:${String(r.schedule_id)}`),
          Buffer.from(r.payload as Uint8Array),
        );
        out.push(validateSchedulePayload(raw));
      } catch {
        /* Reject tampered or invalid schedule rows fail-closed. */
      }
    }
    return out;
  }

  deleteTaskSchedule(scheduleId: unknown): boolean {
    if (typeof scheduleId !== "string" || !scheduleId.trim()) return false;
    const res = this.db
      .prepare("DELETE FROM task_schedules WHERE schedule_id=?")
      .run(scheduleId.trim());
    return Number(res.changes ?? 0) > 0;
  }

  close(): void {
    this.db.close();
    this.key.fill(0);
  }
}
