#!/usr/bin/env python3
"""
competitor_research.py — Builds Obsidian atomic notes from top YouTube competitor videos.

For each channel provided, fetches the most-viewed videos from the last year,
then uses Claude vision to analyse each thumbnail. Saves ~30 atomic .md notes.

Usage:
    python competitor_research.py https://www.youtube.com/@channel1 https://www.youtube.com/@channel2
    python competitor_research.py --count 30 --days 365 https://www.youtube.com/@channelname
    python competitor_research.py --vault "C:/My Vault/competitors" https://www.youtube.com/@channelname
"""

import os
import sys
import json
import base64
import subprocess
import argparse
from pathlib import Path
from datetime import datetime, timedelta

if sys.stdout is not None and sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import anthropic
import httpx
from dotenv import load_dotenv

# Look for .env in this script's dir, then in script_agent/ sibling
_here = Path(__file__).parent
load_dotenv(_here / ".env")
load_dotenv(_here / "script_agent" / ".env", override=False)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
_DEFAULT_VAULT = _here / "competitor_vault"
MODEL = "claude-opus-4-7"

# ── yt-dlp: fetch channel videos ───────────────────────────────────────────────

def _best_thumbnail(data: dict) -> str:
    for t in reversed(data.get("thumbnails") or []):
        if t.get("url"):
            return t["url"]
    vid_id = data.get("id", "")
    return f"https://img.youtube.com/vi/{vid_id}/maxresdefault.jpg"


def _parse_upload_date(data: dict) -> str:
    """Return upload_date as YYYYMMDD string, or empty string."""
    d = data.get("upload_date") or ""
    if isinstance(d, int):
        return datetime.utcfromtimestamp(d).strftime("%Y%m%d")
    return str(d)


def get_channel_videos(channel_url: str, max_videos: int, days_back: int) -> list[dict]:
    """Fetch video list with full metadata from a YouTube channel via yt-dlp."""
    base = channel_url.rstrip("/")
    url = base + "/videos" if not base.endswith("/videos") else base

    print(f"  [yt-dlp] {url}")

    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y%m%d")

    try:
        proc = subprocess.run(
            [
                "yt-dlp",
                "--dump-json",
                "--no-download",
                "--no-warnings",
                "--quiet",
                "--playlist-end", str(max_videos),
                "--dateafter", cutoff,
                url,
            ],
            capture_output=True,
            text=True,
            timeout=300,
            encoding="utf-8",
        )
    except subprocess.TimeoutExpired:
        print("    Timeout — пропускаю канал")
        return []
    except FileNotFoundError:
        print("yt-dlp не найден. Установи: pip install yt-dlp")
        sys.exit(1)

    if not proc.stdout.strip():
        print(f"    Нет вывода от yt-dlp (код {proc.returncode})")
        if proc.stderr:
            print(f"    stderr: {proc.stderr[:200]}")
        return []

    videos: list[dict] = []

    for line in proc.stdout.strip().splitlines():
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue

        upload_date = _parse_upload_date(data)
        if upload_date and upload_date < cutoff:
            continue

        vid_id = data.get("id") or ""
        videos.append({
            "id": vid_id,
            "title": data.get("title") or data.get("fulltitle") or vid_id,
            "url": (
                data.get("url")
                or data.get("webpage_url")
                or f"https://www.youtube.com/watch?v={vid_id}"
            ),
            "channel": (
                data.get("channel")
                or data.get("uploader")
                or _extract_channel_handle(channel_url)
            ),
            "channel_url": channel_url,
            "view_count": data.get("view_count") or 0,
            "upload_date": upload_date,
            "duration": data.get("duration"),
            "tags": (data.get("tags") or [])[:15],
            "description": (data.get("description") or "")[:400],
            "thumbnail_url": _best_thumbnail(data),
        })

    videos.sort(key=lambda v: v["view_count"], reverse=True)
    return videos


def _extract_channel_handle(url: str) -> str:
    """Extract @handle or channel name from URL."""
    parts = url.rstrip("/").split("/")
    for part in reversed(parts):
        if part:
            return part
    return url

# ── Thumbnail download ─────────────────────────────────────────────────────────

def download_thumbnail(url: str) -> tuple[str, str]:
    """Return (base64_data, media_type) or ('', '') on failure."""
    try:
        resp = httpx.get(url, timeout=15, follow_redirects=True)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
        if ctype not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
            ctype = "image/jpeg"
        return base64.standard_b64encode(resp.content).decode("utf-8"), ctype
    except Exception:
        return "", ""

# ── Claude vision analysis ─────────────────────────────────────────────────────

_ANALYSIS_PROMPT = """\
Ты анализируешь превью (thumbnail) YouTube-видео конкурента для базы знаний контент-мейкера.

Видео: {title}
Канал: {channel}
Просмотры: {views}
Дата: {date}
Теги: {tags}

На изображении — превью этого видео. Напиши анализ строго в следующем формате (без лишних слов до или после):

## Название

**Формула:** [тип формулы: curiosity gap / число + результат / провокация / личный опыт / вопрос / другое]
**Крючок:** [1 предложение — почему это название заставляет кликнуть]
**Сильные слова:** [2-4 ключевых слова из названия, которые цепляют]

## Превью

**Эмоция:** [одно слово — какую эмоцию вызывает превью]
**Композиция:** [что изображено, где расположены объекты, есть ли лицо и какое выражение, что на фоне]
**Текст на превью:** [что написано, если есть; «отсутствует» если нет]
**Цвета:** [основная палитра, контраст, общее настроение]
**Крючок превью:** [почему зритель остановится именно на этом превью]

## Что позаимствовать

[1-2 конкретных приёма из этого видео, которые стоит применить]\
"""


def analyze_video(client: anthropic.Anthropic, video: dict) -> str:
    """Run Claude vision on the thumbnail + metadata, return markdown analysis."""
    thumbnail_b64, media_type = download_thumbnail(video["thumbnail_url"])

    prompt = _ANALYSIS_PROMPT.format(
        title=video["title"],
        channel=video["channel"] or "неизвестен",
        views=_fmt_views(video["view_count"]),
        date=_fmt_date(video["upload_date"]),
        tags=", ".join(video["tags"]) if video["tags"] else "нет",
    )

    content: list = []
    if thumbnail_b64:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": media_type, "data": thumbnail_b64},
        })
    content.append({"type": "text", "text": prompt})

    response = client.messages.create(
        model=MODEL,
        max_tokens=1200,
        messages=[{"role": "user", "content": content}],
    )
    return response.content[0].text.strip()

# ── Obsidian note ──────────────────────────────────────────────────────────────

def save_atomic_note(vault: Path, video: dict, analysis: str) -> Path:
    vault.mkdir(parents=True, exist_ok=True)

    date_str = _fmt_date(video["upload_date"])
    safe_title = "".join(
        c for c in (video["title"] or "untitled") if c not in r'\/:*?"<>|'
    ).strip()[:55]

    content = f"""\
---
title: "{video['title'].replace('"', "'")}"
channel: "{video['channel'] or ''}"
channel_url: "{video['channel_url']}"
views: {video['view_count']}
upload_date: {date_str}
url: "{video['url']}"
thumbnail_url: "{video['thumbnail_url']}"
type: competitor-research
---

# {video['title']}

**Канал:** {video['channel'] or 'неизвестен'}
**Просмотры:** {_fmt_views(video['view_count'])}
**Дата:** {date_str}
**Ссылка:** [YouTube]({video['url']})

![Превью]({video['thumbnail_url']})

{analysis}
"""

    filename = f"{date_str} {safe_title}.md"
    filepath = vault / filename
    counter = 1
    while filepath.exists():
        filepath = vault / f"{date_str} {safe_title} ({counter}).md"
        counter += 1

    filepath.write_text(content, encoding="utf-8")
    return filepath

# ── Formatting helpers ─────────────────────────────────────────────────────────

def _fmt_views(n: int | None) -> str:
    if not n:
        return "н/д"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K"
    return str(n)


def _fmt_date(s: str) -> str:
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s or "дата неизвестна"

# ── Entry point ────────────────────────────────────────────────────────────────

def main() -> None:
    if not ANTHROPIC_API_KEY:
        print("Ошибка: ANTHROPIC_API_KEY не задан.")
        print("Создай .env в папке проекта: ANTHROPIC_API_KEY=sk-ant-...")
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="Competitor Research — атомарные заметки о топ-видео конкурентов в Obsidian"
    )
    parser.add_argument(
        "channels", nargs="+", metavar="CHANNEL_URL",
        help="URL каналов (https://www.youtube.com/@channelname)",
    )
    parser.add_argument(
        "--count", type=int, default=30, metavar="N",
        help="Сколько заметок сохранить, по умолчанию 30",
    )
    parser.add_argument(
        "--days", type=int, default=365, metavar="DAYS",
        help="Анализировать видео за последние N дней, по умолчанию 365",
    )
    parser.add_argument(
        "--vault", metavar="PATH", default=str(_DEFAULT_VAULT),
        help=f"Папка для заметок, по умолчанию {_DEFAULT_VAULT}",
    )
    args = parser.parse_args()

    vault = Path(args.vault)

    print("=" * 60)
    print("  Competitor Research Agent")
    print("=" * 60)
    print(f"Vault:   {vault}")
    print(f"Каналов: {len(args.channels)}")
    print(f"Заметок: {args.count}  |  Период: {args.days} дней\n")

    # Fetch videos from all channels
    all_videos: list[dict] = []
    # Fetch ~2x target per channel so sorting across channels works well
    per_channel_fetch = max(20, (args.count * 2 + len(args.channels) - 1) // len(args.channels))

    for ch_url in args.channels:
        print(f"[канал] {ch_url}")
        videos = get_channel_videos(ch_url, max_videos=per_channel_fetch, days_back=args.days)
        found = len(videos)
        print(f"  Найдено за период: {found} видео")
        if found == 0:
            print("  Попробуй увеличить --days или проверить URL канала")
        all_videos.extend(videos)

    # Deduplicate, then sort globally by views
    seen: set[str] = set()
    unique: list[dict] = []
    for v in sorted(all_videos, key=lambda v: v["view_count"], reverse=True):
        if v["id"] not in seen and v["id"]:
            seen.add(v["id"])
            unique.append(v)

    if not unique:
        print("\nНе найдено видео. Проверь URL каналов и попробуй --days 730.")
        sys.exit(0)

    target = min(args.count, len(unique))
    selected = unique[:target]

    print(f"\nОтобрано топ-{target} видео. Запускаю анализ превью...\n" + "─" * 60)

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    saved = 0
    errors = 0

    for i, video in enumerate(selected, 1):
        title_preview = video["title"][:50] + ("…" if len(video["title"]) > 50 else "")
        views_str = _fmt_views(video["view_count"])
        print(f"[{i:02d}/{target}] {title_preview}")
        print(f"        {video['channel']} | {views_str} просмотров | {_fmt_date(video['upload_date'])}")

        try:
            analysis = analyze_video(client, video)
            filepath = save_atomic_note(vault, video, analysis)
            print(f"        -> {filepath.name}\n")
            saved += 1
        except Exception as e:
            print(f"        Ошибка: {e}\n")
            errors += 1

    print("─" * 60)
    print(f"[OK] Готово. Сохранено: {saved}  |  Ошибок: {errors}")
    print(f"     Vault: {vault}")


if __name__ == "__main__":
    main()
