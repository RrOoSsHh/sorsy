from __future__ import annotations

import asyncio
from typing import Any

from telethon.errors import FloodWaitError

from .db import Database


async def send_broadcast(
    client: Any,
    db: Database,
    account_id: str,
    account_user_id: int,
    text: str,
    lookback_hours: int | None = None,
    delay_seconds: float = 0.2,
) -> tuple[int, int, int]:
    # ``lookback_hours`` remains accepted for compatibility with older callers,
    # but broadcasts intentionally include every known private chat.
    del lookback_hours
    recipients = db.broadcast_recipients(account_id, account_user_id)
    sent = 0
    failed = 0
    for chat_id, _ in recipients:
        try:
            await client.send_message(chat_id, text)
            sent += 1
        except FloodWaitError as exc:
            await asyncio.sleep(min(exc.seconds, 300))
            try:
                await client.send_message(chat_id, text)
                sent += 1
            except Exception:
                failed += 1
        except Exception:
            failed += 1
        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)
    return len(recipients), sent, failed