from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from userbot.automation import AutomationManager
from userbot.events import AccountHandlers


class AutomationLinesTests(unittest.TestCase):
    def test_roast_uses_the_configured_number_of_sentences(self) -> None:
        db = SimpleNamespace(
            get_setting=Mock(
                side_effect=lambda _account_id, key, default: (
                    "3" if key == "automation_roast_length" else default
                )
            )
        )
        automation = AutomationManager(db, default_delay=15, max_delay=3600, max_roast_length=6)

        self.assertEqual(automation.roast_length("account-1"), 3)
        with patch(
            "userbot.automation.random.sample",
            return_value=["جملة أولى", "جملة ثانية", "جملة ثالثة"],
        ):
            self.assertEqual(
                automation.roast(None, automation.roast_length("account-1")),
                "جملة أولى جملة ثانية جملة ثالثة",
            )

    def test_command_delay_overrides_global_delay(self) -> None:
        db = SimpleNamespace(
            get_setting=Mock(
                side_effect=lambda _account_id, key, default: {
                    "automation_delay_reply_by_name": "10",
                    "automation_delay": "25",
                }.get(key, default)
            )
        )
        automation = AutomationManager(db, default_delay=15, max_delay=3600, max_roast_length=6)

        self.assertEqual(automation.delay("account-1", "reply_by_name"), 10)
        self.assertEqual(automation.delay("account-1", "start"), 25)

        empty_db = SimpleNamespace(get_setting=Mock(return_value=None))
        default_automation = AutomationManager(
            empty_db,
            default_delay=15,
            max_delay=3600,
            max_roast_length=6,
        )
        self.assertEqual(default_automation.delay("account-1"), 15)

    def test_named_lines_override_global_lines(self) -> None:
        db = SimpleNamespace(
            get_setting=Mock(
                side_effect=lambda _account_id, key, default: {
                    "automation_roast_length_reply_by_name": "2",
                    "automation_roast_length": "5",
                }.get(key, default)
            )
        )
        automation = AutomationManager(db, default_delay=15, max_delay=3600, max_roast_length=6)

        self.assertEqual(automation.roast_length("account-1", "reply_by_name"), 2)
        self.assertEqual(automation.roast_length("account-1", "sequence"), 5)

    def test_lines_command_can_use_a_renamed_alias(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(
                side_effect=lambda _account_id, key, default: (
                    "جمل" if key == "lines" else default
                )
            ),
            set_setting=Mock(),
        )
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler.settings = SimpleNamespace(max_roast_length=6)
        handler._delete_control = AsyncMock()

        self.assertEqual(handler._canonical_command("جمل 3"), "سطور 3")

    async def _run_lines_command(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(side_effect=lambda _account_id, _key, default: default),
            set_setting=Mock(),
        )
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler.settings = SimpleNamespace(max_roast_length=6)
        handler._canonical_command = lambda command: command
        handler._delete_control = AsyncMock()
        message = SimpleNamespace(is_reply=False)

        await handler._handle_outgoing(message, 123, "سطور 3")

        db.set_setting.assert_called_once_with(
            "account-1",
            "automation_roast_length",
            3,
        )
        handler.client.send_message.assert_awaited_once_with(
            123,
            "تم ضبط عدد الجمل العام في الجلد على 3.",
        )

    async def _run_named_lines_command(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(side_effect=lambda _account_id, _key, default: default),
            set_setting=Mock(),
        )
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler.settings = SimpleNamespace(max_roast_length=6)
        handler._canonical_command = lambda command: command
        handler._delete_control = AsyncMock()
        message = SimpleNamespace(is_reply=False)

        await handler._handle_outgoing(message, 123, "سطور رد_باسم 2")

        db.set_setting.assert_called_once_with(
            "account-1",
            "automation_roast_length_reply_by_name",
            2,
        )
        handler.client.send_message.assert_awaited_once_with(
            123,
            "تم ضبط عدد الجمل لأمر «امسك» على 2.",
        )


class AutomationLinesAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_reply_uses_original_reply_if_history_lookup_fails(self) -> None:
        db = SimpleNamespace(get_setting=Mock(return_value=None))
        automation = AutomationManager(db, default_delay=0.01, max_delay=1, max_roast_length=6)
        sent = asyncio.Event()
        client = SimpleNamespace(
            send_message=AsyncMock(side_effect=lambda *_args, **_kwargs: sent.set())
        )

        async def no_history_result() -> int | None:
            return None

        automation.start_text(
            "account-1",
            123,
            client,
            lambda: "رد تجريبي",
            reply_to=789,
            automation_key="auto_reply",
            target_user_id=456,
            reply_resolver=no_history_result,
        )
        try:
            await asyncio.wait_for(sent.wait(), timeout=1)
            self.assertEqual(
                client.send_message.await_args.kwargs["reply_to"],
                789,
            )
        finally:
            automation.stop("account-1", 123, "auto_reply")

    async def test_lines_command_saves_per_account(self) -> None:
        await AutomationLinesTests()._run_lines_command()

    async def test_named_lines_command_saves_per_automation(self) -> None:
        await AutomationLinesTests()._run_named_lines_command()

    async def test_start_command_uses_the_supplied_text(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(side_effect=lambda _account_id, _key, default: default),
            get_shortcut=Mock(return_value=None),
        )
        automation = Mock()
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler.settings = SimpleNamespace(max_delay_seconds=3600)
        handler.automation = automation
        handler._canonical_command = lambda command: command
        handler._delete_control = AsyncMock()
        handler._pending_shortcuts = {}
        message = SimpleNamespace(is_reply=False)

        await handler._handle_outgoing(message, 123, "بدء النص الذي أريده")

        automation.start_text.assert_called_once()
        self.assertEqual(automation.start_text.call_args.args[:3], ("account-1", 123, handler.client))
        self.assertEqual(automation.start_text.call_args.kwargs["automation_key"], "start")
        self.assertEqual(automation.start_text.call_args.args[3](), "النص الذي أريده")

    async def test_named_speed_is_saved_without_changing_global_speed(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(side_effect=lambda _account_id, _key, default: default),
            set_setting=Mock(),
        )
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler.settings = SimpleNamespace(max_delay_seconds=3600)
        handler._canonical_command = lambda command: command
        handler._delete_control = AsyncMock()
        message = SimpleNamespace(is_reply=False)

        await handler._handle_outgoing(message, 123, "تسريع رد_باسم 10")

        db.set_setting.assert_called_once_with(
            "account-1",
            "automation_delay_reply_by_name",
            10,
        )

    async def test_multiple_automation_commands_can_run_in_one_chat(self) -> None:
        db = SimpleNamespace(get_setting=Mock(return_value=None))
        automation = AutomationManager(db, 15, 3600, 6)
        first_task = Mock()
        first_task.done.return_value = False
        second_task = Mock()
        second_task.done.return_value = False
        client = SimpleNamespace()
        tasks = iter((first_task, second_task))

        def fake_create_task(coroutine):
            coroutine.close()
            return next(tasks)

        with patch(
            "userbot.automation.asyncio.create_task",
            side_effect=fake_create_task,
        ):
            automation.start_text(
                "account-1",
                123,
                client,
                lambda: "الأول",
                automation_key="start",
            )
            automation.start_text(
                "account-1",
                123,
                client,
                lambda: "الثاني",
                automation_key="sequence",
            )

        self.assertEqual(len(automation._tasks), 2)
        automation.stop("account-1", 123, "start")
        first_task.cancel.assert_called_once()
        self.assertIn(("account-1", 123, "sequence"), automation._tasks)

    async def test_forgiving_a_user_stops_only_automations_targeting_that_user(self) -> None:
        db = SimpleNamespace(
            get_setting=Mock(return_value=None),
            get_command_alias=Mock(
                side_effect=lambda _account_id, _key, default: default
            ),
            get_shortcut=Mock(return_value=None),
            unmute_user=Mock(),
        )
        automation = Mock()
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.automation = automation
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler._delete_control = AsyncMock()
        handler._pending_shortcuts = {}
        handler._canonical_command = lambda command: command
        handler._is_disabled_default_command = lambda _command: False
        reply = SimpleNamespace(sender_id=456, id=789)
        message = SimpleNamespace(
            is_reply=True,
            get_reply_message=AsyncMock(return_value=reply),
            is_private=False,
            is_group=True,
            is_channel=False,
            chat=SimpleNamespace(megagroup=True),
        )

        await handler._handle_outgoing(message, 123, "عفو")

        db.unmute_user.assert_called_once_with("account-1", 123, 456)
        automation.stop_for_user.assert_called_once_with("account-1", 123, 456)

    async def test_general_forgiveness_stops_chat_automation_and_unmutes_chat(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(
                side_effect=lambda _account_id, _key, default: default
            ),
            get_shortcut=Mock(return_value=None),
            clear_muted_for_chat=Mock(return_value=3),
        )
        automation = Mock()
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.automation = automation
        handler.client = SimpleNamespace(send_message=AsyncMock())
        handler._delete_control = AsyncMock()
        handler._canonical_command = lambda command: command
        handler._is_disabled_default_command = lambda _command: False
        handler._pending_shortcuts = {}
        message = SimpleNamespace(
            is_reply=False,
            is_private=False,
            is_group=True,
            is_channel=False,
            chat=SimpleNamespace(megagroup=True),
        )

        await handler._handle_outgoing(message, 123, "عفو عام")

        automation.stop.assert_called_once_with("account-1", 123)
        db.clear_muted_for_chat.assert_called_once_with("account-1", 123)

    async def test_import_automation_accepts_up_to_10000_texts(self) -> None:
        db = SimpleNamespace(add_automation_texts=Mock(return_value=10000))
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db
        handler.client = SimpleNamespace(
            download_media=AsyncMock(
                return_value=("\n".join(f"نص {index}" for index in range(10000))).encode()
            )
        )

        imported = await handler._import_automation_texts(SimpleNamespace())

        self.assertEqual(imported, 10000)
        db.add_automation_texts.assert_called_once()
        self.assertEqual(len(db.add_automation_texts.call_args.args[1]), 10000)

    async def test_import_automation_rejects_more_than_10000_texts(self) -> None:
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = SimpleNamespace(add_automation_texts=Mock())
        handler.client = SimpleNamespace(
            download_media=AsyncMock(
                return_value=("\n".join(f"نص {index}" for index in range(10001))).encode()
            )
        )

        with self.assertRaisesRegex(ValueError, "10000"):
            await handler._import_automation_texts(SimpleNamespace())

if __name__ == "__main__":
    unittest.main()