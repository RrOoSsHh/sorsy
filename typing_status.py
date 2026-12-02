from __future__ import annotations

from typing import Any

from .events import AccountHandlers

def install_typing_status_commands(db: Any) -> None:
    """Install the per-account on/off commands for typing status."""
    original_outgoing = AccountHandlers._handle_outgoing
    original_is_control_command = AccountHandlers._is_control_command
    original_help_text = AccountHandlers._help_text

    async def handle_outgoing(
        handler: AccountHandlers, message: Any, chat_id: int, command: str
    ) -> None:
        command_text = str(command or "").strip()
        setting = {
            "تفعيل حالة الكتابة": "1",
            "تعطيل حالة الكتابة": "0",
        }.get(command_text)
        if setting is not None:
            db.set_setting(handler.account_id, "typing_status_enabled", setting)
            status = "تفعيل" if setting == "1" else "تعطيل"
            await handler.client.send_message(chat_id, f"تم {status} حالة الكتابة.")
            await handler._delete_control(message)
            return
        await original_outgoing(handler, message, chat_id, command)

    def is_control_command(handler: AccountHandlers, text: str) -> bool:
        if str(text or "").strip() in {
            "تفعيل حالة الكتابة",
            "تعطيل حالة الكتابة",
        }:
            return True
        return original_is_control_command(handler, text)

    def help_text(handler: AccountHandlers, detailed: bool) -> str:
        text = original_help_text(handler, detailed)
        return (
            f"{text}\n"
            "• تفعيل حالة الكتابة — إظهار المؤشر قبل رسائل الأتمتة النصية وردود «الحق».\n"
            "• تعطيل حالة الكتابة — إيقاف المؤشر لهذه الرسائل."
        )

    AccountHandlers._handle_outgoing = handle_outgoing
    AccountHandlers._is_control_command = is_control_command
    AccountHandlers._help_text = help_text
