from __future__ import annotations

import asyncio
import logging

from .account_manager import AccountManager
from .automation import AutomationManager
from .config import Settings
from .control_bot import ControlBot
from .db import Database
from .storage_policy import image_cleanup_worker, install_storage_policy
from .typing_status import install_typing_status_commands
from .worker import destroy_worker


async def run() -> None:
    settings = Settings.from_env()
    settings.ensure_directories()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    db = Database(settings.database_path, settings.media_dir)
    install_storage_policy(db)
    install_typing_status_commands(db)
    automation = AutomationManager(
        db,
        settings.default_delay_seconds,
        settings.max_delay_seconds,
        settings.max_roast_length,
    )
    manager = AccountManager(db, settings, automation)
    await manager.start_saved_accounts()
    worker = asyncio.create_task(destroy_worker(db, manager, settings))
    image_worker = asyncio.create_task(image_cleanup_worker(db))

    control: ControlBot | None = None
    try:
        if settings.bot_token:
            settings.validate_control_bot_config()
            control = ControlBot(settings.bot_token, settings.control_owner_ids, db, manager)
            await control.run()
        else:
            print("Userbot accounts are running. Set CONTROL_BOT_TOKEN for remote account management.")
            await asyncio.Event().wait()
    finally:
        worker.cancel()
        image_worker.cancel()
        await manager.shutdown()
        if control:
            await control.close()
        db.close()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
