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


REGULAR_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/YuGothM.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
]


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    for path in (FONT_CANDIDATES if bold else REGULAR_CANDIDATES + FONT_CANDIDATES):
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


# ---------- 楽天トラベル用カード ----------
NAVY = (22, 38, 66)
NAVY_2 = (35, 58, 96)
CORAL = (236, 78, 62)
GOLD = (244, 180, 64)
CREAM = (250, 246, 239)
INK = (28, 32, 40)
MUTED = (112, 118, 128)


def _text_w(d: ImageDraw.ImageDraw, s: str, font) -> float:
    return d.textlength(s, font=font)


def _fit(d: ImageDraw.ImageDraw, s: str, size: int, max_w: int, bold: bool = True, min_size: int = 28):
    """max_w に収まるまで文字を小さくしたフォントを返す"""
    while size > min_size and _text_w(d, s, _font(size, bold)) > max_w:
        size -= 2
    return _font(size, bold)


def _star(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    import math
    pts = []
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=fill)


def render_travel_card(card: dict, footer: str, out_path: Path) -> Path:
    """楽天トラベルのお得情報カード。

    card: label（上の小さな帯）/ name（宿・企画名）/ badge（例 50%OFF）/ badge_note /
          price_label（例 1人あたり）/ price（例 5,400円〜）/ price_note（人数・食事などの条件）/
          facts: [{label, value, sub}]（最大2つ。場所・口コミなど）/ cta（下の一言）
    """
    img = Image.new("RGB", (W, H), CREAM)
    d = ImageDraw.Draw(img)
    pad = 64

    # --- 上半分：紺のヒーロー ---
    hero_h = 600
    d.rectangle([0, 0, W, hero_h], fill=NAVY)
    # 右上に大きな円（飾り）
    d.ellipse([W - 360, -220, W + 220, 360], fill=NAVY_2)
    d.ellipse([W - 160, 200, W + 60, 420], fill=NAVY_2)

    # ラベル（角丸の帯）
    label = card.get("label", "楽天トラベル")
    f_label = _font(32)
    lw = _text_w(d, label, f_label)
    d.rounded_rectangle([pad, 60, pad + lw + 48, 60 + 58], radius=29, fill=GOLD)
    d.text((pad + 24, 60 + 8), label, font=f_label, fill=NAVY)

    # 名前（最大2行）
    name_lines = _wrap(d, card.get("name", ""), _font(64), W - pad * 2)
    f_name = _font(64 if len(name_lines) == 1 else 52)
    y = 150
    for line in _wrap(d, card.get("name", ""), f_name, W - pad * 2)[:2]:
        d.text((pad, y), line, font=f_name, fill=(255, 255, 255))
        y += f_name.size + 14

    # 割引バッジ（大きな数字）
    badge = card.get("badge", "")
    if badge:
        import re as _re
        m = _re.match(r"^(最大)?(\d+)(%?)(.*)$", badge)
        by = max(y + 30, 270)
        if m:
            prefix, num, pct, rest = m.group(1) or "", m.group(2), m.group(3), m.group(4)
            f_num = _font(200)
            f_pct = _font(100)
            x = pad - 6
            if prefix:
                d.text((pad, by + 70), prefix, font=_font(64), fill=(255, 255, 255))
                x = pad + _text_w(d, prefix, _font(64)) + 12
            d.text((x, by - 40), num, font=f_num, fill=CORAL)
            nx = x + _text_w(d, num, f_num) + 8
            d.text((nx, by + 30), pct, font=f_pct, fill=CORAL)
            if rest.strip():
                d.text((nx, by + 130), rest.strip(), font=_font(56), fill=(255, 255, 255))
        else:
            d.text((pad, by + 20), badge, font=_fit(d, badge, 150, W - pad * 2), fill=CORAL)
        if card.get("badge_note"):
            d.text((pad, by + 205), card["badge_note"], font=_fit(d, card["badge_note"], 34, W - pad * 2, bold=False),
                   fill=(210, 220, 235))

    # --- 料金パネル（ヒーローにかぶせる白いカード） ---
    py0, py1 = hero_h - 30, hero_h + 290
    d.rounded_rectangle([pad - 16, py0 + 8, W - pad + 16, py1 + 8], radius=36, fill=(230, 224, 214))  # 影
    d.rounded_rectangle([pad - 16, py0, W - pad + 16, py1], radius=36, fill=(255, 255, 255))
    d.text((pad + 24, py0 + 30), card.get("price_label", ""), font=_font(32, bold=False), fill=MUTED)
    price = card.get("price", "")
    f_price = _fit(d, price, 116, W - pad * 2 - 48)
    d.text((pad + 20, py0 + 66), price, font=f_price, fill=NAVY)
    f_note = _font(28, bold=False)
    ny = py0 + 66 + f_price.size + 34
    for line in _wrap(d, card.get("price_note", ""), f_note, W - pad * 2 - 48)[:2]:
        d.text((pad + 24, ny), line, font=f_note, fill=MUTED)
        ny += 38

    # --- 事実のチップ（場所・口コミ） ---
    facts = card.get("facts", [])[:2]
    if facts:
        gap = 24
        cw = (W - pad * 2 - gap * (len(facts) - 1)) // len(facts)
        cy0, cy1 = py1 + 32, py1 + 32 + 190
        for i, f in enumerate(facts):
            x0 = pad + i * (cw + gap)
            d.rounded_rectangle([x0, cy0, x0 + cw, cy1], radius=28, fill=(255, 255, 255))
            d.text((x0 + 28, cy0 + 26), f.get("label", ""), font=_font(28, bold=False), fill=MUTED)
            value = f.get("value", "")
            vx = x0 + 28
            if value.startswith("★"):
                _star(d, vx + 22, cy0 + 102, 24, GOLD)
                vx += 54
                value = value[1:]
            d.text((vx, cy0 + 68), value, font=_fit(d, value, 56, cw - 56 - (vx - x0 - 28)), fill=INK)
            sub = f.get("sub", "")
            d.text((x0 + 28, cy0 + 142), sub, font=_fit(d, sub, 26, cw - 56, bold=False, min_size=20), fill=MUTED)

    # --- 下：一言（矢印つきの帯）と注意書き ---
    cta = card.get("cta", "")
    if cta:
        f_cta = _fit(d, cta + "　→", 38, W - pad * 2 - 60)
        d.rounded_rectangle([pad, H - 200, W - pad, H - 120], radius=40, fill=CORAL)
        cw_ = _text_w(d, cta + "　→", f_cta)
        d.text(((W - cw_) / 2, H - 200 + (80 - f_cta.size) / 2 - 4), cta + "　→", font=f_cta, fill=(255, 255, 255))
    foot_lines = _wrap(d, footer, _font(24, bold=False), W - pad * 2)[:2]
    fy = H - 30 - 32 * len(foot_lines)
    for line in foot_lines:
        d.text((pad, fy), line, font=_font(24, bold=False), fill=MUTED)
        fy += 32

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)
    return out_path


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
