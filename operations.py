from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from telethon import functions, types
from telethon.errors import FloodWaitError


MAX_BULK_MEMBERS = 500
BULK_DELAY_SECONDS = 1.0
RIYADH_TIMEZONE = timezone(timedelta(hours=3), name="AST")


class OperationError(RuntimeError):
    pass


@dataclass(frozen=True)
class MessageLink:
    peer: str | int
    message_id: int


@dataclass(frozen=True)
class StoryLink:
    peer: str
    story_id: int


@dataclass
class BulkResult:
    attempted: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)

    def add_error(self, error: Exception | str) -> None:
        self.failed += 1
        if len(self.errors) < 5:
            self.errors.append(str(error))


def format_timestamp(value: Any) -> str:
    if value is None or value == "":
        return "غير متوفر"
    try:
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, (int, float)):
            parsed = datetime.fromtimestamp(value, tz=timezone.utc)
        else:
            parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(RIYADH_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, TypeError, ValueError):
        return str(value)


def saved_content_type(message: Any) -> str:
    if getattr(message, "photo", None):
        return "صورة"
    if getattr(message, "video", None):
        return "فيديو"
    if getattr(message, "voice", None) or getattr(message, "audio", None):
        return "صوتية"

    document = getattr(message, "document", None)
    mime_type = str(getattr(document, "mime_type", "") or "").lower()
    if mime_type.startswith("image/"):
        return "صورة"
    if mime_type.startswith("video/"):
        return "فيديو"
    if mime_type.startswith("audio/"):
        return "صوتية"
    if document or getattr(message, "sticker", None) or getattr(message, "media", None):
        return "ملف"
    return "نص"


def stored_media_label(media_type: str | None) -> str:
    return {
        "photo": "صورة",
        "video": "فيديو",
        "voice": "صوتية",
        "audio": "صوتية",
        "document": "ملف",
        "sticker": "ملف",
        "media": "ملف",
    }.get(str(media_type or "").lower(), "نص")


def format_saved_notice(
    content_type: str,
    sender_username: str | None,
    sender_id: int | str | None,
    sent_at: Any,
    content: str | None = None,
    saved_at: Any = None,
    max_length: int = 1020,
    username_missing_label: str = "المستخدم لا يمتلك يوزر",
) -> str:
    username = (
        f"@{sender_username.lstrip('@')}"
        if sender_username
        else username_missing_label
    )
    identifier = str(sender_id) if sender_id is not None else "غير متوفر"
    lines = [
        f"تم حفظ {content_type}",
        f"صاحب اليوزر: {username}",
        f"ايديه: {identifier}",
        f"تاريخ إرسال الرسالة: {format_timestamp(sent_at)}",
        f"تاريخ الحفظ: {format_timestamp(saved_at or datetime.now(timezone.utc))}",
    ]
    if content:
        heading = "النص المحفوظ:" if content_type == "نص" else "النص المرفق:"
        lines.extend(["", heading, content.strip()])
    result = "\n".join(lines)
    if len(result) > max_length:
        result = result[: max_length - 1].rstrip() + "…"
    return result


async def resolve_message_sender(client: Any, message: Any) -> Any:
    sender = getattr(message, "sender", None)
    if sender is not None:
        return sender

    get_sender = getattr(message, "get_sender", None)
    if callable(get_sender):
        try:
            sender = await get_sender()
            if sender is not None:
                return sender
        except Exception:
            pass

    sender_id = getattr(message, "sender_id", None)
    if sender_id:
        try:
            return await client.get_entity(sender_id)
        except Exception:
            pass
    return None


def _url_parts(value: str) -> list[str]:
    raw = value.strip()
    if not raw:
        raise OperationError("الرابط فارغ.")
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if parsed.netloc.lower().removeprefix("www.") not in {
        "t.me",
        "telegram.me",
        "telegram.dog",
    }:
        raise OperationError("استخدم رابط Telegram صالحًا.")
    return [part for part in parsed.path.split("/") if part]


def parse_message_link(value: str) -> MessageLink:
    parts = _url_parts(value)
    if len(parts) >= 3 and parts[0] == "c":
        try:
            return MessageLink(int(f"-100{parts[1]}"), int(parts[2]))
        except ValueError as exc:
            raise OperationError("رابط الرسالة غير صالح.") from exc
    if len(parts) < 2 or parts[0].startswith(("+", "joinchat")):
        raise OperationError(
            "رابط الدعوة وحده لا يحدد رسالة. أرسل رابط الرسالة أو رد على الرسالة مباشرة."
        )
    try:
        return MessageLink(parts[0], int(parts[1]))
    except ValueError as exc:
        raise OperationError("رابط الرسالة غير صالح.") from exc


def parse_story_link(value: str) -> StoryLink:
    parts = _url_parts(value)
    if len(parts) >= 3 and parts[1] == "s":
        try:
            return StoryLink(parts[0], int(parts[2]))
        except ValueError as exc:
            raise OperationError("رابط الستوري غير صالح.") from exc
    raise OperationError("استخدم رابط الستوري بالشكل: https://t.me/username/s/123")


def _target_directory(root: Path, kind: str) -> Path:
    directory = root / "manual" / kind
    directory.mkdir(parents=True, exist_ok=True)
    return directory


async def _deliver_media(
    client: Any,
    media: Any,
    target: Path,
    caption: str,
) -> str:
    if not media:
        raise OperationError("الرسالة لا تحتوي على وسائط قابلة للحفظ.")
    result = await client.download_media(media, file=str(target))
    if not result:
        raise OperationError("فشل تنزيل الوسائط من Telegram.")
    await client.send_file("me", result, caption=caption)
    return str(result)


async def save_message_media(
    client: Any,
    message: Any,
    media_root: Path,
) -> str:
    message_id = int(getattr(message, "id", 0) or 0)
    text = (getattr(message, "raw_text", None) or "").strip()
    sender = await resolve_message_sender(client, message)
    sender_username = getattr(sender, "username", None)
    caption = format_saved_notice(
        saved_content_type(message),
        sender_username,
        getattr(message, "sender_id", None) or getattr(sender, "id", None),
        getattr(message, "date", None),
        content=text,
        username_missing_label=(
            "المستخدم لا يمتلك يوزر" if sender is not None else "غير متوفر"
        ),
    )
    return await _deliver_media(
        client,
        getattr(message, "media", None),
        _target_directory(media_root, "restricted") / f"message-{message_id}",
        caption,
    )


async def save_message_from_link(
    client: Any,
    link: str,
    media_root: Path,
) -> str:
    parsed = parse_message_link(link)
    message = await client.get_messages(parsed.peer, ids=parsed.message_id)
    if not message:
        raise OperationError("لم يتم العثور على الرسالة. تأكد أن الحساب يستطيع فتحها.")
    return await save_message_media(client, message, media_root)


async def save_story_from_link(
    client: Any,
    link: str,
    media_root: Path,
) -> str:
    parsed = parse_story_link(link)
    entity = None
    try:
        entity = await client.get_entity(parsed.peer)
    except Exception:
        pass
    peer = await client.get_input_entity(entity or parsed.peer)
    result = await client(
        functions.stories.GetStoriesByIDRequest(peer=peer, id=[parsed.story_id])
    )
    stories = list(getattr(result, "stories", []) or [])
    if not stories:
        raise OperationError("لم يتم العثور على الستوري أو لا يملك الحساب صلاحية مشاهدتها.")
    story = stories[0]
    caption = format_saved_notice(
        "ستوري",
        getattr(entity, "username", None) if entity is not None else parsed.peer,
        getattr(entity, "id", None),
        getattr(story, "date", None),
        username_missing_label=(
            "المستخدم لا يمتلك يوزر" if entity is not None else "غير متوفر"
        ),
    )
    return await _deliver_media(
        client,
        getattr(story, "media", None),
        _target_directory(media_root, "stories") / f"story-{parsed.peer}-{parsed.story_id}",
        caption,
    )


async def _has_admin_right(client: Any, chat: Any, right: str) -> bool:
    me = await client.get_me()
    permissions = await client.get_permissions(chat, int(me.id))
    if getattr(permissions, "is_creator", False):
        return True
    rights = getattr(permissions, "admin_rights", None)
    return bool(getattr(rights, right, False))


async def _run_with_flood_retry(action: Any) -> None:
    try:
        await action()
    except FloodWaitError as exc:
        if exc.seconds > 300:
            raise OperationError(
                f"طلب Telegram الانتظار {exc.seconds} ثانية؛ أوقفت العملية لحماية الحساب."
            ) from exc
        await asyncio.sleep(exc.seconds)
        await action()


def _eligible_user(user: Any, me_id: int) -> bool:
    return not (
        getattr(user, "id", None) in {None, me_id}
        or bool(getattr(user, "bot", False))
        or bool(getattr(user, "deleted", False))
    )


async def transfer_members(
    client: Any,
    source: str | int,
    destination: str | int,
    limit: int,
) -> BulkResult:
    if limit < 1 or limit > MAX_BULK_MEMBERS:
        raise OperationError(f"الحد يجب أن يكون بين 1 و{MAX_BULK_MEMBERS}.")
    if source == destination:
        raise OperationError("المصدر والوجهة يجب أن يكونا مختلفين.")
    if not await _has_admin_right(client, destination, "invite_users"):
        raise OperationError("الحساب يحتاج صلاحية إضافة أعضاء في المجموعة الوجهة.")

    destination_entity = await client.get_entity(destination)
    if isinstance(destination_entity, types.Channel) and not destination_entity.megagroup:
        raise OperationError("الوجهة يجب أن تكون مجموعة، وليست قناة بث.")
    if not isinstance(destination_entity, (types.Channel, types.Chat)):
        raise OperationError("الوجهة ليست مجموعة قابلة لإضافة الأعضاء.")

    me = await client.get_me()
    candidates: list[Any] = []
    result = BulkResult()
    async for user in client.iter_participants(source):
        if not _eligible_user(user, int(me.id)):
            result.skipped += 1
            continue
        candidates.append(user)
        if len(candidates) >= limit:
            break

    for user in candidates:
        result.attempted += 1

        async def invite() -> None:
            if isinstance(destination_entity, types.Channel):
                await client(
                    functions.channels.InviteToChannelRequest(
                        channel=destination_entity,
                        users=[user],
                    )
                )
            else:
                await client(
                    functions.messages.AddChatUserRequest(
                        chat_id=destination_entity.id,
                        user_id=user,
                        fwd_limit=0,
                    )
                )

        try:
            await _run_with_flood_retry(invite)
            result.succeeded += 1
        except OperationError as exc:
            result.add_error(exc)
            break
        except Exception as exc:
            result.add_error(exc)
        await asyncio.sleep(BULK_DELAY_SECONDS)
    return result


async def kick_members(
    client: Any,
    chat: str | int,
    limit: int,
) -> BulkResult:
    if limit < 1 or limit > MAX_BULK_MEMBERS:
        raise OperationError(f"الحد يجب أن يكون بين 1 و{MAX_BULK_MEMBERS}.")
    if not await _has_admin_right(client, chat, "ban_users"):
        raise OperationError("الحساب يحتاج صلاحية حظر/طرد الأعضاء في المجموعة.")

    me = await client.get_me()
    entity = await client.get_entity(chat)
    candidates: list[Any] = []
    result = BulkResult()
    async for user in client.iter_participants(entity):
        participant = getattr(user, "participant", None)
        if not _eligible_user(user, int(me.id)):
            result.skipped += 1
            continue
        if isinstance(
            participant,
            (
                types.ChannelParticipantAdmin,
                types.ChannelParticipantCreator,
                types.ChatParticipantAdmin,
                types.ChatParticipantCreator,
            ),
        ):
            result.skipped += 1
            continue
        candidates.append(user)
        if len(candidates) >= limit:
            break

    for user in candidates:
        result.attempted += 1
        try:
            await _run_with_flood_retry(
                lambda: client.kick_participant(entity, user)
            )
            result.succeeded += 1
        except OperationError as exc:
            result.add_error(exc)
            break
        except Exception as exc:
            result.add_error(exc)
        await asyncio.sleep(BULK_DELAY_SECONDS)
    return result