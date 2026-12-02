from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .operations import format_saved_notice, saved_content_type

log = logging.getLogger("business-guard-userbot")
IMAGE_RETENTION_DAYS = 20


def _managed_file(db: Any, raw_path: Any) -> Path | None:
    if not raw_path or not getattr(db, "media_root", None):
        return None
    try:
        root = Path(db.media_root).expanduser().resolve()
        path = Path(str(raw_path)).expanduser().resolve()
        return path if path.is_relative_to(root) and path.is_file() else None
    except (OSError, RuntimeError, ValueError):
        return None


def _forget_message_media(db: Any, account_id: str, chat_id: int, message_id: int) -> str | None:
    with db._lock, db.conn:
        row = db.conn.execute(
            "SELECT media_path FROM messages WHERE account_id = ? AND chat_id = ? AND message_id = ?",
            (account_id, chat_id, message_id),
        ).fetchone()
        if not row or not row["media_path"]:
            return None
        path = str(row["media_path"])
        db.conn.execute(
            "UPDATE messages SET media_path = NULL WHERE account_id = ? AND chat_id = ? AND message_id = ?",
            (account_id, chat_id, message_id),
        )
    return path


def _remove_unreferenced(db: Any, raw_path: Any) -> None:
    if raw_path:
        db._remove_unreferenced_media([str(raw_path)])


def install_storage_policy(db: Any) -> None:
    """Expire local image archives after 20 days and remove copies after Saved Messages delivery."""
    from . import events as event_module

    # Media from restricted-link/manual saves exists only to upload it to Saved
    # Messages. Drop the local temporary file as soon as Telegram accepts it.
    for function_name in ("save_message_media", "save_story_from_link"):
        original = getattr(event_module, function_name)

        async def send_then_cleanup(*args: Any, _original: Any = original, **kwargs: Any) -> Any:
            path = await _original(*args, **kwargs)
            _remove_unreferenced(db, path)
            return path

        setattr(event_module, function_name, send_then_cleanup)

    async def deliver_ephemeral_media(
        handler: Any, media_path: str, chat_id: int, message_id: int
    ) -> None:
        saved = handler.db.get_message(handler.account_id, chat_id, message_id)
        try:
            caption = format_saved_notice(
                str(saved_content_type(saved) if saved else "صورة"),
                saved.get("sender_username") if saved else None,
                saved.get("sender_id") if saved else None,
                saved.get("timestamp") if saved else None,
                content=saved.get("text") if saved else None,
                username_missing_label="المستخدم لا يمتلك يوزر" if saved else "غير متوفر",
            )
            await handler.client.send_file("me", media_path, caption=caption)
        except Exception as exc:
            log.warning(
                "ephemeral media delivery failed for %s/%s/%s: %s",
                handler.account_id,
                chat_id,
                message_id,
                exc,
            )
            return

        # Keep the message snapshot for notifications but stop referencing the
        # local file after the same media has been safely delivered to Telegram.
        original_path = _forget_message_media(
            handler.db, handler.account_id, chat_id, message_id
        ) or media_path
        _remove_unreferenced(handler.db, original_path)

    event_module.AccountHandlers._deliver_ephemeral_media = deliver_ephemeral_media

    async def save_replied_media(handler: Any, message: Any, chat_id: int) -> None:
        if (
            not message.out
            or handler._is_control_command(getattr(message, "raw_text", None) or "")
            or not handler.db.chat_feature_enabled(
                handler.account_id, chat_id, "save_replied_media", "save_replied_media", False
            )
            or not message.is_reply
        ):
            return
        reply = await message.get_reply_message()
        if not reply or not getattr(reply, "media", None):
            return
        media_type = event_module._media_type(reply)
        media_path = await handler._archive_media(reply, chat_id, media_type, force=True)
        if not media_path:
            return
        sender = await event_module.resolve_message_sender(handler.client, reply)
        handler.db.save_message(
            handler.account_id,
            chat_id,
            reply.id,
            reply.sender_id,
            event_module._sender_name(reply, sender),
            reply.raw_text or "",
            media_type,
            media_path,
            reply.date.isoformat() if reply.date else None,
            sender_username=event_module._sender_username(reply, sender),
        )
        caption = format_saved_notice(
            saved_content_type(reply),
            getattr(sender, "username", None),
            reply.sender_id or getattr(sender, "id", None),
            getattr(reply, "date", None),
            content=reply.raw_text or "",
            username_missing_label="المستخدم لا يمتلك يوزر" if sender is not None else "غير متوفر",
        )
        try:
            await handler.client.send_file("me", media_path, caption=caption)
        except Exception as exc:
            log.warning("replied media delivery failed: %s", exc)
            return
        original_path = _forget_message_media(
            handler.db, handler.account_id, chat_id, int(reply.id)
        ) or media_path
        _remove_unreferenced(handler.db, original_path)

    event_module.AccountHandlers._save_replied_media = save_replied_media

    original_featured_copy = event_module.AccountHandlers._send_featured_copy

    async def featured_copy_then_cleanup(
        handler: Any, reply: Any, source_chat_id: int
    ) -> None:
        await original_featured_copy(handler, reply, source_chat_id)
        message_id = int(getattr(reply, "id", 0) or 0)
        if not message_id:
            return
        saved = handler.db.get_message(handler.account_id, source_chat_id, message_id)
        path = saved.get("media_path") if saved else None
        if path:
            path = _forget_message_media(
                handler.db, handler.account_id, source_chat_id, message_id
            ) or path
        else:
            media_type = event_module._media_type(reply)
            if media_type:
                path = (
                    handler.settings.media_dir
                    / handler.account_id
                    / str(source_chat_id)
                    / f"{message_id}-{media_type}"
                )
        _remove_unreferenced(handler.db, path)

    event_module.AccountHandlers._send_featured_copy = featured_copy_then_cleanup


def cleanup_saved_images(db: Any, retention_days: int = IMAGE_RETENTION_DAYS) -> int:
    """Delete local image files and automation-image records older than retention."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
    paths: list[str] = []
    with db._lock, db.conn:
        rows = db.conn.execute(
            "SELECT media_path FROM automation_images WHERE created_at < ?",
            (cutoff,),
        ).fetchall()
        paths.extend(str(row["media_path"]) for row in rows if row["media_path"])
        db.conn.execute("DELETE FROM automation_images WHERE created_at < ?", (cutoff,))

        # Preserve message records and their notification metadata, but drop
        # locally cached photo files after 20 days.
        archived = db.conn.execute(
            "SELECT account_id, chat_id, message_id, media_path FROM messages "
            "WHERE media_type = 'photo' AND timestamp < ? AND media_path IS NOT NULL",
            (cutoff,),
        ).fetchall()
        paths.extend(str(row["media_path"]) for row in archived if row["media_path"])
        db.conn.execute(
            "UPDATE messages SET media_path = NULL "
            "WHERE media_type = 'photo' AND timestamp < ? AND media_path IS NOT NULL",
            (cutoff,),
        )

    # Let the DB's path guard and reference checks protect shared files and
    # files outside the configured media root.
    before = len(paths)
    db._remove_unreferenced_media(paths)
    return before


async def image_cleanup_worker(db: Any, interval_seconds: int = 3600) -> None:
    while True:
        try:
            cleanup_saved_images(db)
        except Exception:
            log.exception("saved image cleanup failed")
        await asyncio.sleep(max(60, interval_seconds))
