from __future__ import annotations

import asyncio
import logging
from typing import Any

from .account_manager import AccountManager
from .config import Settings
from .db import Database

log = logging.getLogger("business-guard-userbot")


async def destroy_worker(db: Database, manager: AccountManager, settings: Settings) -> None:
    last_cleanup = 0.0
    while True:
        try:
            for account_id in list(manager.clients):
                if db.has_subscription(account_id) and not db.subscription_active(account_id):
                    log.info("stopping expired account %s", account_id)
                    await manager.stop_account(account_id)
            for account_id, chat_id, message_id in db.due_destroy():
                client = manager.clients.get(account_id)
                if client is None:
                    continue
                if not db.is_private_chat(account_id, chat_id):
                    db.remove_pending_destroy(account_id, chat_id, message_id)
                    continue
                try:
                    method = db.get_setting(account_id, "destroy_method", "delete")
                    if method == "edit":
                        await client.edit_message(chat_id, message_id, ".")
                    else:
                        await client.delete_messages(chat_id, [message_id])
                    db.remove_pending_destroy(account_id, chat_id, message_id)
                except Exception as exc:
                    log.warning(
                        "destroy failed for %s/%s/%s: %s",
                        account_id,
                        chat_id,
                        message_id,
                        exc,
                    )
            now = asyncio.get_running_loop().time()
            if now - last_cleanup >= settings.db_cleanup_interval_seconds:
                db.cleanup_old_data(settings.message_retention_days)
                last_cleanup = now
        except Exception:
            log.exception("destroy worker failure")
        await asyncio.sleep(settings.worker_interval_seconds)