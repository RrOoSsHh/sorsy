from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

from telethon import functions, types
from telethon.errors import FloodWaitError, RPCError

from .db import Database

log = logging.getLogger("business-guard-userbot")


WORDS = [
    "أهلاً بك وسهلاً، أتمنى لك يوماً سعيداً",
    "شكراً لتواصلك معنا وحضورك الكريم",
    "نحن هنا لمساعدتك دائماً وبكل سرور",
    "يرجى الانتظار قليلاً وسيتم الرد عليك",
    "أتمنى لك التوفيق والنجاح الدائم",
    "مرحباً بك في المحادثة، كيف حالك اليوم؟",
    "تمنياتي لك بوقت ممتع ومفيد",
    "يسعدنا تواجدك معنا دائماً",
    "كل السلام والتحية لك وللجميع",
    "شكراً على وقتك واهتمامك",
]


class AutomationManager:
    WORDS = WORDS

    def __init__(
        self,
        db: Database,
        default_delay: float,
        max_delay: float,
        max_roast_length: int,
    ):
        self.db = db
        self.default_delay = default_delay
        self.max_delay = max_delay
        self.max_roast_length = max_roast_length
        self._tasks: dict[tuple[str, int, str], asyncio.Task[Any]] = {}
        self._task_targets: dict[tuple[str, int, str], int | None] = {}
        self._hunters: dict[tuple[str, int], dict[int, str | None]] = {}

    def delay(self, account_id: str, automation_key: str | None = None) -> float:
        setting_key = (
            f"automation_delay_{automation_key}"
            if automation_key
            else "automation_delay"
        )
        try:
            raw_value = self.db.get_setting(account_id, setting_key, None)
            if raw_value in (None, ""):
                raw_value = self.db.get_setting(
                    account_id,
                    "automation_delay",
                    self.default_delay,
                )
            if raw_value in (None, ""):
                raw_value = self.default_delay
            raw = float(raw_value or 0)
        except (TypeError, ValueError):
            raw = self.default_delay
        return max(0.01, min(raw, self.max_delay))

    def typing_status_enabled(self, account_id: str) -> bool:
        return self.db.get_setting(account_id, "typing_status_enabled", "0") == "1"

    async def show_typing(self, account_id: str, chat_id: int, client: Any) -> None:
        if not self.typing_status_enabled(account_id):
            return
        send_chat_action = getattr(client, "send_chat_action", None)
        if callable(send_chat_action):
            try:
                await send_chat_action(chat_id, "typing")
                return
            except Exception:
                pass
        try:
            peer = await client.get_input_entity(chat_id)
            await client(
                functions.messages.SetTypingRequest(
                    peer=peer,
                    action=types.SendMessageTypingAction(),
                )
            )
            return
        except Exception as exc:
            log.debug("could not show typing status in chat %s: %s", chat_id, exc)
        send_typing = getattr(client, "send_typing", None)
        if callable(send_typing):
            try:
                await send_typing(chat_id)
            except Exception:
                pass

    def roast_length(self, account_id: str, automation_key: str | None = None) -> int:
        setting_key = (
            f"automation_roast_length_{automation_key}"
            if automation_key
            else "automation_roast_length"
        )
        try:
            raw = int(self.db.get_setting(account_id, setting_key, None) or 0)
        except (TypeError, ValueError):
            raw = 0
        if raw <= 0 and automation_key:
            try:
                raw = int(
                    self.db.get_setting(
                        account_id, "automation_roast_length", self.max_roast_length
                    )
                    or 0
                )
            except (TypeError, ValueError):
                raw = self.max_roast_length
        if raw <= 0:
            raw = self.max_roast_length
        return max(1, min(raw, self.max_roast_length))

    def available_words(self, account_id: str) -> list[str]:
        custom = [
            str(row["text"]).strip()
            for row in self.db.list_automation_texts(account_id)
            if str(row["text"]).strip()
        ]
        return [*WORDS, *custom]

    @staticmethod
    def roast(name: str | None, length: int) -> str:
        selected = random.sample(WORDS, min(max(1, length), len(WORDS)))
        text = " ".join(selected)
        return f"يا {name} {text}" if name else text

    def roast_for_account(
        self,
        account_id: str,
        name: str | None,
        length: int,
    ) -> str:
        words = self.available_words(account_id)
        selected = random.sample(words, min(max(1, length), len(words)))
        text = " ".join(selected)
        return f"يا {name} {text}" if name else text

    @staticmethod
    def _task_key(
        account_id: str,
        chat_id: int,
        automation_key: str | None,
    ) -> tuple[str, int, str]:
        return account_id, chat_id, automation_key or "__default__"

    def _stop_task_key(self, key: tuple[str, int, str]) -> None:
        task = self._tasks.pop(key, None)
        self._task_targets.pop(key, None)
        if task and not task.done():
            task.cancel()

    def stop(
        self,
        account_id: str,
        chat_id: int,
        automation_key: str | None = None,
    ) -> None:
        if automation_key:
            self._stop_task_key(self._task_key(account_id, chat_id, automation_key))
            return
        for key in list(self._tasks):
            if key[:2] == (account_id, chat_id):
                self._stop_task_key(key)
        self._hunters.pop((account_id, chat_id), None)

    def stop_for_user(self, account_id: str, chat_id: int, user_id: int) -> None:
        for key, target_user_id in list(self._task_targets.items()):
            if key[:2] == (account_id, chat_id) and target_user_id == user_id:
                self._stop_task_key(key)
        hunters = self._hunters.get((account_id, chat_id))
        if hunters:
            hunters.pop(user_id, None)
            if not hunters:
                self._hunters.pop((account_id, chat_id), None)

    def stop_all_for_account(self, account_id: str) -> None:
        for current_account_id, chat_id, _automation_key in list(self._tasks):
            if current_account_id == account_id:
                self._stop_task_key((current_account_id, chat_id, _automation_key))
        for current_account_id, chat_id in list(self._hunters):
            if current_account_id == account_id:
                self._hunters.pop((current_account_id, chat_id), None)

    def add_hunter(self, account_id: str, chat_id: int, user_id: int, name: str | None) -> None:
        self._hunters.setdefault((account_id, chat_id), {})[user_id] = name

    def hunter_name(self, account_id: str, chat_id: int, user_id: int) -> str | None:
        return self._hunters.get((account_id, chat_id), {}).get(user_id)

    def has_hunter(self, account_id: str, chat_id: int, user_id: int) -> bool:
        return user_id in self._hunters.get((account_id, chat_id), {})

    def start_text(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        text_func: Callable[[], str],
        reply_to: int | None = None,
        automation_key: str | None = None,
        target_user_id: int | None = None,
        reply_resolver: Callable[[], Awaitable[int | None]] | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            current_reply_to = reply_to
            while True:
                try:
                    if reply_resolver is not None:
                        resolved_reply_to = await reply_resolver()
                        if resolved_reply_to is not None:
                            current_reply_to = resolved_reply_to
                    await self.show_typing(account_id, chat_id, client)
                    await client.send_message(
                        chat_id,
                        text_func(),
                        reply_to=current_reply_to,
                    )
                except FloodWaitError as exc:
                    await asyncio.sleep(min(exc.seconds, 300))
                except asyncio.CancelledError:
                    raise
                except RPCError:
                    await asyncio.sleep(self.delay(account_id, automation_key))
                except Exception:
                    await asyncio.sleep(self.delay(account_id, automation_key))
                await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id

    def start_sticker(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        sticker: Any,
        reply_to: int | None = None,
        automation_key: str | None = None,
        target_user_id: int | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            while True:
                try:
                    await client.send_file(chat_id, sticker, reply_to=reply_to)
                except FloodWaitError as exc:
                    await asyncio.sleep(min(exc.seconds, 300))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await asyncio.sleep(self.delay(account_id, automation_key))
                await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id

    def start_images(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        images_func: Callable[[], list[str]],
        reply_to: int | None = None,
        automation_key: str | None = None,
        target_user_id: int | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            while True:
                images = images_func()
                if not images:
                    return
                for image_path in images:
                    try:
                        await client.send_file(chat_id, image_path, reply_to=reply_to)
                    except FloodWaitError as exc:
                        await asyncio.sleep(min(exc.seconds, 300))
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        await asyncio.sleep(self.delay(account_id, automation_key))
                    await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id

    def start_image_edit(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        image_func: Callable[[], str | None],
        automation_key: str | None = None,
        target_user_id: int | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            while True:
                image_path = image_func()
                if not image_path:
                    return
                try:
                    carrier = await client.send_message(chat_id, "\u2063")
                    await client.edit_message(chat_id, carrier.id, file=image_path)
                except FloodWaitError as exc:
                    await asyncio.sleep(min(exc.seconds, 300))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    try:
                        await client.send_file(chat_id, image_path)
                    except Exception:
                        await asyncio.sleep(self.delay(account_id, automation_key))
                await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id
