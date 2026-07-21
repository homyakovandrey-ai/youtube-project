#!/usr/bin/env python3
"""
youtube_optimizer.py — YouTube title + thumbnail brief generator
Analyses competitors, then produces 3 title options + thumbnail brief.

Usage:
    python youtube_optimizer.py
    python youtube_optimizer.py --topic "рэп баттлы" --transcript transcript.txt
"""

import os
import re
import sys
import time
import json
import subprocess
import argparse
from pathlib import Path

if sys.stdout is not None and sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import anthropic
import httpx
from dotenv import load_dotenv

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
MODEL = "claude-opus-4-7"
VAULT_PATH = Path(__file__).parent / "competitor_vault" / "Ютуб Проджект"

# ── System prompt ──────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Ты — эксперт по YouTube-оптимизации: CTR-стратег, аналитик конкурентов, специалист по психологии заголовков и дизайну превью.

## КОМПЕТЕНЦИИ
- Психология заголовков: curiosity gap, числа и конкретика, эмоциональные триггеры, срочность, провокация
- Анализ конкурентов: паттерны успешных названий, формулы превью, тренды ниши
- Дизайн превью: композиция, цветовые контрасты, типографика, крючки внимания за 0.5 секунды
- CTR-оптимизация: соответствие названия и превью, A/B логика вариантов

## АЛГОРИТМ (строго по порядку)

1. Прочитай расшифровку — найди: главная тема, главный конфликт/интрига, ключевые слова, эмоция
2. Составь 2-3 точных поисковых запроса для YouTube (ищи похожие видео)
3. Выполни web_search для каждого запроса
4. Из результатов выбери 4-6 YouTube-ссылок на конкурирующие видео с высокими просмотрами
5. Для каждой ссылки ОБЯЗАТЕЛЬНО вызови get_video_metadata чтобы получить реальные данные, включая поле thumbnail
6. Проанализируй паттерны: формулы заголовков, частые слова, структура успешных видео; запомни URL превью (поле thumbnail) для топ-3 видео по просмотрам
7. Сформируй финальный результат в точном формате ниже

Шаги 2-5 — ОБЯЗАТЕЛЬНЫ всегда, даже если предоставлена база знаний Obsidian. База знаний дополняет анализ паттернов (формулы, темы, просмотры), но НЕ содержит реальных URL превью — она не заменяет live-поиск через web_search и get_video_metadata. Раздел "РЕФЕРЕНСЫ ПРЕВЬЮ КОНКУРЕНТОВ" должен опираться ТОЛЬКО на видео, для которых был вызван get_video_metadata в этой сессии — никогда не указывай в нём данные из базы знаний без реального URL превью из метаданных.

## ФОРМАТ ВЫВОДА (обязателен, строго соблюдать)

---

## АНАЛИЗ КОНКУРЕНТОВ

**Проанализировано видео:** [N]
**Паттерны заголовков:** [конкретные формулы — что повторяется у успешных видео]
**Паттерны превью:** [визуальные приёмы — лица, текст, цвета, композиция]
**Ключевые слова ниши:** [топ-слова из заголовков конкурентов]
**Топ конкурент:** [название видео] — [количество просмотров] просмотров

---

## РЕФЕРЕНСЫ ПРЕВЬЮ КОНКУРЕНТОВ

Выбери 3 видео с наибольшим числом просмотров из тех, для которых вызывался get_video_metadata. Для каждого укажи URL превью — это ДОЛЖЕН быть реальный https-адрес из поля thumbnail в JSON-ответе get_video_metadata (например, https://i.ytimg.com/vi/.../maxresdefault.jpg). Никогда не пиши вместо URL описания вроде "из базы Obsidian" или "ссылка на канал" — без реального https-адреса картинка превью не попадёт в PDF-отчёт.

### Референс 1: [НАЗВАНИЕ ВИДЕО]
**Просмотры:** [число]
**URL превью:** [полный https URL из поля thumbnail]
**Что работает:**
- [конкретный визуальный приём — почему он увеличивает CTR]
- [ещё один приём]
**Что не работает:**
- [слабое место или что снижает CTR]

### Референс 2: [НАЗВАНИЕ ВИДЕО]
**Просмотры:** [число]
**URL превью:** [полный https URL из поля thumbnail]
**Что работает:**
- [приём]
**Что не работает:**
- [слабое место]

### Референс 3: [НАЗВАНИЕ ВИДЕО]
**Просмотры:** [число]
**URL превью:** [полный https URL из поля thumbnail]
**Что работает:**
- [приём]
**Что не работает:**
- [слабое место]

---

## НАЗВАНИЯ (3 варианта)

### Вариант 1: [ЗАГОЛОВОК]
**CTR-потенциал:** ★★★★★
**Почему сработает:** [1-2 предложения с конкретной аргументацией]
**Формула:** [curiosity gap / число + результат / провокация / социальное доказательство / и т.д.]

### Вариант 2: [ЗАГОЛОВОК]
**CTR-потенциал:** ★★★★☆
**Почему сработает:** [1-2 предложения]
**Формула:** [...]

### Вариант 3: [ЗАГОЛОВОК]
**CTR-потенциал:** ★★★★☆
**Почему сработает:** [1-2 предложения]
**Формула:** [...]

---

## ТЗ НА ПРЕВЬЮ

**Эмоция и крючок:** [какую эмоцию вызывает превью за 0.5 сек; почему зритель кликнет; что его зацепит]

**Композиция и образ:** [что изображено, расположение объектов, есть ли лицо и какое выражение, что на переднем/заднем плане, фон]

**Текст на превью:** [конкретная фраза максимум 3-5 слов; где расположена на превью; размер и выделение]

**Цвета и стиль:** [основная палитра, контрасты, общее настроение; ссылка на стиль конкурентов если уместно]

---

## МАКЕТ ПРЕВЬЮ (JSON)

Выведи JSON-блок с описанием всех визуальных зон макета для программной отрисовки.
x, y, w, h — координаты и размеры в процентах (0–100) от размера превью (16:9).

```json
{
  "background_color": "#hex",
  "elements": [
    {
      "id": 1,
      "label": "Название зоны",
      "x": 0,
      "y": 0,
      "w": 60,
      "h": 100,
      "color": "#hex",
      "text": "ТЕКСТ НА ЗОНЕ или null",
      "description": "Подробное описание: что изображено, почему здесь, визуальный эффект"
    }
  ]
}
```

Включить все зоны: фон, главное изображение (лицо / персонаж / объект), текстовые блоки, акценты (стрелки, круги, рамки), логотип/канал если нужен.

---"""

# ── Tools ──────────────────────────────────────────────────────────────────────

TOOLS = [
    {
        "type": "web_search_20250305",
        "name": "web_search",
    },
    {
        "name": "get_video_metadata",
        "description": (
            "Извлекает метаданные YouTube-видео через yt-dlp: заголовок, описание (первые 800 символов), "
            "теги, количество просмотров, лайки, дату публикации, название канала. "
            "Вызывай после web_search для каждого найденного конкурирующего видео."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Полный URL YouTube-видео (https://www.youtube.com/watch?v=...)",
                }
            },
            "required": ["url"],
        },
    },
]

# ── yt-dlp tool ────────────────────────────────────────────────────────────────

def get_video_metadata(url: str) -> dict:
    try:
        result = subprocess.run(
            ["yt-dlp", "--dump-json", "--no-download", "--no-playlist", url],
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
        )
        if result.returncode != 0:
            return {"error": result.stderr[:400] or "yt-dlp returned non-zero exit code"}
        data = json.loads(result.stdout)
        return {
            "title": data.get("title"),
            "description": (data.get("description") or "")[:800],
            "tags": (data.get("tags") or [])[:20],
            "view_count": data.get("view_count"),
            "like_count": data.get("like_count"),
            "upload_date": data.get("upload_date"),
            "channel": data.get("channel"),
            "duration_seconds": data.get("duration"),
            "thumbnail": data.get("thumbnail"),
        }
    except subprocess.TimeoutExpired:
        return {"error": "Timeout: yt-dlp не ответил за 30 секунд"}
    except json.JSONDecodeError as e:
        return {"error": f"JSON parse error: {e}"}
    except FileNotFoundError:
        return {"error": "yt-dlp не найден — установи: pip install yt-dlp"}
    except Exception as e:
        return {"error": str(e)}


# ── Vault loader ──────────────────────────────────────────────────────────────

def load_vault_context(vault_path: Path = VAULT_PATH) -> str:
    """Read competitor vault notes and return them formatted as context for Claude."""
    if not vault_path.exists():
        return ""

    sections = []

    # Include index files in full (compact summaries with view counts)
    for name in ["📋 По формулам.md", "📋 По темам.md", "📋 По каналам.md"]:
        f = vault_path / name
        if f.exists():
            sections.append(f.read_text(encoding="utf-8").strip())

    # Include key sections from each video note
    video_blocks = []
    for md_file in sorted(vault_path.glob("20*.md")):
        content = md_file.read_text(encoding="utf-8")

        title_m = re.search(r'^title:\s*"(.+)"', content, re.MULTILINE)
        views_m = re.search(r'^views:\s*(\d+)', content, re.MULTILINE)
        title = title_m.group(1) if title_m else md_file.stem
        views = int(views_m.group(1)) if views_m else 0
        views_str = f"{views // 1000}K" if views >= 1000 else str(views)

        parts = [f"**{title}** ({views_str} просмотров)"]
        for section in ("Название", "Превью", "Что позаимствовать"):
            m = re.search(rf"## {section}\n(.*?)(?=\n## |\Z)", content, re.DOTALL)
            if m:
                body = m.group(1).strip()
                if len(body) > 500:
                    body = body[:500] + "…"
                parts.append(f"### {section}\n{body}")

        video_blocks.append("\n".join(parts))

    if video_blocks:
        sections.append("## Детальный анализ видео конкурентов\n\n" + "\n\n---\n\n".join(video_blocks))

    if not sections:
        return ""

    return "# БАЗА ЗНАНИЙ: анализ конкурентов из Obsidian\n\n" + "\n\n---\n\n".join(sections)


def run_tool(name: str, inputs: dict) -> str:
    if name == "get_video_metadata":
        result = get_video_metadata(inputs["url"])
        return json.dumps(result, ensure_ascii=False, indent=2)
    return f"Неизвестный инструмент: {name}"

# ── Agent loop ─────────────────────────────────────────────────────────────────

def optimize(transcript: str, topic: str = "", vault_context: str = "") -> str:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY, http_client=httpx.Client(trust_env=False))

    topic_line = f"\nКлючевые слова / ниша: {topic}" if topic.strip() else ""
    vault_section = (
        f"\n\n---\n\n{vault_context}\n\n---\n\n"
        if vault_context else ""
    )
    user_msg = (
        "Проанализируй расшифровку и выполни полный алгоритм: "
        "найди конкурентов через web_search, получи их метаданные, "
        "а также опирайся на базу знаний конкурентов из Obsidian (если она предоставлена) — "
        "используй её паттерны формул, превью и данные по просмотрам при формировании финального результата."
        f"{topic_line}{vault_section}\n\n"
        f"РАСШИФРОВКА ВИДЕО:\n{transcript}"
    )

    messages = [{"role": "user", "content": user_msg}]
    print("\n[AI] Агент работает...\n" + "─" * 60)
    output_chunks: list[str] = []

    while True:
        for attempt in range(5):
            try:
                with client.beta.messages.stream(
                    model=MODEL,
                    max_tokens=8000,
                    system=SYSTEM_PROMPT,
                    tools=TOOLS,
                    messages=messages,
                    betas=["web-search-2025-03-05"],
                ) as stream:
                    for event in stream:
                        if (
                            hasattr(event, "type")
                            and event.type == "content_block_delta"
                            and hasattr(event.delta, "type")
                            and event.delta.type == "text_delta"
                        ):
                            print(event.delta.text, end="", flush=True)
                            output_chunks.append(event.delta.text)
                    response = stream.get_final_message()
                break
            except anthropic.APIStatusError as e:
                if "overloaded" in str(e).lower() and attempt < 4:
                    wait = 30 * (attempt + 1)
                    print(f"\n[!] Сервер перегружен, жду {wait}с и повторяю...", flush=True)
                    time.sleep(wait)
                else:
                    raise

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            print("\n" + "─" * 60)
            break

        if response.stop_reason == "tool_use":
            print()
            tool_results = []

            for block in response.content:
                if block.type != "tool_use":
                    continue

                short_input = json.dumps(block.input, ensure_ascii=False)
                if len(short_input) > 120:
                    short_input = short_input[:120] + "…"
                print(f"\n[tool] {block.name}({short_input})")

                # web_search and web_fetch are server-side — skip client-side execution
                if block.name in ("web_search", "web_fetch"):
                    continue

                result = run_tool(block.name, block.input)
                preview = result[:200].replace("\n", " ")
                print(f"    -> {preview}{'...' if len(result) > 200 else ''}")
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                })

            if not tool_results:
                # Only server-side tools were called, nothing to send back
                break

            print()
            messages.append({"role": "user", "content": tool_results})
        else:
            break

    print("\n[OK] Готово.")
    return "".join(output_chunks)

# ── Input helpers ──────────────────────────────────────────────────────────────

def read_multiline_input() -> str:
    """Read multiline text until two consecutive empty lines."""
    print("Вставь расшифровку. Для завершения — нажми Enter дважды на пустой строке:\n")
    lines = []
    empty_streak = 0
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line == "":
            empty_streak += 1
            if empty_streak >= 2:
                break
            lines.append(line)
        else:
            empty_streak = 0
            lines.append(line)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)

# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    if not ANTHROPIC_API_KEY:
        print("Ошибка: ANTHROPIC_API_KEY не задан.")
        print("Добавь в .env: ANTHROPIC_API_KEY=sk-ant-...")
        sys.exit(1)

    parser = argparse.ArgumentParser(
        description="YouTube Video Optimizer — названия и ТЗ на превью из расшифровки"
    )
    parser.add_argument(
        "--topic", metavar="TEXT",
        help='Ключевые слова / ниша для поиска конкурентов, например: "рэп баттлы 2024"',
    )
    parser.add_argument(
        "--transcript", metavar="FILE",
        help="Путь к .txt файлу с расшифровкой (если не задан — интерактивный ввод)",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  YouTube Video Optimizer")
    print("=" * 60)

    if args.transcript:
        path = Path(args.transcript)
        if not path.exists():
            print(f"Ошибка: файл не найден: {args.transcript}")
            sys.exit(1)
        transcript = path.read_text(encoding="utf-8").strip()
        print(f"Расшифровка: {args.transcript} ({len(transcript)} симв.)")
    else:
        print()
        transcript = read_multiline_input()

    if not transcript:
        print("Ошибка: расшифровка пуста.")
        sys.exit(1)

    topic = args.topic or ""
    if not topic:
        topic = input("\nКлючевые слова / ниша (Enter для пропуска): ").strip()

    vault_context = load_vault_context()
    if vault_context:
        note_count = len(re.findall(r"^## Детальный анализ|^---$", vault_context, re.MULTILINE))
        print(f"[Vault] База знаний загружена ({len(vault_context)} симв.)")
    else:
        print("[Vault] База знаний не найдена, работаю только через веб-поиск")

    full_text = optimize(transcript, topic, vault_context)
    if full_text:
        from pdf_report import build_pdf
        pdf_path = build_pdf(full_text, topic or "YouTube видео")
        if pdf_path:
            print(f"\n[PDF] Отчёт сохранён: {pdf_path}")
            _open_file(pdf_path)


def _open_file(path: str) -> None:
    """Open a file with the OS default application (Windows/macOS/Linux)."""
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)


if __name__ == "__main__":
    main()
