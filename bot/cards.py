"""保存されやすい「情報カード」画像を作る（商品画像は使わず、文字と表だけ）"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350
BG = (255, 248, 240)
ACCENT = (191, 0, 0)  # 楽天っぽい赤ではなく、少し落ち着いた赤
TEXT = (40, 40, 40)
SUB = (110, 110, 110)
ROW_BG = (255, 255, 255)

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/YuGothB.ttc",
    "C:/Windows/Fonts/meiryob.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise FileNotFoundError("日本語フォントが見つからない。FONT_CANDIDATES にパスを追加してください")


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    """日本語を1文字ずつ詰めて折り返す"""
    lines, line = [], ""
    for ch in text:
        if ch == "\n" or draw.textlength(line + ch, font=font) > width:
            lines.append(line)
            line = "" if ch == "\n" else ch
        else:
            line += ch
    if line:
        lines.append(line)
    return lines


def render_card(title: str, rows: list[dict], footer: str, out_path: Path) -> Path:
    """rows: [{"head": "12/4(金) 20:00〜", "body": "楽天スーパーSALE", "note": "エントリー必須"}]"""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f_title, f_head, f_body, f_note, f_foot = _font(64), _font(34), _font(44), _font(30), _font(32)

    # 見出し
    d.rectangle([0, 0, W, 210], fill=ACCENT)
    y = 60
    for line in _wrap(d, title, f_title, W - 120)[:2]:
        d.text((60, y), line, font=f_title, fill=(255, 255, 255))
        y += 76

    # 行
    y = 260
    row_h_max = (H - 260 - 140) // max(len(rows), 1)
    for row in rows[:6]:
        body_lines = _wrap(d, row.get("body", ""), f_body, W - 200)[:2]
        note_lines = _wrap(d, row.get("note", ""), f_note, W - 200)[:2] if row.get("note") else []
        h = min(row_h_max, 40 + 46 + len(body_lines) * 56 + len(note_lines) * 40 + 20)
        d.rounded_rectangle([50, y, W - 50, y + h - 16], radius=24, fill=ROW_BG)
        cy = y + 24
        d.text((90, cy), row.get("head", ""), font=f_head, fill=ACCENT)
        cy += 50
        for line in body_lines:
            d.text((90, cy), line, font=f_body, fill=TEXT)
            cy += 56
        for line in note_lines:
            d.text((90, cy), line, font=f_note, fill=SUB)
            cy += 40
        y += h

    # フッター（長いときは2行に折り返す）
    foot_lines = _wrap(d, footer, f_foot, W - 120)[:2]
    fy = H - 60 - 44 * len(foot_lines)
    for line in foot_lines:
        d.text((60, fy), line, font=f_foot, fill=SUB)
        fy += 44
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)
    return out_path
