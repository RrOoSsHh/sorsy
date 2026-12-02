from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from userbot.db import Database


class StorageCleanupTests(unittest.TestCase):
    def test_old_message_media_is_removed_with_the_message(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media_root = root / "media"
            media_root.mkdir()
            media_path = media_root / "account-1" / "123" / "17-photo"
            media_path.parent.mkdir(parents=True)
            media_path.write_bytes(b"archived")

            db = Database(root / "userbot.sqlite3", media_root)
            try:
                account_id = db.add_account(1, "one", "+1001")["account_id"]
                old_timestamp = (
                    datetime.now(timezone.utc) - timedelta(days=2)
                ).isoformat()
                db.save_message(
                    account_id,
                    123,
                    17,
                    456,
                    "Sender",
                    "old message",
                    "photo",
                    str(media_path),
                    old_timestamp,
                )

                removed = db.cleanup_old_data(1)

                self.assertEqual(removed, 1)
                self.assertIsNone(db.get_message(account_id, 123, 17))
                self.assertFalse(media_path.exists())
            finally:
                db.close()

    def test_media_still_used_by_a_shortcut_is_kept(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media_root = root / "media"
            media_root.mkdir()
            media_path = media_root / "account-1" / "shortcut-photo"
            media_path.parent.mkdir(parents=True)
            media_path.write_bytes(b"shared")

            db = Database(root / "userbot.sqlite3", media_root)
            try:
                account_id = db.add_account(1, "one", "+1001")["account_id"]
                old_timestamp = (
                    datetime.now(timezone.utc) - timedelta(days=2)
                ).isoformat()
                db.save_message(
                    account_id,
                    123,
                    17,
                    456,
                    "Sender",
                    "old message",
                    "photo",
                    str(media_path),
                    old_timestamp,
                )
                db.save_shortcut(
                    account_id,
                    "photo",
                    "media",
                    media_path=str(media_path),
                )

                db.cleanup_old_data(1)

                self.assertFalse(db.get_message(account_id, 123, 17))
                self.assertTrue(media_path.exists())
            finally:
                db.close()

    def test_broadcast_recipients_are_not_limited_by_lookback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "userbot.sqlite3")
            try:
                account_id = db.add_account(1, "one", "+1001")["account_id"]
                db.touch_chat(account_id, 10, "Old private chat", "private")
                db.touch_chat(account_id, 11, "Group", "group")
                db.touch_chat(account_id, 12, "Self", "private")
                db.conn.execute(
                    "UPDATE chats_seen SET last_seen = '2000-01-01T00:00:00+00:00' "
                    "WHERE account_id = ? AND chat_id = 10",
                    (account_id,),
                )

                recipients = db.broadcast_recipients(
                    account_id,
                    12,
                    "2999-01-01T00:00:00+00:00",
                )

                self.assertEqual(recipients, [(10, "Old private chat")])
            finally:
                db.close()

    def test_reset_automation_delays_removes_global_and_specific_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "userbot.sqlite3")
            try:
                account_id = db.add_account(1, "one", "+1001")["account_id"]
                db.set_setting(account_id, "automation_delay", 0.5)
                db.set_setting(account_id, "automation_delay_reply_by_name", 0.01)
                db.set_setting(account_id, "automation_roast_length", 3)

                removed = db.reset_automation_delays(account_id)

                self.assertEqual(removed, 2)
                self.assertIsNone(db.get_setting(account_id, "automation_delay"))
                self.assertIsNone(
                    db.get_setting(account_id, "automation_delay_reply_by_name")
                )
                self.assertEqual(db.get_setting(account_id, "automation_roast_length"), "3")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()