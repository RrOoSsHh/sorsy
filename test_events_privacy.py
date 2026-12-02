from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from telethon import functions, types

from userbot.events import AccountHandlers, _chat_type, _should_archive_media


def _handler() -> AccountHandlers:
    handler = AccountHandlers.__new__(AccountHandlers)
    handler.account_id = "account-1"
    handler.db = SimpleNamespace(get_setting=Mock(return_value="1"))
    handler.client = SimpleNamespace(send_message=AsyncMock())
    handler.settings = SimpleNamespace(media_dir=Path("/tmp/userbot-test-media"))
    handler._pending_media_archives = {}
    handler._pending_shortcuts = {}
    handler._canonical_command = lambda command: command
    return handler


def _command_message(command: str, reply: object | None = None) -> SimpleNamespace:
    if reply is not None and not hasattr(reply, "id"):
        reply.id = 17
    return SimpleNamespace(
        is_reply=reply is not None,
        get_reply_message=AsyncMock(return_value=reply),
        delete=AsyncMock(),
        chat=SimpleNamespace(title=None, first_name=None, username=None),
        raw_text=command,
    )


class MediaArchiveDecisionTests(unittest.TestCase):
    def test_negative_chat_ids_are_not_private(self) -> None:
        message = SimpleNamespace(chat_id=-1003555828336, chat=None)

        self.assertNotEqual(_chat_type(message), "private")

    def test_monitored_incoming_media_is_saved_without_archive_toggle(self) -> None:
        self.assertTrue(
            _should_archive_media(
                "photo",
                archive_enabled=False,
                monitored_incoming_media=True,
                ephemeral_media=False,
            )
        )

    def test_unmonitored_media_is_not_saved_unless_archiving_is_enabled(self) -> None:
        self.assertFalse(
            _should_archive_media(
                "photo",
                archive_enabled=False,
                monitored_incoming_media=False,
                ephemeral_media=False,
            )
        )
        self.assertTrue(
            _should_archive_media(
                "photo",
                archive_enabled=True,
                monitored_incoming_media=False,
                ephemeral_media=False,
            )
        )

    def test_control_command_media_is_not_archived(self) -> None:
        self.assertFalse(
            _should_archive_media(
                "photo",
                archive_enabled=True,
                monitored_incoming_media=True,
                ephemeral_media=False,
                is_control_command=True,
            )
        )


class SilentSaveCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_featured_command_is_deleted_without_source_chat_confirmation(self) -> None:
        handler = _handler()
        reply = SimpleNamespace(media=None, raw_text="رسالة أصلية")
        message = _command_message("مميز", reply)
        handler._send_featured_copy = AsyncMock()

        await handler._handle_outgoing(message, 123, "مميز")

        message.delete.assert_awaited_once()
        handler._send_featured_copy.assert_awaited_once_with(reply, 123)
        handler.client.send_message.assert_not_awaited()

    async def test_save_command_is_deleted_and_success_is_silent_in_source_chat(self) -> None:
        handler = _handler()
        reply = SimpleNamespace(media=object())
        message = _command_message("حفظ المحتوى", reply)

        with patch("userbot.events.save_message_media", new_callable=AsyncMock) as save:
            await handler._handle_outgoing(message, 123, "حفظ المحتوى")

        message.delete.assert_awaited_once()
        save.assert_awaited_once_with(
            handler.client,
            reply,
            handler.settings.media_dir / handler.account_id,
        )
        handler.client.send_message.assert_not_awaited()

    async def test_featured_failure_is_reported_only_to_that_accounts_saved_messages(self) -> None:
        handler = _handler()
        reply = SimpleNamespace(media=None, raw_text="رسالة أصلية")
        message = _command_message("مميز", reply)
        handler._send_featured_copy = AsyncMock(side_effect=RuntimeError("copy failed"))

        await handler._handle_outgoing(message, 123, "مميز")

        message.delete.assert_awaited_once()
        handler.client.send_message.assert_awaited_once()
        self.assertEqual(handler.client.send_message.await_args.args[0], "me")

    async def test_action_is_not_run_if_command_cannot_be_deleted(self) -> None:
        handler = _handler()
        reply = SimpleNamespace(media=None, raw_text="رسالة أصلية")
        message = _command_message("مميز", reply)
        message.delete.side_effect = RuntimeError("delete failed")
        handler._send_featured_copy = AsyncMock()

        await handler._handle_outgoing(message, 123, "مميز")

        handler._send_featured_copy.assert_not_awaited()
        handler.client.send_message.assert_awaited_once()
        self.assertEqual(handler.client.send_message.await_args.args[0], "me")


class DeletedMediaRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_deleted_group_message_is_ignored(self) -> None:
        handler = _handler()
        event = SimpleNamespace(chat_id=-1003555828336, deleted_ids=[17])

        await handler.on_deleted_messages(event)

        handler.client.send_message.assert_not_awaited()

    async def test_deleted_message_media_is_attached_to_that_accounts_saved_messages(self) -> None:
        handler = _handler()
        handler.account = {"telegram_user_id": 888}
        handler.client.send_file = AsyncMock()
        handler._saved_sender_username = AsyncMock(return_value="sender")

        with tempfile.TemporaryDirectory() as directory:
            media_path = Path(directory) / "deleted-photo.jpg"
            media_path.write_bytes(b"test-media")
            old_message = {
                "chat_id": 123,
                "sender_id": 777,
                "sender_name": "Sender",
                "sender_username": "sender",
                "timestamp": "2026-09-24T19:44:08+00:00",
                "text": "",
                "media_type": "photo",
                "media_path": None,
            }
            handler.db = SimpleNamespace(
                is_monitorable_chat=Mock(return_value=True),
                get_message=Mock(return_value=old_message),
                chat_feature_enabled=Mock(return_value=True),
                get_setting=Mock(return_value="1"),
                mark_deleted=Mock(),
            )
            async def finish_archive() -> str:
                await asyncio.sleep(0)
                return str(media_path)

            handler._pending_media_archives[(123, 17)] = asyncio.create_task(
                finish_archive()
            )
            event = SimpleNamespace(chat_id=123, deleted_ids=[17])

            await handler.on_deleted_messages(event)

            handler.client.send_file.assert_awaited_once()
            self.assertEqual(
                handler.client.send_file.await_args.args[:2],
                ("me", str(media_path)),
            )
            alert_text = handler.client.send_message.await_args.args[1]
            self.assertIn("تتوفر نسخة محفوظة", alert_text)


class ShortcutCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_shortcuts_shows_saved_names(self) -> None:
        handler = _handler()
        handler.db = SimpleNamespace(
            list_shortcuts=Mock(
                return_value=[
                    {"name": "ترحيب", "content_type": "text"},
                    {"name": "صورة", "content_type": "media"},
                ]
            )
        )
        handler._delete_control = AsyncMock()
        message = _command_message("الاختصارات")

        await handler._handle_outgoing(message, 123, "الاختصارات")

        sent_text = handler.client.send_message.await_args.args[1]
        self.assertIn("ترحيب", sent_text)
        self.assertIn("صورة", sent_text)

    async def test_delete_shortcut_accepts_the_requested_spelling(self) -> None:
        handler = _handler()
        handler.db = SimpleNamespace(delete_shortcut=Mock(return_value=True))
        handler._delete_control = AsyncMock()
        message = _command_message("حذف إختصار ترحيب")

        await handler._handle_outgoing(message, 123, "حذف إختصار ترحيب")

        handler.db.delete_shortcut.assert_called_once_with("account-1", "ترحيب")
        self.assertIn("تم حذف الاختصار", handler.client.send_message.await_args.args[1])


class OwnershipGuardTests(unittest.IsolatedAsyncioTestCase):
    def _handler(self, enabled: str = "1") -> AccountHandlers:
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = SimpleNamespace(
            get_setting=Mock(return_value=enabled),
            increment_ownership_rejection=Mock(),
        )
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler._ownership_guard_in_progress = set()
        return handler

    async def test_service_notice_leaves_channel_and_counts_success(self) -> None:
        handler = self._handler()
        handler.client = AsyncMock()
        handler.client.send_message = AsyncMock()
        handler.client.get_entity = AsyncMock(
            return_value=types.Channel(
                id=321,
                title="الحماية",
                photo=types.ChatPhotoEmpty(),
                date=None,
                creator=True,
                broadcast=True,
            )
        )
        handler.client.get_input_entity = AsyncMock(return_value="input-channel")
        message = SimpleNamespace(
            out=False,
            sender_id=777000,
            chat_id=123,
            id=17,
            raw_text="تم نقل قناة: الحماية @alhimaya إليك",
            buttons=[[SimpleNamespace(text="رفض نقل القناة")]],
            click=AsyncMock(),
        )

        handled = await handler._handle_ownership_guard_message(message)

        self.assertTrue(handled)
        message.click.assert_awaited_once_with(text="رفض نقل القناة")
        handler.client.assert_awaited_once()
        self.assertIsInstance(
            handler.client.call_args.args[0],
            functions.channels.LeaveChannelRequest,
        )
        handler.db.increment_ownership_rejection.assert_called_once_with("account-1")
        self.assertEqual(handler.client.send_message.await_count, 2)

    async def test_disabled_guard_ignores_service_notice(self) -> None:
        handler = self._handler(enabled="0")
        message = SimpleNamespace(
            out=False,
            sender_id=777000,
            buttons=[[SimpleNamespace(text="رفض نقل القناة")]],
        )

        handled = await handler._handle_ownership_guard_message(message)

        self.assertFalse(handled)

    async def test_decline_failure_does_not_increment_counter(self) -> None:
        handler = self._handler()
        message = SimpleNamespace(
            out=False,
            sender_id=777000,
            chat_id=123,
            id=17,
            raw_text="تم نقل قروب: الحماية إليك",
            buttons=[[SimpleNamespace(text="Decline transfer")]],
        )

        await handler._handle_ownership_guard_message(message)

        handler.db.increment_ownership_rejection.assert_not_called()
        self.assertIn(
            "فشل الخروج",
            handler.client.send_message.await_args_list[-1].args[1],
        )

    async def test_service_notice_without_decline_button_is_ignored(self) -> None:
        handler = self._handler()
        message = SimpleNamespace(
            out=False,
            sender_id=777000,
            buttons=[[SimpleNamespace(text="معلومات")]],
        )

        handled = await handler._handle_ownership_guard_message(message)

        self.assertFalse(handled)

if __name__ == "__main__":
    unittest.main()