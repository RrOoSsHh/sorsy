from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any
from uuid import uuid4


class YouTubeError(RuntimeError):
    """Raised when YouTube search or download cannot be completed."""


def _import_youtube_search() -> Any:
    try:
        from youtube_search import YoutubeSearch
    except ImportError as exc:
        raise YouTubeError(
            "ميزة يوت تحتاج تثبيت youtube-search من requirements.txt."
        ) from exc
    return YoutubeSearch


def _import_yt_dlp() -> Any:
    try:
        import yt_dlp
    except ImportError as exc:
        raise YouTubeError(
            "ميزة يوت تحتاج تثبيت الحزمة yt-dlp من requirements.txt."
        ) from exc
    return yt_dlp


def _yt_dlp_options(**overrides: Any) -> dict[str, Any]:
    """Use the same anonymous Android player client and headers as the plugin."""
    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "color": "no_color",
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "*/*",
        },
        "extractor_args": {"youtube": {"player_client": ["android"]}},
        "youtube_include_dash_manifest": False,
        "youtube_include_hls_manifest": False,
        "socket_timeout": 10,
        "retries": 3,
    }
    options.update(overrides)
    return options


def _friendly_youtube_error(exc: Exception) -> YouTubeError:
    text = str(exc).replace("\x1b", "").strip()
    if "Sign in to confirm" in text or "not a bot" in text.lower():
        return YouTubeError(
            "رفض YouTube الطلب المجهول عبر عميل Android. جرّب تحديث yt-dlp "
            "وإعادة المحاولة؛ هذا المسار لا يستخدم Cookies."
        )
    return YouTubeError(f"تعذر الوصول إلى YouTube: {text}")


def _search_sync(query: str) -> dict[str, Any] | None:
    # Search separately from yt-dlp, matching the working exteraGram plugin.
    YoutubeSearch = _import_youtube_search()
    results = YoutubeSearch(query, max_results=5).to_dict()
    for entry in results or []:
        video_id = str(entry.get("id") or "").strip()
        if not video_id:
            suffix = str(entry.get("url_suffix") or "")
            match = re.search(r"(?:v=|/)([A-Za-z0-9_-]{6,20})", suffix)
            video_id = match.group(1) if match else ""
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", video_id):
            continue
        return {
            "id": video_id,
            "title": str(entry.get("title") or "بدون عنوان"),
            "duration": entry.get("duration"),
            "channel": entry.get("channel") or "غير معروف",
            "url": f"https://youtu.be/{video_id}",
        }
    return None


async def search_youtube(query: str) -> dict[str, Any] | None:
    value = query.strip()
    if not value:
        raise YouTubeError("اكتب اسم الأغنية أو الفيديو بعد أمر «يوت».")
    try:
        return await asyncio.to_thread(_search_sync, value)
    except YouTubeError:
        raise
    except Exception as exc:
        raise YouTubeError(
            f"فشل البحث في YouTube: {_friendly_youtube_error(exc)}"
        ) from exc


def _download_sync(result: dict[str, Any], output_dir: Path) -> Path:
    yt_dlp = _import_yt_dlp()
    output_dir.mkdir(parents=True, exist_ok=True)
    video_id = str(result["id"])
    prefix = f"{video_id}-"
    options = _yt_dlp_options(
        format="bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best",
        restrictfilenames=True,
        outtmpl=str(output_dir / f"{prefix}%(title).80s.%(ext)s"),
    )
    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([str(result["url"])])

    candidates = sorted(
        path
        for path in output_dir.glob(f"{prefix}*")
        if path.is_file() and not path.name.endswith((".part", ".ytdl"))
    )
    if not candidates:
        raise YouTubeError("تعذر العثور على الملف الذي تم تنزيله.")
    return candidates[-1]


async def download_youtube_audio(result: dict[str, Any], output_dir: Path) -> Path:
    try:
        return await asyncio.to_thread(_download_sync, result, output_dir)
    except YouTubeError:
        raise
    except Exception as exc:
        raise YouTubeError(
            f"تعذر تنزيل المحتوى من YouTube: {_friendly_youtube_error(exc)}"
        ) from exc


def unique_download_dir(media_root: Path, account_id: str) -> Path:
    return media_root / account_id / "youtube" / uuid4().hex