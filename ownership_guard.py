from __future__ import annotations

import re
from typing import Any


TELEGRAM_SERVICE_ID = 777000

DECLINE_RE = re.compile(r"رفض نقل|رفض النقل|decline", re.IGNORECASE)
USERNAME_RE = re.compile(r"(?<![\w])@([A-Za-z0-9_]{5,32})")
TITLE_RES = (
    re.compile(r"(?:لقناة|للمجموعة|لمجموعة|للقروب)\s*[:：]\s*(.+?)\s*بنقل"),
    re.compile(r"تم نقل\s*(?:قناة|مجموعة|قروب)\s*[:：]\s*(.+?)\s*إليك"),
)


def find_decline_button_text(message: Any) -> str | None:
    """Return the text of Telegram's ownership-decline button, if present."""
    for row in getattr(message, "buttons", None) or ():
        for button in row or ():
            text = getattr(button, "text", None)
            if text and DECLINE_RE.search(str(text)):
                return str(text)
    return None


def extract_transfer_title(text: str | None) -> str:
    """Extract the transferred channel/group title from Telegram's notice."""
    value = text or ""
    for pattern in TITLE_RES:
        match = pattern.search(value)
        if match:
            return match.group(1).strip(" .:：")
    return "غير معروف"


def extract_transfer_username(text: str | None) -> str | None:
    """Return the transferred channel/group username from Telegram's notice."""
    match = USERNAME_RE.search(text or "")
    return match.group(1) if match else None