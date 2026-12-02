from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Small SQLite repository with explicit account namespacing."""

    def __init__(self, path: Path, media_root: Path | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.media_root = media_root.expanduser() if media_root else None
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self.conn:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    session_name TEXT NOT NULL UNIQUE,
                    telegram_user_id INTEGER,
                    username TEXT,
                    first_name TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_connected_at TEXT
                );
                CREATE TABLE IF NOT EXISTS account_settings (
                    account_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    PRIMARY KEY (account_id, key),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS messages (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    sender_id INTEGER,
                    sender_name TEXT,
                    sender_username TEXT,
                    text TEXT NOT NULL DEFAULT '',
                    media_type TEXT,
                    media_path TEXT,
                    timestamp TEXT NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    edited INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (account_id, chat_id, message_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS chats_seen (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    chat_title TEXT,
                    chat_type TEXT NOT NULL DEFAULT 'private',
                    last_seen TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS muted_users (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    muted_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id, user_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS locked_chats (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    locked_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS destroy_exceptions (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS broadcast_exceptions (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS pending_destroy (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    destroy_at INTEGER NOT NULL,
                    PRIMARY KEY (account_id, chat_id, message_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS subscriptions (
                    account_id TEXT PRIMARY KEY,
                    root_account_id TEXT NOT NULL,
                    plan_key TEXT NOT NULL,
                    price_stars INTEGER NOT NULL DEFAULT 0,
                    starts_at TEXT NOT NULL,
                    expires_at TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_by INTEGER NOT NULL,
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE,
                    FOREIGN KEY (root_account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_subscriptions_root
                    ON subscriptions(root_account_id);
                CREATE TABLE IF NOT EXISTS chat_feature_overrides (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    feature TEXT NOT NULL,
                    enabled INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id, feature),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS shortcuts (
                    account_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    content_type TEXT NOT NULL DEFAULT 'text',
                    text TEXT NOT NULL DEFAULT '',
                    media_type TEXT,
                    media_path TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, name),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS mandatory_exceptions (
                    account_id TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, user_id),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS welcome_deliveries (
                    account_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    scope TEXT NOT NULL,
                    welcomed_at TEXT NOT NULL,
                    PRIMARY KEY (account_id, chat_id, user_id, scope),
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS automation_texts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_automation_texts_account
                    ON automation_texts(account_id, id);
                CREATE TABLE IF NOT EXISTS automation_images (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id TEXT NOT NULL,
                    media_path TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (account_id) REFERENCES accounts(account_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_automation_images_account
                    ON automation_images(account_id, id);
                CREATE INDEX IF NOT EXISTS idx_pending_destroy_due
                    ON pending_destroy(destroy_at);
                """
            )
            columns = {
                row["name"]
                for row in self.conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            if "media_path" not in columns:
                self.conn.execute("ALTER TABLE messages ADD COLUMN media_path TEXT")
            if "sender_username" not in columns:
                self.conn.execute("ALTER TABLE messages ADD COLUMN sender_username TEXT")
            subscription_columns = {
                row["name"]
                for row in self.conn.execute("PRAGMA table_info(subscriptions)").fetchall()
            }
            if "price_stars" not in subscription_columns:
                self.conn.execute(
                    "ALTER TABLE subscriptions ADD COLUMN price_stars INTEGER NOT NULL DEFAULT 0"
                )

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def add_account(self, owner_id: int, label: str, phone: str) -> dict[str, Any]:
        account_id = uuid.uuid4().hex[:16]
        session_name = f"account_{account_id}"
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO accounts
                    (account_id, owner_id, label, phone, session_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (account_id, owner_id, label.strip()[:80], phone.strip(), session_name, now_iso()),
            )
        return self.get_account(account_id)

    def get_account(self, account_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?", (account_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_accounts(self, owner_id: int | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM accounts"
        args: tuple[Any, ...] = ()
        if owner_id is not None:
            query += " WHERE owner_id = ?"
            args = (owner_id,)
        query += " ORDER BY created_at DESC"
        with self._lock:
            rows = self.conn.execute(query, args).fetchall()
        return [dict(row) for row in rows]

    def update_account_identity(
        self,
        account_id: str,
        telegram_user_id: int,
        username: str | None,
        first_name: str | None,
    ) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                UPDATE accounts
                SET telegram_user_id = ?, username = ?, first_name = ?,
                    last_connected_at = ?
                WHERE account_id = ?
                """,
                (telegram_user_id, username or "", first_name or "", now_iso(), account_id),
            )

    def set_account_enabled(self, account_id: str, enabled: bool) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "UPDATE accounts SET enabled = ? WHERE account_id = ?",
                (int(enabled), account_id),
            )

    def delete_account(self, account_id: str) -> None:
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM accounts WHERE account_id = ?", (account_id,))

    def get_setting(self, account_id: str, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT value FROM account_settings WHERE account_id = ? AND key = ?",
                (account_id, key),
            ).fetchone()
        return row["value"] if row else default

    def set_setting(self, account_id: str, key: str, value: Any) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO account_settings(account_id, key, value)
                VALUES (?, ?, ?)
                ON CONFLICT(account_id, key) DO UPDATE SET value = excluded.value
                """,
                (account_id, key, str(value)),
            )

    def ownership_rejection_count(self, account_id: str) -> int:
        raw = self.get_setting(account_id, "ownership_rejected_count", "0")
        try:
            return max(0, int(raw or 0))
        except (TypeError, ValueError):
            return 0

    def increment_ownership_rejection(self, account_id: str) -> int:
        count = self.ownership_rejection_count(account_id) + 1
        self.set_setting(account_id, "ownership_rejected_count", count)
        return count

    def get_command_alias(self, account_id: str, key: str, default: str) -> str:
        return str(self.get_setting(account_id, f"command_alias:{key}", default) or default)

    def set_command_alias(self, account_id: str, key: str, value: str) -> None:
        self.set_setting(account_id, f"command_alias:{key}", value.strip()[:80])

    def set_chat_feature_override(
        self, account_id: str, chat_id: int, feature: str, enabled: bool
    ) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO chat_feature_overrides
                    (account_id, chat_id, feature, enabled, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(account_id, chat_id, feature) DO UPDATE SET
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (account_id, chat_id, feature, int(enabled), now_iso()),
            )

    def chat_feature_enabled(
        self,
        account_id: str,
        chat_id: int,
        feature: str,
        global_key: str,
        default: bool,
    ) -> bool:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT enabled FROM chat_feature_overrides
                WHERE account_id = ? AND chat_id = ? AND feature = ?
                """,
                (account_id, chat_id, feature),
            ).fetchone()
        if row is not None:
            return bool(row["enabled"])
        return self.get_setting(account_id, global_key, "1" if default else "0") == "1"

    def has_subscription(self, account_id: str) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM subscriptions WHERE account_id = ?",
                (account_id,),
            ).fetchone()
        return row is not None

    def get_subscription(self, account_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT child.*, root.plan_key AS root_plan_key,
                       root.starts_at AS root_starts_at,
                       root.expires_at AS root_expires_at,
                       root.active AS root_active
                FROM subscriptions child
                JOIN subscriptions root ON root.account_id = child.root_account_id
                WHERE child.account_id = ?
                """,
                (account_id,),
            ).fetchone()
        return dict(row) if row else None

    def subscription_active(self, account_id: str, at: datetime | None = None) -> bool:
        subscription = self.get_subscription(account_id)
        if not subscription or not subscription["active"] or not subscription["root_active"]:
            return False
        expires_at = subscription["root_expires_at"]
        if not expires_at:
            return True
        current = at or datetime.now(timezone.utc)
        try:
            expiry = datetime.fromisoformat(str(expires_at))
        except ValueError:
            return False
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        return expiry > current

    def activate_subscription(
        self,
        account_id: str,
        plan_key: str,
        duration_days: int | None,
        created_by: int,
        price_stars: int = 0,
    ) -> dict[str, Any]:
        existing = self.get_subscription(account_id)
        now = datetime.now(timezone.utc)
        start = now
        if existing and existing["root_account_id"] == account_id:
            current_expiry = existing["root_expires_at"]
            if current_expiry:
                try:
                    parsed = datetime.fromisoformat(str(current_expiry))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    if parsed > now:
                        start = parsed
                except ValueError:
                    pass
        expires = None if duration_days is None else start + timedelta(days=duration_days)
        starts_at = now_iso()
        expires_at = expires.isoformat() if expires else None
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO subscriptions
                    (account_id, root_account_id, plan_key, price_stars, starts_at,
                     expires_at, active, created_by)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    root_account_id = excluded.root_account_id,
                    plan_key = excluded.plan_key,
                    price_stars = excluded.price_stars,
                    starts_at = excluded.starts_at,
                    expires_at = excluded.expires_at,
                    active = 1,
                    created_by = excluded.created_by
                """,
                (
                    account_id,
                    account_id,
                    plan_key,
                    price_stars,
                    starts_at,
                    expires_at,
                    created_by,
                ),
            )
        return self.get_subscription(account_id) or {}

    def add_subscription_account(
        self, account_id: str, root_account_id: str, created_by: int
    ) -> dict[str, Any]:
        if account_id == root_account_id:
            raise ValueError("The additional account must be different from the primary account.")
        if not self.subscription_active(root_account_id):
            raise ValueError("The primary account subscription is not active.")
        if self.has_subscription(account_id):
            raise ValueError("This account already has a subscription.")
        root = self.get_subscription(root_account_id)
        if not root:
            raise ValueError("The primary account has no subscription.")
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO subscriptions
                    (account_id, root_account_id, plan_key, price_stars, starts_at,
                     expires_at, active, created_by)
                VALUES (?, ?, 'addon', 50, ?, ?, 1, ?)
                """,
                (
                    account_id,
                    root_account_id,
                    now_iso(),
                    root["root_expires_at"],
                    created_by,
                ),
            )
        return self.get_subscription(account_id) or {}

    def deactivate_subscription(self, account_id: str) -> bool:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "UPDATE subscriptions SET active = 0 WHERE account_id = ?",
                (account_id,),
            )
        return cursor.rowcount > 0

    def list_subscriptions(self, owner_id: int | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT s.*, a.label, a.owner_id, root_a.label AS root_label,
                   root_s.plan_key AS root_plan_key,
                   root_s.expires_at AS root_expires_at,
                   root_s.active AS root_active
            FROM subscriptions s
            JOIN accounts a ON a.account_id = s.account_id
            JOIN subscriptions root_s ON root_s.account_id = s.root_account_id
            JOIN accounts root_a ON root_a.account_id = s.root_account_id
        """
        args: tuple[Any, ...] = ()
        if owner_id is not None:
            query += " WHERE a.owner_id = ?"
            args = (owner_id,)
        query += " ORDER BY root_s.expires_at IS NULL DESC, root_s.expires_at DESC"
        with self._lock:
            rows = self.conn.execute(query, args).fetchall()
        return [dict(row) for row in rows]

    def save_message(
        self,
        account_id: str,
        chat_id: int,
        message_id: int,
        sender_id: int | None,
        sender_name: str,
        text: str,
        media_type: str | None,
        media_path: str | None = None,
        timestamp: str | None = None,
        sender_username: str | None = None,
    ) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO messages
                    (account_id, chat_id, message_id, sender_id, sender_name, sender_username,
                    text, media_type, media_path, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id, chat_id, message_id) DO UPDATE SET
                    sender_id = excluded.sender_id,
                    sender_name = excluded.sender_name,
                    sender_username = excluded.sender_username,
                    text = excluded.text,
                    media_type = excluded.media_type,
                    media_path = excluded.media_path,
                    timestamp = excluded.timestamp
                """,
                (
                    account_id,
                    chat_id,
                    message_id,
                    sender_id,
                    sender_name,
                    sender_username,
                    text or "",
                    media_type,
                    media_path,
                    timestamp or now_iso(),
                ),
            )

    def get_message(self, account_id: str, chat_id: int, message_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT * FROM messages
                WHERE account_id = ? AND chat_id = ? AND message_id = ?
                """,
                (account_id, chat_id, message_id),
            ).fetchone()
        return dict(row) if row else None

    def find_private_messages_by_id(
        self, account_id: str, message_id: int
    ) -> list[dict[str, Any]]:
        """Find stored private messages when Telegram omits the chat ID on deletion."""
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT m.*
                FROM messages AS m
                JOIN chats_seen AS c
                  ON c.account_id = m.account_id AND c.chat_id = m.chat_id
                WHERE m.account_id = ?
                  AND m.message_id = ?
                  AND c.chat_type = 'private'
                ORDER BY m.timestamp DESC
                """,
                (account_id, message_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_deleted(self, account_id: str, chat_id: int, message_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                UPDATE messages SET deleted = 1
                WHERE account_id = ? AND chat_id = ? AND message_id = ?
                """,
                (account_id, chat_id, message_id),
            )

    def mark_edited(self, account_id: str, chat_id: int, message_id: int, text: str) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                UPDATE messages SET text = ?, edited = 1
                WHERE account_id = ? AND chat_id = ? AND message_id = ?
                """,
                (text or "", account_id, chat_id, message_id),
            )

    def touch_chat(self, account_id: str, chat_id: int, title: str, chat_type: str) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO chats_seen(account_id, chat_id, chat_title, chat_type, last_seen)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(account_id, chat_id) DO UPDATE SET
                    chat_title = excluded.chat_title,
                    chat_type = excluded.chat_type,
                    last_seen = excluded.last_seen
                """,
                (account_id, chat_id, title, chat_type or "private", now_iso()),
            )

    def list_chats(self, account_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT * FROM chats_seen
                WHERE account_id = ? ORDER BY last_seen DESC LIMIT 100
                """,
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def is_private_chat(self, account_id: str, chat_id: int) -> bool:
        return self.chat_type(account_id, chat_id) == "private"

    def chat_type(self, account_id: str, chat_id: int) -> str | None:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT chat_type FROM chats_seen
                WHERE account_id = ? AND chat_id = ?
                """,
                (account_id, chat_id),
            ).fetchone()
        return str(row["chat_type"]) if row else None

    def is_monitorable_chat(self, account_id: str, chat_id: int) -> bool:
        # Telegram user/private peer IDs are positive; groups and channels use
        # negative IDs. Keep this guard independent of cached chat metadata so
        # an old or misclassified row can never re-enable group monitoring.
        try:
            if int(chat_id) <= 0:
                return False
        except (TypeError, ValueError):
            return False
        return self.is_private_chat(account_id, chat_id)

    def save_shortcut(
        self,
        account_id: str,
        name: str,
        content_type: str,
        text: str = "",
        media_type: str | None = None,
        media_path: str | None = None,
    ) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO shortcuts
                    (account_id, name, content_type, text, media_type, media_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id, name) DO UPDATE SET
                    content_type = excluded.content_type,
                    text = excluded.text,
                    media_type = excluded.media_type,
                    media_path = excluded.media_path,
                    created_at = excluded.created_at
                """,
                (
                    account_id,
                    name.strip()[:80],
                    content_type,
                    text or "",
                    media_type,
                    media_path,
                    now_iso(),
                ),
            )

    def get_shortcut(self, account_id: str, name: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM shortcuts WHERE account_id = ? AND name = ?",
                (account_id, name.strip()),
            ).fetchone()
        return dict(row) if row else None

    def list_shortcuts(self, account_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM shortcuts WHERE account_id = ? ORDER BY name",
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_shortcut(self, account_id: str, name: str) -> bool:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "DELETE FROM shortcuts WHERE account_id = ? AND name = ?",
                (account_id, name.strip()),
            )
        return cursor.rowcount > 0

    def clear_shortcuts(self, account_id: str) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "DELETE FROM shortcuts WHERE account_id = ?", (account_id,)
            )
        return cursor.rowcount

    def add_automation_text(self, account_id: str, text: str) -> dict[str, Any]:
        value = text.strip()[:4000]
        if not value:
            raise ValueError("Automation text cannot be empty.")
        with self._lock, self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO automation_texts(account_id, text, created_at)
                VALUES (?, ?, ?)
                """,
                (account_id, value, now_iso()),
            )
            text_id = int(cursor.lastrowid)
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM automation_texts WHERE id = ? AND account_id = ?",
                (text_id, account_id),
            ).fetchone()
        return dict(row) if row else {"id": text_id, "account_id": account_id, "text": value}

    def add_automation_texts(self, account_id: str, texts: list[str]) -> int:
        values = [text.strip()[:4000] for text in texts if text and text.strip()]
        if not values:
            return 0
        with self._lock, self.conn:
            self.conn.executemany(
                """
                INSERT INTO automation_texts(account_id, text, created_at)
                VALUES (?, ?, ?)
                """,
                ((account_id, value, now_iso()) for value in values),
            )
        return len(values)

    def list_automation_texts(self, account_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT * FROM automation_texts
                WHERE account_id = ? ORDER BY id
                """,
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_automation_text(self, account_id: str, selector: str) -> dict[str, Any] | None:
        rows = self.list_automation_texts(account_id)
        value = selector.strip()
        selected: dict[str, Any] | None = None
        try:
            position = int(value)
        except ValueError:
            position = 0
        if 1 <= position <= len(rows):
            selected = rows[position - 1]
        else:
            selected = next((row for row in rows if row["text"] == value), None)
        if not selected:
            return None
        with self._lock, self.conn:
            self.conn.execute(
                "DELETE FROM automation_texts WHERE account_id = ? AND id = ?",
                (account_id, selected["id"]),
            )
        return selected

    def clear_automation_texts(self, account_id: str) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "DELETE FROM automation_texts WHERE account_id = ?", (account_id,)
            )
        return cursor.rowcount

    def add_automation_image(self, account_id: str, media_path: str) -> dict[str, Any]:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO automation_images(account_id, media_path, created_at)
                VALUES (?, ?, ?)
                """,
                (account_id, media_path, now_iso()),
            )
            image_id = int(cursor.lastrowid)
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM automation_images WHERE id = ? AND account_id = ?",
                (image_id, account_id),
            ).fetchone()
        return dict(row) if row else {
            "id": image_id,
            "account_id": account_id,
            "media_path": media_path,
        }

    def list_automation_images(self, account_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT * FROM automation_images
                WHERE account_id = ? ORDER BY id
                """,
                (account_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_automation_image(self, account_id: str, image_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM automation_images WHERE account_id = ? AND id = ?",
                (account_id, image_id),
            ).fetchone()
        if not row:
            return None
        with self._lock, self.conn:
            self.conn.execute(
                "DELETE FROM automation_images WHERE account_id = ? AND id = ?",
                (account_id, image_id),
            )
        return dict(row)

    def clear_automation_images(self, account_id: str) -> list[str]:
        rows = self.list_automation_images(account_id)
        with self._lock, self.conn:
            self.conn.execute(
                "DELETE FROM automation_images WHERE account_id = ?", (account_id,)
            )
        return [str(row["media_path"]) for row in rows]

    def mandatory_enabled(self, account_id: str) -> bool:
        return self.get_setting(account_id, "mandatory_enabled", "0") == "1"

    def mandatory_chat(self, account_id: str) -> str:
        return str(self.get_setting(account_id, "mandatory_chat", "") or "").strip()

    def mandatory_message(self, account_id: str) -> str:
        return str(
            self.get_setting(
                account_id,
                "mandatory_message",
                "يجب الاشتراك أولاً في القناة أو المجموعة المحددة.",
            )
            or ""
        )

    def add_mandatory_exception(self, account_id: str, user_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO mandatory_exceptions(account_id, user_id, created_at)
                VALUES (?, ?, ?)
                """,
                (account_id, user_id, now_iso()),
            )

    def remove_mandatory_exception(self, account_id: str, user_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "DELETE FROM mandatory_exceptions WHERE account_id = ? AND user_id = ?",
                (account_id, user_id),
            )

    def is_mandatory_exception(self, account_id: str, user_id: int) -> bool:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT 1 FROM mandatory_exceptions
                WHERE account_id = ? AND user_id = ?
                """,
                (account_id, user_id),
            ).fetchone()
        return row is not None

    def list_mandatory_exceptions(self, account_id: str) -> list[int]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT user_id FROM mandatory_exceptions WHERE account_id = ?",
                (account_id,),
            ).fetchall()
        return [int(row["user_id"]) for row in rows]

    def welcome_was_delivered(
        self, account_id: str, chat_id: int, user_id: int, scope: str
    ) -> bool:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT 1 FROM welcome_deliveries
                WHERE account_id = ? AND chat_id = ? AND user_id = ? AND scope = ?
                """,
                (account_id, chat_id, user_id, scope),
            ).fetchone()
        return row is not None

    def mark_welcome_delivered(
        self, account_id: str, chat_id: int, user_id: int, scope: str
    ) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO welcome_deliveries
                    (account_id, chat_id, user_id, scope, welcomed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (account_id, chat_id, user_id, scope, now_iso()),
            )

    def get_all_pending_destroy(self, account_id: str) -> list[tuple[int, int]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT chat_id, message_id FROM pending_destroy
                WHERE account_id = ?
                """,
                (account_id,),
            ).fetchall()
        return [(int(row["chat_id"]), int(row["message_id"])) for row in rows]

    def list_destroy_exceptions(self, account_id: str) -> list[int]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT chat_id FROM destroy_exceptions WHERE account_id = ?",
                (account_id,),
            ).fetchall()
        return [int(row["chat_id"]) for row in rows]

    def clear_destroy_exceptions(self, account_id: str) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "DELETE FROM destroy_exceptions WHERE account_id = ?", (account_id,)
            )
        return cursor.rowcount

    def clear_broadcast_exceptions(self, account_id: str) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "DELETE FROM broadcast_exceptions WHERE account_id = ?", (account_id,)
            )
        return cursor.rowcount

    def cleanup_old_data(self, retention_days: int) -> int:
        if retention_days <= 0:
            return 0
        cutoff = (
            datetime.now(timezone.utc).timestamp() - retention_days * 24 * 60 * 60
        )
        cutoff_iso = datetime.fromtimestamp(cutoff, timezone.utc).isoformat()
        with self._lock, self.conn:
            media_rows = self.conn.execute(
                """
                SELECT DISTINCT media_path
                FROM messages
                WHERE timestamp < ?
                  AND media_path IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM pending_destroy p
                      WHERE p.account_id = messages.account_id
                        AND p.chat_id = messages.chat_id
                        AND p.message_id = messages.message_id
                  )
                """,
                (cutoff_iso,),
            ).fetchall()
            media_paths = [
                str(row["media_path"])
                for row in media_rows
                if row["media_path"]
            ]
            cursor = self.conn.execute(
                """
                DELETE FROM messages
                WHERE timestamp < ?
                  AND NOT EXISTS (
                      SELECT 1 FROM pending_destroy p
                      WHERE p.account_id = messages.account_id
                        AND p.chat_id = messages.chat_id
                        AND p.message_id = messages.message_id
                  )
                """,
                (cutoff_iso,),
            )
            self.conn.execute(
                "DELETE FROM chats_seen WHERE last_seen < ?", (cutoff_iso,)
            )
        self._remove_unreferenced_media(media_paths)
        return cursor.rowcount

    def _remove_unreferenced_media(self, media_paths: list[str]) -> None:
        if not self.media_root or not media_paths:
            return
        try:
            media_root = self.media_root.resolve()
        except OSError:
            return
        for raw_path in set(media_paths):
            candidate = Path(raw_path)
            try:
                resolved = candidate.resolve()
                if not resolved.is_relative_to(media_root):
                    continue
                if not resolved.is_file():
                    continue
                with self._lock:
                    still_referenced = self.conn.execute(
                        """
                        SELECT 1 FROM messages WHERE media_path = ?
                        UNION ALL
                        SELECT 1 FROM shortcuts WHERE media_path = ?
                        UNION ALL
                        SELECT 1 FROM automation_images WHERE media_path = ?
                        UNION ALL
                        SELECT 1 FROM account_settings
                        WHERE key = 'edit_image_path' AND value = ?
                        LIMIT 1
                        """,
                        (raw_path, raw_path, raw_path, raw_path),
                    ).fetchone()
                if still_referenced:
                    continue
                resolved.unlink()
            except OSError:
                continue

    def add_broadcast_exception(self, account_id: str, chat_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO broadcast_exceptions(account_id, chat_id, created_at)
                VALUES (?, ?, ?)
                """,
                (account_id, chat_id, now_iso()),
            )

    def remove_broadcast_exception(self, account_id: str, chat_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                DELETE FROM broadcast_exceptions
                WHERE account_id = ? AND chat_id = ?
                """,
                (account_id, chat_id),
            )

    def list_broadcast_exceptions(self, account_id: str) -> list[int]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT chat_id FROM broadcast_exceptions
                WHERE account_id = ? ORDER BY chat_id
                """,
                (account_id,),
            ).fetchall()
        return [int(row["chat_id"]) for row in rows]

    def broadcast_recipients(
        self,
        account_id: str,
        account_user_id: int,
        since_iso: str | None = None,
    ) -> list[tuple[int, str]]:
        # ``since_iso`` remains accepted for compatibility; broadcasts now
        # target every known private chat instead of applying a lookback limit.
        del since_iso
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT s.chat_id, s.chat_title
                FROM chats_seen s
                WHERE s.account_id = ?
                  AND s.chat_type = 'private'
                  AND s.chat_id != ?
                  AND NOT EXISTS (
                      SELECT 1 FROM broadcast_exceptions e
                      WHERE e.account_id = s.account_id AND e.chat_id = s.chat_id
                  )
                ORDER BY s.last_seen DESC
                """,
                (account_id, account_user_id),
            ).fetchall()
        return [(int(row["chat_id"]), row["chat_title"] or "") for row in rows]

    def reset_automation_delays(self, account_id: str) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                """
                DELETE FROM account_settings
                WHERE account_id = ?
                  AND (
                      key = 'automation_delay'
                      OR key LIKE 'automation_delay_%'
                  )
                """,
                (account_id,),
            )
        return cursor.rowcount

    def mute_user(self, account_id: str, chat_id: int, user_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO muted_users(account_id, chat_id, user_id, muted_at)
                VALUES (?, ?, ?, ?)
                """,
                (account_id, chat_id, user_id, now_iso()),
            )

    def unmute_user(self, account_id: str, chat_id: int, user_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                DELETE FROM muted_users
                WHERE account_id = ? AND chat_id = ? AND user_id = ?
                """,
                (account_id, chat_id, user_id),
            )

    def is_muted(self, account_id: str, chat_id: int, user_id: int) -> bool:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT 1 FROM muted_users
                WHERE account_id = ? AND chat_id = ? AND user_id = ?
                """,
                (account_id, chat_id, user_id),
            ).fetchone()
        return row is not None

    def list_muted(self, account_id: str) -> list[tuple[int, int]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT chat_id, user_id FROM muted_users WHERE account_id = ?",
                (account_id,),
            ).fetchall()
        return [(row["chat_id"], row["user_id"]) for row in rows]

    def clear_muted(self, account_id: str) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                "DELETE FROM muted_users WHERE account_id = ?", (account_id,)
            )
        return cursor.rowcount

    def clear_muted_for_chat(self, account_id: str, chat_id: int) -> int:
        with self._lock, self.conn:
            cursor = self.conn.execute(
                """
                DELETE FROM muted_users
                WHERE account_id = ? AND chat_id = ?
                """,
                (account_id, chat_id),
            )
        return cursor.rowcount

    def lock_chat(self, account_id: str, chat_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO locked_chats(account_id, chat_id, locked_at)
                VALUES (?, ?, ?)
                """,
                (account_id, chat_id, now_iso()),
            )

    def unlock_chat(self, account_id: str, chat_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "DELETE FROM locked_chats WHERE account_id = ? AND chat_id = ?",
                (account_id, chat_id),
            )

    def is_locked(self, account_id: str, chat_id: int) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM locked_chats WHERE account_id = ? AND chat_id = ?",
                (account_id, chat_id),
            ).fetchone()
        return row is not None

    def set_destroy_exception(self, account_id: str, chat_id: int, enabled: bool) -> None:
        with self._lock, self.conn:
            if enabled:
                self.conn.execute(
                    """
                    INSERT OR REPLACE INTO destroy_exceptions(account_id, chat_id, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (account_id, chat_id, now_iso()),
                )
            else:
                self.conn.execute(
                    "DELETE FROM destroy_exceptions WHERE account_id = ? AND chat_id = ?",
                    (account_id, chat_id),
                )

    def is_destroy_excepted(self, account_id: str, chat_id: int) -> bool:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT 1 FROM destroy_exceptions
                WHERE account_id = ? AND chat_id = ?
                """,
                (account_id, chat_id),
            ).fetchone()
        return row is not None

    def schedule_destroy(self, account_id: str, chat_id: int, message_id: int, delay: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO pending_destroy
                    (account_id, chat_id, message_id, destroy_at)
                VALUES (?, ?, ?, ?)
                """,
                (account_id, chat_id, message_id, int(time.time()) + max(0, delay)),
            )

    def due_destroy(self, now: int | None = None) -> list[tuple[str, int, int]]:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT account_id, chat_id, message_id FROM pending_destroy
                WHERE destroy_at <= ?
                """,
                (now or int(time.time()),),
            ).fetchall()
        return [(row["account_id"], row["chat_id"], row["message_id"]) for row in rows]

    def remove_pending_destroy(self, account_id: str, chat_id: int, message_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                """
                DELETE FROM pending_destroy
                WHERE account_id = ? AND chat_id = ? AND message_id = ?
                """,
                (account_id, chat_id, message_id),
            )