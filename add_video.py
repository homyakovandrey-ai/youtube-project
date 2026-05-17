#!/usr/bin/env python3
"""
add_video.py — Save a single YouTube video as an atomic note in Obsidian.

Usage:
    python add_video.py https://www.youtube.com/watch?v=VIDEO_ID
"""

import os
import sys
import json
import base64
import subprocess
from pathlib import Path

if sys.stdout is not None and sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import anthropic
import httpx
from dotenv import load_dotenv

_here = Path(__file__).parent
load_dotenv(_here / ".env")
load_dotenv(_here / "script_agent" / ".env", override=False)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
VAULT = _here / "competitor_vault" / "Ютуб Проджект"
MODEL = "claude-opus-4-7"

# ── yt-dlp ─────────────────────────────────────────────────────────────────────

def get_video_metadata(url: str) -> dict:
    try:
        proc = subprocess.run(
            ["yt-dlp", "--dump-json", "--no-download", "--no-playlist", "--no-warnings", url],
            capture_output=True, text=True, timeout=30, encoding="utf-8",
        )
    except FileNotFoundError:
        print("yt-dlp не найден. Установи: pip install yt-dlp")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("Timeout — yt-dlp не ответил")
        sys.exit(1)

    if proc.returncode != 0 or not proc.stdout.strip():
        print(f"Ошибка yt-dlp: {proc.stderr[:300]}")
        sys.exit(1)

    data = json.loads(proc.stdout)
    vid_id = data.get("id", "")

    # Best thumbnail
    thumbnail_url = ""
    for t in reversed(data.get("thumbnails") or []):
        if t.get("url"):
            thumbnail_url = t["url"]
            break
    if not thumbnail_url:
        thumbnail_url = f"https://img.youtube.com/vi/{vid_id}/maxresdefault.jpg"

    upload_raw = data.get("upload_date") or ""

    return {
        "id": vid_id,
        "title": data.get("title") or vid_id,
        "url": data.get("webpage_url") or url,
        "channel": data.get("channel") or data.get("uploader") or "",
        "channel_url": data.get("channel_url") or "",
        "view_count": data.get("view_count") or 0,
        "like_count": data.get("like_count"),
        "upload_date": upload_raw,
        "duration": data.get("duration"),
        "tags": (data.get("tags") or [])[:15],
        "description": (data.get("description") or "")[:400],
        "thumbnail_url": thumbnail_url,
    }

# ── Thumbnail ──────────────────────────────────────────────────────────────────

def download_thumbnail(url: str) -> tuple[str, str]:
    try:
        resp = httpx.get(url, timeout=15, follow_redirects=True)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
        if ctype not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
            ctype = "image/jpeg"
        return base64.standard_b64encode(resp.content).decode("utf-8"), ctype
    except Exception as e:
        print(f"  Превью не загружено: {e}")
        return "", ""

# ── Claude vision ──────────────────────────────────────────────────────────────

_PROMPT = """\
Ты анализируешь превью (thumbnail) YouTube-видео для базы знаний контент-мейкера.

Видео: {title}
Канал: {channel}
Просмотры: {views}
Дата: {date}
Теги: {tags}

На изображении — превью этого видео. Напиши анализ строго в этом формате:

## Название

**Формула:** [curiosity gap / число + результат / провокация / личный опыт / вопрос / запрет / другое]
**Крючок:** [1 предложение — почему это название заставляет кликнуть]
**Сильные слова:** [2-4 ключевых слова из названия]

## Превью

**Эмоция:** [одно слово]
**Композиция:** [что изображено, где объекты, есть ли лицо и какое выражение, фон]
**Текст на превью:** [что написано; «отсутствует» если нет]
**Цвета:** [палитра, контраст, настроение]
**Крючок превью:** [почему зритель остановится именно здесь]

## Что позаимствовать

[1-2 конкретных приёма из этого видео]\
"""

def analyse(client: anthropic.Anthropic, video: dict) -> str:
    def fmt_views(n):
        if not n: return "н/д"
        if n >= 1_000_000: return f"{n/1_000_000:.1f}M"
        if n >= 1_000: return f"{n/1_000:.0f}K"
        return str(n)

    def fmt_date(s):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}" if len(s) == 8 else s or ""

    thumbnail_b64, media_type = download_thumbnail(video["thumbnail_url"])

    prompt = _PROMPT.format(
        title=video["title"],
        channel=video["channel"] or "неизвестен",
        views=fmt_views(video["view_count"]),
        date=fmt_date(video["upload_date"]),
        tags=", ".join(video["tags"]) if video["tags"] else "нет",
    )

    content = []
    if thumbnail_b64:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": media_type, "data": thumbnail_b64},
        })
    content.append({"type": "text", "text": prompt})

    resp = client.messages.create(
        model=MODEL, max_tokens=1200,
        messages=[{"role": "user", "content": content}],
    )
    return resp.content[0].text.strip()

# ── Save note ──────────────────────────────────────────────────────────────────

def save_note(video: dict, analysis: str) -> Path:
    def fmt_views(n):
        if not n: return "н/д"
        if n >= 1_000_000: return f"{n/1_000_000:.1f}M"
        if n >= 1_000: return f"{n/1_000:.0f}K"
        return str(n)

    def fmt_date(s):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}" if len(s) == 8 else s or "дата неизвестна"

    VAULT.mkdir(parents=True, exist_ok=True)

    date_str = fmt_date(video["upload_date"])
    safe_title = "".join(c for c in video["title"] if c not in r'\/:*?"<>|').strip()[:55]

    content = f"""\
---
title: "{video['title'].replace('"', "'")}"
channel: "{video['channel']}"
channel_url: "{video['channel_url']}"
views: {video['view_count']}
upload_date: {date_str}
url: "{video['url']}"
thumbnail_url: "{video['thumbnail_url']}"
type: competitor-research
---

# {video['title']}

**Канал:** {video['channel'] or 'неизвестен'}
**Просмотры:** {fmt_views(video['view_count'])}
**Дата:** {date_str}
**Ссылка:** [YouTube]({video['url']})

![Превью]({video['thumbnail_url']})

{analysis}
"""

    filename = f"{date_str} {safe_title}.md"
    filepath = VAULT / filename
    counter = 1
    while filepath.exists():
        filepath = VAULT / f"{date_str} {safe_title} ({counter}).md"
        counter += 1

    filepath.write_text(content, encoding="utf-8")
    return filepath

# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    if not ANTHROPIC_API_KEY:
        print("Ошибка: ANTHROPIC_API_KEY не задан.")
        sys.exit(1)

    if len(sys.argv) < 2:
        print("Использование: python add_video.py <YouTube URL>")
        sys.exit(1)

    url = sys.argv[1]

    print(f"[1/3] Получаю метаданные: {url}")
    video = get_video_metadata(url)
    print(f"      {video['title']}")
    print(f"      {video['channel']} | {video['view_count']:,} просмотров")

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    print("[2/3] Анализирую превью...")
    analysis = analyse(client, video)

    print("[3/3] Сохраняю заметку...")
    filepath = save_note(video, analysis)

    print(f"\n[OK] {filepath.name}")
    print(f"     {VAULT}")


if __name__ == "__main__":
    main()
