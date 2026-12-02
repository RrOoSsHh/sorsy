from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from userbot.automation import AutomationManager
from userbot.db import Database
from userbot.events import AccountHandlers


class CustomAutomationStorageTests(unittest.TestCase):
    def test_texts_and_images_are_isolated_per_account(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "test.sqlite3")
            try:
                account_one = db.add_account(1, "one", "+1001")["account_id"]
                account_two = db.add_account(2, "two", "+1002")["account_id"]
                db.add_automation_text(account_one, "نص الحساب الأول")
                db.add_automation_text(account_two, "نص الحساب الثاني")
                db.add_automation_image(account_one, "/tmp/one-image")

                self.assertEqual(
                    [row["text"] for row in db.list_automation_texts(account_one)],
                    ["نص الحساب الأول"],
                )
                self.assertEqual(
                    [row["text"] for row in db.list_automation_texts(account_two)],
                    ["نص الحساب الثاني"],
                )
                self.assertEqual(len(db.list_automation_images(account_one)), 1)
                self.assertEqual(db.list_automation_images(account_two), [])
            finally:
                db.close()

    def test_text_can_be_deleted_by_position_or_exact_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "test.sqlite3")
            try:
                account_id = db.add_account(1, "one", "+1001")["account_id"]
                db.add_automation_text(account_id, "الأول")
                db.add_automation_text(account_id, "الثاني")

                self.assertEqual(
                    db.delete_automation_text(account_id, "1")["text"],
                    "الأول",
                )
                self.assertEqual(
                    db.delete_automation_text(account_id, "الثاني")["text"],
                    "الثاني",
                )
                self.assertEqual(db.list_automation_texts(account_id), [])
            finally:
                db.close()


class CustomAutomationBehaviorTests(unittest.TestCase):
    def test_custom_texts_are_added_to_the_automation_pool(self) -> None:
        db = SimpleNamespace(
            get_setting=Mock(return_value="15"),
            list_automation_texts=Mock(
                return_value=[{"text": "نص مخصص"}],
            ),
        )
        automation = AutomationManager(db, 15, 3600, 6)

        self.assertIn("نص مخصص", automation.available_words("account-1"))

    def test_old_command_name_is_disabled_after_rename(self) -> None:
        db = SimpleNamespace(
            get_command_alias=Mock(
                side_effect=lambda _account_id, key, default: (
                    "رد بالاسم" if key == "reply_by_name" else default
                )
            )
        )
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = db

        self.assertTrue(handler._is_disabled_default_command("رد_باسم شخص"))
        self.assertFalse(handler._is_disabled_default_command("رد بالاسم شخص"))


if __name__ == "__main__":
    unittest.main()