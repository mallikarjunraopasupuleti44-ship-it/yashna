"""Encrypted persistent personal memory SQLite repository (Windows DPAPI + CNG AES-256-GCM)."""

from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import sys
import threading
from ctypes import wintypes
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from .models import (
    MemoryCategory,
    MemoryConsent,
    MemoryRecord,
    MemoryRevision,
    MemorySource,
    MemoryStatus,
)
from .privacy import protect_memory_content

SCHEMA_VERSION = 1

_MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE memory_vault (
        key BLOB NOT NULL
    );
    CREATE TABLE memory_consent (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        explicit_enabled INTEGER NOT NULL,
        paused INTEGER NOT NULL,
        behavioral_enabled INTEGER NOT NULL,
        routine_enabled INTEGER NOT NULL,
        proactive_enabled INTEGER NOT NULL,
        retention_days INTEGER NOT NULL,
        consent_generation INTEGER NOT NULL,
        updated_at TEXT NOT NULL
    );
    INSERT INTO memory_consent VALUES (1, 0, 0, 0, 0, 0, 90, 0, '');
    CREATE TABLE memory_records (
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
    CREATE TABLE memory_revisions (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        memory_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        action TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        payload BLOB NOT NULL
    );
    CREATE INDEX idx_memory_revisions_id ON memory_revisions(memory_id, revision DESC);
    """,
)


class MemoryStorageError(RuntimeError):
    """Raised when encrypted memory storage fails closed or detects corruption/tampering."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class MemoryRevisionConflictError(MemoryStorageError):
    """Raised on stale revision update attempts."""

    def __init__(
        self, message: str = "Memory record changed concurrently; reload and retry."
    ) -> None:
        super().__init__("MEMORY_REVISION_CONFLICT", message)


class KeyProtectorProtocol(Protocol):
    """OS-backed key wrapping interface matching Electron safeStorage KeyProtector."""

    def wrap(self, secret: bytes) -> bytes: ...

    def unwrap(self, data: bytes) -> bytes: ...


class WindowsDpapiKeyProtector:
    """Windows DPAPI CryptProtectData/CryptUnprotectData wrapper requiring no plaintext key file."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise MemoryStorageError(
                "KEY_STORE_UNAVAILABLE",
                "Windows DPAPI key protection requires Windows or explicit KeyProtector.",
            )
        self._crypt32 = ctypes.windll.crypt32
        self._kernel32 = ctypes.windll.kernel32

    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    def wrap(self, secret: bytes) -> bytes:
        buf = (ctypes.c_ubyte * len(secret)).from_buffer_copy(secret)
        in_blob = self._DataBlob(len(secret), buf)
        out_blob = self._DataBlob()
        ok = self._crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            1,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(out_blob),
        )
        if not ok:
            raise MemoryStorageError("KEY_STORE_UNAVAILABLE", "DPAPI key wrap failed.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            self._kernel32.LocalFree(out_blob.pbData)

    def unwrap(self, data: bytes) -> bytes:
        if not data:
            raise MemoryStorageError(
                "KEY_STORE_UNAVAILABLE", "Wrapped key payload is empty."
            )
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        in_blob = self._DataBlob(len(data), buf)
        out_blob = self._DataBlob()
        ok = self._crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            1,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(out_blob),
        )
        if not ok:
            raise MemoryStorageError(
                "KEY_STORE_UNAVAILABLE", "DPAPI key unwrap failed."
            )
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            self._kernel32.LocalFree(out_blob.pbData)


class _BcryptAuthInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwInfoVersion", ctypes.c_uint32),
        ("pbNonce", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbNonce", ctypes.c_uint32),
        ("pbAuthData", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbAuthData", ctypes.c_uint32),
        ("pbTag", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbTag", ctypes.c_uint32),
        ("pbMacContext", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbMacContext", ctypes.c_uint32),
        ("cbAAD", ctypes.c_uint32),
        ("cbData", ctypes.c_uint64),
        ("dwFlags", ctypes.c_uint32),
    ]


class _AesGcmCipher:
    """Windows CNG bcrypt.dll AES-256-GCM AEAD cipher with cached handle and unique 12-byte nonces."""

    def __init__(self, key: bytes) -> None:
        if sys.platform != "win32":
            raise MemoryStorageError(
                "CIPHER_UNAVAILABLE",
                "AES-256-GCM CNG cipher requires Windows.",
            )
        if len(key) != 32:
            raise MemoryStorageError("INVALID_KEY", "AES-256 key must be 32 bytes.")
        self._bcrypt = ctypes.windll.bcrypt
        self._alg = ctypes.c_void_p()
        self._key_handle = ctypes.c_void_p()
        if (
            self._bcrypt.BCryptOpenAlgorithmProvider(
                ctypes.byref(self._alg), "AES", None, 0
            )
            != 0
        ):
            raise MemoryStorageError(
                "CIPHER_UNAVAILABLE", "Failed to open AES provider."
            )
        mode = "ChainingModeGCM".encode("utf-16-le")
        if (
            self._bcrypt.BCryptSetProperty(
                self._alg, "ChainingMode", mode, len(mode), 0
            )
            != 0
        ):
            self.close()
            raise MemoryStorageError(
                "CIPHER_UNAVAILABLE", "Failed to configure AES-GCM."
            )
        kbuf = (ctypes.c_ubyte * 32).from_buffer_copy(key)
        if (
            self._bcrypt.BCryptGenerateSymmetricKey(
                self._alg, ctypes.byref(self._key_handle), None, 0, kbuf, 32, 0
            )
            != 0
        ):
            self.close()
            raise MemoryStorageError("CIPHER_UNAVAILABLE", "Failed to load AES key.")

    def seal(self, aad: bytes, plaintext: bytes) -> bytes:
        nonce = os.urandom(12)
        tag = (ctypes.c_ubyte * 16)()
        nbuf = (ctypes.c_ubyte * 12).from_buffer_copy(nonce)
        abuf = (ctypes.c_ubyte * max(1, len(aad))).from_buffer_copy(aad or b"\x00")
        pbuf = (ctypes.c_ubyte * max(1, len(plaintext))).from_buffer_copy(
            plaintext or b"\x00"
        )
        cbuf = (ctypes.c_ubyte * max(1, len(plaintext)))()
        info = _BcryptAuthInfo()
        info.cbSize = ctypes.sizeof(info)
        info.dwInfoVersion = 1
        info.pbNonce = nbuf
        info.cbNonce = 12
        info.pbAuthData = abuf if aad else None
        info.cbAuthData = len(aad)
        info.pbTag = tag
        info.cbTag = 16
        out_len = ctypes.c_uint32()
        st = self._bcrypt.BCryptEncrypt(
            self._key_handle,
            pbuf if plaintext else None,
            len(plaintext),
            ctypes.byref(info),
            None,
            0,
            cbuf if plaintext else None,
            len(plaintext),
            ctypes.byref(out_len),
            0,
        )
        if st != 0:
            raise MemoryStorageError(
                "MEMORY_ENCRYPTION_FAILED", "AES-256-GCM encryption failed."
            )
        return nonce + bytes(tag) + bytes(cbuf[: out_len.value])

    def unseal(self, aad: bytes, blob: bytes) -> bytes:
        if len(blob) < 28:
            raise MemoryStorageError(
                "CORRUPTED_MEMORY_RECORD", "Encrypted memory payload truncated."
            )
        nonce = blob[:12]
        tag = blob[12:28]
        ciphertext = blob[28:]
        nbuf = (ctypes.c_ubyte * 12).from_buffer_copy(nonce)
        tbuf = (ctypes.c_ubyte * 16).from_buffer_copy(tag)
        abuf = (ctypes.c_ubyte * max(1, len(aad))).from_buffer_copy(aad or b"\x00")
        cbuf = (ctypes.c_ubyte * max(1, len(ciphertext))).from_buffer_copy(
            ciphertext or b"\x00"
        )
        pbuf = (ctypes.c_ubyte * max(1, len(ciphertext)))()
        info = _BcryptAuthInfo()
        info.cbSize = ctypes.sizeof(info)
        info.dwInfoVersion = 1
        info.pbNonce = nbuf
        info.cbNonce = 12
        info.pbAuthData = abuf if aad else None
        info.cbAuthData = len(aad)
        info.pbTag = tbuf
        info.cbTag = 16
        out_len = ctypes.c_uint32()
        st = self._bcrypt.BCryptDecrypt(
            self._key_handle,
            cbuf if ciphertext else None,
            len(ciphertext),
            ctypes.byref(info),
            None,
            0,
            pbuf if ciphertext else None,
            len(ciphertext),
            ctypes.byref(out_len),
            0,
        )
        if st != 0:
            raise MemoryStorageError(
                "CORRUPTED_MEMORY_RECORD",
                "Memory record authentication tag check failed.",
            )
        return bytes(pbuf[: out_len.value])

    def close(self) -> None:
        if getattr(self, "_key_handle", None) and self._key_handle.value:
            self._bcrypt.BCryptDestroyKey(self._key_handle)
            self._key_handle = ctypes.c_void_p()
        if getattr(self, "_alg", None) and self._alg.value:
            self._bcrypt.BCryptCloseAlgorithmProvider(self._alg, 0)
            self._alg = ctypes.c_void_p()


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def compute_expiry_iso(retention_days: int, from_iso: str | None = None) -> str:
    base = datetime.fromisoformat(from_iso) if from_iso else datetime.now(UTC)
    return (base + timedelta(days=retention_days)).isoformat().replace("+00:00", "Z")


class EncryptedSqliteMemoryRepository:
    """Dedicated AES-256-GCM encrypted SQLite persistence for memory.sqlite."""

    def __init__(
        self,
        db_path: str | Path,
        protector: KeyProtectorProtocol | None = None,
    ) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._protector = protector or WindowsDpapiKeyProtector()
        self._conn = sqlite3.connect(
            str(self._path), check_same_thread=False, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA secure_delete=ON")
            key = self._init_and_load_key()
            self._cipher = _AesGcmCipher(key)
            self.prune_expired()
        except Exception:
            self.close()
            raise

    def _init_and_load_key(self) -> bytes:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                ver = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
                if ver > len(_MIGRATIONS):
                    raise MemoryStorageError(
                        "UNSUPPORTED_MEMORY_SCHEMA",
                        f"Unsupported memory database schema version {ver}.",
                    )
                for n in range(ver, len(_MIGRATIONS)):
                    for stmt in _MIGRATIONS[n].split(";"):
                        clean_stmt = stmt.strip()
                        if clean_stmt:
                            self._conn.execute(clean_stmt)
                    self._conn.execute(f"PRAGMA user_version = {n + 1}")
                row = self._conn.execute(
                    "SELECT key FROM memory_vault LIMIT 1"
                ).fetchone()
                if row is not None:
                    try:
                        raw = self._protector.unwrap(bytes(row["key"]))
                    except MemoryStorageError:
                        raise
                    except (ValueError, RuntimeError, OSError) as exc:
                        raise MemoryStorageError(
                            "KEY_STORE_UNAVAILABLE",
                            "Memory key protector failed to unwrap database key.",
                        ) from exc
                    if len(raw) != 32:
                        raise MemoryStorageError(
                            "INVALID_MEMORY_KEY",
                            "Unwrapped memory storage key length invalid.",
                        )
                    self._conn.execute("COMMIT")
                    return raw
                key = os.urandom(32)
                wrapped = self._protector.wrap(key)
                self._conn.execute(
                    "INSERT INTO memory_vault(key) VALUES (?)", (wrapped,)
                )
                self._conn.execute("COMMIT")
                return key
            except Exception:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise

    def close(self) -> None:
        with self._lock:
            cipher = getattr(self, "_cipher", None)
            if cipher is not None:
                cipher.close()
                self._cipher = None  # type: ignore[assignment]
            conn = getattr(self, "_conn", None)
            if conn is not None:
                conn.close()
                self._conn = None  # type: ignore[assignment]

    def _seal_record(self, rec: MemoryRecord) -> bytes:
        aad = f"memory-v1:{rec.memory_id}:r{rec.revision}".encode()
        return self._cipher.seal(aad, rec.model_dump_json().encode("utf-8"))

    def _unseal_record(
        self, memory_id: str, revision: int, blob: bytes
    ) -> MemoryRecord:
        aad = f"memory-v1:{memory_id}:r{revision}".encode()
        raw = self._cipher.unseal(aad, bytes(blob))
        return MemoryRecord.model_validate_json(raw.decode("utf-8"))

    def _seal_revision(self, rev: MemoryRevision) -> bytes:
        aad = f"memory-rev-v1:{rev.memory_id}:r{rev.revision}".encode()
        return self._cipher.seal(aad, rev.model_dump_json().encode("utf-8"))

    def _unseal_revision(
        self, memory_id: str, revision: int, blob: bytes
    ) -> MemoryRevision:
        aad = f"memory-rev-v1:{memory_id}:r{revision}".encode()
        raw = self._cipher.unseal(aad, bytes(blob))
        return MemoryRevision.model_validate_json(raw.decode("utf-8"))

    def get_consent(self) -> MemoryConsent:
        with self._lock:
            row = self._conn.execute(
                "SELECT explicit_enabled, paused, behavioral_enabled, routine_enabled, "
                "proactive_enabled, retention_days, consent_generation, updated_at "
                "FROM memory_consent WHERE id = 1"
            ).fetchone()
            if row is None:
                raise MemoryStorageError(
                    "CORRUPTED_CONSENT", "Memory consent row missing."
                )
            return MemoryConsent(
                explicit_memory_enabled=bool(row["explicit_enabled"]),
                paused=bool(row["paused"]),
                behavioral_observation_enabled=False,
                routine_learning_enabled=False,
                proactive_suggestions_enabled=False,
                retention_days=int(row["retention_days"]),
                consent_generation=int(row["consent_generation"]),
                updated_at=str(row["updated_at"]),
            )

    def configure_consent(
        self,
        *,
        explicit_memory_enabled: bool | None = None,
        paused: bool | None = None,
        retention_days: int | None = None,
        bump_generation: bool = False,
    ) -> MemoryConsent:
        """Update consent preferences without deleting saved memories on disable/pause."""
        with self._lock:
            cur = self.get_consent()
            next_enabled = (
                cur.explicit_memory_enabled
                if explicit_memory_enabled is None
                else bool(explicit_memory_enabled)
            )
            next_paused = cur.paused if paused is None else bool(paused)
            next_days = (
                cur.retention_days
                if retention_days is None
                else max(1, min(3650, int(retention_days)))
            )
            revoked = (
                bump_generation
                or (cur.explicit_memory_enabled and not next_enabled)
                or (not cur.paused and next_paused)
            )
            next_gen = cur.consent_generation + 1 if revoked else cur.consent_generation
            now_iso = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "UPDATE memory_consent SET explicit_enabled=?, paused=?, behavioral_enabled=0, "
                    "routine_enabled=0, proactive_enabled=0, retention_days=?, consent_generation=?, "
                    "updated_at=? WHERE id=1",
                    (
                        1 if next_enabled else 0,
                        1 if next_paused else 0,
                        next_days,
                        next_gen,
                        now_iso,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_consent()

    def create_record(
        self,
        *,
        key: str,
        summary: str,
        value: str,
        category: MemoryCategory = MemoryCategory.PREFERENCE,
        metadata: dict | None = None,
        source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND,
        confirmed: bool = True,
        confidence: float = 1.0,
        provenance: str = "Explicit user confirmation",
        retention_days: int | None = None,
        memory_id: str | None = None,
    ) -> MemoryRecord:
        with self._lock:
            consent = self.get_consent()
            if not consent.explicit_memory_enabled:
                raise MemoryStorageError(
                    "MEMORY_DISABLED", "Personal memory is currently disabled."
                )
            if consent.paused:
                raise MemoryStorageError(
                    "MEMORY_PAUSED", "Personal memory is currently paused."
                )
            ck, cs, cv, cm = protect_memory_content(
                key=key,
                summary=summary,
                value=value,
                metadata=metadata,
                category=category,
            )
            now_iso = utc_now_iso()
            ret_days = retention_days or consent.retention_days
            exp_iso = compute_expiry_iso(ret_days, now_iso)
            rec = MemoryRecord(
                memory_id=memory_id or str(uuid4()),
                category=category,
                key=ck,
                summary=cs,
                value=cv,
                metadata=cm,
                source=source,
                confirmed=bool(confirmed),
                confidence=max(0.0, min(1.0, float(confidence))),
                provenance=provenance[:160],
                retention_days=ret_days,
                revision=1,
                active=True,
                status=MemoryStatus.ACTIVE,
                created_at=now_iso,
                updated_at=now_iso,
                expires_at=exp_iso,
            )
            blob = self._seal_record(rec)
            rev = MemoryRevision(
                memory_id=rec.memory_id,
                revision=1,
                action="create",
                summary=rec.summary,
                source=rec.source.value,
                updated_at=now_iso,
            )
            rev_blob = self._seal_revision(rev)
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    "INSERT INTO memory_records(memory_id, category, status, revision, confirmed, "
                    "created_at, updated_at, expires_at, payload) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        rec.memory_id,
                        rec.category.value,
                        rec.status.value,
                        rec.revision,
                        1 if rec.confirmed else 0,
                        rec.created_at,
                        rec.updated_at,
                        rec.expires_at,
                        blob,
                    ),
                )
                self._conn.execute(
                    "INSERT INTO memory_revisions(memory_id, revision, action, updated_at, payload) "
                    "VALUES (?,?,?,?,?)",
                    (rec.memory_id, 1, "create", now_iso, rev_blob),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return rec

    def update_record(
        self,
        memory_id: str,
        *,
        summary: str | None = None,
        value: str | None = None,
        category: MemoryCategory | None = None,
        key: str | None = None,
        metadata: dict | None = None,
        expected_revision: int | None = None,
        confirmed: bool | None = None,
        source: MemorySource = MemorySource.EXPLICIT_USER_COMMAND,
    ) -> MemoryRecord:
        with self._lock:
            consent = self.get_consent()
            if not consent.explicit_memory_enabled:
                raise MemoryStorageError(
                    "MEMORY_DISABLED", "Personal memory is currently disabled."
                )
            if consent.paused:
                raise MemoryStorageError(
                    "MEMORY_PAUSED", "Personal memory is currently paused."
                )
            row = self._conn.execute(
                "SELECT revision, payload FROM memory_records WHERE memory_id=?",
                (memory_id,),
            ).fetchone()
            if row is None:
                raise MemoryStorageError(
                    "MEMORY_NOT_FOUND", "Memory record does not exist."
                )
            existing = self._unseal_record(
                memory_id, int(row["revision"]), bytes(row["payload"])
            )
            if not existing.active or existing.status != MemoryStatus.ACTIVE:
                raise MemoryStorageError(
                    "MEMORY_NOT_FOUND", "Deleted or inactive memory cannot be edited."
                )
            if expected_revision is not None and existing.revision != expected_revision:
                raise MemoryRevisionConflictError()
            next_cat = category or existing.category
            ck, cs, cv, cm = protect_memory_content(
                key=key or existing.key,
                summary=summary or existing.summary,
                value=value or existing.value,
                metadata=metadata if metadata is not None else existing.metadata,
                category=next_cat,
            )
            now_iso = utc_now_iso()
            next_rev = existing.revision + 1
            updated = MemoryRecord(
                memory_id=existing.memory_id,
                category=next_cat,
                key=ck,
                summary=cs,
                value=cv,
                metadata=cm,
                source=source,
                confirmed=existing.confirmed if confirmed is None else bool(confirmed),
                confidence=1.0
                if (confirmed or existing.confirmed)
                else existing.confidence,
                provenance=existing.provenance,
                retention_days=existing.retention_days,
                revision=next_rev,
                active=True,
                status=MemoryStatus.ACTIVE,
                created_at=existing.created_at,
                updated_at=now_iso,
                expires_at=compute_expiry_iso(existing.retention_days, now_iso),
            )
            blob = self._seal_record(updated)
            rev = MemoryRevision(
                memory_id=updated.memory_id,
                revision=next_rev,
                action="update",
                summary=updated.summary,
                source=source.value,
                updated_at=now_iso,
            )
            rev_blob = self._seal_revision(rev)
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self._conn.execute(
                    "UPDATE memory_records SET category=?, status=?, revision=?, confirmed=?, "
                    "updated_at=?, expires_at=?, payload=? WHERE memory_id=? AND revision=?",
                    (
                        updated.category.value,
                        updated.status.value,
                        updated.revision,
                        1 if updated.confirmed else 0,
                        updated.updated_at,
                        updated.expires_at,
                        blob,
                        memory_id,
                        existing.revision,
                    ),
                )
                if cur.rowcount != 1:
                    raise MemoryRevisionConflictError()
                self._conn.execute(
                    "INSERT INTO memory_revisions(memory_id, revision, action, updated_at, payload) "
                    "VALUES (?,?,?,?,?)",
                    (updated.memory_id, next_rev, "update", now_iso, rev_blob),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return updated

    def delete_record(self, memory_id: str) -> bool:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self._conn.execute(
                    "DELETE FROM memory_records WHERE memory_id=?", (memory_id,)
                )
                self._conn.execute(
                    "DELETE FROM memory_revisions WHERE memory_id=?", (memory_id,)
                )
                self._conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def clear_all(self) -> MemoryConsent:
        """Permanently delete saved records & revisions while incrementing consent generation."""
        with self._lock:
            cur = self.get_consent()
            next_gen = cur.consent_generation + 1
            now_iso = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute("DELETE FROM memory_records")
                self._conn.execute("DELETE FROM memory_revisions")
                self._conn.execute(
                    "UPDATE memory_consent SET consent_generation=?, updated_at=? WHERE id=1",
                    (next_gen, now_iso),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_consent()

    def prune_expired(self, now_iso: str | None = None) -> int:
        with self._lock:
            cutoff = now_iso or utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self._conn.execute(
                    "DELETE FROM memory_records WHERE expires_at IS NOT NULL AND expires_at <= ?",
                    (cutoff,),
                )
                self._conn.execute("COMMIT")
                return int(cur.rowcount)
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def list_records(self, *, include_expired: bool = False) -> list[MemoryRecord]:
        with self._lock:
            if not include_expired:
                self.prune_expired()
            rows = self._conn.execute(
                "SELECT memory_id, revision, payload FROM memory_records ORDER BY updated_at DESC"
            ).fetchall()
            out: list[MemoryRecord] = []
            for r in rows:
                out.append(
                    self._unseal_record(
                        str(r["memory_id"]), int(r["revision"]), bytes(r["payload"])
                    )
                )
            return out

    def count_all_stored(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM memory_records"
            ).fetchone()
            return int(row["cnt"]) if row is not None else 0

    def list_revisions(self, memory_id: str) -> list[MemoryRevision]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT memory_id, revision, payload FROM memory_revisions WHERE memory_id=? ORDER BY revision ASC",
                (memory_id,),
            ).fetchall()
            return [
                self._unseal_revision(
                    str(r["memory_id"]), int(r["revision"]), bytes(r["payload"])
                )
                for r in rows
            ]

    def export_records(self, memory_ids: list[str] | None = None) -> dict[str, object]:
        """Export explicitly selected records with explicit unencrypted-output disclosure."""
        records = self.list_records()
        if memory_ids is not None:
            wanted = set(memory_ids)
            records = [r for r in records if r.memory_id in wanted]
        return {
            "exported_at": utc_now_iso(),
            "encrypted": False,
            "disclosure": (
                "UNENCRYPTED EXPORT WARNING: Exported JSON is stored/shown in plaintext and is outside "
                "memory.sqlite AES-256-GCM encryption at rest."
            ),
            "count": len(records),
            "records": [json.loads(r.model_dump_json()) for r in records],
        }
