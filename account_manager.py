from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Awaitable, Callable

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from .automation import AutomationManager
from .config import Settings
from .db import Database
from .events import AccountHandlers

log = logging.getLogger("business-guard-userbot")

CodeProvider = Callable[[], Awaitable[str]]
PasswordProvider = Callable[[], Awaitable[str]]


class TwoFactorRequired(RuntimeError):
    pass


class AccountManager:
    def __init__(self, db: Database, settings: Settings, automation: AutomationManager):
        settings.validate_login_config()
        self.db = db
        self.settings = settings
        self.automation = automation
        self.clients: dict[str, TelegramClient] = {}
        self._connection_tasks: dict[str, asyncio.Task[None]] = {}
        self._pending_auth: dict[str, TelegramClient] = {}

    def _session_path(self, account: dict) -> str:
        path = self.settings.sessions_dir / account["session_name"]
        return str(path)

    async def prepare_login(self, account_id: str) -> None:
        account = self._require_account(account_id)
        if self.db.has_subscription(account_id) and not self.db.subscription_active(account_id):
            raise RuntimeError("The account subscription is inactive.")
        if account_id in self.clients:
            raise RuntimeError("The account is already connected.")
        previous_pending = self._pending_auth.pop(account_id, None)
        if previous_pending:
            await self._disconnect_client(previous_pending)
        client = TelegramClient(
            self._session_path(account),
            self.settings.api_id,
            self.settings.api_hash,
        )
        try:
            await client.connect()
            if await client.is_user_authorized():
                await self._attach(account, client)
                return
            sent_code = await client.send_code_request(account["phone"])
            delivery_type = getattr(sent_code, "type", None)
            next_type = getattr(sent_code, "next_type", None)
            log.info(
                "Telegram login code request returned for account %s: "
                "response=%s, delivery=%s, next_delivery=%s, timeout=%s",
                account_id,
                type(sent_code).__name__,
                type(delivery_type).__name__ if delivery_type is not None else "none",
                type(next_type).__name__ if next_type is not None else "none",
                getattr(sent_code, "timeout", None),
            )
            self._pending_auth[account_id] = client
        except Exception:
            log.exception("account login preparation failed for account %s", account_id)
            await self._disconnect_client(client)
            raise

    async def finish_login(
        self,
        account_id: str,
        code: str,
        password_provider: PasswordProvider | None = None,
    ) -> None:
        account = self._require_account(account_id)
        client = self._pending_auth.get(account_id)
        if client is None:
            raise RuntimeError("There is no pending login for this account.")
        try:
            await client.sign_in(phone=account["phone"], code=code.replace(" ", ""))
        except SessionPasswordNeededError as exc:
            if password_provider is None:
                raise TwoFactorRequired from exc
            password = await password_provider()
            await client.sign_in(password=password)
        self._pending_auth.pop(account_id, None)
        await self._attach(account, client)

    async def finish_two_factor_login(self, account_id: str, password: str) -> None:
        account = self._require_account(account_id)
        client = self._pending_auth.get(account_id)
        if client is None:
            raise RuntimeError("There is no pending login for this account.")
        await client.sign_in(password=password)
        self._pending_auth.pop(account_id, None)
        await self._attach(account, client)

    async def _attach(self, account: dict, client: TelegramClient) -> None:
        me = await client.get_me()
        account = dict(account)
        account["telegram_user_id"] = int(me.id)
        account_id = account["account_id"]
        old_client = self.clients.pop(account_id, None)
        old_task = self._connection_tasks.pop(account_id, None)
        if old_task and old_task is not asyncio.current_task():
            await self._cancel_task(old_task)
        if old_client and old_client is not client:
            await self._disconnect_client(old_client)
        pending_client = self._pending_auth.pop(account_id, None)
        if pending_client and pending_client is not client:
            await self._disconnect_client(pending_client)
        self.db.update_account_identity(
            account_id,
            int(me.id),
            getattr(me, "username", None),
            getattr(me, "first_name", None),
        )
        self.clients[account_id] = client
        handlers = AccountHandlers(account, client, self.db, self.automation, self.settings)
        handlers.register()
        self._connection_tasks[account_id] = asyncio.create_task(
            self._run_until_disconnect(account_id, client)
        )
        log.info("connected account %s as %s", account_id, getattr(me, "username", me.id))

    async def _run_until_disconnect(self, account_id: str, client: TelegramClient) -> None:
        try:
            await client.run_until_disconnected()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("account %s disconnected with an error", account_id)
        finally:
            if self.clients.get(account_id) is client:
                self.clients.pop(account_id, None)
            task = self._connection_tasks.get(account_id)
            if task is asyncio.current_task():
                self._connection_tasks.pop(account_id, None)

    async def start_saved_accounts(self) -> None:
        for account in self.db.list_accounts():
            if not account["enabled"]:
                continue
            if self.db.has_subscription(account["account_id"]) and not self.db.subscription_active(
                account["account_id"]
            ):
                log.info("subscription for account %s is inactive", account["account_id"])
                continue
            try:
                await self.connect_saved(account["account_id"])
            except Exception as exc:
                log.warning("saved account %s was not started: %s", account["account_id"], exc)

    async def connect_saved(self, account_id: str) -> None:
        account = self._require_account(account_id)
        if self.db.has_subscription(account_id) and not self.db.subscription_active(account_id):
            raise RuntimeError("The account subscription is inactive.")
        client = TelegramClient(
            self._session_path(account),
            self.settings.api_id,
            self.settings.api_hash,
        )
        try:
            await client.connect()
            if not await client.is_user_authorized():
                await self._disconnect_client(client)
                log.info("account %s needs an interactive login", account_id)
                return
            await self._attach(account, client)
        except Exception:
            await self._disconnect_client(client)
            raise

    async def stop_account(self, account_id: str) -> None:
        self.automation.stop_all_for_account(account_id)
        task = self._connection_tasks.pop(account_id, None)
        if task and task is not asyncio.current_task():
            await self._cancel_task(task)
        clients = []
        active_client = self.clients.pop(account_id, None)
        pending_client = self._pending_auth.pop(account_id, None)
        if active_client:
            clients.append(active_client)
        if pending_client and pending_client is not active_client:
            clients.append(pending_client)
        for client in clients:
            await self._disconnect_client(client)

    @staticmethod
    async def _cancel_task(task: asyncio.Task[None]) -> None:
        if task.done():
            await asyncio.gather(task, return_exceptions=True)
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    @staticmethod
    async def _disconnect_client(client: TelegramClient) -> None:
        try:
            await client.disconnect()
        except Exception:
            log.debug("client disconnect failed", exc_info=True)

    async def delete_account(self, account_id: str) -> None:
        account = self._require_account(account_id)
        await self.stop_account(account_id)
        self.db.delete_account(account_id)
        session_base = Path(self._session_path(account))
        for candidate in session_base.parent.glob(f"{session_base.name}.session*"):
            try:
                candidate.unlink()
            except OSError:
                log.warning("could not remove session file %s", candidate)
        media_base = self.settings.media_dir / account_id
        if media_base.exists():
            shutil.rmtree(media_base, ignore_errors=True)

    async def shutdown(self) -> None:
        for account_id in list(self.clients) + list(self._pending_auth):
            await self.stop_account(account_id)

    def _require_account(self, account_id: str) -> dict:
        account = self.db.get_account(account_id)
        if not account:
            raise ValueError(f"Unknown account: {account_id}")
        return account