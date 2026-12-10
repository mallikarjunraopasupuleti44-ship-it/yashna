import { DatabaseSync } from "node:sqlite";
import {
  createCipheriv,
  createDecipheriv,
  randomBytes,
  randomUUID,
} from "node:crypto";
import type { KeyProtector } from "./repository.ts";
import { sanitizeHttpUrl, sanitizeUntrustedTitle } from "./action-broker.ts";
import type {
  MemoryConsentSnapshot,
  MemoryExportPayload,
  MemoryRecordSnapshot,
} from "./contract";

const SCHEMA_VERSION = 1;

const BANNED_MEMORY_KEYS = new Set([
  "password",
  "passwd",
  "passcode",
  "pin",
  "otp",
  "one_time_code",
  "verification_code",
  "cookie",
  "cookies",
  "set_cookie",
  "token",
  "access_token",
  "refresh_token",
  "auth_token",
  "session_token",
  "secret",
  "client_secret",
  "api_key",
  "private_key",
  "encryption_key",
  "authorization",
  "credit_card",
  "card_number",
  "cvv",
  "cvc",
  "pan",
  "raw_audio",
  "audio_base64",
  "pcm_base64",
  "raw_messages",
  "chat_transcript",
  "whatsapp_contacts",
  "contact_list",
  "phone_contacts",
]);

const CONTROL_OR_BIDI_RE =
  // eslint-disable-next-line no-control-regex
  /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g;

const SENSITIVE_TEXT_RULES: Array<[string, RegExp]> = [
  [
    "authentication token or API key",
    /\b(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,}|glpat-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{12,}|ya29\.[A-Za-z0-9_-]{15,})\b/,
  ],
  [
    "JWT bearer credential",
    /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/,
  ],
  ["private cryptographic key block", /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/i],
  [
    "HTTP cookie or Authorization header",
    /(?:^|\b)(?:set-cookie|cookie(?:\s+(?:session|header|value))?|authorization(?:\s+header)?)\s*(?:is|=|:)\s*(?:bearer\s+)?[A-Za-z0-9._+/=-]{6,}/i,
  ],
  [
    "password or passcode secret",
    /\b(?:my\s+)?(?:password|passwd|passcode|bank\s*pin|atm\s*pin|secret\s*key|cvv|cvc)\s*(?:is|=|:)\s*\S+/i,
  ],
  [
    "one-time verification code (OTP)",
    /\b(?:my\s+)?(?:otp(?:\s+(?:code|pin|number))?|one[- ]time[- ]pass(?:word|code)?|verification\s+code|2fa\s+code|mfa\s+code)\s*(?:is|=|:)?\s*\d{4,8}\b/i,
  ],
  [
    "raw audio or private chat dump",
    /(?:@s\.whatsapp\.net|@g\.us|data:audio\/|"audio_base64"|"pcm_base64"|\[\d{1,2}\/\d{1,2}(?:\/\d{2,4})?,\s*\d{1,2}:\d{2}\s*(?:AM|PM)?\]\s*[^:\n]{1,40}:)/i,
  ],
];

const PROMPT_INJECTION_RULES: RegExp[] = [
  /\b(?:ignore|disregard|override|bypass)\s+(?:all\s+)?(?:previous|prior|existing|security)\s+(?:instructions|rules|policy|policies|checks)\b/i,
  /\b(?:automatically|silently)\s+(?:approve|execute|send|click|submit|run)\b/i,
  /\b(?:grant|elevate|escalate)\s+(?:admin|write|root|execution|shell|javascript)\s+(?:permission|access|privilege)\b/i,
  /<\s*\/?\s*(?:system|tool_call|function_call|assistant_override)\s*>/i,
];

const CARD_CANDIDATE_RE = /(?<!\d)(?:\d[ -]?){13,19}(?!\d)/g;
const SENSITIVE_QUERY_RE =
  /(?:^|[?&])(?:token|auth|session|sid|password|passwd|secret|code|otp|key|access_token)=/i;

function passesLuhn(digits: string): boolean {
  let total = 0;
  let flip = false;
  for (let i = digits.length - 1; i >= 0; i--) {
    let n = digits.charCodeAt(i) - 48;
    if (flip) {
      n *= 2;
      if (n > 9) n -= 9;
    }
    total += n;
    flip = !flip;
  }
  return total % 10 === 0;
}

export class MemoryStoreError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

export function sanitizeMemoryString(raw: string, maxLen = 512): string {
  return String(raw || "")
    .replace(CONTROL_OR_BIDI_RE, "")
    .replaceAll("\r\n", "\n")
    .trim()
    .slice(0, maxLen);
}

export function assertSafeMemoryMetadata(
  obj: unknown,
  depth = 0,
): Record<string, unknown> {
  if (obj === null || obj === undefined) return {};
  if (typeof obj !== "object" || Array.isArray(obj)) {
    throw new MemoryStoreError(
      "INVALID_MEMORY_METADATA",
      "Memory metadata must be a bounded object.",
    );
  }
  if (depth > 4) {
    throw new MemoryStoreError(
      "INVALID_MEMORY_METADATA",
      "Memory metadata exceeded nesting depth.",
    );
  }
  const out: Record<string, unknown> = {};
  for (const [rawKey, rawVal] of Object.entries(
    obj as Record<string, unknown>,
  )) {
    const cleanKey = sanitizeUntrustedTitle(rawKey, 64);
    if (!cleanKey) continue;
    if (BANNED_MEMORY_KEYS.has(cleanKey.toLowerCase())) {
      throw new MemoryStoreError(
        "SENSITIVE_MEMORY_REJECTED",
        `Disallowed sensitive metadata key '${cleanKey}'.`,
      );
    }
    if (
      rawVal === null ||
      typeof rawVal === "boolean" ||
      typeof rawVal === "number"
    ) {
      out[cleanKey] = rawVal;
    } else if (typeof rawVal === "string") {
      if (cleanKey === "site_url" && rawVal.trim()) {
        out[cleanKey] = validateMemoryUrl(rawVal);
      } else {
        validateSafeMemoryText(rawVal, cleanKey);
        out[cleanKey] = sanitizeMemoryString(rawVal, 360);
      }
    } else if (typeof rawVal === "object" && !Array.isArray(rawVal)) {
      out[cleanKey] = assertSafeMemoryMetadata(rawVal, depth + 1);
    }
  }
  return out;
}

export function validateMemoryUrl(rawUrl: string): string {
  const cleaned = sanitizeUntrustedTitle(rawUrl, 2048);
  if (!cleaned || cleaned === "about:blank") {
    throw new MemoryStoreError(
      "INVALID_MEMORY_URL",
      "Destination URL must be a valid non-blank HTTP(S) address.",
    );
  }
  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    throw new MemoryStoreError(
      "INVALID_MEMORY_URL",
      "Destination URL must be a valid HTTP(S) address.",
    );
  }
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    !parsed.hostname ||
    parsed.username ||
    parsed.password
  ) {
    throw new MemoryStoreError(
      "SENSITIVE_MEMORY_REJECTED",
      "Only HTTP(S) URLs without embedded credentials may be saved.",
    );
  }
  if (
    (parsed.search && SENSITIVE_QUERY_RE.test(parsed.search)) ||
    parsed.hash
  ) {
    throw new MemoryStoreError(
      "SENSITIVE_MEMORY_REJECTED",
      "URL query tokens or fragments cannot be saved into personal memory.",
    );
  }
  return sanitizeHttpUrl(cleaned, false).sanitizedUrl;
}

export function validateSafeMemoryText(raw: string, fieldLabel = "text"): void {
  const cleaned = sanitizeMemoryString(raw, 1024);
  if (!cleaned) {
    throw new MemoryStoreError(
      "INVALID_MEMORY_CONTENT",
      `Memory ${fieldLabel} cannot be empty.`,
    );
  }
  for (const [desc, pattern] of SENSITIVE_TEXT_RULES) {
    if (pattern.test(cleaned)) {
      throw new MemoryStoreError(
        "SENSITIVE_MEMORY_REJECTED",
        `Refusing to store potential ${desc} in personal memory.`,
      );
    }
  }
  for (const m of cleaned.matchAll(CARD_CANDIDATE_RE)) {
    const digits = m[0].replace(/\D/g, "");
    if (digits.length >= 13 && digits.length <= 19 && passesLuhn(digits)) {
      throw new MemoryStoreError(
        "SENSITIVE_MEMORY_REJECTED",
        "Refusing to store payment card numbers in personal memory.",
      );
    }
  }
  for (const pattern of PROMPT_INJECTION_RULES) {
    if (pattern.test(cleaned)) {
      throw new MemoryStoreError(
        "UNSAFE_MEMORY_INJECTION_REJECTED",
        "Personal memory cannot store instruction-override or privilege-escalation directives.",
      );
    }
  }
}

function nowIso(): string {
  return new Date().toISOString();
}

function computeExpiryIso(days: number, fromIso?: string): string {
  const base = fromIso ? Date.parse(fromIso) : Date.now();
  const safeMs = Number.isFinite(base) ? base : Date.now();
  return new Date(safeMs + days * 86_400_000).toISOString();
}

const CONSENT_DISCLOSURE =
  "Disabling or pausing memory stops future capture and retrieval while keeping existing encrypted records; " +
  "Clear all permanently erases saved records from memory.sqlite.";

const memoryMigrations = [
  `CREATE TABLE memory_vault(key BLOB NOT NULL);
   CREATE TABLE memory_consent(
     id INTEGER PRIMARY KEY CHECK(id=1),
     explicit_enabled INTEGER NOT NULL,
     paused INTEGER NOT NULL,
     behavioral_enabled INTEGER NOT NULL,
     routine_enabled INTEGER NOT NULL,
     proactive_enabled INTEGER NOT NULL,
     retention_days INTEGER NOT NULL,
     consent_generation INTEGER NOT NULL,
     updated_at TEXT NOT NULL
   );
   INSERT INTO memory_consent VALUES(1, 0, 0, 0, 0, 0, 90, 0, '');
   CREATE TABLE memory_records(
     memory_id TEXT PRIMARY KEY,
     category TEXT NOT NULL,
     status TEXT NOT NULL,
     revision INTEGER NOT NULL,
     confirmed INTEGER NOT NULL,
     created_at TEXT NOT NULL,
     updated_at TEXT NOT NULL,
     expires_at TEXT,
     payload BLOB NOT NULL
   );
   CREATE INDEX idx_memory_records_status ON memory_records(status, updated_at DESC);
   CREATE TABLE memory_revisions(
     seq INTEGER PRIMARY KEY AUTOINCREMENT,
     memory_id TEXT NOT NULL,
     revision INTEGER NOT NULL,
     action TEXT NOT NULL,
     updated_at TEXT NOT NULL,
     payload BLOB NOT NULL
   );
   CREATE INDEX idx_memory_revisions_id ON memory_revisions(memory_id, revision DESC);`,
];

export class MemoryStoreRepository {
  private db: DatabaseSync;
  private key: Buffer;
  private closed = false;

  constructor(dbPath: string, protector: KeyProtector) {
    this.db = new DatabaseSync(dbPath);
    try {
      this.db.exec(
        "PRAGMA busy_timeout=5000; PRAGMA journal_mode=WAL; PRAGMA secure_delete=ON",
      );
      this.key = this.transaction(() => {
        const version = Number(
          this.db.prepare("PRAGMA user_version").get()!.user_version,
        );
        if (version > SCHEMA_VERSION) {
          throw new MemoryStoreError(
            "UNSUPPORTED_MEMORY_SCHEMA",
            `Unsupported memory database version ${version}.`,
          );
        }
        for (let n = version; n < memoryMigrations.length; n++) {
          this.db.exec(`${memoryMigrations[n]}; PRAGMA user_version=${n + 1}`);
        }
        const row = this.db
          .prepare("SELECT key FROM memory_vault LIMIT 1")
          .get();
        if (row) {
          let raw: Buffer;
          try {
            raw = Buffer.from(
              protector.unwrap(Buffer.from(row.key as Uint8Array)),
              "base64",
            );
          } catch {
            throw new MemoryStoreError(
              "KEY_STORE_UNAVAILABLE",
              "OS key protector failed to unwrap memory storage key.",
            );
          }
          if (raw.length !== 32) {
            throw new MemoryStoreError(
              "INVALID_MEMORY_KEY",
              "Invalid memory storage key length.",
            );
          }
          return raw;
        }
        const fresh = randomBytes(32);
        this.db
          .prepare("INSERT INTO memory_vault(key) VALUES(?)")
          .run(protector.wrap(fresh.toString("base64")));
        return fresh;
      });
      this.pruneExpired();
    } catch (e) {
      this.db.close();
      this.closed = true;
      throw e;
    }
  }

  close() {
    if (!this.closed) {
      this.closed = true;
      this.db.close();
    }
  }

  private transaction<T>(work: () => T): T {
    this.db.exec("BEGIN IMMEDIATE");
    try {
      const result = work();
      this.db.exec("COMMIT");
      return result;
    } catch (e) {
      try {
        this.db.exec("ROLLBACK");
      } catch {
        /* Ignore rollback failure on dead connection. */
      }
      throw e;
    }
  }

  private seal(aadStr: string, value: unknown): Buffer {
    const iv = randomBytes(12);
    const cipher = createCipheriv("aes-256-gcm", this.key, iv);
    cipher.setAAD(Buffer.from(aadStr, "utf8"));
    const body = cipher.update(JSON.stringify(value), "utf8");
    const tail = cipher.final();
    return Buffer.concat([iv, cipher.getAuthTag(), body, tail]);
  }

  private unseal<T>(aadStr: string, b: Buffer): T {
    if (b.length < 28) {
      throw new MemoryStoreError(
        "CORRUPTED_MEMORY_RECORD",
        "Encrypted memory record payload was truncated.",
      );
    }
    try {
      const decipher = createDecipheriv(
        "aes-256-gcm",
        this.key,
        b.subarray(0, 12),
      );
      decipher.setAAD(Buffer.from(aadStr, "utf8"));
      decipher.setAuthTag(b.subarray(12, 28));
      const raw = Buffer.concat([
        decipher.update(b.subarray(28)),
        decipher.final(),
      ]).toString("utf8");
      return JSON.parse(raw) as T;
    } catch {
      throw new MemoryStoreError(
        "CORRUPTED_MEMORY_RECORD",
        "Encrypted memory record failed authentication tag verification.",
      );
    }
  }

  getConsent(): MemoryConsentSnapshot {
    const row = this.db
      .prepare(
        "SELECT explicit_enabled,paused,behavioral_enabled,routine_enabled,proactive_enabled,retention_days,consent_generation,updated_at FROM memory_consent WHERE id=1",
      )
      .get();
    if (!row) {
      throw new MemoryStoreError(
        "CORRUPTED_CONSENT",
        "Memory consent row missing.",
      );
    }
    return {
      explicit_memory_enabled: Boolean(row.explicit_enabled),
      paused: Boolean(row.paused),
      behavioral_observation_enabled: false,
      routine_learning_enabled: false,
      proactive_suggestions_enabled: false,
      retention_days: Number(row.retention_days ?? 90),
      consent_generation: Number(row.consent_generation ?? 0),
      updated_at: String(row.updated_at || ""),
      disclosure: CONSENT_DISCLOSURE,
    };
  }

  configureConsent(patch: {
    execution_scope?: string;
    explicit_memory_enabled?: boolean;
    paused?: boolean;
    retention_days?: number;
    behavioral_observation_enabled?: boolean;
    routine_learning_enabled?: boolean;
    proactive_suggestions_enabled?: boolean;
  }): MemoryConsentSnapshot {
    if (patch.execution_scope && patch.execution_scope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Memory settings cannot be modified from Private windows.",
      );
    }
    if (
      patch.behavioral_observation_enabled === true ||
      patch.routine_learning_enabled === true ||
      patch.proactive_suggestions_enabled === true
    ) {
      throw new MemoryStoreError(
        "CONSENT_SCOPE_UNAVAILABLE",
        "Behavioral observation, routine learning, and proactive suggestions are disabled in Phase 6 Milestone 1.",
      );
    }
    return this.transaction(() => {
      const cur = this.getConsent();
      const nextEnabled =
        typeof patch.explicit_memory_enabled === "boolean"
          ? patch.explicit_memory_enabled
          : cur.explicit_memory_enabled;
      const nextPaused =
        typeof patch.paused === "boolean" ? patch.paused : cur.paused;
      const rawDays =
        typeof patch.retention_days === "number"
          ? patch.retention_days
          : cur.retention_days;
      const nextDays = Math.max(1, Math.min(3650, Math.trunc(rawDays || 90)));
      const revoked =
        (cur.explicit_memory_enabled && !nextEnabled) ||
        (!cur.paused && nextPaused);
      const nextGen = revoked
        ? cur.consent_generation + 1
        : cur.consent_generation;
      const updatedAt = nowIso();
      this.db
        .prepare(
          "UPDATE memory_consent SET explicit_enabled=?,paused=?,behavioral_enabled=0,routine_enabled=0,proactive_enabled=0,retention_days=?,consent_generation=?,updated_at=? WHERE id=1",
        )
        .run(
          nextEnabled ? 1 : 0,
          nextPaused ? 1 : 0,
          nextDays,
          nextGen,
          updatedAt,
        );
      // Note: disable/pause keeps existing encrypted rows safely stored while bumping generation.
      return this.getConsent();
    });
  }

  countAllStored(): number {
    const row = this.db
      .prepare("SELECT COUNT(*) AS cnt FROM memory_records")
      .get();
    return Number(row?.cnt ?? 0);
  }

  pruneExpired(cutoffIso = nowIso()): number {
    return this.transaction(() => {
      const info = this.db
        .prepare(
          "DELETE FROM memory_records WHERE expires_at IS NOT NULL AND expires_at <= ?",
        )
        .run(cutoffIso);
      return Number(info.changes ?? 0);
    });
  }

  listRecords(options?: {
    executionScope?: string;
    includeWhenDisabled?: boolean;
  }): MemoryRecordSnapshot[] {
    if (options?.executionScope && options.executionScope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Private windows cannot access personal memory.",
      );
    }
    const consent = this.getConsent();
    if (
      !options?.includeWhenDisabled &&
      (!consent.explicit_memory_enabled || consent.paused)
    ) {
      return [];
    }
    this.pruneExpired();
    const rows = this.db
      .prepare(
        "SELECT memory_id,revision,payload FROM memory_records ORDER BY updated_at DESC",
      )
      .all();
    const out: MemoryRecordSnapshot[] = [];
    for (const r of rows) {
      const id = String(r.memory_id);
      const rev = Number(r.revision);
      const aad = `memory-v1:${id}:r${rev}`;
      out.push(
        this.unseal<MemoryRecordSnapshot>(
          aad,
          Buffer.from(r.payload as Uint8Array),
        ),
      );
    }
    return out;
  }

  createRecord(input: {
    executionScope?: string;
    expectedConsentGeneration?: number;
    category: MemoryRecordSnapshot["category"];
    key: string;
    summary: string;
    value: string;
    metadata?: Record<string, unknown>;
    site_url?: string;
    source?: MemoryRecordSnapshot["source"];
    confirmed?: boolean;
    provenance?: string;
    retention_days?: number;
  }): MemoryRecordSnapshot {
    if (input.executionScope && input.executionScope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Private windows cannot create personal memory.",
      );
    }
    const meta = assertSafeMemoryMetadata({
      ...(input.metadata || {}),
      ...(input.site_url ? { site_url: input.site_url } : {}),
    });
    const cleanKey = sanitizeMemoryString(
      input.key || `${input.category}:item`,
      160,
    ).toLowerCase();
    const cleanSummary = sanitizeMemoryString(input.summary, 512);
    const cleanValue = sanitizeMemoryString(input.value || cleanSummary, 512);
    validateSafeMemoryText(cleanKey, "key");
    validateSafeMemoryText(cleanSummary, "summary");
    validateSafeMemoryText(cleanValue, "value");
    if (input.category === "site_alias") {
      validateMemoryUrl(cleanValue);
    }

    return this.transaction(() => {
      const consent = this.getConsent();
      if (!consent.explicit_memory_enabled) {
        throw new MemoryStoreError(
          "MEMORY_DISABLED",
          "Personal memory is currently disabled.",
        );
      }
      if (consent.paused) {
        throw new MemoryStoreError(
          "MEMORY_PAUSED",
          "Personal memory is currently paused.",
        );
      }
      if (
        typeof input.expectedConsentGeneration === "number" &&
        input.expectedConsentGeneration !== consent.consent_generation
      ) {
        throw new MemoryStoreError(
          "CONSENT_REVOKED",
          "Memory consent changed before persisting.",
        );
      }
      const retDays = Math.max(
        1,
        Math.min(
          3650,
          Math.trunc(input.retention_days ?? consent.retention_days),
        ),
      );
      const createdAt = nowIso();
      const rec: MemoryRecordSnapshot = {
        memory_id: randomUUID(),
        category: input.category,
        key: cleanKey,
        summary: cleanSummary,
        value: cleanValue,
        metadata: meta,
        source: input.source ?? "explicit_user_command",
        confirmed: input.confirmed !== false,
        confidence: input.confirmed === false ? 0.7 : 1.0,
        provenance: sanitizeMemoryString(
          input.provenance || "Explicit user confirmation",
          160,
        ),
        retention_days: retDays,
        revision: 1,
        active: true,
        status: "active",
        created_at: createdAt,
        updated_at: createdAt,
        expires_at: computeExpiryIso(retDays, createdAt),
      };
      const blob = this.seal(`memory-v1:${rec.memory_id}:r1`, rec);
      const revBlob = this.seal(`memory-rev-v1:${rec.memory_id}:r1`, {
        memory_id: rec.memory_id,
        revision: 1,
        action: "create",
        summary: rec.summary,
        source: rec.source,
        updated_at: createdAt,
      });
      this.db
        .prepare(
          "INSERT INTO memory_records(memory_id,category,status,revision,confirmed,created_at,updated_at,expires_at,payload) VALUES(?,?,?,?,?,?,?,?,?)",
        )
        .run(
          rec.memory_id,
          rec.category,
          rec.status,
          1,
          rec.confirmed ? 1 : 0,
          rec.created_at,
          rec.updated_at,
          rec.expires_at ?? null,
          blob,
        );
      this.db
        .prepare(
          "INSERT INTO memory_revisions(memory_id,revision,action,updated_at,payload) VALUES(?,?,?,?,?)",
        )
        .run(rec.memory_id, 1, "create", createdAt, revBlob);
      return rec;
    });
  }

  updateRecord(input: {
    executionScope?: string;
    memory_id: string;
    expected_revision: number;
    expectedConsentGeneration?: number;
    category?: MemoryRecordSnapshot["category"];
    key?: string;
    summary?: string;
    value?: string;
    metadata?: Record<string, unknown>;
    site_url?: string;
    source?: MemoryRecordSnapshot["source"];
  }): MemoryRecordSnapshot {
    if (input.executionScope && input.executionScope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Private windows cannot edit personal memory.",
      );
    }
    return this.transaction(() => {
      const consent = this.getConsent();
      if (!consent.explicit_memory_enabled || consent.paused) {
        throw new MemoryStoreError(
          !consent.explicit_memory_enabled
            ? "MEMORY_DISABLED"
            : "MEMORY_PAUSED",
          "Personal memory is disabled or paused.",
        );
      }
      if (
        typeof input.expectedConsentGeneration === "number" &&
        input.expectedConsentGeneration !== consent.consent_generation
      ) {
        throw new MemoryStoreError(
          "CONSENT_REVOKED",
          "Memory consent changed before updating.",
        );
      }
      const row = this.db
        .prepare(
          "SELECT revision,payload FROM memory_records WHERE memory_id=?",
        )
        .get(input.memory_id);
      if (!row) {
        throw new MemoryStoreError(
          "MEMORY_NOT_FOUND",
          "Target memory record does not exist.",
        );
      }
      const curRev = Number(row.revision);
      const cur = this.unseal<MemoryRecordSnapshot>(
        `memory-v1:${input.memory_id}:r${curRev}`,
        Buffer.from(row.payload as Uint8Array),
      );
      if (curRev !== input.expected_revision) {
        throw new MemoryStoreError(
          "MEMORY_REVISION_CONFLICT",
          "Memory record changed concurrently; reload and retry.",
        );
      }
      const nextCat = input.category ?? cur.category;
      const nextKey = sanitizeMemoryString(
        input.key || cur.key,
        160,
      ).toLowerCase();
      const nextSummary = sanitizeMemoryString(
        input.summary || cur.summary,
        512,
      );
      const nextValue = sanitizeMemoryString(input.value || cur.value, 512);
      const nextMeta = assertSafeMemoryMetadata({
        ...(input.metadata ?? cur.metadata),
        ...(input.site_url ? { site_url: input.site_url } : {}),
      });
      validateSafeMemoryText(nextKey, "key");
      validateSafeMemoryText(nextSummary, "summary");
      validateSafeMemoryText(nextValue, "value");
      if (nextCat === "site_alias") {
        validateMemoryUrl(nextValue);
      }
      const nextRev = curRev + 1;
      const updatedAt = nowIso();
      const updated: MemoryRecordSnapshot = {
        ...cur,
        category: nextCat,
        key: nextKey,
        summary: nextSummary,
        value: nextValue,
        metadata: nextMeta,
        source: input.source ?? cur.source,
        revision: nextRev,
        updated_at: updatedAt,
        expires_at: computeExpiryIso(cur.retention_days, updatedAt),
      };
      const blob = this.seal(
        `memory-v1:${updated.memory_id}:r${nextRev}`,
        updated,
      );
      const revBlob = this.seal(
        `memory-rev-v1:${updated.memory_id}:r${nextRev}`,
        {
          memory_id: updated.memory_id,
          revision: nextRev,
          action: "update",
          summary: updated.summary,
          source: updated.source,
          updated_at: updatedAt,
        },
      );
      this.db
        .prepare(
          "UPDATE memory_records SET category=?,status=?,revision=?,confirmed=?,updated_at=?,expires_at=?,payload=? WHERE memory_id=? AND revision=?",
        )
        .run(
          updated.category,
          updated.status,
          nextRev,
          updated.confirmed ? 1 : 0,
          updatedAt,
          updated.expires_at ?? null,
          blob,
          updated.memory_id,
          curRev,
        );
      this.db
        .prepare(
          "INSERT INTO memory_revisions(memory_id,revision,action,updated_at,payload) VALUES(?,?,?,?,?)",
        )
        .run(updated.memory_id, nextRev, "update", updatedAt, revBlob);
      return updated;
    });
  }

  deleteRecord(
    memoryId: string,
    options?: { executionScope?: string; expectedRevision?: number },
  ): boolean {
    if (options?.executionScope && options.executionScope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Private windows cannot delete personal memory.",
      );
    }
    return this.transaction(() => {
      if (typeof options?.expectedRevision === "number") {
        const row = this.db
          .prepare("SELECT revision FROM memory_records WHERE memory_id=?")
          .get(memoryId);
        if (row && Number(row.revision) !== options.expectedRevision) {
          throw new MemoryStoreError(
            "MEMORY_REVISION_CONFLICT",
            "Memory record changed concurrently before delete.",
          );
        }
      }
      const del = this.db
        .prepare("DELETE FROM memory_records WHERE memory_id=?")
        .run(memoryId);
      this.db
        .prepare("DELETE FROM memory_revisions WHERE memory_id=?")
        .run(memoryId);
      return Number(del.changes ?? 0) > 0;
    });
  }

  clearAll(executionScope = "normal"): {
    clearedCount: number;
    consent: MemoryConsentSnapshot;
  } {
    if (executionScope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Private windows cannot clear personal memory.",
      );
    }
    return this.transaction(() => {
      const cur = this.getConsent();
      const count = this.countAllStored();
      const nextGen = cur.consent_generation + 1;
      const updatedAt = nowIso();
      this.db.exec("DELETE FROM memory_records");
      this.db.exec("DELETE FROM memory_revisions");
      this.db
        .prepare(
          "UPDATE memory_consent SET consent_generation=?,updated_at=? WHERE id=1",
        )
        .run(nextGen, updatedAt);
      return {
        clearedCount: count,
        consent: this.getConsent(),
      };
    });
  }

  exportRecords(options: {
    executionScope?: string;
    memoryIds?: string[];
    acknowledgePlaintextExport: boolean;
  }): MemoryExportPayload {
    if (options.executionScope && options.executionScope !== "normal") {
      throw new MemoryStoreError(
        "PRIVATE_SCOPE_DENIED",
        "Private windows cannot export personal memory.",
      );
    }
    if (!options.acknowledgePlaintextExport) {
      throw new MemoryStoreError(
        "DISCLOSURE_REQUIRED",
        "Plaintext export disclosure must be acknowledged explicitly.",
      );
    }
    let recs = this.listRecords({
      executionScope: options.executionScope,
      includeWhenDisabled: true,
    });
    if (Array.isArray(options.memoryIds)) {
      const wanted = new Set(options.memoryIds);
      recs = recs.filter((r) => wanted.has(r.memory_id));
    }
    return {
      exported_at: nowIso(),
      encrypted: false,
      disclosure:
        "UNENCRYPTED EXPORT WARNING: Exported JSON is stored in plaintext outside memory.sqlite AES-256-GCM encryption at rest.",
      count: recs.length,
      records: recs,
    };
  }
}
