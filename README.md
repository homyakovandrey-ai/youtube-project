# YouTube Project

AI-агент для оптимизации YouTube-роликов. Три инструмента в одном проекте.

## Инструменты

### 1. `youtube_optimizer.py` — Название + ТЗ на превью
Принимает расшифровку видео → ищет конкурентов → возвращает 3 варианта названия и техническое задание на превью.

```bash
cd script_agent
python youtube_optimizer.py
python youtube_optimizer.py --transcript transcript.txt --topic "ключевые слова"
```

### 2. `competitor_research.py` — Анализ каналов конкурентов
Принимает URL YouTube-каналов → находит топ-видео за последний год → Claude анализирует каждое превью визуально → сохраняет ~30 атомарных заметок в Obsidian.

```bash
python competitor_research.py https://www.youtube.com/@channel1 https://www.youtube.com/@channel2
python competitor_research.py --count 30 --days 365 https://www.youtube.com/@channelname
```

### 3. `add_video.py` — Добавить одно видео
Принимает ссылку на конкретное видео → анализирует → сохраняет заметку в Obsidian.

```bash
python add_video.py https://www.youtube.com/watch?v=VIDEO_ID
```

### 4. `link_vault.py` — Связи между заметками
Создаёт индексные заметки и `[[wikilinks]]` между всеми заметками в vault (по каналу, теме, формуле названия).

```bash
python link_vault.py
```

## Установка

```bash
pip install -r requirements.txt
```

Создай `.env` файл:
```
ANTHROPIC_API_KEY=sk-ant-...
```

## Структура vault

Заметки сохраняются в `competitor_vault/Ютуб Проджект/` — подключи эту папку как vault в Obsidian.

## Стек

- Claude Opus 4.7 (Anthropic API) — анализ, vision, web search
- yt-dlp — получение метаданных YouTube
- Obsidian — хранилище атомарных заметок
