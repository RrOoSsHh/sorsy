from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, str(default)).strip()
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc


@dataclass(frozen=True)
class Settings:
    api_id: int
    api_hash: str
    bot_token: str
    control_owner_ids: tuple[int, ...]
    data_dir: Path
    database_path: Path
    sessions_dir: Path
    media_dir: Path
    destroy_after_seconds: int
    worker_interval_seconds: int
    db_cleanup_interval_seconds: int
    message_retention_days: int
    broadcast_delay_seconds: float
    default_delay_seconds: float
    max_delay_seconds: float
    max_roast_length: int

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("USERBOT_DATA_DIR", "userbot_data")).expanduser()
        owner_ids = tuple(
            int(item.strip())
            for item in os.getenv("CONTROL_OWNER_IDS", "").split(",")
            if item.strip()
        )
        return cls(
            api_id=_int_env("TELEGRAM_API_ID", 0),
            api_hash=os.getenv("TELEGRAM_API_HASH", "").strip(),
            bot_token=os.getenv("CONTROL_BOT_TOKEN", "").strip(),
            control_owner_ids=owner_ids,
            data_dir=data_dir,
            database_path=Path(
                os.getenv("USERBOT_DATABASE", str(data_dir / "userbot.sqlite3"))
            ).expanduser(),
            sessions_dir=Path(
                os.getenv("USERBOT_SESSIONS_DIR", str(data_dir / "sessions"))
            ).expanduser(),
            media_dir=Path(
                os.getenv("USERBOT_MEDIA_DIR", str(data_dir / "media"))
            ).expanduser(),
            destroy_after_seconds=max(1, _int_env("DESTROY_AFTER_SECONDS", 86400)),
            worker_interval_seconds=max(2, _int_env("WORKER_INTERVAL_SECONDS", 15)),
            db_cleanup_interval_seconds=max(60, _int_env("DB_CLEANUP_INTERVAL_SECONDS", 3600)),
            message_retention_days=max(0, _int_env("MESSAGE_RETENTION_DAYS", 30)),
            broadcast_delay_seconds=max(
                0.0, _float_env("BROADCAST_DELAY_SECONDS", 0.10)
            ),
            default_delay_seconds=max(
                0.01, _float_env("AUTOMATION_DELAY_SECONDS", 15.0)
            ),
            max_delay_seconds=max(
                0.01, _float_env("AUTOMATION_MAX_DELAY_SECONDS", 3600.0)
            ),
            max_roast_length=max(1, _int_env("AUTOMATION_MAX_ROAST_LENGTH", 6)),
        )

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.data_dir.chmod(0o700)
            self.sessions_dir.chmod(0o700)
            self.media_dir.chmod(0o700)
        except OSError:
            pass

    def validate_login_config(self) -> None:
        if self.api_id <= 0:
            raise RuntimeError("TELEGRAM_API_ID is missing or invalid.")
        if not self.api_hash:
            raise RuntimeError("TELEGRAM_API_HASH is missing.")

    def validate_control_bot_config(self) -> None:
        if not self.bot_token:
            raise RuntimeError("CONTROL_BOT_TOKEN is missing.")
        if not self.control_owner_ids:
            raise RuntimeError("CONTROL_OWNER_IDS must contain at least one Telegram user ID.")