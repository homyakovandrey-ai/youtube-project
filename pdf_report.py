#!/usr/bin/env python3
"""
pdf_report.py — builds a PDF report from youtube_optimizer output.

Pages:
  1. Competitor analysis
  2. Audience (ЦА-clone) evaluation
  3. Competitor thumbnail references (screenshots)
  4. Title options
  5. Thumbnail visual mockup (16:9 diagram + legend + ТЗ)
"""

import json
import re
import sys
import urllib.request
from datetime import datetime
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph, SimpleDocTemplate, Spacer, PageBreak, Table, TableStyle, Image as RLImage
)
from reportlab.platypus.flowables import HRFlowable
from reportlab.graphics.shapes import Drawing, Rect, String, Circle
from reportlab.graphics import renderPDF
from reportlab.lib.colors import HexColor, white, black


# ── Font registration ──────────────────────────────────────────────────────────
#
# The report is in Russian, so the chosen font must cover Cyrillic — built-in
# PDF fonts (Helvetica etc.) don't. DejaVu Sans is bundled in fonts/ so this
# works identically on Windows/macOS/Linux without relying on what happens to
# be installed on the system; system fonts are only a fallback.

_BUNDLED_FONT_DIR = Path(__file__).parent / "fonts"

_SYSTEM_FONT_DIRS = {
    "win32": [Path("C:/Windows/Fonts")],
    "darwin": [
        Path("/System/Library/Fonts/Supplemental"),
        Path("/Library/Fonts"),
        Path.home() / "Library/Fonts",
    ],
}
_LINUX_FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype/liberation"),
    Path.home() / ".fonts",
    Path.home() / ".local/share/fonts",
]


def _register_fonts():
    candidates = [
        ("DejaVu", "DejaVu-Bold", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
        ("Arial", "Arial-Bold", "arial.ttf", "arialbd.ttf"),
        ("Arial", "Arial-Bold", "Arial.ttf", "Arial Bold.ttf"),
        ("LiberationSans", "LiberationSans-Bold", "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
    ]
    font_dirs = [_BUNDLED_FONT_DIR] + _SYSTEM_FONT_DIRS.get(sys.platform, []) + _LINUX_FONT_DIRS

    for font_dir in font_dirs:
        for reg, regb, fn, fnb in candidates:
            p, pb = font_dir / fn, font_dir / fnb
            if p.exists() and pb.exists():
                pdfmetrics.registerFont(TTFont(reg, str(p)))
                pdfmetrics.registerFont(TTFont(regb, str(pb)))
                return reg, regb

    # Last resort: built-in Helvetica has no Cyrillic glyphs, so Russian text
    # would render blank — surface that loudly instead of failing silently.
    print(
        "[pdf_report] WARNING: no Cyrillic-capable font found (checked "
        f"{_BUNDLED_FONT_DIR} and system font dirs) — falling back to "
        "Helvetica, Russian text will not render correctly.",
        file=sys.stderr,
    )
    return "Helvetica", "Helvetica-Bold"


FONT, FONT_BOLD = _register_fonts()

# ── Styles ─────────────────────────────────────────────────────────────────────

def _make_styles():
    base = getSampleStyleSheet()
    def ps(name, parent="Normal", **kw):
        kw.setdefault("fontName", FONT)
        return ParagraphStyle(name, parent=base[parent], **kw)

    return {
        "h1":    ps("H1",    fontSize=18, fontName=FONT_BOLD, spaceAfter=6, textColor=HexColor("#1a1a2e")),
        "h2":    ps("H2",    fontSize=13, fontName=FONT_BOLD, spaceAfter=4, textColor=HexColor("#16213e"), spaceBefore=10),
        "h3":    ps("H3",    fontSize=11, fontName=FONT_BOLD, spaceAfter=3, textColor=HexColor("#0f3460"), spaceBefore=6),
        "body":  ps("Body",  fontSize=9,  leading=13, spaceAfter=4),
        "small": ps("Small", fontSize=8,  leading=11, textColor=HexColor("#555555"), spaceAfter=2),
        "tag":   ps("Tag",   fontSize=8,  fontName=FONT_BOLD, textColor=HexColor("#1a73e8")),
        "legend":ps("Legend",fontSize=9,  leading=12, spaceAfter=3),
    }


# ── Section parsers ────────────────────────────────────────────────────────────

def _section(text: str, header: str, stop: str = r"##|\Z") -> str:
    m = re.search(rf"## {re.escape(header)}[^\n]*\n(.*?)(?={stop})", text, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _parse_json_layout(text: str) -> dict | None:
    m = re.search(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def _strip_markdown(s: str) -> str:
    s = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\*(.*?)\*", r"<i>\1</i>", s)
    s = re.sub(r"`(.*?)`", r"\1", s)
    s = re.sub(r"^#+\s+", "", s, flags=re.MULTILINE)
    return s


# ── Palette for auto-coloring elements ────────────────────────────────────────

_AUTO_COLORS = [
    "#4A90D9", "#E8734A", "#5CB85C", "#9B59B6",
    "#F0C040", "#E74C3C", "#1ABC9C", "#3498DB",
]

def _elem_color(elem: dict, idx: int) -> HexColor:
    c = elem.get("color", "")
    if c and re.match(r"^#[0-9a-fA-F]{3,6}$", c):
        return HexColor(c)
    return HexColor(_AUTO_COLORS[idx % len(_AUTO_COLORS)])


# ── Page 1: Competitor analysis ────────────────────────────────────────────────

def _page_analysis(story, text: str, styles):
    story.append(Paragraph("Анализ конкурентов", styles["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=HexColor("#1a73e8"), spaceAfter=8))

    body = _section(text, "АНАЛИЗ КОНКУРЕНТОВ", r"## ОЦЕНКА|## РЕФЕРЕНСЫ|## НАЗВАНИЯ|## ТЗ|## МАКЕТ|\Z")
    if not body:
        story.append(Paragraph("Секция анализа конкурентов не найдена.", styles["body"]))
        story.append(PageBreak())
        return

    for line in body.split("\n"):
        line = line.strip()
        if not line:
            story.append(Spacer(1, 3))
            continue
        if line.startswith("**") and line.endswith("**"):
            story.append(Paragraph(_strip_markdown(line), styles["h3"]))
        elif line.startswith("**"):
            story.append(Paragraph(_strip_markdown(line), styles["body"]))
        else:
            story.append(Paragraph(_strip_markdown(line), styles["body"]))

    story.append(PageBreak())


# ── Page: ЦА-clone audience evaluation ──────────────────────────────────────────

def _page_audience(story, text: str, styles):
    body = _section(text, "ОЦЕНКА ЦА-КЛОНОВ", r"## РЕФЕРЕНСЫ|## НАЗВАНИЯ|## ТЗ|## МАКЕТ|\Z")
    if not body:
        return

    story.append(Paragraph("Оценка целевой аудитории", styles["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=HexColor("#1a73e8"), spaceAfter=8))

    blocks = re.split(r"### (ЦА-агент \d[^\n]*)", body)
    # blocks[0] is any preamble before the first "### ЦА-агент" header
    preamble = blocks[0].strip()
    if preamble:
        for line in preamble.split("\n"):
            line = line.strip()
            if line:
                story.append(Paragraph(_strip_markdown(line), styles["body"]))

    for i in range(1, len(blocks), 2):
        heading = blocks[i].strip()
        block = blocks[i + 1].strip() if i + 1 < len(blocks) else ""

        story.append(Spacer(1, 4))
        story.append(Paragraph(heading, styles["h2"]))

        for line in block.split("\n"):
            line = line.strip()
            if not line:
                story.append(Spacer(1, 2))
                continue
            if line.startswith("#"):
                story.append(Paragraph(_strip_markdown(line), styles["h3"]))
            else:
                story.append(Paragraph(_strip_markdown(line), styles["small"]))

        story.append(Spacer(1, 6))
        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#cccccc"), spaceAfter=4))

    story.append(PageBreak())


# ── Thumbnail downloader ───────────────────────────────────────────────────────

def _download_thumbnail(url: str):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return BytesIO(resp.read())
    except Exception:
        return None


# ── Page 2: Competitor thumbnail references ────────────────────────────────────

_REF_IMG_W = 95 * mm
_REF_IMG_H = _REF_IMG_W * 9 / 16


def _page_references(story, text: str, styles):
    story.append(Paragraph("Референсы превью конкурентов", styles["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=HexColor("#1a73e8"), spaceAfter=8))

    body = _section(text, "РЕФЕРЕНСЫ ПРЕВЬЮ КОНКУРЕНТОВ", r"## НАЗВАНИЯ|## ТЗ|## МАКЕТ|\Z")
    if not body:
        story.append(Paragraph("Секция референсов не найдена.", styles["body"]))
        story.append(PageBreak())
        return

    refs = re.split(r"### Референс \d+:", body)
    for i, block in enumerate(refs):
        block = block.strip()
        if not block:
            continue

        lines = block.split("\n")
        title_line = lines[0].strip().strip("*").strip()
        rest = "\n".join(lines[1:])

        url_m = re.search(r"\*\*URL превью:\*\*\s*(https?://\S+)", rest)
        url = url_m.group(1).strip().rstrip(").,") if url_m else ""

        views_m = re.search(r"\*\*Просмотры:\*\*\s*(.+)", rest)
        views = views_m.group(1).strip() if views_m else ""

        works_m = re.search(r"\*\*Что работает[^*]*:\*\*\n(.*?)(?=\*\*Что не работает|\Z)", rest, re.DOTALL)
        works_text = works_m.group(1).strip() if works_m else ""

        doesnt_m = re.search(r"\*\*Что не работает[^*]*:\*\*\n(.*?)(?=###|\Z)", rest, re.DOTALL)
        doesnt_text = doesnt_m.group(1).strip() if doesnt_m else ""

        # Download thumbnail
        img_element = None
        if url:
            img_data = _download_thumbnail(url)
            if img_data:
                try:
                    img_element = RLImage(img_data, width=_REF_IMG_W, height=_REF_IMG_H)
                except Exception:
                    img_element = None

        # Build analysis cell
        analysis = []
        analysis.append(Paragraph(f"<b>{title_line}</b>", styles["h3"]))
        if views:
            analysis.append(Paragraph(f"Просмотров: {views}", styles["small"]))
        if works_text:
            analysis.append(Spacer(1, 5))
            analysis.append(Paragraph("<b>✓ Что работает:</b>", styles["body"]))
            for line in works_text.split("\n"):
                line = line.strip().lstrip("- •").strip()
                if line:
                    analysis.append(Paragraph(f"  • {_strip_markdown(line)}", styles["small"]))
        if doesnt_text:
            analysis.append(Spacer(1, 5))
            analysis.append(Paragraph("<b>✗ Что не работает:</b>", styles["body"]))
            for line in doesnt_text.split("\n"):
                line = line.strip().lstrip("- •").strip()
                if line:
                    analysis.append(Paragraph(f"  • {_strip_markdown(line)}", styles["small"]))

        if img_element:
            tbl = Table([[img_element, analysis]], colWidths=[_REF_IMG_W + 4 * mm, None])
            tbl.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (1, 0), (1, 0), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]))
            story.append(tbl)
        else:
            story.append(Paragraph(f"<b>{title_line}</b>", styles["h3"]))
            if url:
                story.append(Paragraph(f"[превью недоступно: {url[:60]}…]", styles["small"]))
            for p in analysis[1:]:
                story.append(p)

        story.append(Spacer(1, 8))
        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#cccccc"), spaceAfter=6))

    story.append(PageBreak())


# ── Page 3: Title options ──────────────────────────────────────────────────────

def _page_titles(story, text: str, styles):
    story.append(Paragraph("Варианты названий", styles["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=HexColor("#1a73e8"), spaceAfter=8))

    body = _section(text, "НАЗВАНИЯ", r"## ТЗ|## МАКЕТ|\Z")
    if not body:
        story.append(Paragraph("Секция названий не найдена.", styles["body"]))
        story.append(PageBreak())
        return

    variants = re.split(r"### Вариант \d+:", body)
    for i, block in enumerate(variants):
        block = block.strip()
        if not block:
            continue

        # Title is the first line
        lines = block.split("\n")
        title_line = lines[0].strip().strip("*").strip()
        rest = "\n".join(lines[1:]).strip()

        # Colored header box
        story.append(Spacer(1, 4))
        story.append(Paragraph(f"Вариант {i}: {title_line}", styles["h2"]))

        # Body fields
        for line in rest.split("\n"):
            line = line.strip()
            if not line:
                story.append(Spacer(1, 2))
                continue
            story.append(Paragraph(_strip_markdown(line), styles["body"]))

        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#cccccc"), spaceAfter=4))

    story.append(PageBreak())


# ── Page 3: Thumbnail mockup ───────────────────────────────────────────────────

_THUMB_W = 160 * mm   # 16:9 at A4 width minus margins
_THUMB_H = _THUMB_W * 9 / 16


def _draw_mockup(layout: dict) -> Drawing:
    d = Drawing(_THUMB_W, _THUMB_H)

    # Background
    bg = layout.get("background_color", "#222222")
    try:
        bg_color = HexColor(bg)
    except Exception:
        bg_color = HexColor("#222222")
    d.add(Rect(0, 0, _THUMB_W, _THUMB_H, fillColor=bg_color, strokeColor=None))

    elements = layout.get("elements", [])
    for idx, elem in enumerate(elements):
        # Convert percent coords to drawing units (reportlab Y=0 at bottom)
        x_pct  = float(elem.get("x", 0))
        y_pct  = float(elem.get("y", 0))
        w_pct  = float(elem.get("w", 10))
        h_pct  = float(elem.get("h", 10))

        x = x_pct / 100 * _THUMB_W
        # Flip Y: reportlab origin is bottom-left, but our JSON is top-left
        y_top = y_pct / 100 * _THUMB_H
        h     = h_pct / 100 * _THUMB_H
        y     = _THUMB_H - y_top - h
        w     = w_pct / 100 * _THUMB_W

        color = _elem_color(elem, idx)
        # Semi-transparent fill: draw with 50% opacity by blending with bg
        r = Rect(x, y, w, h,
                 fillColor=color,
                 strokeColor=white,
                 strokeWidth=0.8,
                 fillOpacity=0.55)
        d.add(r)

        # Number badge
        badge_r = min(w, h) * 0.12 + 3
        badge_r = max(badge_r, 6)
        badge_x = x + badge_r + 2
        badge_y = y + h - badge_r - 2
        d.add(Circle(badge_x, badge_y, badge_r, fillColor=white, strokeColor=color, strokeWidth=1))
        d.add(String(badge_x, badge_y - 3.5,
                     str(elem.get("id", idx + 1)),
                     fontSize=7, fillColor=black,
                     textAnchor="middle"))

        # Text label inside zone if it fits
        label_text = elem.get("text") or ""
        if label_text and w > 20 * mm and h > 8 * mm:
            d.add(String(x + w / 2, y + h / 2 - 4,
                         label_text[:30],
                         fontSize=8, fillColor=white,
                         textAnchor="middle"))

    return d


def _page_mockup(story, text: str, layout: dict | None, styles):
    story.append(Paragraph("Схема превью", styles["h1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=HexColor("#1a73e8"), spaceAfter=8))

    if layout:
        drawing = _draw_mockup(layout)
        story.append(drawing)
        story.append(Spacer(1, 6))

        # Legend table
        elements = layout.get("elements", [])
        if elements:
            story.append(Paragraph("Легенда", styles["h2"]))
            table_data = []
            for idx, elem in enumerate(elements):
                color = _elem_color(elem, idx)
                color_hex = "#{:02X}{:02X}{:02X}".format(
                    int(color.red * 255), int(color.green * 255), int(color.blue * 255)
                )
                swatch = f'<font color="{color_hex}">■</font>'
                label = f"<b>{elem.get('id', idx+1)}. {elem.get('label', '')}</b>"
                desc = elem.get("description", "")
                table_data.append([
                    Paragraph(swatch, styles["body"]),
                    Paragraph(label, styles["body"]),
                    Paragraph(desc, styles["small"]),
                ])

            t = Table(table_data, colWidths=[8 * mm, 50 * mm, None])
            t.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 0), (-1, -1), [HexColor("#f9f9f9"), white]),
                ("GRID", (0, 0), (-1, -1), 0.3, HexColor("#dddddd")),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(t)
            story.append(Spacer(1, 8))
    else:
        story.append(Paragraph("JSON-макет не найден в ответе агента.", styles["body"]))
        story.append(Spacer(1, 6))

    # ТЗ на превью section
    tz_body = _section(text, "ТЗ НА ПРЕВЬЮ", r"## МАКЕТ|\Z")
    if tz_body:
        story.append(Paragraph("ТЗ на превью", styles["h2"]))
        story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#cccccc"), spaceAfter=4))
        for line in tz_body.split("\n"):
            line = line.strip()
            if not line:
                story.append(Spacer(1, 2))
                continue
            story.append(Paragraph(_strip_markdown(line), styles["body"]))


# ── Public API ─────────────────────────────────────────────────────────────────

def build_pdf(text: str, topic: str = "YouTube видео") -> str | None:
    output_dir = Path(__file__).parent / "output"
    output_dir.mkdir(exist_ok=True)
    filename = datetime.now().strftime("%Y-%m-%d_%H-%M") + "_превью.pdf"
    pdf_path = output_dir / filename

    styles = _make_styles()
    layout = _parse_json_layout(text)

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=f"YouTube Optimizer — {topic}",
        author="Ютуб Проджект",
    )

    story = []
    _page_analysis(story, text, styles)
    _page_audience(story, text, styles)
    _page_references(story, text, styles)
    _page_titles(story, text, styles)
    _page_mockup(story, text, layout, styles)

    try:
        doc.build(story)
        return str(pdf_path)
    except Exception as e:
        print(f"[PDF] Ошибка при создании PDF: {e}")
        return None
