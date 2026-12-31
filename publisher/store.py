"""SQLite persistence for OAuth accounts and TikTok draft upload jobs."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

# Ruta de la base de datos (se puede sobrescribir en pruebas mediante monkeypatch).
DATABASE_PATH = Path(os.getenv("PUBLISHER_DATABASE", "/data/publisher.sqlite3"))


def _get_database_path() -> Path:
    """Lee la ruta de la base de datos desde el entorno en cada llamada."""
    return Path(os.getenv("PUBLISHER_DATABASE", "/data/publisher.sqlite3"))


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
    db_path = DATABASE_PATH
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=15)
    connection.row_factory = sqlite3.Row
    db_path.chmod(0o600)
    return connection


def save_oauth_state(state: str, expires_at: int, code_verifier: str | None = None) -> None:
    with _db() as connection:
        connection.execute("DELETE FROM oauth_states WHERE expires_at < ?", (int(time.time()),))
        connection.execute(
            "INSERT INTO oauth_states(state, expires_at, code_verifier) VALUES (?, ?, ?)",
            (state, expires_at, code_verifier),
        )


def consume_oauth_state_record(state: str) -> dict[str, Any] | None:
    now = int(time.time())
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT state, expires_at, code_verifier FROM oauth_states WHERE state = ?",
            (state,),
        ).fetchone()
        connection.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    if row is None or int(row["expires_at"]) < now:
        return None
    return dict(row)


def consume_oauth_state(state: str) -> bool:
    return consume_oauth_state_record(state) is not None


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
    *,
    mode: str = "draft",
    title: str | None = None,
    privacy_level: str | None = None,
    disable_comment: bool = False,
    disable_duet: bool = False,
    disable_stitch: bool = False,
) -> tuple[dict[str, Any], bool]:
    if mode not in {"draft", "direct"}:
        raise ValueError("Invalid publish mode.")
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
            "AND status IN ('PENDING', 'VALIDATING', 'INITIALIZING', 'UPLOADING', 'PROCESSING', 'DRAFT_UPLOADED', 'PUBLISHED')",
            (open_id, now - 86400),
        ).fetchone()["count"]
        if int(count) >= 5:
            raise DraftLimitReached("five local drafts are still pending")
        connection.execute(
            "INSERT INTO draft_uploads(id, open_id, editor_job_id, description, status, "
            "mode, title, privacy_level, disable_comment, disable_duet, disable_stitch, "
            "created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'PENDING', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                upload_id,
                open_id,
                editor_job_id,
                description,
                mode,
                title,
                privacy_level,
                int(bool(disable_comment)),
                int(bool(disable_duet)),
                int(bool(disable_stitch)),
                now,
                now,
            ),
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
            "AND status IN ('PENDING', 'VALIDATING', 'INITIALIZING', 'UPLOADING', 'PROCESSING', 'DRAFT_UPLOADED', 'PUBLISHED')",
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


# ---------------------------------------------------------------------------
# Publicaciones de Buffer
# ---------------------------------------------------------------------------

def _ensure_buffer_tables() -> None:
    """Crea la tabla de publicaciones de Buffer si no existe."""
    with _db() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS buffer_publications ("
            "publication_id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, "
            "media_id TEXT NOT NULL, text TEXT, method TEXT NOT NULL, "
            "scheduled_at TEXT, status TEXT NOT NULL, buffer_update_id TEXT, "
            "error TEXT, tiktok_status TEXT, local_job_id TEXT, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
            "UNIQUE(local_job_id))"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS ix_buffer_publications_local_job "
            "ON buffer_publications(local_job_id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS ix_buffer_publications_status "
            "ON buffer_publications(status)"
        )


def create_buffer_publication(publication: dict[str, Any]) -> dict[str, Any]:
    """Crea un registro de publicaci\u00f3n de Buffer (idempotente por local_job_id)."""
    _ensure_buffer_tables()
    now = int(time.time())
    with _db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT * FROM buffer_publications WHERE local_job_id = ?",
            (publication.get("local_job_id"),),
        ).fetchone()
        if existing:
            return dict(existing)
        connection.execute(
            "INSERT INTO buffer_publications("
            "publication_id, channel_id, media_id, text, method, scheduled_at, "
            "status, buffer_update_id, error, local_job_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                publication["publication_id"],
                publication["channel_id"],
                publication["media_id"],
                publication.get("text"),
                publication["method"],
                publication.get("scheduled_at"),
                publication["status"],
                publication.get("buffer_update_id"),
                publication.get("error"),
                publication["local_job_id"],
                str(now),
                str(now),
            ),
        )
        row = connection.execute(
            "SELECT * FROM buffer_publications WHERE publication_id = ?",
            (publication["publication_id"],),
        ).fetchone()
    return dict(row) if row else dict(publication)


def get_buffer_publication(publication_id: str) -> dict[str, Any] | None:
    """Obtiene una publicaci\u00f3n de Buffer por su ID."""
    _ensure_buffer_tables()
    with _db() as connection:
        row = connection.execute(
            "SELECT * FROM buffer_publications WHERE publication_id = ?",
            (publication_id,),
        ).fetchone()
    return dict(row) if row else None


def find_buffer_publication_by_job(local_job_id: str) -> dict[str, Any] | None:
    """Busca una publicaci\u00f3n de Buffer por el ID del job local (idempotencia)."""
    _ensure_buffer_tables()
    with _db() as connection:
        row = connection.execute(
            "SELECT * FROM buffer_publications WHERE local_job_id = ?",
            (local_job_id,),
        ).fetchone()
    return dict(row) if row else None


def update_buffer_publication(
    publication_id: str, **fields: Any
) -> dict[str, Any] | None:
    """Actualiza campos de una publicaci\u00f3n de Buffer."""
    _ensure_buffer_tables()
    allowed = {
        "status",
        "buffer_update_id",
        "error",
        "tiktok_status",
        "media_id",
        "channel_id",
        "method",
        "scheduled_at",
        "text",
        "updated_at",
    }
    if not fields or not fields.keys() <= allowed:
        raise ValueError("Invalid buffer publication update.")
    fields["updated_at"] = str(int(time.time()))
    assignments = ", ".join(f"{column} = ?" for column in fields)
    with _db() as connection:
        current = connection.execute(
            "SELECT status, error FROM buffer_publications WHERE publication_id = ?",
            (publication_id,),
        ).fetchone()
        if current is None:
            return None
        connection.execute(
            f"UPDATE buffer_publications SET {assignments} WHERE publication_id = ?",
            (*fields.values(), publication_id),
        )
        row = connection.execute(
            "SELECT * FROM buffer_publications WHERE publication_id = ?",
            (publication_id,),
        ).fetchone()
    return dict(row) if row else None


def list_buffer_publications(limit: int = 50) -> list[dict[str, Any]]:
    """Lista publicaciones de Buffer ordenadas por creaci\u00f3n."""
    _ensure_buffer_tables()
    with _db() as connection:
        rows = connection.execute(
            "SELECT * FROM buffer_publications ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def initialize_storage() -> None:
    """Create current tables and migrate the former singleton token record."""
    _ensure_buffer_tables()
    with _db() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS oauth_states ("
            "state TEXT PRIMARY KEY, expires_at INTEGER NOT NULL, code_verifier TEXT)"
        )
        oauth_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(oauth_states)")
        }
        if "code_verifier" not in oauth_columns:
            connection.execute("ALTER TABLE oauth_states ADD COLUMN code_verifier TEXT")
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
            "mode TEXT NOT NULL DEFAULT 'draft', title TEXT, privacy_level TEXT, "
            "disable_comment INTEGER NOT NULL DEFAULT 0, "
            "disable_duet INTEGER NOT NULL DEFAULT 0, "
            "disable_stitch INTEGER NOT NULL DEFAULT 0, "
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
        if "mode" not in columns:
            connection.execute(
                "ALTER TABLE draft_uploads ADD COLUMN mode TEXT NOT NULL DEFAULT 'draft'"
            )
        if "title" not in columns:
            connection.execute("ALTER TABLE draft_uploads ADD COLUMN title TEXT")
        if "privacy_level" not in columns:
            connection.execute("ALTER TABLE draft_uploads ADD COLUMN privacy_level TEXT")
        if "disable_comment" not in columns:
            connection.execute(
                "ALTER TABLE draft_uploads ADD COLUMN disable_comment INTEGER NOT NULL DEFAULT 0"
            )
        if "disable_duet" not in columns:
            connection.execute(
                "ALTER TABLE draft_uploads ADD COLUMN disable_duet INTEGER NOT NULL DEFAULT 0"
            )
        if "disable_stitch" not in columns:
            connection.execute(
                "ALTER TABLE draft_uploads ADD COLUMN disable_stitch INTEGER NOT NULL DEFAULT 0"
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
