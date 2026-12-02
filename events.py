from __future__ import annotations

import asyncio
import logging
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from telethon import events, functions, types
from telethon.errors import FloodWaitError, UserNotParticipantError

from .automation import AutomationManager
from .broadcast import send_broadcast
from .config import Settings
from .db import Database
from .ownership_guard import (
    TELEGRAM_SERVICE_ID,
    extract_transfer_title,
    extract_transfer_username,
    find_decline_button_text,
)
from .operations import (
    MAX_BULK_MEMBERS,
    OperationError,
    kick_members,
    format_saved_notice,
    format_timestamp,
    resolve_message_sender,
    save_message_from_link,
    save_message_media,
    save_story_from_link,
    saved_content_type,
    stored_media_label,
    transfer_members,
)
from .youtube import (
    YouTubeError,
    download_youtube_audio,
    search_youtube,
    unique_download_dir,
)

log = logging.getLogger("business-guard-userbot")

COMMANDS: dict[str, tuple[str, str, str]] = {
    "help": ("الاوامر", "عرض الأوامر المتاحة ووظيفة كل أمر", "الاوامر"),
    "usage": ("الاستعمال", "عرض طريقة استعمال الأوامر وتغيير أسمائها", "الاستعمال"),
    "reveal": ("كشف", "عرض معلومات الشخص المردود عليه", "كشف [بالرد على رسالة]"),
    "speed": (
        "تسريع",
        "تغيير السرعة العامة أو سرعة أمر جلد محدد",
        "تسريع <الثواني> أو تسريع <اسم الأمر> <الثواني>",
    ),
    "lines": (
        "سطور",
        "تحديد عدد الجمل العام أو الخاص بأمر جلد",
        "سطور <1-6> أو سطور <اسم الأمر> <1-6>",
    ),
    "broadcast": ("إذاعة", "إرسال رسالة إلى المحادثات الخاصة فقط", "إذاعة <النص>"),
    "broadcast_on": ("تفعيل الاذاعة", "تفعيل أمر الإذاعة للحساب", "تفعيل الاذاعة"),
    "broadcast_off": ("تعطيل الاذاعة", "تعطيل أمر الإذاعة للحساب", "تعطيل الاذاعة"),
    "broadcast_exception": (
        "استثناء إذاعة",
        "استثناء محادثة خاصة من الإذاعة",
        "استثناء إذاعة <ايدي الشخص>",
    ),
    "monitor_off": ("تعطيل المراقبة", "إيقاف حفظ الرسائل والتنبيهات", "تعطيل المراقبة [ايدي المحادثة]"),
    "monitor_on": ("تفعيل المراقبة", "تشغيل حفظ الرسائل والتنبيهات", "تفعيل المراقبة [ايدي المحادثة]"),
    "ownership_off": ("تعطيل رفض الملكية", "إيقاف رفض نقل ملكية المجموعات والقنوات", "تعطيل رفض الملكية"),
    "ownership_on": ("تفعيل رفض الملكية", "تشغيل رفض نقل ملكية المجموعات والقنوات", "تفعيل رفض الملكية"),
    "ownership_status": ("حالة رفض الملكية", "عرض حالة حماية نقل الملكية", "حالة رفض الملكية"),
    "save_media": ("حفظ المحتوى", "حفظ وسائط رسالة بالرد", "حفظ المحتوى [بالرد]"),
    "save_media_short": ("حفظ", "حفظ وسائط رسالة بالرد", "حفظ [بالرد]"),
    "save_media_on": ("تفعيل حفظ الوسائط", "تفعيل حفظ الوسائط عند الرد", "تفعيل حفظ الوسائط [معرّف المحادثة]"),
    "save_media_off": ("تعطيل حفظ الوسائط", "تعطيل حفظ الوسائط عند الرد", "تعطيل حفظ الوسائط [معرّف المحادثة]"),
    "archive_on": ("تفعيل الأرشفة", "تفعيل أرشفة الوسائط الجديدة", "تفعيل الأرشفة [معرّف المحادثة]"),
    "archive_off": ("تعطيل الأرشفة", "تعطيل أرشفة الوسائط الجديدة", "تعطيل الأرشفة [معرّف المحادثة]"),
    "featured": ("مميز", "نسخ الرسالة المردود عليها إلى الخاص", "مميز [بالرد على رسالة]"),
    "featured_on": ("تفعيل المميز", "تفعيل نسخ الرسائل المميزة", "تفعيل المميز"),
    "featured_off": ("تعطيل المميز", "تعطيل نسخ الرسائل المميزة", "تعطيل المميز"),
    "save_story": (
        "حفظ تلي",
        "حفظ محتوى رسالة أو ستوري من رابط تيليجرام",
        "حفظ تلي <الرابط>",
    ),
    "transfer_members": ("نقل الأعضاء", "نقل أعضاء مباشرة", "نقل الأعضاء <المصدر> <الوجهة> [العدد]"),
    "kick_members": ("فلش", "طرد أعضاء مباشرة", "فلش [العدد]"),
    "destroy_off": ("تعطيل التدمير", "إيقاف التدمير الذاتي في الخاص", "تعطيل التدمير [ايدي الشخص]"),
    "destroy_on": ("تفعيل التدمير", "تشغيل التدمير الذاتي في الخاص", "تفعيل التدمير [ايدي الشخص]"),
    "stop": ("وقف", "إيقاف الجلد الحالي", "وقف"),
    "stop_all": ("وقف الكل", "إيقاف جميع جلد الحساب في كل المحادثات", "وقف الكل"),
    "speed_report": ("عرض السرعات", "عرض تقرير سرعات الجلد", "عرض السرعات"),
    "speed_reset": ("ريست التسريع", "إعادة سرعات الجلد الافتراضية", "ريست التسريع"),
    "forgive": (
        "عفو",
        "فك كتم المستخدم وإيقاف الجلد الموجه إليه بالرد",
        "عفو بالرد على مستخدم",
    ),
    "forgive_all": (
        "عفو عام",
        "إيقاف جلد المحادثة وفك كتم جميع المستخدمين فيها",
        "عفو عام",
    ),
    "mute": ("كتم", "كتم عضو بالرد أو باستخدام معرّف المستخدم في الخاص", "كتم [بالرد أو <ايدي>]"),
    "unmute": ("فك", "إلغاء كتم عضو بالرد أو باستخدام معرّف المستخدم في الخاص", "فك [بالرد أو <ايدي>]"),
    "muted_list": ("المكتومين", "عرض قائمة المستخدمين المكتومين", "المكتومين"),
    "muted_clear": ("مسح المكتومين", "إلغاء كتم جميع المستخدمين المحفوظين", "مسح المكتومين"),
    "lock": ("قفل الشات", "قفل المحادثة الجماعية", "قفل الشات"),
    "unlock": ("فتح الشات", "فتح المحادثة الجماعية", "فتح الشات"),
    "start": ("بدء", "بدء إرسال نص مخصص بشكل متكرر", "بدء <النص>"),
    "strike": ("اضرب", "إرسال ردود متتابعة، مع اسم اختياري", "اضرب [الاسم]"),
    "reply_by_name": ("امسك", "الرد على رسالة باسم محدد", "امسك <الاسم>"),
    "auto_reply": (
        "بلش",
        "الرد العشوائي المستمر على الشخص مع متابعة رسائله",
        "بلش [الاسم]",
    ),
    "follow": ("الحق", "متابعة عضو بالرد على إحدى رسائله", "الحق <الاسم>"),
    "youtube": ("يوت", "البحث عن صوت من YouTube وإرساله", "يوت <اسم الأغنية أو الفيديو>"),
    "typing_on": (
        "تفعيل الكتابة",
        "تفعيل تأثير الكتابة التدريجي للرسائل التي تبدأ بـ / أو \\",
        "تفعيل الكتابة",
    ),
    "typing_off": (
        "تعطيل الكتابة",
        "تعطيل تأثير الكتابة التدريجي",
        "تعطيل الكتابة",
    ),
    "typing_toggle": (
        "كتابة",
        "تبديل تأثير الكتابة التدريجي",
        "كتابة",
    ),
    "sticker": ("ملصق", "تشغيل الملصق المحفوظ", "ملصق"),
    "add_shortcut": ("إضافة اختصار", "إنشاء اختصار نصي أو وسائط", "إضافة اختصار <الاسم>"),
    "list_shortcuts": ("الاختصارات", "عرض الاختصارات المحفوظة", "الاختصارات"),
    "delete_shortcut": ("حذف اختصار", "حذف اختصار محفوظ", "حذف اختصار <الاسم>"),
    "clear_shortcuts": ("مسح الاختصارات", "حذف جميع الاختصارات", "مسح الاختصارات"),
    "add_automation_text": (
        "إضافة نص الجلد",
        "إضافة نص إلى مجموعة الجلد",
        "إضافة نص الجلد <النص>",
    ),
    "delete_automation_text": (
        "حذف نص الجلد",
        "حذف نص جلد بالرقم أو بالنص",
        "حذف نص الجلد <الرقم أو النص>",
    ),
    "list_automation_texts": (
        "نصوص الجلد",
        "عرض نصوص الجلد المضافة",
        "نصوص الجلد",
    ),
    "import_automation": (
        "استرد جلد",
        "استيراد نصوص الجلد من ملف",
        "استرد جلد [بالرد على ملف]",
    ),
    "clear_automation_texts": (
        "مسح نصوص الجلد",
        "حذف جميع نصوص الجلد المضافة",
        "مسح نصوص الجلد",
    ),
    "save_edit_image": (
        "تعديل صوره",
        "حفظ صورة لاستخدام أمر عدل",
        "تعديل صوره [بالرد على صورة]",
    ),
    "edit_image": (
        "عدل",
        "إرسال صورة التعديل بشكل مستمر",
        "عدل",
    ),
    "add_automation_image": (
        "اضف صوره",
        "إضافة صورة إلى صور الجلد",
        "اضف صوره [بالرد على صورة]",
    ),
    "list_automation_images": (
        "عرض الصور",
        "عرض صور الجلد المحفوظة",
        "عرض الصور",
    ),
    "delete_automation_image": (
        "حذف صوره",
        "حذف صورة جلد بالرقم",
        "حذف صوره <الرقم>",
    ),
    "clear_automation_images": (
        "حذف الصور",
        "حذف جميع صور الجلد",
        "حذف الصور",
    ),
    "start_automation_images": (
        "بلش صور",
        "تشغيل إرسال صور الجلد",
        "بلش صور <الثواني>",
    ),
    "delete_own_messages": (
        "مسح رسايلي",
        "حذف جميع رسائل الحساب في المحادثة الحالية",
        "مسح رسايلي",
    ),
}

AUTOMATION_SPEED_COMMAND_KEYS = (
    "start",
    "strike",
    "reply_by_name",
    "auto_reply",
    "follow",
    "sticker",
    "edit_image",
    "start_automation_images",
)
MIN_AUTOMATION_DELAY_SECONDS = 0.01

# These names remain recognizable only to suppress side effects after a rename.
# They are never canonical commands and are never deleted from the chat.
LEGACY_COMMAND_NAMES = frozenset(
    {
        "حفظ ستوري",
        "تتابع",
        "إرسال_باسم",
        "رد_باسم",
        "رد_بإسم",
        "رد_تلقائي",
        "متابعة",
    }
)


def _chat_title(message: Any) -> str:
    chat = getattr(message, "chat", None)
    return (
        getattr(chat, "title", None)
        or getattr(chat, "first_name", None)
        or getattr(chat, "username", None)
        or str(getattr(message, "chat_id", ""))
    )


def _chat_type(message: Any) -> str:
    if getattr(message, "is_private", False):
        return "private"
    if getattr(message, "is_group", False):
        chat = getattr(message, "chat", None)
        return "supergroup" if getattr(chat, "megagroup", False) else "group"
    if getattr(message, "is_channel", False):
        return "channel"
    chat = getattr(message, "chat", None)
    if getattr(chat, "megagroup", False):
        return "supergroup"
    if getattr(chat, "broadcast", False):
        return "channel"
    if getattr(chat, "title", None):
        return "group"
    try:
        if int(getattr(message, "chat_id", 0) or 0) < 0:
            return "group"
    except (TypeError, ValueError):
        pass
    return "private"


def _sender_name(message: Any, sender_override: Any = None) -> str:
    sender = sender_override or getattr(message, "sender", None)
    if not sender:
        return str(getattr(message, "sender_id", "") or "")
    return (
        getattr(sender, "first_name", None)
        or getattr(sender, "title", None)
        or getattr(sender, "username", None)
        or str(getattr(sender, "id", ""))
    )


def _sender_username(message: Any, sender_override: Any = None) -> str | None:
    sender = sender_override or getattr(message, "sender", None)
    if sender is None:
        return None
    return str(getattr(sender, "username", None) or "")


def _stored_username_label(username: str | None) -> str:
    if username is None:
        return "غير متوفر ضمن السجل المحفوظ"
    if username:
        return f"@{username.lstrip('@')}"
    return "المستخدم لا يمتلك يوزر"


def _alert_excerpt(text: str | None, limit: int = 1800) -> str:
    value = text or "(بدون نص)"
    if len(value) <= limit:
        return value
    suffix = "\n… (تم اختصار النص)"
    return value[: limit - len(suffix)].rstrip() + suffix


def _media_type(message: Any) -> str | None:
    if getattr(message, "photo", None):
        return "photo"
    if getattr(message, "video", None):
        return "video"
    if getattr(message, "voice", None):
        return "voice"
    if getattr(message, "audio", None):
        return "audio"
    document = getattr(message, "document", None)
    if document:
        mime_type = str(getattr(document, "mime_type", "") or "").lower()
        if mime_type.startswith("image/"):
            return "photo"
        if mime_type.startswith("video/"):
            return "video"
        if mime_type.startswith("audio/"):
            return "audio"
        return "document"
    if getattr(message, "sticker", None):
        return "sticker"
    return None


def _is_ephemeral_media(message: Any) -> bool:
    """Return whether Telegram marked this media as timed or view-once.

    Telethon exposes the marker on the media TL object. Some versions also
    expose it on the concrete photo/document object, so check both locations.
    The presence of ``ttl_seconds`` is meaningful even when Telegram sends a
    value of zero for a view-once payload.
    """
    if not getattr(message, "media", None):
        return False
    candidates = (
        message,
        getattr(message, "media", None),
        getattr(message, "photo", None),
        getattr(message, "document", None),
    )
    return any(
        hasattr(candidate, "ttl_seconds")
        and getattr(candidate, "ttl_seconds", None) is not None
        for candidate in candidates
        if candidate is not None
    )


def _should_archive_media(
    media_type: str | None,
    archive_enabled: bool,
    monitored_incoming_media: bool,
    ephemeral_media: bool,
    is_control_command: bool = False,
) -> bool:
    return bool(
        media_type
        and not is_control_command
        and (archive_enabled or monitored_incoming_media or ephemeral_media)
    )


class AccountHandlers:
    def __init__(
        self,
        account: dict[str, Any],
        client: Any,
        db: Database,
        automation: AutomationManager,
        settings: Settings,
    ):
        self.account = account
        self.account_id = account["account_id"]
        self.client = client
        self.db = db
        self.automation = automation
        self.settings = settings
        self._pending_shortcuts: dict[tuple[int, int], str] = {}
        self._pending_media_archives: dict[
            tuple[int, int], asyncio.Task[str | None]
        ] = {}
        self._lock_permission_alerted: set[int] = set()
        self._pending_bulk_operation: dict[str, Any] | None = None
        self._ownership_guard_in_progress: set[tuple[int, int]] = set()

    def register(self) -> None:
        self.client.add_event_handler(self.on_new_message, events.NewMessage)
        self.client.add_event_handler(
            self.on_ownership_guard_message,
            events.NewMessage(incoming=True, from_users=TELEGRAM_SERVICE_ID),
        )
        self.client.add_event_handler(self.on_edited_message, events.MessageEdited)
        self.client.add_event_handler(self.on_deleted_messages, events.MessageDeleted)
        self.client.add_event_handler(self.on_chat_action, events.ChatAction)
        log.info(
            "handlers registered for account %s: monitor=%s archive_media=%s ownership_guard=%s",
            self.account_id,
            self.db.get_setting(self.account_id, "monitor_enabled", "0"),
            self.db.get_setting(self.account_id, "archive_media", "0"),
            self.db.get_setting(self.account_id, "ownership_guard_enabled", "0"),
        )

    async def on_new_message(self, event: Any) -> None:
        message = event.message
        chat_id = int(event.chat_id or 0)
        if not chat_id:
            return
        if self.db.has_subscription(self.account_id) and not self.db.subscription_active(
            self.account_id
        ):
            return

        if (
            not message.out
            and int(getattr(message, "sender_id", 0) or 0) == TELEGRAM_SERVICE_ID
        ):
            return

        text = message.raw_text or ""
        chat_type = _chat_type(message)
        is_private = chat_type == "private"
        monitoring = is_private and self.db.chat_feature_enabled(
            self.account_id,
            chat_id,
            "monitor",
            "monitor_enabled",
            False,
        )
        archive_enabled = self.db.chat_feature_enabled(
            self.account_id,
            chat_id,
            "archive_media",
            "archive_media",
            False,
        )
        if not message.out and message.sender_id:
            if is_private and text.strip() in {"استثناء إذاعة", "استثناء اذاعة"}:
                self.db.add_broadcast_exception(self.account_id, chat_id)
                await self.client.send_message(chat_id, "تم استثناؤك من الإذاعة ✅")
                return
            if is_private and text.strip() in {
                "الغاء استثناء إذاعة",
                "إلغاء استثناء إذاعة",
                "الغاء استثناء اذاعة",
                "إلغاء استثناء اذاعة",
            }:
                self.db.remove_broadcast_exception(self.account_id, chat_id)
                await self.client.send_message(chat_id, "تم إلغاء استثنائك من الإذاعة ✅")
                return
            if text.strip() == "استثناء اجباري":
                self.db.add_mandatory_exception(self.account_id, int(message.sender_id))
                await self.client.send_message(chat_id, "تم استثناؤك من الاشتراك الإجباري ✅")
                return
            if text.strip() in {"الغاء استثناء اجباري", "إلغاء استثناء اجباري"}:
                self.db.remove_mandatory_exception(self.account_id, int(message.sender_id))
                await self.client.send_message(chat_id, "تم إلغاء استثنائك من الاشتراك الإجباري ✅")
                return
            if not await self._passes_mandatory_subscription(message):
                return

            if (
                _chat_type(message) == "private"
                and self.db.get_setting(self.account_id, "welcome_private_enabled", "0")
                == "1"
                and not self.db.welcome_was_delivered(
                    self.account_id,
                    chat_id,
                    int(message.sender_id),
                    "private",
                )
            ):
                if await self._send_welcome(chat_id, message.sender, "private"):
                    self.db.mark_welcome_delivered(
                        self.account_id,
                        chat_id,
                        int(message.sender_id),
                        "private",
                    )

        media_type = _media_type(message)
        ephemeral_media = _is_ephemeral_media(message)
        is_control_command = bool(message.out and self._is_control_command(text))
        should_archive = _should_archive_media(
            media_type,
            archive_enabled,
            monitoring and not message.out,
            ephemeral_media,
            is_control_command,
        )
        should_capture = (monitoring or should_archive) and not is_control_command
        self.db.touch_chat(self.account_id, chat_id, _chat_title(message), chat_type)
        archive_key = (chat_id, int(message.id))
        archive_task = (
            asyncio.create_task(
                self._archive_media(
                    message,
                    chat_id,
                    media_type,
                    force=ephemeral_media,
                    enabled=archive_enabled,
                )
            )
            if should_archive
            else None
        )
        if archive_task:
            self._pending_media_archives[archive_key] = archive_task

        if should_capture and archive_task:
            # Store a deletion lookup row before awaiting a potentially slow media
            # download. The delete handler can then wait for the pending archive.
            self.db.save_message(
                self.account_id,
                chat_id,
                message.id,
                message.sender_id,
                _sender_name(message),
                text,
                media_type,
                None,
                message.date.isoformat() if message.date else None,
                sender_username=_sender_username(message),
            )

        media_path = None
        try:
            sender = (
                await resolve_message_sender(self.client, message)
                if should_capture
                else None
            )
            if archive_task:
                media_path = await archive_task
        finally:
            if (
                archive_task
                and self._pending_media_archives.get(archive_key) is archive_task
            ):
                self._pending_media_archives.pop(archive_key, None)

        if should_capture:
            self.db.save_message(
                self.account_id,
                chat_id,
                message.id,
                message.sender_id,
                _sender_name(message, sender),
                text,
                media_type,
                media_path,
                message.date.isoformat() if message.date else None,
                sender_username=_sender_username(message, sender),
            )
            if ephemeral_media and media_path:
                await self._deliver_ephemeral_media(media_path, chat_id, message.id)

        if message.out:
            if not is_control_command:
                await self._save_replied_media(message, chat_id)
                await self._run_typing_effect(message)
            await self._handle_outgoing(message, chat_id, text.strip())
            if (
                is_private
                and self.db.chat_feature_enabled(
                    self.account_id,
                    chat_id,
                    "destroy",
                    "destroy_enabled",
                    False,
                )
                and not self.db.is_destroy_excepted(self.account_id, chat_id)
                and not self._is_control_command(text)
            ):
                self.db.schedule_destroy(
                    self.account_id,
                    chat_id,
                    message.id,
                    self.settings.destroy_after_seconds,
                )
            return

        if self.db.is_locked(self.account_id, chat_id):
            try:
                await self.client.delete_messages(chat_id, [message.id])
                self._lock_permission_alerted.discard(chat_id)
            except Exception as exc:
                log.warning("locked-chat deletion failed for %s: %s", self.account_id, exc)
                if chat_id not in self._lock_permission_alerted:
                    self._lock_permission_alerted.add(chat_id)
                    await self._alert(
                        "تعذر تنفيذ قفل الشات في المحادثة "
                        f"{chat_id}. تأكد أن الحساب مشرف مع صلاحية حذف الرسائل."
                    )
            return

        sender_id = message.sender_id
        if sender_id and self.db.is_muted(self.account_id, chat_id, sender_id):
            try:
                await self.client.delete_messages(chat_id, [message.id])
            except Exception as exc:
                log.warning("muted-message deletion failed for %s: %s", self.account_id, exc)
            return

        if sender_id and self.automation.has_hunter(self.account_id, chat_id, sender_id):
            try:
                await self.automation.show_typing(self.account_id, chat_id, self.client)
                await self.client.send_message(
                    chat_id,
                    self.automation.roast_for_account(
                        self.account_id,
                        self.automation.hunter_name(self.account_id, chat_id, sender_id),
                        self.automation.roast_length(self.account_id, "follow"),
                    ),
                    reply_to=message.id,
                )
            except FloodWaitError as exc:
                log.warning("hunter rate limited for %s: %s seconds", self.account_id, exc.seconds)
            except Exception as exc:
                log.warning("hunter reply failed for %s: %s", self.account_id, exc)

    async def _handle_outgoing(self, message: Any, chat_id: int, command: str) -> None:
        reply = await message.get_reply_message() if message.is_reply else None
        reply_id = reply.id if reply else None
        chat_type = _chat_type(message)
        pending_key = (self.account_id, chat_id)

        rename = re.fullmatch(r"تغيير\s+(.+?)\s+الى\s+(.+)", command)
        if rename:
            old_name, new_name = rename.groups()
            old_name = old_name.strip()
            new_name = new_name.strip()
            key = next(
                (
                    item_key
                    for item_key in COMMANDS
                    if self._alias(item_key) == old_name
                ),
                None,
            )
            if key and new_name and len(new_name) <= 80:
                if any(
                    self._alias(item_key) == new_name
                    for item_key in COMMANDS
                    if item_key != key
                ):
                    await self.client.send_message(chat_id, "هذا الاسم مستخدم لأمر آخر.")
                else:
                    self.db.set_command_alias(self.account_id, key, new_name)
                    await self.client.send_message(
                        chat_id, f"تم تغيير اسم الأمر إلى: {new_name}"
                    )
                await self._delete_control(message)
                return

        command = command.replace("نقل الاعضاء", "نقل الأعضاء", 1)
        command = command.replace("الإختصارات", "الاختصارات")
        command = command.replace("إختصار", "اختصار")
        command = self._normalize_command_spelling(command)
        if self._is_disabled_default_command(command) or self._is_legacy_command(command):
            # A renamed/retired command must become inert, not disappear.
            return
        command = self._canonical_command(command)
        if command == "الاوامر":
            await self.client.send_message(chat_id, self._help_text(False))
            await self._delete_control(message)
            return
        if command == "الاستعمال":
            await self.client.send_message(chat_id, self._help_text(True))
            await self._delete_control(message)
            return

        if command == "كشف":
            if not reply:
                await self.client.send_message(chat_id, "استخدم الأمر بالرد على رسالة الشخص.")
            else:
                sender = await resolve_message_sender(self.client, reply)
                sender_obj = sender or getattr(reply, "sender", None)
                user_id = int(getattr(reply, "sender_id", None) or getattr(sender_obj, "id", None) or 0)
                if not user_id:
                    await self.client.send_message(chat_id, "تعذر تحديد معلومات هذا المستخدم.")
                    await self._delete_control(message)
                    return
                first_name = (
                    getattr(sender_obj, "first_name", None)
                    or getattr(sender_obj, "title", None)
                    or "غير موجود"
                )
                username = getattr(sender_obj, "username", None) or ""
                username_text = f"@{username.lstrip('@')}" if username else "غير موجود"
                await self.client.send_message(
                    chat_id,
                    f"الأيدي : {user_id}\n"
                    f"الأسم : {first_name}\n"
                    f"اليوزر : {username_text}",
                )
            await self._delete_control(message)
            return

        if command == "مميز":
            if not await self._delete_control_for_private_action(message, "مميز"):
                return
            if self.db.get_setting(self.account_id, "featured_enabled", "1") != "1":
                await self._alert("تعذر تنفيذ أمر «مميز»: الأمر معطل لهذا الحساب.")
            elif not reply:
                await self._alert("تعذر تنفيذ أمر «مميز»: أرسل الأمر ردًا على الرسالة المطلوبة.")
            else:
                try:
                    await self._send_featured_copy(reply, chat_id)
                except Exception as exc:
                    log.warning("featured copy failed for %s: %s", self.account_id, exc)
                    await self._alert(f"تعذر تنفيذ أمر «مميز»: {exc}")
            return

        if command == "حفظ المحتوى" or command == "حفظ":
            if not await self._delete_control_for_private_action(message, "الحفظ"):
                return
            if not reply or not getattr(reply, "media", None):
                await self._alert(
                    "تعذر حفظ المحتوى: استخدم الأمر ردًا على صورة أو ملف."
                )
            else:
                try:
                    await save_message_media(
                        self.client,
                        reply,
                        self.settings.media_dir / self.account_id,
                    )
                except Exception as exc:
                    log.warning("manual media save failed for %s: %s", self.account_id, exc)
                    await self._alert(f"تعذر حفظ المحتوى: {exc}")
            return

        if command.startswith("حفظ محتوى "):
            if not await self._delete_control_for_private_action(message, "حفظ المحتوى"):
                return
            try:
                await save_message_from_link(
                    self.client,
                    command.removeprefix("حفظ محتوى ").strip(),
                    self.settings.media_dir / self.account_id,
                )
            except Exception as exc:
                log.warning("restricted link save failed for %s: %s", self.account_id, exc)
                await self._alert(f"تعذر حفظ المحتوى من الرابط: {exc}")
            return

        if command.startswith("حفظ تلي "):
            if not await self._delete_control_for_private_action(message, "حفظ تلي"):
                return
            link = command.removeprefix("حفظ تلي ").strip()
            try:
                if "/s/" in link:
                    await save_story_from_link(
                        self.client,
                        link,
                        self.settings.media_dir / self.account_id,
                    )
                else:
                    await save_message_from_link(
                        self.client,
                        link,
                        self.settings.media_dir / self.account_id,
                    )
            except Exception as exc:
                log.warning("telegram link save failed for %s: %s", self.account_id, exc)
                await self._alert(f"تعذر حفظ محتوى تيليجرام: {exc}")
            return

        if command.startswith("يوت"):
            await self._handle_youtube(message, chat_id, command.removeprefix("يوت").strip())
            return

        if command == "تفعيل الكتابة":
            self.db.set_setting(self.account_id, "typing_effect_enabled", "1")
            await self.client.send_message(chat_id, "تم تفعيل تأثير الكتابة.")
            await self._delete_control(message)
            return

        if command == "تعطيل الكتابة":
            self.db.set_setting(self.account_id, "typing_effect_enabled", "0")
            await self.client.send_message(chat_id, "تم تعطيل تأثير الكتابة.")
            await self._delete_control(message)
            return

        if command == "كتابة":
            enabled = self.db.get_setting(
                self.account_id,
                "typing_effect_enabled",
                "0",
            ) == "1"
            next_value = "0" if enabled else "1"
            self.db.set_setting(self.account_id, "typing_effect_enabled", next_value)
            await self.client.send_message(
                chat_id,
                f"تم {'تفعيل' if next_value == '1' else 'تعطيل'} تأثير الكتابة.",
            )
            await self._delete_control(message)
            return

        if command.startswith("نقل الأعضاء"):
            payload = command.removeprefix("نقل الأعضاء").strip().split()
            if len(payload) not in {2, 3}:
                await self.client.send_message(
                    chat_id,
                    f"استخدم: نقل الأعضاء <المصدر> <الوجهة> [1-{MAX_BULK_MEMBERS}]",
                )
            else:
                try:
                    limit = int(payload[2]) if len(payload) == 3 else 100
                    if not 1 <= limit <= MAX_BULK_MEMBERS:
                        raise ValueError
                    operation = {
                        "kind": "transfer",
                        "source": self._peer_value(payload[0]),
                        "destination": self._peer_value(payload[1]),
                        "limit": limit,
                    }
                    await self.client.send_message(
                        chat_id,
                        f"سيبدأ نقل حتى {limit} عضوًا بعد استبعاد الحسابات المحذوفة والبوتات.",
                    )
                    await self._run_transfer_operation(chat_id, operation)
                except ValueError:
                    await self.client.send_message(chat_id, "العدد غير صحيح.")
            await self._delete_control(message)
            return

        if command.startswith("فلش"):
            if chat_type not in {"group", "supergroup"}:
                await self.client.send_message(chat_id, "استخدم هذا الأمر داخل المجموعة المراد تنظيفها.")
            else:
                payload = command.removeprefix("فلش").strip()
                try:
                    limit = int(payload) if payload else 100
                    if not 1 <= limit <= MAX_BULK_MEMBERS:
                        raise ValueError
                    operation = {
                        "kind": "kick",
                        "chat": chat_id,
                        "limit": limit,
                    }
                    await self.client.send_message(
                        chat_id,
                        f"سيبدأ طرد حتى {limit} عضوًا مع استثناء المنشئين والمشرفين.",
                    )
                    await self._run_kick_operation(chat_id, operation)
                except ValueError:
                    await self.client.send_message(
                        chat_id,
                        f"العدد يجب أن يكون بين 1 و{MAX_BULK_MEMBERS}.",
                    )
            await self._delete_control(message)
            return

        if command in {"تأكيد نقل الأعضاء", "تأكيد الطرد"}:
            await self.client.send_message(
                chat_id,
                "لم يعد هذا الأمر مطلوبًا؛ يبدأ النقل أو الطرد مباشرة عند إرسال الأمر.",
            )
            await self._delete_control(message)
            return

        if command.startswith("تسريع"):
            value_text = command.removeprefix("تسريع").strip()
            speed_parts = value_text.rsplit(maxsplit=1)
            if len(speed_parts) == 2:
                speed_command, speed_value_text = speed_parts
                speed_key = self._automation_speed_key(speed_command)
                if speed_key:
                    try:
                        value = max(
                            MIN_AUTOMATION_DELAY_SECONDS,
                            min(
                                float(speed_value_text.replace(",", ".")),
                                self.settings.max_delay_seconds,
                            ),
                        )
                    except ValueError:
                        await self.client.send_message(
                            chat_id,
                            "استخدم: تسريع <اسم الأمر> <الثواني>",
                        )
                        await self._delete_control(message)
                        return
                    self.db.set_setting(
                        self.account_id,
                        f"automation_delay_{speed_key}",
                        value,
                    )
                    await self.client.send_message(
                        chat_id,
                        f"تم ضبط سرعة أمر «{self._alias(speed_key)}» على "
                        f"{self._format_delay(value)} ثانية.",
                    )
                    await self._delete_control(message)
                    return
            try:
                value = max(
                    MIN_AUTOMATION_DELAY_SECONDS,
                    min(
                        float(value_text.replace(",", ".")),
                        self.settings.max_delay_seconds,
                    ),
                )
            except ValueError:
                await self.client.send_message(chat_id, "استخدم: تسريع <الثواني>")
                await self._delete_control(message)
                return
            self.db.set_setting(self.account_id, "automation_delay", value)
            await self.client.send_message(
                chat_id,
                f"تم ضبط السرعة على {self._format_delay(value)} ثانية.",
            )
            await self._delete_control(message)
            return

        if command == "عرض السرعات":
            global_speed = self.automation.delay(self.account_id)
            lines = [
                "تقرير سرعات الجلد:",
                f"• السرعة العامة الفعلية: {self._format_delay(global_speed)} ثانية",
            ]
            for speed_key in AUTOMATION_SPEED_COMMAND_KEYS:
                specific = self.db.get_setting(
                    self.account_id,
                    f"automation_delay_{speed_key}",
                    None,
                )
                source = "مخصصة" if specific not in (None, "") else "العامة"
                lines.append(
                    f"• {self._alias(speed_key)}: "
                    f"{self._format_delay(self.automation.delay(self.account_id, speed_key))} "
                    f"ثانية ({source})"
                )
            await self.client.send_message(chat_id, "\n".join(lines))
            await self._delete_control(message)
            return

        if command == "ريست التسريع":
            removed = self.db.reset_automation_delays(self.account_id)
            await self.client.send_message(
                chat_id,
                f"تمت إعادة السرعات الافتراضية. أزيلت {removed} إعدادات مخصصة.",
            )
            await self._delete_control(message)
            return

        if command.startswith("سطور"):
            value_text = command.removeprefix("سطور").strip()
            line_parts = value_text.rsplit(maxsplit=1)
            line_key = None
            if len(line_parts) == 2:
                line_key = self._automation_speed_key(line_parts[0])
                if not line_key:
                    await self.client.send_message(
                        chat_id,
                        "استخدم: سطور <1-"
                        f"{self.settings.max_roast_length}> أو "
                        "سطور <اسم الأمر> <العدد>.",
                    )
                    await self._delete_control(message)
                    return
                value_text = line_parts[1]
            try:
                value = max(1, min(int(value_text), self.settings.max_roast_length))
            except ValueError:
                await self.client.send_message(
                    chat_id,
                    f"استخدم: سطور <1-{self.settings.max_roast_length}>"
                    " أو سطور <اسم الأمر> <العدد>.",
                )
                await self._delete_control(message)
                return
            setting_key = (
                f"automation_roast_length_{line_key}"
                if line_key
                else "automation_roast_length"
            )
            self.db.set_setting(self.account_id, setting_key, value)
            if line_key:
                confirmation = (
                    f"تم ضبط عدد الجمل لأمر «{self._alias(line_key)}» على {value}."
                )
            else:
                confirmation = f"تم ضبط عدد الجمل العام في الجلد على {value}."
            await self.client.send_message(
                chat_id,
                confirmation,
            )
            await self._delete_control(message)
            return

        if command in {"تفعيل الاذاعة", "تفعيل الاذاعه", "تفعيل إذاعة"}:
            self.db.set_setting(self.account_id, "broadcast_enabled", "1")
            await self.client.send_message(chat_id, "تم تفعيل الإذاعة.")
            await self._delete_control(message)
            return

        if command in {"تعطيل الاذاعة", "تعطيل الاذاعه", "تعطيل إذاعة"}:
            self.db.set_setting(self.account_id, "broadcast_enabled", "0")
            await self.client.send_message(chat_id, "تم تعطيل الإذاعة.")
            await self._delete_control(message)
            return

        ownership_commands = {
            "تفعيل رفض الملكية": True,
            "تعطيل رفض الملكية": False,
        }
        if command in ownership_commands:
            enabled = ownership_commands[command]
            self.db.set_setting(
                self.account_id,
                "ownership_guard_enabled",
                "1" if enabled else "0",
            )
            status_text = (
                "تم تفعيل رفض الملكية التلقائي ✅"
                if enabled
                else "تم تعطيل رفض الملكية التلقائي."
            )
            await self.client.send_message(
                chat_id,
                status_text,
            )
            await self._delete_control(message)
            return

        if command == "حالة رفض الملكية":
            enabled = self.db.get_setting(
                self.account_id,
                "ownership_guard_enabled",
                "0",
            ) == "1"
            count = self.db.ownership_rejection_count(self.account_id)
            await self.client.send_message(
                chat_id,
                f"• رفض الملكية التلقائي: {'مفعل ✓' if enabled else 'معطل ✘'}\n"
                f"• عدد الملكيات المرفوضة: {count}",
            )
            await self._delete_control(message)
            return

        if command.startswith("استثناء إذاعة ") or command.startswith("استثناء اذاعة "):
            target_text = command.split(" ", 2)[-1].strip()
            try:
                target_chat_id = int(target_text)
            except ValueError:
                target_chat_id = 0
            if target_chat_id <= 0:
                await self.client.send_message(
                    chat_id, "استخدم: استثناء إذاعة <ايدي الشخص>"
                )
            else:
                self.db.add_broadcast_exception(self.account_id, target_chat_id)
                await self.client.send_message(chat_id, "تم حفظ استثناء الإذاعة.")
            await self._delete_control(message)
            return

        if command.startswith("الغاء استثناء إذاعة ") or command.startswith(
            "إلغاء استثناء إذاعة "
        ) or command.startswith("الغاء استثناء اذاعة ") or command.startswith(
            "إلغاء استثناء اذاعة "
        ):
            target_text = command.split(" ")[-1].strip()
            try:
                target_chat_id = int(target_text)
            except ValueError:
                target_chat_id = 0
            if target_chat_id <= 0:
                await self.client.send_message(
                    chat_id, "استخدم: الغاء استثناء إذاعة <ايدي الشخص>"
                )
            else:
                self.db.remove_broadcast_exception(self.account_id, target_chat_id)
                await self.client.send_message(chat_id, "تم إلغاء استثناء الإذاعة.")
            await self._delete_control(message)
            return

        if command.startswith("إذاعة") or command.startswith("اذاعة"):
            if self.db.get_setting(self.account_id, "broadcast_enabled", "1") != "1":
                await self.client.send_message(chat_id, "الإذاعة معطلة لهذا الحساب.")
                await self._delete_control(message)
                return
            if chat_type != "private":
                return
            broadcast_text = (
                command.removeprefix("إذاعة").removeprefix("اذاعة").strip()
            )
            if not broadcast_text:
                await self.client.send_message(chat_id, "استخدم: إذاعة <النص>")
                await self._delete_control(message)
                return
            total, sent, failed = await send_broadcast(
                self.client,
                self.db,
                self.account_id,
                int(self.account.get("telegram_user_id") or 0),
                broadcast_text,
                delay_seconds=self.settings.broadcast_delay_seconds,
            )
            await self.client.send_message(
                chat_id,
                f"انتهت الإذاعة.\nالمستهدفون: {total}\nنجح: {sent}\nفشل: {failed}",
            )
            await self._delete_control(message)
            return

        for key, feature, enabled, global_key, label in (
            ("monitor_off", "monitor", False, "monitor_enabled", "المراقبة"),
            ("monitor_on", "monitor", True, "monitor_enabled", "المراقبة"),
            ("save_media_off", "save_replied_media", False, "save_replied_media", "حفظ الوسائط"),
            ("save_media_on", "save_replied_media", True, "save_replied_media", "حفظ الوسائط"),
            ("archive_off", "archive_media", False, "archive_media", "الأرشفة"),
            ("archive_on", "archive_media", True, "archive_media", "الأرشفة"),
            ("featured_off", "featured", False, "featured_enabled", "المميز"),
            ("featured_on", "featured", True, "featured_enabled", "المميز"),
            ("destroy_off", "destroy", False, "destroy_enabled", "التدمير"),
            ("destroy_on", "destroy", True, "destroy_enabled", "التدمير"),
        ):
            default = COMMANDS[key][0]
            if command == default or command.startswith(f"{default} "):
                if chat_type != "private":
                    return
                target_text = command[len(default) :].strip()
                if target_text:
                    try:
                        target_chat_id = int(target_text)
                    except ValueError:
                        await self.client.send_message(chat_id, "ايدي الشخص يجب أن يكون رقمًا.")
                        await self._delete_control(message)
                        return
                    self.db.set_chat_feature_override(
                        self.account_id, target_chat_id, feature, enabled
                    )
                    scope = f"للمحادثة {target_chat_id}"
                else:
                    self.db.set_setting(self.account_id, global_key, "1" if enabled else "0")
                    scope = "بشكل عام"
                await self.client.send_message(
                    chat_id, f"تم {'تفعيل' if enabled else 'تعطيل'} {label} {scope}."
                )
                await self._delete_control(message)
                return

        pending_name = self._pending_shortcuts.get(pending_key)
        if pending_name and not command.startswith("إضافة اختصار"):
            media_type = _media_type(message)
            media_path = await self._archive_media(message, chat_id, media_type, force=True)
            self.db.save_shortcut(
                self.account_id,
                pending_name,
                "media" if media_type else "text",
                message.raw_text or "",
                media_type,
                media_path,
            )
            self._pending_shortcuts.pop(pending_key, None)
            await self._delete_control(message)
            return

        if command.startswith("إضافة اختصار "):
            payload = command.removeprefix("إضافة اختصار ").strip()
            if "|" in payload:
                name, shortcut_text = (part.strip() for part in payload.split("|", 1))
                self.db.save_shortcut(self.account_id, name, "text", shortcut_text)
            elif payload:
                self._pending_shortcuts[pending_key] = payload[:80]
            await self._delete_control(message)
            return

        if command == "الاختصارات":
            shortcuts = self.db.list_shortcuts(self.account_id)
            if not shortcuts:
                text = "لا توجد اختصارات محفوظة."
            else:
                lines = ["الاختصارات المحفوظة:"]
                lines.extend(
                    f"• {row['name']} ({'وسائط' if row['content_type'] == 'media' else 'نص'})"
                    for row in shortcuts
                )
                text = "\n".join(lines)
            await self.client.send_message(chat_id, text)
            await self._delete_control(message)
            return

        if command.startswith("حذف اختصار"):
            name = command.removeprefix("حذف اختصار").strip()
            if not name:
                await self.client.send_message(chat_id, "استخدم: حذف اختصار <الاسم>")
            elif self.db.delete_shortcut(self.account_id, name):
                await self.client.send_message(chat_id, f"تم حذف الاختصار «{name}».")
            else:
                await self.client.send_message(chat_id, "لا يوجد اختصار بهذا الاسم.")
            await self._delete_control(message)
            return

        if command == "مسح الاختصارات":
            shortcut_paths = [
                row.get("media_path")
                for row in self.db.list_shortcuts(self.account_id)
                if row.get("media_path")
            ]
            removed = self.db.clear_shortcuts(self.account_id)
            for path in shortcut_paths:
                self._remove_media_file(path)
            await self.client.send_message(
                chat_id,
                f"تم مسح {removed} اختصار.",
            )
            await self._delete_control(message)
            return

        if command.startswith("إضافة نص الجلد"):
            text = command.removeprefix("إضافة نص الجلد").strip()
            if not text:
                await self.client.send_message(
                    chat_id,
                    "استخدم: إضافة نص الجلد <النص المراد إضافته>",
                )
            else:
                self.db.add_automation_text(self.account_id, text)
                await self.client.send_message(chat_id, "تمت إضافة نص الجلد.")
            await self._delete_control(message)
            return

        if command.startswith("حذف نص الجلد"):
            selector = command.removeprefix("حذف نص الجلد").strip()
            if not selector:
                await self.client.send_message(
                    chat_id,
                    "استخدم: حذف نص الجلد <رقم النص أو النص نفسه>",
                )
            else:
                removed = self.db.delete_automation_text(self.account_id, selector)
                if removed:
                    await self.client.send_message(chat_id, "تم حذف نص الجلد.")
                else:
                    await self.client.send_message(
                        chat_id,
                        "لم أعثر على نص جلد بهذا الرقم أو النص.",
                    )
            await self._delete_control(message)
            return

        if command == "نصوص الجلد":
            rows = self.db.list_automation_texts(self.account_id)
            if not rows:
                text = "لا توجد نصوص جلد مضافة."
            else:
                text = "نصوص الجلد المضافة:\n" + "\n".join(
                    f"{index}. {row['text']}"
                    for index, row in enumerate(rows, start=1)
                )
            await self.client.send_message(chat_id, text)
            await self._delete_control(message)
            return

        if command == "استرد جلد":
            if not reply or not getattr(reply, "media", None):
                await self.client.send_message(
                    chat_id,
                    "استخدم الأمر بالرد على ملف نصي.",
                )
            else:
                try:
                    imported = await self._import_automation_texts(reply)
                    await self.client.send_message(
                        chat_id,
                        f"تم استيراد {imported} نص جلد.",
                    )
                except Exception as exc:
                    log.warning("automation import failed for %s: %s", self.account_id, exc)
                    await self._alert(f"تعذر استيراد نصوص الجلد: {exc}")
            await self._delete_control(message)
            return

        if command == "مسح نصوص الجلد":
            removed = self.db.clear_automation_texts(self.account_id)
            await self.client.send_message(
                chat_id,
                f"تم مسح {removed} نص جلد.",
            )
            await self._delete_control(message)
            return

        if command == "تعديل صوره":
            if not await self._delete_control_for_private_action(message, "تعديل صوره"):
                return
            if not reply or not self._is_image_message(reply):
                await self._alert("تعذر حفظ صورة التعديل: أرسل الأمر بالرد على صورة.")
            else:
                try:
                    path = await self._download_automation_image(reply, "edit-image")
                    previous = self.db.get_setting(self.account_id, "edit_image_path")
                    self.db.set_setting(self.account_id, "edit_image_path", path)
                    if previous and previous != path:
                        self._remove_media_file(previous)
                    await self._alert("تم حفظ صورة التعديل لهذا الحساب.")
                except Exception as exc:
                    log.warning("edit image save failed for %s: %s", self.account_id, exc)
                    await self._alert(f"تعذر حفظ صورة التعديل: {exc}")
            return

        if command == "عدل":
            if not await self._delete_control_for_private_action(
                message,
                "عدل",
                alert_chat_id=chat_id,
            ):
                return
            if chat_type == "private":
                await self._alert(
                    "أمر «عدل» يعمل داخل القروب أو القناة فقط.",
                    chat_id=chat_id,
                )
                return
            image_path = self.db.get_setting(self.account_id, "edit_image_path")
            if not image_path or not Path(image_path).is_file():
                await self._alert(
                    "لا توجد صورة تعديل محفوظة. استخدم: تعديل صوره بالرد على صورة.",
                    chat_id=chat_id,
                )
                return
            self.automation.start_image_edit(
                self.account_id,
                chat_id,
                self.client,
                lambda: self._current_edit_image_path(),
                automation_key="edit_image",
            )
            return

        if command == "اضف صوره":
            if not await self._delete_control_for_private_action(message, "اضف صوره"):
                return
            if not reply or not self._is_image_message(reply):
                await self._alert("تعذر إضافة الصورة: أرسل الأمر بالرد على صورة.")
            else:
                try:
                    path = await self._download_automation_image(reply, "images")
                    image = self.db.add_automation_image(self.account_id, path)
                    await self._alert(f"تمت إضافة الصورة رقم {image['id']}.")
                except Exception as exc:
                    log.warning("automation image save failed for %s: %s", self.account_id, exc)
                    await self._alert(f"تعذر إضافة الصورة: {exc}")
            return

        if command == "عرض الصور":
            rows = self.db.list_automation_images(self.account_id)
            if not rows:
                await self.client.send_message(chat_id, "لا توجد صور جلد محفوظة.")
            else:
                await self.client.send_message(
                    chat_id,
                    "الصور المحفوظة:\n"
                    + "\n".join(
                        f"{index}. رقم الصورة: {row['id']}"
                        for index, row in enumerate(rows, start=1)
                    ),
                )
            await self._delete_control(message)
            return

        if command.startswith("حذف صوره"):
            image_number = command.removeprefix("حذف صوره").strip()
            try:
                image_id = int(image_number)
            except ValueError:
                image_id = 0
            removed = self.db.delete_automation_image(self.account_id, image_id) if image_id else None
            if removed:
                self._remove_media_file(removed.get("media_path"))
                await self.client.send_message(chat_id, "تم حذف الصورة.")
            else:
                await self.client.send_message(chat_id, "لم أعثر على صورة بهذا الرقم.")
            await self._delete_control(message)
            return

        if command == "حذف الصور":
            paths = self.db.clear_automation_images(self.account_id)
            for path in paths:
                self._remove_media_file(path)
            await self.client.send_message(
                chat_id,
                f"تم حذف {len(paths)} صورة.",
            )
            await self._delete_control(message)
            return

        if command.startswith("بلش صور"):
            delay_text = command.removeprefix("بلش صور").strip()
            try:
                delay = max(
                    MIN_AUTOMATION_DELAY_SECONDS,
                    min(
                        float(delay_text.replace(",", ".")),
                        self.settings.max_delay_seconds,
                    ),
                )
            except ValueError:
                await self.client.send_message(chat_id, "استخدم: بلش صور <الثواني>")
                await self._delete_control(message)
                return
            if not self.db.list_automation_images(self.account_id):
                await self.client.send_message(chat_id, "لا توجد صور محفوظة للجلد.")
            else:
                self.db.set_setting(
                    self.account_id,
                    "automation_delay_start_automation_images",
                    delay,
                )
                self.automation.start_images(
                    self.account_id,
                    chat_id,
                    self.client,
                    lambda: [
                        str(row["media_path"])
                        for row in self.db.list_automation_images(self.account_id)
                        if Path(str(row["media_path"])).is_file()
                    ],
                    automation_key="start_automation_images",
                )
            await self._delete_control(message)
            return

        if command == "مسح رسايلي":
            try:
                removed = await self._delete_own_messages(chat_id)
                log.info(
                    "deleted %s own messages in %s/%s",
                    removed,
                    self.account_id,
                    chat_id,
                )
            except Exception as exc:
                log.warning("own message cleanup failed for %s: %s", self.account_id, exc)
                await self._alert(f"تعذر مسح رسائلي في المحادثة: {exc}")
            return

        shortcut = self.db.get_shortcut(self.account_id, command)
        if shortcut:
            try:
                if shortcut["content_type"] == "media" and shortcut.get("media_path"):
                    await self.client.send_file(
                        chat_id,
                        shortcut["media_path"],
                        caption=shortcut["text"] or None,
                        reply_to=reply_id,
                    )
                else:
                    await self.client.send_message(
                        chat_id, shortcut["text"], reply_to=reply_id
                    )
                await self._delete_control(message)
            except Exception as exc:
                log.warning("shortcut send failed for %s: %s", self.account_id, exc)
            return

        if command == "وقف":
            self.automation.stop(self.account_id, chat_id)
            await self._delete_control(message)
            return

        if command == "وقف الكل":
            self.automation.stop_all_for_account(self.account_id)
            await self.client.send_message(
                chat_id,
                "تم إيقاف جميع الجلد في جميع المحادثات.",
            )
            await self._delete_control(message)
            return

        if command == "عفو عام":
            self.automation.stop(self.account_id, chat_id)
            removed = self.db.clear_muted_for_chat(self.account_id, chat_id)
            await self.client.send_message(
                chat_id,
                f"تم تنفيذ العفو العام وإلغاء كتم {removed} مستخدمًا وإيقاف جلد المحادثة.",
            )
            await self._delete_control(message)
            return

        if command == "عفو":
            if not reply or not reply.sender_id:
                await self.client.send_message(
                    chat_id,
                    "استخدم: عفو بالرد على رسالة المستخدم.",
                )
            else:
                target_user_id = int(reply.sender_id)
                self.db.unmute_user(self.account_id, chat_id, target_user_id)
                self.automation.stop_for_user(
                    self.account_id,
                    chat_id,
                    target_user_id,
                )
            await self._delete_control(message)
            return

        if command == "المكتومين":
            muted = self.db.list_muted(self.account_id)
            if not muted:
                await self.client.send_message(chat_id, "لا يوجد مستخدمون مكتومون.")
            else:
                lines = ["المستخدمون المكتومون:"]
                lines.extend(
                    f"• المستخدم {user_id} — المحادثة {muted_chat_id}"
                    for muted_chat_id, user_id in muted
                )
                await self.client.send_message(chat_id, "\n".join(lines))
            await self._delete_control(message)
            return

        if command == "مسح المكتومين":
            removed = self.db.clear_muted(self.account_id)
            await self.client.send_message(
                chat_id, f"تم إلغاء كتم {removed} مستخدم."
            )
            await self._delete_control(message)
            return

        if command == "كتم" and reply and reply.sender_id:
            self.db.mute_user(self.account_id, chat_id, int(reply.sender_id))
            await self._delete_control(message)
            return

        if command.startswith("كتم "):
            target_text = command.removeprefix("كتم").strip()
            try:
                target_user_id = int(target_text)
            except ValueError:
                target_user_id = 0
            if target_user_id <= 0:
                await self.client.send_message(chat_id, "استخدم: كتم <ايدي المستخدم> أو أرسل الأمر بالرد.")
            else:
                self.db.mute_user(self.account_id, chat_id, target_user_id)
            await self._delete_control(message)
            return

        if command in {"فك", "فك الكتم", "الغاء كتم", "إلغاء كتم"} and reply and reply.sender_id:
            self.db.unmute_user(self.account_id, chat_id, int(reply.sender_id))
            await self._delete_control(message)
            return

        if command.startswith("فك "):
            target_text = command.removeprefix("فك").strip()
            try:
                target_user_id = int(target_text)
            except ValueError:
                target_user_id = 0
            if target_user_id <= 0:
                await self.client.send_message(chat_id, "استخدم: فك <ايدي المستخدم> أو أرسل الأمر بالرد.")
            else:
                self.db.unmute_user(self.account_id, chat_id, target_user_id)
            await self._delete_control(message)
            return

        if command == "قفل الشات":
            if chat_type not in {"group", "supergroup"}:
                await self.client.send_message(chat_id, "قفل الشات يعمل داخل المجموعات فقط.")
                await self._delete_control(message)
                return
            if not await self._can_delete_group_messages(chat_id):
                await self.client.send_message(
                    chat_id,
                    "تعذر قفل الشات: الحساب يحتاج صلاحية مشرف مع حذف الرسائل.",
                )
                await self._delete_control(message)
                return
            self.db.lock_chat(self.account_id, chat_id)
            self._lock_permission_alerted.discard(chat_id)
            await self.client.send_message(chat_id, "تم قفل الشات. ستُحذف رسائل الأعضاء الجدد.")
            await self._delete_control(message)
            return

        if command == "فتح الشات":
            if chat_type not in {"group", "supergroup"}:
                await self.client.send_message(chat_id, "فتح الشات يعمل داخل المجموعات فقط.")
                await self._delete_control(message)
                return
            self.db.unlock_chat(self.account_id, chat_id)
            await self.client.send_message(chat_id, "تم فتح الشات.")
            await self._delete_control(message)
            return

        if command.startswith("بدء"):
            start_text = command.removeprefix("بدء").strip()
            if not start_text:
                await self.client.send_message(
                    chat_id,
                    "استخدم: بدء <الكلمة أو الجملة المراد إرسالها>",
                )
                await self._delete_control(message)
                return
            self.automation.start_text(
                self.account_id,
                chat_id,
                self.client,
                lambda: start_text,
                automation_key="start",
            )
            await self._delete_control(message)
            return

        if command.startswith("اضرب"):
            name = command.removeprefix("اضرب").strip() or None
            self.automation.start_text(
                self.account_id,
                chat_id,
                self.client,
                lambda: self.automation.roast_for_account(
                    self.account_id,
                    name,
                    self.automation.roast_length(self.account_id, "strike"),
                ),
                reply_id,
                automation_key="strike",
                target_user_id=int(reply.sender_id) if reply and reply.sender_id else None,
            )
            await self._delete_control(message)
            return

        if command.startswith("امسك") and reply_id:
            name = command.removeprefix("امسك").strip() or None
            self.automation.start_text(
                self.account_id,
                chat_id,
                self.client,
                lambda: self.automation.roast_for_account(
                    self.account_id,
                    name,
                    self.automation.roast_length(self.account_id, "reply_by_name"),
                ),
                reply_id,
                automation_key="reply_by_name",
                target_user_id=int(reply.sender_id) if reply and reply.sender_id else None,
            )
            await self._delete_control(message)
            return

        if command.startswith("بلش"):
            if not reply or not reply.sender_id:
                await self._alert("استخدم «بلش» بالرد على رسالة الشخص المطلوب.")
                await self._delete_control(message)
                return
            name = command.removeprefix("بلش").strip() or None
            target_user_id = int(reply.sender_id)
            self.automation.start_text(
                self.account_id,
                chat_id,
                self.client,
                lambda: self.automation.roast_for_account(
                    self.account_id,
                    name,
                    self.automation.roast_length(self.account_id, "auto_reply"),
                ),
                reply_id,
                automation_key="auto_reply",
                target_user_id=target_user_id,
                reply_resolver=lambda: self._latest_message_id_from_user(
                    chat_id,
                    target_user_id,
                ),
            )
            await self._delete_control(message)
            return

        if command == "ملصق":
            sticker = self.db.get_setting(self.account_id, "last_sticker_message_id")
            if sticker:
                try:
                    sticker_message = await self.client.get_messages(chat_id, ids=int(sticker))
                    if sticker_message and sticker_message.media:
                        self.automation.start_sticker(
                            self.account_id,
                            chat_id,
                            self.client,
                            sticker_message.media,
                            reply_id,
                            automation_key="sticker",
                            target_user_id=(
                                int(reply.sender_id)
                                if reply and reply.sender_id
                                else None
                            ),
                        )
                        await self._delete_control(message)
                except Exception as exc:
                    log.warning("sticker automation failed for %s: %s", self.account_id, exc)
            return

        if command.startswith("الحق") and reply and reply.sender_id:
            name = command.removeprefix("الحق").strip() or None
            self.automation.add_hunter(self.account_id, chat_id, int(reply.sender_id), name)
            await self._delete_control(message)

        if getattr(message, "sticker", None):
            self.db.set_setting(self.account_id, "last_sticker_message_id", message.id)

    async def _latest_message_id_from_user(
        self,
        chat_id: int,
        user_id: int,
    ) -> int | None:
        """Find a surviving message so «بلش» can continue after deletion."""
        try:
            async for candidate in self.client.iter_messages(
                chat_id,
                from_user=user_id,
                limit=1,
            ):
                candidate_id = getattr(candidate, "id", None)
                if candidate_id:
                    return int(candidate_id)
        except Exception as exc:
            log.debug(
                "could not resolve latest message for %s/%s: %s",
                chat_id,
                user_id,
                exc,
            )
        return None

    async def _run_typing_effect(self, message: Any) -> None:
        if self.db.get_setting(self.account_id, "typing_effect_enabled", "0") != "1":
            return
        if getattr(message, "media", None) or getattr(message, "voice", None):
            return
        text = str(getattr(message, "raw_text", None) or "")
        if len(text) < 2 or text[0] not in {"\\", "/"}:
            return
        payload = text[1:]
        if not payload.strip() or len(payload) > 500:
            return
        try:
            for index in range(1, len(payload) + 1):
                await message.edit(f"{payload[:index]}▒")
                await asyncio.sleep(0.05)
            await message.edit(payload)
        except FloodWaitError as exc:
            await asyncio.sleep(min(exc.seconds, 30))
        except Exception as exc:
            log.debug("typing effect failed for %s: %s", self.account_id, exc)

    async def _handle_youtube(
        self,
        message: Any,
        chat_id: int,
        query: str,
    ) -> None:
        if not query:
            await self._alert("استخدم: يوت <اسم الأغنية أو الفيديو>")
            await self._delete_control(message)
            return

        status = await self.client.send_message(chat_id, "جاري البحث في YouTube…")
        download_dir = unique_download_dir(self.settings.media_dir, self.account_id)
        audio_path: Path | None = None
        completed = False
        try:
            result = await search_youtube(query)
            if not result:
                await status.edit("لم أجد نتيجة مناسبة في YouTube.")
                return
            await status.edit(f"جاري تنزيل: {result['title']}")
            audio_path = await download_youtube_audio(result, download_dir)
            await self.client.send_file(
                chat_id,
                str(audio_path),
                caption=f"🎧 {result['title']}",
                reply_to=getattr(message, "id", None),
            )
            await status.delete()
            await self._delete_control(message)
            completed = True
        except YouTubeError as exc:
            await status.edit(str(exc))
        except Exception as exc:
            log.warning("youtube command failed for %s: %s", self.account_id, exc)
            await status.edit(f"تعذر تنفيذ «يوت»: {exc}")
        finally:
            if not completed:
                await self._delete_control(message)
            if download_dir.exists():
                shutil.rmtree(download_dir, ignore_errors=True)


    @staticmethod
    def _peer_value(value: str) -> str | int:
        try:
            return int(value)
        except ValueError:
            return value

    def _is_image_message(self, message: Any) -> bool:
        return _media_type(message) == "photo" and bool(getattr(message, "media", None))

    def _automation_media_directory(self, kind: str) -> Path:
        directory = self.settings.media_dir / self.account_id / "automation" / kind
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    async def _download_automation_image(self, message: Any, kind: str) -> str:
        if not self._is_image_message(message):
            raise ValueError("الرسالة لا تحتوي على صورة.")
        target = self._automation_media_directory(kind) / f"image-{uuid.uuid4().hex}"
        result = await self.client.download_media(message, file=str(target))
        if not result:
            raise RuntimeError("فشل تنزيل الصورة من Telegram.")
        return str(result)

    def _current_edit_image_path(self) -> str | None:
        path = self.db.get_setting(self.account_id, "edit_image_path")
        return str(path) if path and Path(path).is_file() else None

    @staticmethod
    def _remove_media_file(path: Any) -> None:
        if not path:
            return
        try:
            candidate = Path(str(path))
            if candidate.is_file():
                candidate.unlink()
        except OSError:
            log.warning("could not remove automation media %s", path)

    async def _import_automation_texts(self, message: Any) -> int:
        payload = await self.client.download_media(message, file=bytes)
        if not payload:
            raise RuntimeError("تعذر تنزيل الملف.")
        if isinstance(payload, str):
            raw = Path(payload).read_bytes()
        else:
            raw = bytes(payload)
        decoded: str | None = None
        for encoding in ("utf-8-sig", "utf-8", "cp1256"):
            try:
                decoded = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise ValueError("الملف ليس ملفًا نصيًا بترميز مفهوم.")
        lines = [line.strip() for line in decoded.splitlines() if line.strip()]
        if len(lines) > 10000:
            raise ValueError("الحد الأقصى لاستيراد الجلد هو 10000 نص في العملية الواحدة.")
        return self.db.add_automation_texts(self.account_id, lines)

    async def _delete_own_messages(self, chat_id: int) -> int:
        message_ids: list[int] = []
        async for own_message in self.client.iter_messages(chat_id, from_user="me"):
            message_id = getattr(own_message, "id", None)
            if message_id:
                message_ids.append(int(message_id))
        for start in range(0, len(message_ids), 100):
            await self.client.delete_messages(
                chat_id,
                message_ids[start : start + 100],
                revoke=True,
            )
        return len(message_ids)

    @staticmethod
    def _bulk_result_text(label: str, result: Any) -> str:
        text = (
            f"{label}\n"
            f"المحاولة: {result.attempted}\n"
            f"نجح: {result.succeeded}\n"
            f"تخطى: {result.skipped}\n"
            f"فشل: {result.failed}"
        )
        if result.errors:
            text += "\nأمثلة على الفشل:\n" + "\n".join(
                f"• {error[:180]}" for error in result.errors
            )
        return text

    @staticmethod
    def _format_delay(value: float) -> str:
        return f"{float(value):.2f}"

    async def _run_transfer_operation(
        self,
        chat_id: int,
        operation: dict[str, Any],
    ) -> None:
        await self.client.send_message(
            chat_id,
            "بدأ نقل الأعضاء. سيطبق Telegram حدود الإضافة وقد تتوقف العملية مبكرًا.",
        )
        try:
            result = await transfer_members(
                self.client,
                operation["source"],
                operation["destination"],
                int(operation["limit"]),
            )
            await self.client.send_message(
                chat_id,
                self._bulk_result_text("اكتمل نقل الأعضاء.", result),
            )
        except Exception as exc:
            log.warning("member transfer failed for %s: %s", self.account_id, exc)
            await self.client.send_message(chat_id, f"تعذر نقل الأعضاء: {exc}")

    async def _run_kick_operation(
        self,
        chat_id: int,
        operation: dict[str, Any],
    ) -> None:
        await self.client.send_message(
            chat_id,
            "بدأ التفليش. سيُستثنى المنشئون والمشرفون والحسابات المحذوفة والبوتات.",
        )
        try:
            result = await kick_members(
                self.client,
                operation["chat"],
                int(operation["limit"]),
            )
            await self.client.send_message(
                chat_id,
                self._bulk_result_text("اكتمل التفليش.", result),
            )
        except Exception as exc:
            log.warning("bulk kick failed for %s: %s", self.account_id, exc)
            await self.client.send_message(chat_id, f"تعذر التفليش: {exc}")

    def _alias(self, key: str) -> str:
        getter = getattr(self.db, "get_command_alias", None)
        if callable(getter):
            return getter(self.account_id, key, COMMANDS[key][0])
        return COMMANDS[key][0]

    def _automation_speed_key(self, command_name: str) -> str | None:
        normalized = command_name.strip()
        for key in AUTOMATION_SPEED_COMMAND_KEYS:
            if normalized == self._alias(key):
                return key
        legacy_keys = {
            "تتابع": "strike",
            "إرسال_باسم": "strike",
            "رد_باسم": "reply_by_name",
            "رد_بإسم": "reply_by_name",
            "رد_تلقائي": "auto_reply",
            "متابعة": "follow",
        }
        return legacy_keys.get(normalized)

    def _canonical_command(self, command: str) -> str:
        command = command.replace("الإختصارات", "الاختصارات")
        command = command.replace("إختصار", "اختصار")
        if command in {".switch-typing", "/switch-typing", "switch-typing"}:
            return "كتابة"
        for key, (default, _description, _usage) in COMMANDS.items():
            alias = self._alias(key)
            if command == alias:
                return default
            if command.startswith(f"{alias} "):
                return default + command[len(alias) :]
        return command

    @staticmethod
    def _normalize_command_spelling(command: str) -> str:
        replacements = (
            ("تعديل صورة", "تعديل صوره"),
            ("أضف صورة", "اضف صوره"),
            ("اضف صورة", "اضف صوره"),
            ("حذف صورة", "حذف صوره"),
            ("مسح رسائلي", "مسح رسايلي"),
        )
        for old, new in replacements:
            command = command.replace(old, new)
        return command

    def _is_disabled_default_command(self, command: str) -> bool:
        if self._is_legacy_command(command):
            return True
        for key, (default, _description, _usage) in COMMANDS.items():
            alias = self._alias(key)
            if alias != default and (
                command == default or command.startswith(f"{default} ")
            ):
                return True
        return False

    def _help_text(self, detailed: bool) -> str:
        lines = ["الأوامر المتاحة:"]
        for key, (_default, description, usage) in COMMANDS.items():
            alias = self._alias(key)
            shown_usage = usage.replace(_default, alias, 1)
            lines.append(f"• {shown_usage} — {description}")
        if detailed:
            lines.extend(
                [
                    "",
                    "أمثلة:",
                    "• تعطيل المراقبة — يوقف الحفظ والتنبيهات في الخاص.",
                    "• تعطيل المراقبة 123456789 — يستثني خاص شخص محدد.",
                    "• تفعيل التدمير — يشغل التدمير الذاتي في الخاص.",
                    "• بدء مرحباً بالجميع — يرسل النص نفسه بشكل متكرر.",
                    "• تسريع 0.50 — يضبط السرعة العامة لكل الأوامر على نصف ثانية.",
                    "• تسريع امسك 0.01 — يضبط سرعة أمر امسك فقط.",
                    "• عرض السرعات — يعرض السرعة الفعلية لكل أمر ومصدرها.",
                    "• ريست التسريع — يعيد كل السرعات إلى الإعدادات الافتراضية.",
                    "• سطور 3 — يضبط عدد الجمل العام في رسائل الجلد.",
                    "• سطور امسك 2 — يضبط عدد الجمل لأمر امسك فقط.",
                    "• يمكن تشغيل أكثر من أمر جلد في المحادثة نفسها، ووقف يوقفها كلها.",
                    "• وقف الكل — يوقف جميع جلد الحساب في كل المحادثات.",
                    "• عفو بالرد على مستخدم — يفك كتمه ويوقف الجلد الموجه إليه.",
                    "• عفو عام — يوقف جلد المحادثة ويفك كتم الجميع فيها.",
                    "• تغيير تسريع الى سرعة — يغير اسم الأمر.",
                    "• يمكن تغيير أسماء جميع أوامر الجلد مثل بدء واضرب وبلش والحق وسطوور.",
                    "• كتم 123456789 — يكتم المستخدم في الخاص باستخدام المعرّف.",
                    "• المكتومين — يعرض المكتومين، ومسح المكتومين يلغي كتمهم جميعًا.",
                    "• حفظ المحتوى بالرد على صورة أو ملف — يحفظه في الرسائل المحفوظة.",
                    "• حفظ محتوى <رابط الرسالة> — يحفظ وسائط رسالة يستطيع الحساب فتحها.",
                    "• حفظ تلي <رابط رسالة أو ستوري> — يحفظ محتوى تيليجرام المقيد الذي يستطيع الحساب فتحه.",
                    "• مميز بالرد على أي رسالة — ينسخ النص أو الوسائط إلى الخاص.",
                    "• تفعيل/تعطيل المميز — تشغيل أو إيقاف أمر النسخ إلى الخاص.",
                    "• تفعيل/تعطيل حفظ الوسائط — يفصل حفظ الوسائط عند الرد عن المراقبة.",
                    "• تفعيل/تعطيل الأرشفة — يفصل أرشفة الوسائط الجديدة عن المراقبة.",
                    "• نقل الأعضاء <المصدر> <الوجهة> [العدد] — يبدأ مباشرة ويتطلب صلاحية إضافة أعضاء.",
                    "• فلش [العدد] — يبدأ مباشرة داخل المجموعة ويتطلب صلاحية الحظر.",
                    "الأوامر الخاصة بالمراقبة والتدمير تعمل في المحادثات الخاصة فقط.",
                ]
            )
        return "\n".join(lines)

    def _is_control_command(self, text: str) -> bool:
        normalized = text.strip().replace("نقل الاعضاء", "نقل الأعضاء", 1)
        normalized = normalized.replace("الإختصارات", "الاختصارات")
        normalized = normalized.replace("إختصار", "اختصار")
        normalized = self._normalize_command_spelling(normalized)
        if normalized.startswith("تغيير "):
            return True
        if self._is_disabled_default_command(normalized) or self._is_legacy_command(
            normalized
        ):
            return True
        command = self._canonical_command(normalized)
        return any(
            command == default or command.startswith(f"{default} ")
            for default, _description, _usage in COMMANDS.values()
        )

    @staticmethod
    def _is_legacy_command(command: str) -> bool:
        normalized = command.strip()
        return any(
            normalized == legacy or normalized.startswith(f"{legacy} ")
            for legacy in LEGACY_COMMAND_NAMES
        )

    async def _delete_control(self, message: Any) -> bool:
        try:
            await message.delete()
            return True
        except Exception as exc:
            log.debug("control message deletion failed: %s", exc)
            return False

    async def _delete_control_for_private_action(
        self,
        message: Any,
        action_name: str,
        alert_chat_id: int | None = None,
    ) -> bool:
        if await self._delete_control(message):
            return True
        await self._alert(
            f"تعذر حذف أمر «{action_name}» من المحادثة؛ لم أنفذ العملية.",
            chat_id=alert_chat_id,
        )
        return False

    async def on_edited_message(self, event: Any) -> None:
        message = event.message
        chat_id = int(event.chat_id or 0)
        if chat_id <= 0:
            return
        if not self.db.is_monitorable_chat(
            self.account_id, chat_id
        ) or not self.db.chat_feature_enabled(
            self.account_id,
            chat_id,
            "monitor",
            "monitor_enabled",
            False,
        ):
            return
        old = self.db.get_message(self.account_id, chat_id, message.id)
        new_text = message.raw_text or ""
        if old and old["text"] != new_text:
            sender_username = await self._saved_sender_username(old)
            if (
                self.db.get_setting(self.account_id, "notify_edited", "1") != "0"
                and old["sender_id"] != self.account.get("telegram_user_id")
            ):
                await self._alert(
                    "تنبيه مراقبة الرسائل\n"
                    "الحدث: تعديل رسالة\n"
                    f"اسم المرسل: {old['sender_name'] or 'غير معروف'}\n"
                    f"صاحب اليوزر: {_stored_username_label(sender_username)}\n"
                    f"ايديه: {old['sender_id'] if old['sender_id'] is not None else 'غير متوفر'}\n"
                    f"تاريخ إرسال الرسالة: {format_timestamp(old.get('timestamp'))}\n"
                    f"تاريخ التعديل: {format_timestamp(getattr(message, 'edit_date', None) or datetime.now(timezone.utc))}\n"
                    f"المحادثة: {chat_id}\n"
                    f"النص قبل التعديل:\n{_alert_excerpt(old['text'])}\n"
                    f"النص بعد التعديل:\n{_alert_excerpt(new_text)}"
                )
            self.db.mark_edited(self.account_id, chat_id, message.id, new_text)

    async def on_ownership_guard_message(self, event: Any) -> None:
        if self.db.has_subscription(self.account_id) and not self.db.subscription_active(
            self.account_id
        ):
            return
        await self._handle_ownership_guard_message(event.message)

    async def _handle_ownership_guard_message(self, message: Any) -> bool:
        """Use Telegram's official transfer notice and decline button."""
        if (
            bool(getattr(message, "out", False))
            or int(getattr(message, "sender_id", 0) or 0) != TELEGRAM_SERVICE_ID
            or self.db.get_setting(self.account_id, "ownership_guard_enabled", "0") != "1"
        ):
            return False

        decline_text = find_decline_button_text(message)
        if not decline_text:
            return False

        key = (
            int(getattr(message, "chat_id", 0) or 0),
            int(getattr(message, "id", 0) or 0),
        )
        if key in self._ownership_guard_in_progress:
            return True
        self._ownership_guard_in_progress.add(key)

        title = extract_transfer_title(getattr(message, "raw_text", None))
        username = extract_transfer_username(getattr(message, "raw_text", None))
        await self._alert(
            "🚨 تنبيه أمني: نقل ملكية مشبوه\n"
            f"تم نقل ملكية {title} إلى الحساب بدون طلب منك.\n"
            "سيتم ضغط زر رفض الملكية ثم الخروج من القناة/المجموعة."
        )
        try:
            click = getattr(message, "click", None)
            if not callable(click):
                raise RuntimeError("رسالة Telegram لا توفر زر الضغط على الرفض")
            await click(text=decline_text)

            if not username:
                raise RuntimeError(
                    "لم يتم العثور على اسم المستخدم للقناة أو المجموعة في إشعار Telegram"
                )
            entity = await self.client.get_entity(username)
            input_entity = await self.client.get_input_entity(entity)
            if isinstance(entity, types.Channel):
                await self.client(
                    functions.channels.LeaveChannelRequest(channel=input_entity)
                )
                action_text = "الخروج من القناة/المجموعة"
            elif isinstance(entity, types.Chat):
                await self.client(
                    functions.messages.DeleteChatUserRequest(
                        chat_id=int(entity.id),
                        user_id=types.InputUserSelf(),
                    )
                )
                action_text = "الخروج من المجموعة"
            else:
                raise RuntimeError("الكيان الموجود في الإشعار ليس قناة أو مجموعة")
        except Exception as exc:
            log.warning(
                "ownership leave failed for %s/%s: %s",
                self.account_id,
                title,
                exc,
            )
            await self._alert(
                f"❌ فشل الخروج من «{title}»: {exc}\n"
                "يجب الخروج من القناة/المجموعة يدويًا بأسرع وقت."
            )
        else:
            self.db.increment_ownership_rejection(self.account_id)
            await self._alert(
                f"✅ تم {action_text} «{title}» بنجاح — تم رفض الملكية."
            )
        finally:
            self._ownership_guard_in_progress.discard(key)
        return True

    async def on_deleted_messages(self, event: Any) -> None:
        event_chat_id = int(getattr(event, "chat_id", 0) or 0)
        if event_chat_id < 0:
            return
        for raw_message_id in getattr(event, "deleted_ids", ()):
            message_id = int(raw_message_id)
            if event_chat_id:
                if not self.db.is_monitorable_chat(self.account_id, event_chat_id):
                    continue
                old = self.db.get_message(self.account_id, event_chat_id, message_id)
                old_messages = [old] if old else []
            else:
                # UpdateDeleteMessages does not carry a peer. Recover the private
                # chat from the message snapshot saved when it was first received.
                old_messages = self.db.find_private_messages_by_id(
                    self.account_id, message_id
                )

            for old in old_messages:
                chat_id = int(old["chat_id"])
                if chat_id <= 0:
                    continue
                if not self.db.is_monitorable_chat(self.account_id, chat_id):
                    continue
                pending_archive = self._pending_media_archives.get(
                    (chat_id, message_id)
                )
                if pending_archive:
                    try:
                        pending_path = await pending_archive
                        if pending_path:
                            old["media_path"] = pending_path
                    except Exception as exc:
                        log.warning(
                            "pending media archive did not finish before deletion alert: %s",
                            exc,
                        )
                sender_username = await self._saved_sender_username(old)
                monitoring = self.db.chat_feature_enabled(
                    self.account_id,
                    chat_id,
                    "monitor",
                    "monitor_enabled",
                    False,
                )
                if not monitoring and not old.get("media_path"):
                    continue
                self.db.mark_deleted(self.account_id, chat_id, message_id)
                if old["sender_id"] == self.account.get("telegram_user_id"):
                    continue
                if self.db.get_setting(self.account_id, "notify_deleted", "1") == "0":
                    continue
                media_path = old.get("media_path")
                media_exists = bool(media_path and Path(media_path).is_file())
                if old.get("media_type"):
                    media_status = (
                        "تتوفر نسخة محفوظة وستصل كمرفق."
                        if media_exists
                        else "لم تتوفر نسخة محلية من الوسائط."
                    )
                else:
                    media_status = "الرسالة لا تحتوي على وسائط."
                await self._alert(
                    "تنبيه مراقبة الرسائل\n"
                    "الحدث: حذف رسالة\n"
                    f"اسم المرسل: {old['sender_name'] or 'غير معروف'}\n"
                    f"صاحب اليوزر: {_stored_username_label(sender_username)}\n"
                    f"ايديه: {old['sender_id'] if old['sender_id'] is not None else 'غير متوفر'}\n"
                    f"نوع المحتوى: {stored_media_label(old.get('media_type'))}\n"
                    f"تاريخ إرسال الرسالة: {format_timestamp(old.get('timestamp'))}\n"
                    f"تاريخ رصد الحذف: {format_timestamp(datetime.now(timezone.utc))}\n"
                    f"المحادثة: {chat_id}\n"
                    f"حالة الوسائط: {media_status}\n"
                    f"محتوى الرسالة:\n{_alert_excerpt(old['text'])}"
                )
                if media_exists:
                    try:
                        await self.client.send_file(
                            "me",
                            media_path,
                            caption=format_saved_notice(
                                stored_media_label(old.get("media_type")),
                                sender_username,
                                old.get("sender_id"),
                                old.get("timestamp"),
                                content=old.get("text"),
                                username_missing_label=_stored_username_label(
                                    sender_username
                                ),
                            ),
                        )
                    except Exception as exc:
                        log.warning("archived media resend failed: %s", exc)
                        await self._alert(
                            f"تعذر إرسال نسخة الوسائط المحفوظة للرسالة {message_id}: {exc}"
                        )

    async def on_chat_action(self, event: Any) -> None:
        if not (
            getattr(event, "user_joined", False)
            or getattr(event, "user_added", False)
        ):
            return
        if self.db.get_setting(self.account_id, "welcome_group_enabled", "0") != "1":
            return
        users = list(getattr(event, "users", []) or [])
        if not users:
            user = getattr(event, "user", None)
            users = [user] if user else []
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        for user in users:
            user_id = getattr(user, "id", None)
            if not user_id or self.db.welcome_was_delivered(
                self.account_id, chat_id, int(user_id), "group"
            ):
                continue
            if await self._send_welcome(chat_id, user, "group"):
                self.db.mark_welcome_delivered(
                    self.account_id, chat_id, int(user_id), "group"
                )

    async def _alert(self, text: str, chat_id: int | None = None) -> None:
        try:
            destination: int | str = chat_id if chat_id is not None else "me"
            # "me" always resolves to the Telegram account represented by this
            # client. Never use the control-bot owner here: multiple managed
            # accounts must not leak alerts or saved media to one another.
            await self.client.send_message(destination, text)
        except Exception as exc:
            log.warning("saved-messages alert failed for %s: %s", self.account_id, exc)

    async def _saved_sender_username(self, saved_message: dict[str, Any]) -> str | None:
        username = saved_message.get("sender_username")
        if username is not None:
            return str(username)
        sender_id = saved_message.get("sender_id")
        if sender_id is None:
            return None
        try:
            sender = await self.client.get_entity(int(sender_id))
            return str(getattr(sender, "username", None) or "")
        except Exception:
            return None

    async def _deliver_ephemeral_media(
        self,
        media_path: str,
        chat_id: int,
        message_id: int,
    ) -> None:
        try:
            saved = self.db.get_message(self.account_id, chat_id, message_id)
            caption = format_saved_notice(
                stored_media_label(saved.get("media_type") if saved else "media"),
                saved.get("sender_username") if saved else None,
                saved.get("sender_id") if saved else None,
                saved.get("timestamp") if saved else None,
                content=saved.get("text") if saved else None,
                username_missing_label=_stored_username_label(
                    saved.get("sender_username") if saved else None
                ),
            )
            await self.client.send_file(
                "me",
                media_path,
                caption=caption,
            )
        except Exception as exc:
            log.warning(
                "ephemeral media delivery failed for %s/%s/%s: %s",
                self.account_id,
                chat_id,
                message_id,
                exc,
            )

    async def _can_delete_group_messages(self, chat_id: int) -> bool:
        try:
            me = await self.client.get_me()
            permissions = await self.client.get_permissions(chat_id, int(me.id))
        except Exception as exc:
            log.warning(
                "group permission check failed for %s/%s: %s",
                self.account_id,
                chat_id,
                exc,
            )
            return False

        candidates = (
            permissions,
            getattr(permissions, "admin_rights", None),
            getattr(permissions, "permissions", None),
        )
        return any(
            bool(getattr(candidate, "is_creator", False))
            or bool(getattr(candidate, "delete_messages", False))
            for candidate in candidates
            if candidate is not None
        )

    async def _passes_mandatory_subscription(self, message: Any) -> bool:
        sender_id = message.sender_id
        if (
            not sender_id
            or sender_id == self.account.get("telegram_user_id")
            or not self.db.mandatory_enabled(self.account_id)
            or self.db.is_mandatory_exception(self.account_id, int(sender_id))
        ):
            return True
        target = self.db.mandatory_chat(self.account_id)
        if not target:
            return True
        try:
            permissions = await self.client.get_permissions(target, int(sender_id))
            subscribed = getattr(permissions, "participant", None) is not None
        except UserNotParticipantError:
            subscribed = False
        except Exception as exc:
            log.warning("mandatory subscription check failed: %s", exc)
            return True
        if subscribed:
            return True
        try:
            await self.client.delete_messages(message.chat_id, [message.id])
            await self.client.send_message(
                message.chat_id, self.db.mandatory_message(self.account_id)
            )
        except Exception as exc:
            log.warning("mandatory subscription response failed: %s", exc)
        return False

    async def _send_welcome(self, chat_id: int, user: Any, scope: str) -> bool:
        if scope == "private":
            setting = "welcome_private_text"
        else:
            setting = "welcome_group_text"
        template = self.db.get_setting(
            self.account_id,
            setting,
            "مرحباً {name}، أهلاً بك معنا!",
        )
        name = getattr(user, "first_name", None) or getattr(user, "title", None) or ""
        username = getattr(user, "username", None) or ""
        try:
            text = str(template or "").format(
                name=name,
                username=f"@{username}" if username else "",
                id=getattr(user, "id", ""),
            )
        except (KeyError, ValueError):
            text = str(template or "")
        try:
            await self.client.send_message(chat_id, text)
            return True
        except Exception as exc:
            log.warning("welcome failed for %s: %s", self.account_id, exc)
            return False

    async def _save_replied_media(self, message: Any, chat_id: int) -> None:
        if (
            not message.out
            or self._is_control_command(getattr(message, "raw_text", None) or "")
            or not self.db.chat_feature_enabled(
                self.account_id,
                chat_id,
                "save_replied_media",
                "save_replied_media",
                False,
            )
            or not message.is_reply
        ):
            return
        reply = await message.get_reply_message()
        if not reply or not reply.media:
            return
        media_type = _media_type(reply)
        media_path = await self._archive_media(reply, chat_id, media_type, force=True)
        if media_path:
            sender = await resolve_message_sender(self.client, reply)
            self.db.save_message(
                self.account_id,
                chat_id,
                reply.id,
                reply.sender_id,
                _sender_name(reply, sender),
                reply.raw_text or "",
                media_type,
                media_path,
                reply.date.isoformat() if reply.date else None,
                sender_username=_sender_username(reply, sender),
            )
            try:
                caption = format_saved_notice(
                    saved_content_type(reply),
                    getattr(sender, "username", None),
                    reply.sender_id or getattr(sender, "id", None),
                    getattr(reply, "date", None),
                    content=reply.raw_text or "",
                    username_missing_label=(
                        "المستخدم لا يمتلك يوزر"
                        if sender is not None
                        else "غير متوفر"
                    ),
                )
                await self.client.send_file(
                    "me",
                    media_path,
                    caption=caption,
                )
            except Exception as exc:
                log.warning("replied media delivery failed: %s", exc)

    async def _send_featured_copy(self, reply: Any, source_chat_id: int) -> None:
        """Copy a replied message to the owner without forwarding it."""
        original_text = (getattr(reply, "raw_text", None) or "").strip()
        media_type = _media_type(reply)
        if getattr(reply, "media", None) and not media_type:
            media_type = "media"
        sender = await resolve_message_sender(self.client, reply)
        sender_username = getattr(sender, "username", None)
        sender_id = getattr(reply, "sender_id", None) or getattr(sender, "id", None)
        username_missing_label = (
            "المستخدم لا يمتلك يوزر" if sender is not None else "غير متوفر"
        )

        if media_type and getattr(reply, "media", None):
            media_path = await self._archive_media(
                reply,
                source_chat_id,
                media_type,
                force=True,
            )
            if not media_path:
                raise RuntimeError("تعذر تنزيل وسائط الرسالة.")
            caption = format_saved_notice(
                saved_content_type(reply),
                sender_username,
                sender_id,
                getattr(reply, "date", None),
                content=original_text,
                username_missing_label=username_missing_label,
            )
            await self.client.send_file(
                "me",
                media_path,
                caption=caption,
            )
            return

        if original_text:
            await self.client.send_message(
                "me",
                format_saved_notice(
                    "نص",
                    sender_username,
                    sender_id,
                    getattr(reply, "date", None),
                    content=original_text,
                    max_length=4000,
                    username_missing_label=username_missing_label,
                ),
            )
            return

        raise RuntimeError("الرسالة لا تحتوي نصًا أو وسائط قابلة للنسخ.")

    async def _archive_media(
        self,
        message: Any,
        chat_id: int,
        media_type: str | None,
        force: bool = False,
        enabled: bool | None = None,
    ) -> str | None:
        if (
            not media_type
            or not getattr(message, "media", None)
            or (
                not force
                and not (
                    enabled
                    if enabled is not None
                    else self.db.get_setting(self.account_id, "archive_media", "0") == "1"
                )
            )
        ):
            return None
        directory = self.settings.media_dir / self.account_id / str(chat_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"{message.id}-{media_type}"
        try:
            result = await self.client.download_media(message, file=str(target))
            return str(result) if result else None
        except Exception as exc:
            log.warning("media archive failed for %s: %s", self.account_id, exc)
            return None


__all__ = ["AccountHandlers"]
