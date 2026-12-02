from __future__ import annotations

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from userbot.control_bot import ControlBot


class SubscriptionCommandTests(IsolatedAsyncioTestCase):
    def _control(self, db: SimpleNamespace) -> ControlBot:
        control = ControlBot.__new__(ControlBot)
        control.db = db
        control.manager = SimpleNamespace(
            clients={},
            connect_saved=AsyncMock(),
        )
        return control

    async def test_numeric_days_are_recorded_as_subscription_duration(self) -> None:
        db = SimpleNamespace(
            get_account=Mock(return_value={"account_id": "abc123", "owner_id": 42}),
            get_subscription=Mock(return_value=None),
            activate_subscription=Mock(
                return_value={"expires_at": "2026-10-25T00:00:00+00:00"}
            ),
        )
        control = self._control(db)
        message = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            answer=AsyncMock(),
        )

        await control._record_subscription(message, "abc123", "30")

        db.activate_subscription.assert_called_once_with(
            "abc123",
            "30 يوم",
            30,
            42,
            0,
        )
        message.answer.assert_awaited_once()
        self.assertIn("30 يوم", message.answer.await_args.args[0])

    async def test_zero_days_are_rejected(self) -> None:
        db = SimpleNamespace(
            get_account=Mock(return_value={"account_id": "abc123", "owner_id": 42}),
            get_subscription=Mock(return_value=None),
            activate_subscription=Mock(),
        )
        control = self._control(db)
        message = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            answer=AsyncMock(),
        )

        await control._record_subscription(message, "abc123", "0")

        db.activate_subscription.assert_not_called()
        message.answer.assert_awaited_once_with(
            "عدد الأيام يجب أن يكون رقمًا صحيحًا أكبر من صفر."
        )