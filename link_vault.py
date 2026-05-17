#!/usr/bin/env python3
"""
link_vault.py — Builds Obsidian connections between competitor research notes.

Creates:
  - Index notes: by channel, by topic, by title formula
  - [[wikilinks]] inside each note to related notes
"""

import os
import sys
import json
import re
from pathlib import Path
from collections import defaultdict

if sys.stdout is not None and sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import anthropic
from dotenv import load_dotenv

_here = Path(__file__).parent
load_dotenv(_here / ".env")
load_dotenv(_here / "script_agent" / ".env", override=False)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
VAULT = _here / "competitor_vault" / "Ютуб Проджект"
MODEL = "claude-opus-4-7"

# ── Read notes ─────────────────────────────────────────────────────────────────

def read_notes() -> list[dict]:
    notes = []
    for path in sorted(VAULT.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        note = {"path": path, "stem": path.stem, "text": text}

        # Parse frontmatter
        fm_match = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if fm_match:
            fm = fm_match.group(1)
            for key in ("title", "channel", "views", "upload_date", "url"):
                m = re.search(rf'^{key}:\s*"?([^"\n]+)"?', fm, re.MULTILINE)
                note[key] = m.group(1).strip() if m else ""

        # Parse formula from body
        m = re.search(r"\*\*Формула:\*\*\s*(.+)", text)
        note["formula"] = m.group(1).strip() if m else ""

        # Parse emotion from body
        m = re.search(r"\*\*Эмоция:\*\*\s*(.+)", text)
        note["emotion"] = m.group(1).strip() if m else ""

        notes.append(note)
    return notes

# ── Claude: classify by topic ──────────────────────────────────────────────────

CLASSIFY_PROMPT = """\
Тебе дан список YouTube-видео (название + канал). Для каждого видео определи тему из списка:
похудение | суставы и позвоночник | сахар и диабет | сосуды и сердце | кишечник и пищеварение | гормоны и менопауза | мозг и память | питание и продукты | другое

Ответь строго в формате JSON-массива, где i-й элемент — тема для i-го видео.
Пример: ["похудение", "суставы и позвоночник", "питание и продукты"]

Видео:
"""

def classify_topics(notes: list[dict]) -> list[str]:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    items = "\n".join(
        f'{i+1}. {n.get("title", n["stem"])} | {n.get("channel", "")}'
        for i, n in enumerate(notes)
    )

    response = client.messages.create(
        model=MODEL,
        max_tokens=1000,
        messages=[{"role": "user", "content": CLASSIFY_PROMPT + items}],
    )

    raw = response.content[0].text.strip()
    # Extract JSON array
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    if m:
        try:
            topics = json.loads(m.group())
            if len(topics) == len(notes):
                return topics
        except json.JSONDecodeError:
            pass

    # Fallback: return "другое" for all
    print("  Не удалось разобрать ответ Claude, тема = 'другое' для всех")
    return ["другое"] * len(notes)

# ── Normalise formula ──────────────────────────────────────────────────────────

FORMULA_MAP = {
    "curiosity gap": "curiosity gap",
    "curiosity": "curiosity gap",
    "любопытство": "curiosity gap",
    "число": "число + результат",
    "цифра": "число + результат",
    "результат": "число + результат",
    "провокация": "провокация",
    "шок": "провокация",
    "скандал": "провокация",
    "личный опыт": "личный опыт",
    "вопрос": "вопрос",
    "запрет": "запрет / нельзя",
    "нельзя": "запрет / нельзя",
    "ошибк": "ошибки",
}

def normalise_formula(raw: str) -> str:
    low = raw.lower()
    for key, label in FORMULA_MAP.items():
        if key in low:
            return label
    return "другое"

# ── Build index note ───────────────────────────────────────────────────────────

def fmt_views(v) -> str:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return "н/д"
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.0f}K"
    return str(n)


def build_index(title: str, groups: dict[str, list[dict]], sort_by_views: bool = True) -> str:
    lines = [f"# {title}\n"]
    for group_name, items in sorted(groups.items()):
        if sort_by_views:
            items = sorted(items, key=lambda n: int(n.get("views") or 0), reverse=True)
        lines.append(f"\n## {group_name}\n")
        for n in items:
            views = fmt_views(n.get("views"))
            lines.append(f"- [[{n['stem']}]] — {views} просмотров")
    return "\n".join(lines) + "\n"

# ── Add related links to each note ────────────────────────────────────────────

MARKER = "## Связанные заметки"

def add_related(note: dict, same_channel: list[dict], same_topic: list[dict],
                same_formula: list[dict]) -> None:
    text = note["text"]

    # Remove existing related section if present
    if MARKER in text:
        text = text[:text.index(MARKER)].rstrip() + "\n"

    lines = [f"\n\n{MARKER}\n"]

    def link_list(label: str, items: list[dict]) -> None:
        others = [n for n in items if n["stem"] != note["stem"]][:5]
        if others:
            lines.append(f"\n**{label}:**")
            for n in others:
                lines.append(f"- [[{n['stem']}]]")

    link_list("Тот же канал", same_channel)
    link_list("Та же тема", same_topic)
    link_list("Та же формула", same_formula)

    updated = text + "\n".join(lines) + "\n"
    note["path"].write_text(updated, encoding="utf-8")

# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    if not ANTHROPIC_API_KEY:
        print("Ошибка: ANTHROPIC_API_KEY не задан.")
        sys.exit(1)

    print("=" * 55)
    print("  Link Vault — создаю связи между заметками")
    print("=" * 55)

    notes = [n for n in read_notes() if n["stem"] != "Добро пожаловать"]
    print(f"Найдено заметок: {len(notes)}")

    # 1. Classify topics via Claude
    print("\n[1/4] Определяю темы через Claude...")
    topics = classify_topics(notes)
    for note, topic in zip(notes, topics):
        note["topic"] = topic

    # 2. Normalise formulas
    print("[2/4] Нормализую формулы...")
    for note in notes:
        note["formula_norm"] = normalise_formula(note.get("formula", ""))

    # 3. Build group indexes
    print("[3/4] Создаю индексные заметки...")

    by_channel: dict[str, list] = defaultdict(list)
    by_topic: dict[str, list] = defaultdict(list)
    by_formula: dict[str, list] = defaultdict(list)

    for note in notes:
        by_channel[note.get("channel") or "Неизвестен"].append(note)
        by_topic[note["topic"]].append(note)
        by_formula[note["formula_norm"]].append(note)

    index_path = VAULT / "📋 По каналам.md"
    index_path.write_text(build_index("Индекс по каналам", by_channel), encoding="utf-8")
    print(f"  -> {index_path.name}")

    index_path = VAULT / "📋 По темам.md"
    index_path.write_text(build_index("Индекс по темам", by_topic), encoding="utf-8")
    print(f"  -> {index_path.name}")

    index_path = VAULT / "📋 По формулам.md"
    index_path.write_text(build_index("Индекс по формулам названий", by_formula), encoding="utf-8")
    print(f"  -> {index_path.name}")

    # 4. Add related links inside each note
    print("[4/4] Добавляю [[ссылки]] внутрь заметок...")
    for note in notes:
        same_channel = sorted(
            by_channel[note.get("channel") or "Неизвестен"],
            key=lambda n: int(n.get("views") or 0), reverse=True
        )
        same_topic = sorted(
            by_topic[note["topic"]],
            key=lambda n: int(n.get("views") or 0), reverse=True
        )
        same_formula = sorted(
            by_formula[note["formula_norm"]],
            key=lambda n: int(n.get("views") or 0), reverse=True
        )
        add_related(note, same_channel, same_topic, same_formula)
        print(f"  -> {note['stem'][:55]}")

    print(f"\n[OK] Готово. Создано 3 индексных заметки, обновлено {len(notes)} заметок.")
    print(f"     Vault: {VAULT}")


if __name__ == "__main__":
    main()
