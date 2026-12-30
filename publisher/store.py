"""SQLite persistence for OAuth accounts and TikTok draft upload jobs."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

DATABASE_PATH = Path(os.getenv("PUBLISHER_DATABASE", "/data/publisher.sqlite3"))


class DraftLimitReached(RuntimeError):
    """The local account queue already holds five drafts in the rolling day."""


def _fernet() -> Fernet:
    key = os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not configured.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY has an invalid Fernet format.") from exc


def validate_encryption_key() -> None:
    _fernet()


def _db() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    DATABASE_PATH.chmod(0o600)
    return connection


def initialize_storage() -> None:
    """Create current tables and migrate the former singleton token record."""
    with _db() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS oauth_states ("
            "state TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS tiktok_tokens ("
            "slot INTEGER PRIMARY KEY CHECK(slot = 1), payload TEXT NOT NULL, "
            "updated_at INTEGER NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS tiktok_accounts ("
            "open_id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at INTEGER NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS draft_uploads ("
            "id TEXT PRIMARY KEY, open_id TEXT NOT NULL, editor_job_id TEXT NOT NULL, description TEXT, "
            "status TEXT NOT NULL, publish_id TEXT, file_size INTEGER, "
            "tiktok_status TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, "
            "retry_safe INTEGER NOT NULL DEFAULT 0, "
            "created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, "
            "UNIQUE(open_id, editor_job_id))"
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(draft_uploads)")}
        if "description" not in columns:
            connection.execute("ALTER TABLE draft_uploads ADD COLUMN description TEXT")
        if "retry_safe" not in columns:
            connection.execute(
                "ALTER TABLE draft_uploads ADD COLUMN retry_safe INTEGER NOT NULL DEFAULT 0"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS ix_draft_uploads_open_created "
            "ON draft_uploads(open_id, created_at)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS draft_upload_events ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, upload_id TEXT NOT NULL, "
            "status TEXT NOT NULL, tiktok_status TEXT, error TEXT, created_at INTEGER NOT NULL)"
        )

    _migrate_legacy_account()


def save_oauth_state(state: str, expires_at: int) -> None:
    with _db() as connection:
        connection.execute("DELETE FROM oauth_states WHERE expires_at < ?", (int(time.time()),))
        connection.execute(
            "INSERT INTO oauth_states(state, expires_at) VALUES (?, ?)",
            (state, expires_at),
        )


def consume_oauth_state(state: str) -> bool:
    now = int(time.time())
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT expires_at FROM oauth_states WHERE state = ?", (state,)
        ).fetchone()
        connection.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    return row is not None and int(row["expires_at"]) >= now


def _migrate_legacy_account() -> None:
    with _db() as connection:
        legacy = connection.execute(
            "SELECT payload, updated_at FROM tiktok_tokens WHERE slot = 1"
        ).fetchone()
        if legacy is None:
            return
        try:
            tokens = json.loads(_fernet().decrypt(legacy["payload"].encode("ascii")))
        except (InvalidToken, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Legacy TikTok token migration failed safely.") from exc
        open_id = tokens.get("open_id") if isinstance(tokens, dict) else None
        if not isinstance(open_id, str) or not open_id:
            raise RuntimeError("Legacy TikTok account has no open_id; reconnect it before upload.")
        encrypted = _fernet().encrypt(
            json.dumps(tokens, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        connection.execute(
            "INSERT OR IGNORE INTO tiktok_accounts(open_id, payload, updated_at) "
            "VALUES (?, ?, ?)",
            (open_id, encrypted, int(legacy["updated_at"])),
        )
        connection.execute("DELETE FROM tiktok_tokens WHERE slot = 1")


def save_account(tokens: dict[str, Any]) -> None:
    open_id = tokens.get("open_id")
    if not isinstance(open_id, str) or not open_id:
        raise ValueError("TikTok did not return an account open_id.")
    encrypted = _fernet().encrypt(
        json.dumps(tokens, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    with _db() as connection:
        connection.execute(
            "INSERT INTO tiktok_accounts(open_id, payload, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(open_id) DO UPDATE SET payload=excluded.payload, "
            "updated_at=excluded.updated_at",
            (open_id, encrypted, int(time.time())),
        )


def _decode_account(row: sqlite3.Row) -> dict[str, Any]:
    try:
        value = _fernet().decrypt(row["payload"].encode("ascii"))
        account = json.loads(value.decode("utf-8"))
    except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("Could not decrypt the stored TikTok authorization.") from exc
    if not isinstance(account, dict):
        raise RuntimeError("Stored TikTok authorization has an invalid format.")
    return account


def get_account(open_id: str | None = None) -> dict[str, Any] | None:
    with _db() as connection:
        if open_id:
            row = connection.execute(
                "SELECT open_id, payload, updated_at FROM tiktok_accounts WHERE open_id = ?",
                (open_id,),
            ).fetchone()
        else:
            rows = connection.execute(
                "SELECT open_id, payload, updated_at FROM tiktok_accounts ORDER BY updated_at DESC"
            ).fetchall()
            if len(rows) != 1:
                return None
            row = rows[0]
    if row is None:
        return None
    account = _decode_account(row)
    account["open_id"] = row["open_id"]
    return account


def list_accounts() -> list[dict[str, Any]]:
    with _db() as connection:
        rows = connection.execute(
            "SELECT open_id, payload, updated_at FROM tiktok_accounts ORDER BY updated_at DESC"
        ).fetchall()
    result = []
    for row in rows:
        account = _decode_account(row)
        result.append(
            {
                "open_id": row["open_id"],
                "scope": account.get("scope", ""),
                "connected_at": int(row["updated_at"]),
            }
        )
    return result


def delete_account(open_id: str) -> None:
    with _db() as connection:
        connection.execute("DELETE FROM tiktok_accounts WHERE open_id = ?", (open_id,))


def create_draft_job(
    upload_id: str,
    open_id: str,
    editor_job_id: str,
    description: str | None = None,
) -> tuple[dict[str, Any], bool]:
    now = int(time.time())
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT * FROM draft_uploads WHERE open_id = ? AND editor_job_id = ?",
            (open_id, editor_job_id),
        ).fetchone()
        if existing:
            return dict(existing), False
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM draft_uploads WHERE open_id = ? AND created_at >= ? "
            "AND status IN ('PENDING', 'VALIDATING', 'INITIALIZING', 'UPLOADING', 'PROCESSING', 'DRAFT_UPLOADED')",
            (open_id, now - 86400),
        ).fetchone()["count"]
        if int(count) >= 5:
            raise DraftLimitReached("five local drafts are still pending")
        connection.execute(
            "INSERT INTO draft_uploads(id, open_id, editor_job_id, description, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'PENDING', ?, ?)",
            (upload_id, open_id, editor_job_id, description, now, now),
        )
        created = connection.execute(
            "SELECT * FROM draft_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
        connection.execute(
            "INSERT INTO draft_upload_events(upload_id, status, created_at) VALUES (?, 'PENDING', ?)",
            (upload_id, now),
        )
    return dict(created), True


def get_draft_job(upload_id: str) -> dict[str, Any] | None:
    with _db() as connection:
        row = connection.execute(
            "SELECT * FROM draft_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
    return dict(row) if row else None


def find_draft_job(open_id: str, editor_job_id: str) -> dict[str, Any] | None:
    with _db() as connection:
        row = connection.execute(
            "SELECT * FROM draft_uploads WHERE open_id = ? AND editor_job_id = ?",
            (open_id, editor_job_id),
        ).fetchone()
    return dict(row) if row else None


def list_draft_events(upload_id: str) -> list[dict[str, Any]]:
    with _db() as connection:
        rows = connection.execute(
            "SELECT status, tiktok_status, error, created_at FROM draft_upload_events "
            "WHERE upload_id = ? ORDER BY id",
            (upload_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_draft_jobs(open_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    with _db() as connection:
        if open_id:
            rows = connection.execute(
                "SELECT * FROM draft_uploads WHERE open_id = ? ORDER BY created_at DESC LIMIT ?",
                (open_id, limit),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM draft_uploads ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(row) for row in rows]


def pending_draft_jobs() -> list[dict[str, Any]]:
    with _db() as connection:
        rows = connection.execute(
            "SELECT * FROM draft_uploads WHERE status IN "
            "('PENDING', 'VALIDATING', 'INITIALIZING', 'UPLOADING', 'PROCESSING') ORDER BY created_at"
        ).fetchall()
    return [dict(row) for row in rows]


def update_draft_job(upload_id: str, **fields: Any) -> dict[str, Any]:
    allowed = {
        "status",
        "publish_id",
        "file_size",
        "tiktok_status",
        "error",
        "attempts",
        "retry_safe",
    }
    if not fields or not fields.keys() <= allowed:
        raise ValueError("Invalid draft job update.")
    if "retry_safe" in fields:
        fields["retry_safe"] = int(bool(fields["retry_safe"]))
    fields["updated_at"] = int(time.time())
    assignments = ", ".join(f"{column} = ?" for column in fields)
    with _db() as connection:
        current = connection.execute(
            "SELECT status, tiktok_status, error FROM draft_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
        if current is None:
            raise KeyError(upload_id)
        connection.execute(
            f"UPDATE draft_uploads SET {assignments} WHERE id = ?",
            (*fields.values(), upload_id),
        )
        row = connection.execute(
            "SELECT * FROM draft_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
        if any(current[key] != fields.get(key, current[key]) for key in ("status", "tiktok_status", "error")):
            connection.execute(
                "INSERT INTO draft_upload_events(upload_id, status, tiktok_status, error, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    upload_id,
                    row["status"],
                    row["tiktok_status"],
                    row["error"],
                    int(time.time()),
                ),
            )
    if row is None:
        raise KeyError(upload_id)
    return dict(row)


def retry_draft_job(upload_id: str) -> dict[str, Any] | None:
    """Queue a new attempt only when the worker proved init was never started."""
    now = int(time.time())
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM draft_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
        if (
            row is None
            or row["status"] not in {"FAILED", "REQUIRES_REAUTHORIZATION"}
            or not bool(row["retry_safe"])
            or row["publish_id"]
        ):
            return None
        pending = connection.execute(
            "SELECT COUNT(*) AS count FROM draft_uploads WHERE open_id = ? AND created_at >= ? "
            "AND status IN ('PENDING', 'VALIDATING', 'INITIALIZING', 'UPLOADING', 'PROCESSING', 'DRAFT_UPLOADED')",
            (row["open_id"], now - 86400),
        ).fetchone()["count"]
        if int(pending) >= 5:
            raise DraftLimitReached("five local drafts are still pending")
        connection.execute(
            "UPDATE draft_uploads SET status = 'PENDING', error = NULL, retry_safe = 0, updated_at = ? "
            "WHERE id = ?",
            (now, upload_id),
        )
        connection.execute(
            "INSERT INTO draft_upload_events(upload_id, status, created_at) VALUES (?, 'PENDING', ?)",
            (upload_id, now),
        )
        retried = connection.execute(
            "SELECT * FROM draft_uploads WHERE id = ?", (upload_id,)
        ).fetchone()
    return dict(retried) if retried else None
