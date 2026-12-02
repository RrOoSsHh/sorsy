from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from userbot.events import AccountHandlers
from userbot.youtube import (
    YouTubeError,
    _download_sync,
    _search_sync,
    _yt_dlp_options,
    download_youtube_audio,
    search_youtube,
)


class YouTubeWrapperTests(unittest.IsolatedAsyncioTestCase):
    def test_download_options_use_android_client_without_cookies(self) -> None:
        options = _yt_dlp_options()
        self.assertEqual(options["color"], "no_color")
        self.assertEqual(
            options["extractor_args"],
            {"youtube": {"player_client": ["android"]}},
        )
        self.assertNotIn("cookiefile", options)
        self.assertNotIn("cookiesfrombrowser", options)

    def test_search_uses_youtube_search_not_yt_dlp_search(self) -> None:
        searcher = Mock()
        searcher.return_value.to_dict.return_value = [
            {
                "id": "abcDEF12345",
                "title": "عنوان",
                "duration": "3:20",
                "channel": "قناة",
            }
        ]
        with patch("userbot.youtube._import_youtube_search", return_value=searcher):
            result = _search_sync("اسم مقطع")
        searcher.assert_called_once_with("اسم مقطع", max_results=5)
        self.assertEqual(result["url"], "https://youtu.be/abcDEF12345")
        self.assertEqual(result["title"], "عنوان")

    def test_download_uses_android_client_and_browser_headers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            seen: dict = {}

            class FakeYoutubeDL:
                def __init__(self, options: dict):
                    seen.update(options)

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return None

                def download(self, urls: list[str]) -> None:
                    seen["urls"] = urls
                    (output_dir / "abcDEF12345-audio.m4a").write_bytes(b"audio")

            fake_yt_dlp = SimpleNamespace(YoutubeDL=FakeYoutubeDL)
            with patch(
                "userbot.youtube._import_yt_dlp",
                return_value=fake_yt_dlp,
            ):
                path = _download_sync(
                    {
                        "id": "abcDEF12345",
                        "url": "https://youtu.be/abcDEF12345",
                    },
                    output_dir,
                )

            self.assertTrue(path.is_file())
            self.assertEqual(
                seen["extractor_args"],
                {"youtube": {"player_client": ["android"]}},
            )
            self.assertIn("User-Agent", seen["http_headers"])
            self.assertNotIn("cookiefile", seen)
            self.assertNotIn("cookiesfrombrowser", seen)
            self.assertEqual(seen["urls"], ["https://youtu.be/abcDEF12345"])

    async def test_search_wrapper_delegates_to_background_search(self) -> None:
        result = {"id": "abc", "title": "عنوان", "url": "https://youtube.com/watch?v=abc"}
        with patch("userbot.youtube._search_sync", return_value=result) as search:
            self.assertEqual(await search_youtube("  أغنية  "), result)
        search.assert_called_once_with("أغنية")

    async def test_download_wrapper_converts_backend_failure(self) -> None:
        with patch(
            "userbot.youtube._download_sync",
            side_effect=RuntimeError("backend failed"),
        ):
            with self.assertRaisesRegex(YouTubeError, "backend failed"):
                await download_youtube_audio(
                    {"id": "abc", "url": "https://youtube.com/watch?v=abc"},
                    Path("/tmp/youtube-test"),
                )


class NewEventFeatureTests(unittest.IsolatedAsyncioTestCase):
    def _handler(self, media_dir: Path) -> AccountHandlers:
        handler = AccountHandlers.__new__(AccountHandlers)
        handler.account_id = "account-1"
        handler.db = SimpleNamespace(get_setting=Mock(return_value="1"))
        handler.settings = SimpleNamespace(media_dir=media_dir)
        handler.client = SimpleNamespace()
        return handler

    async def test_youtube_success_removes_temporary_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            media_dir = Path(directory) / "media"
            handler = self._handler(media_dir)
            status = SimpleNamespace(edit=AsyncMock(), delete=AsyncMock())
            handler.client.send_message = AsyncMock(return_value=status)
            handler.client.send_file = AsyncMock()
            command = SimpleNamespace(id=12, delete=AsyncMock())
            download_dir = media_dir / "account-1" / "youtube" / "temporary"
            audio_path = download_dir / "audio.m4a"

            async def fake_download(_result: dict, output_dir: Path) -> Path:
                output_dir.mkdir(parents=True)
                audio_path.write_bytes(b"audio")
                return audio_path

            with (
                patch(
                    "userbot.events.unique_download_dir",
                    return_value=download_dir,
                ),
                patch(
                    "userbot.events.search_youtube",
                    new=AsyncMock(
                        return_value={
                            "id": "abc",
                            "title": "عنوان",
                            "url": "https://youtube.com/watch?v=abc",
                        }
                    ),
                ),
                patch(
                    "userbot.events.download_youtube_audio",
                    new=fake_download,
                ),
            ):
                await handler._handle_youtube(command, 123, "عنوان")

            command.delete.assert_awaited_once()
            status.delete.assert_awaited_once()
            self.assertFalse(download_dir.exists())

    async def test_youtube_failure_removes_temporary_directory_and_command(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            media_dir = Path(directory) / "media"
            handler = self._handler(media_dir)
            status = SimpleNamespace(edit=AsyncMock(), delete=AsyncMock())
            handler.client.send_message = AsyncMock(return_value=status)
            command = SimpleNamespace(id=12, delete=AsyncMock())
            download_dir = media_dir / "account-1" / "youtube" / "temporary"

            async def failing_download(_result: dict, output_dir: Path) -> Path:
                output_dir.mkdir(parents=True)
                (output_dir / "partial.part").write_bytes(b"partial")
                raise YouTubeError("تعذر التنزيل")

            with (
                patch(
                    "userbot.events.unique_download_dir",
                    return_value=download_dir,
                ),
                patch(
                    "userbot.events.search_youtube",
                    new=AsyncMock(
                        return_value={
                            "id": "abc",
                            "title": "عنوان",
                            "url": "https://youtube.com/watch?v=abc",
                        }
                    ),
                ),
                patch(
                    "userbot.events.download_youtube_audio",
                    new=failing_download,
                ),
            ):
                await handler._handle_youtube(command, 123, "عنوان")

            command.delete.assert_awaited_once()
            status.edit.assert_awaited()
            self.assertFalse(download_dir.exists())

    async def test_typing_effect_edits_progressively_and_finishes_without_marker(self) -> None:
        handler = self._handler(Path("/tmp/typing-test-media"))
        handler.db.get_setting = Mock(return_value="1")
        message = SimpleNamespace(
            media=None,
            voice=None,
            raw_text="/مرحبا",
            edit=AsyncMock(),
        )

        with patch("userbot.events.asyncio.sleep", new=AsyncMock()):
            await handler._run_typing_effect(message)

        calls = [call.args[0] for call in message.edit.await_args_list]
        self.assertEqual(calls[-1], "مرحبا")
        self.assertIn("م▒", calls)

    async def test_latest_message_resolver_returns_latest_message_id(self) -> None:
        handler = self._handler(Path("/tmp/reply-test-media"))

        async def messages():
            yield SimpleNamespace(id=987)

        handler.client.iter_messages = Mock(return_value=messages())

        self.assertEqual(
            await handler._latest_message_id_from_user(123, 456),
            987,
        )
        handler.client.iter_messages.assert_called_once_with(
            123,
            from_user=456,
            limit=1,
        )


if __name__ == "__main__":
    unittest.main()
