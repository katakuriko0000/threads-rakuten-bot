"""「明細・メモ風」の画像カード

スレッズで伸びている画像は、作り込んだバナーではなく、楽天アプリや予約画面のスクリーンショットのような
「白い背景・標準ゴシック・赤い大きな価格・明細の行」だった（reports/image-analysis-20261204.md）。
その見た目に寄せる。商品や宿の写真は使わない（楽天トラベルは宿の写真の利用が規約で不可）。
引数の card は cards.py の同名関数と同じ形。
"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw

from .cards import H, W, _fit, _font, _star, _text_w, _wrap

WHITE = (255, 255, 255)
INK = (17, 17, 17)
GRAY = (118, 118, 118)
LIGHT = (232, 232, 232)
RED = (214, 0, 0)        # 楽天アプリの価格の赤に近い色
PALE_RED = (253, 236, 236)
GOLD = (245, 166, 35)
PAD = 72


def _line(d: ImageDraw.ImageDraw, y: float) -> None:
    d.line([PAD, y, W - PAD, y], fill=LIGHT, width=2)


def _header(d: ImageDraw.ImageDraw, label: str, title: str, sub: str = "") -> float:
    """上の小さなラベル・太字の見出し・補足。次に描く y を返す"""
    y = 64
    if label:
        d.text((PAD, y), label, font=_font(30, bold=False), fill=GRAY)
        y += 56
    f = _fit(d, title, 60, W - PAD * 2, min_size=44)
    lines = _wrap(d, title, f, W - PAD * 2)[:2]
    for line in lines:
        d.text((PAD, y), line, font=f, fill=INK)
        y += f.size + 14
    if sub:
        y += 6
        d.text((PAD, y), sub, font=_fit(d, sub, 30, W - PAD * 2, bold=False, min_size=22), fill=GRAY)
        y += 46
    y += 20
    _line(d, y)
    return y + 32


def _tag(d: ImageDraw.ImageDraw, x: float, y: float, text: str, color, size: int = 28) -> float:
    """枠線だけの小さなタグ（アプリの「SALE」表示のような）。右端の x を返す"""
    f = _font(size)
    w = _text_w(d, text, f)
    h = size + 20
    d.rounded_rectangle([x, y, x + w + 24, y + h], radius=6, outline=color, width=3)
    d.text((x + 12, y + h / 2), text, font=f, fill=color, anchor="lm")
    return x + w + 24


def _price(d: ImageDraw.ImageDraw, x: float, y: float, price: str, size: int, max_w: int) -> float:
    """「11,800円〜」の数字を大きく、「円〜」を小さく描く。右端の x を返す"""
    m = re.match(r"^(.*?)([\d,]+)(円.*)$", price)
    if not m:
        f = _fit(d, price, size, max_w)
        d.text((x, y), price, font=f, fill=RED)
        return x + _text_w(d, price, f)
    head, num, tail = m.groups()
    f_num = _fit(d, num, size, int(max_w * 0.75))
    f_small = _font(max(int(f_num.size * 0.45), 26))
    base = y + f_num.size  # 数字の下端に小さい文字をそろえる
    if head:
        d.text((x, base - f_small.size * 1.25), head, font=f_small, fill=RED)
        x += _text_w(d, head, f_small) + 6
    d.text((x, y), num, font=f_num, fill=RED)
    x += _text_w(d, num, f_num) + 4
    d.text((x, base - f_small.size * 1.25), tail, font=f_small, fill=RED)
    return x + _text_w(d, tail, f_small)


def _strike(d: ImageDraw.ImageDraw, x: float, y: float, text: str, size: int = 34) -> None:
    f = _font(size, bold=False)
    d.text((x, y), text, font=f, fill=GRAY)
    d.line([x, y + size * 0.62, x + _text_w(d, text, f), y + size * 0.62], fill=GRAY, width=3)


def _detail_rows(d: ImageDraw.ImageDraw, y: float, rows: list[tuple[str, str]], bottom: float,
                 size: int = 32) -> float:
    """「項目　　値」の明細。値が長ければ右側で折り返す"""
    vx = PAD + 250
    lh = int(size * 1.4)
    for label, value in rows:
        f_label = _fit(d, label, size - 2, vx - PAD - 24, bold=False, min_size=22)
        f_value = _font(size)
        lines = _wrap(d, value, f_value, W - PAD - vx)
        # 最後の行が1〜2文字だけになるときは、少し小さくして収める
        if len(lines) > 1 and len(lines[-1]) <= 2:
            f_value = _font(size - 4)
            lines = _wrap(d, value, f_value, W - PAD - vx)
        lines = lines[:3]  # 条件は省かない（楽天トラベルの規約）ので3行まで
        need = lh * len(lines) + int(size * 1.3)
        if y + need > bottom:
            break
        d.text((PAD, y + 2), label, font=f_label, fill=GRAY)
        for i, line in enumerate(lines):
            d.text((vx, y + i * lh), line, font=f_value, fill=INK)
        y += need
        _line(d, y - 14)
    return y


def _bottom(d: ImageDraw.ImageDraw, cta: str, footer: str) -> None:
    f_foot = _font(24, bold=False)
    lines = _wrap(d, footer, f_foot, W - PAD * 2)[:2]
    fy = H - 40 - 34 * len(lines)
    if cta:
        f = _fit(d, cta + "　▶", 36, W - PAD * 2)
        cy = fy - 90
        _line(d, cy - 26)
        d.text((PAD, cy), cta + "　▶", font=f, fill=INK)
    for line in lines:
        d.text((PAD, fy), line, font=f_foot, fill=GRAY)
        fy += 34


def _save(img: Image.Image, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)
    return out_path


# ---------- 楽天トラベル：予約確認画面のような明細 ----------
def render_travel_card(card: dict, footer: str, out_path: Path) -> Path:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    y = _header(d, card.get("label", "楽天トラベル"), card.get("name", ""), card.get("badge_note", ""))

    # 料金ブロック（薄い赤の背景に、赤い大きな価格と割引タグ）
    y += 10
    block_h = 280 if card.get("price_before") else 240
    d.rounded_rectangle([PAD - 20, y, W - PAD + 20, y + block_h], radius=18, fill=PALE_RED)
    d.text((PAD + 8, y + 22), card.get("price_label", "料金"), font=_font(30, bold=False), fill=GRAY)
    py = y + 74
    if card.get("price_before"):
        _strike(d, PAD + 8, py, card["price_before"])
        py += 50
    block_top = y
    right = _price(d, PAD + 4, py, card.get("price", ""), 120, W - PAD * 2 - 40)
    if card.get("badge"):
        tw = _text_w(d, card["badge"], _font(36)) + 24
        if right + 24 + tw <= W - PAD:
            _tag(d, right + 24, py + 62, card["badge"], RED, 36)
        else:  # 価格の横に入らないときは、枠の右上に置く
            _tag(d, W - PAD - tw, block_top + 18, card["badge"], RED, 36)
    y += block_h + 44

    # 明細（条件・場所・口コミ）
    rows = []
    if card.get("price_note"):
        rows.append(("条件", card["price_note"]))
    for f in card.get("facts", [])[:3]:
        value = f.get("value", "")
        if f.get("sub"):
            value += f"（{f['sub']}）"
        rows.append((f.get("label", ""), value))
    _detail_rows(d, y, rows, H - 260, size=38)
    _bottom(d, card.get("cta", ""), footer)
    return _save(img, out_path)


# ---------- 朝の日程：メモ帳のような一覧 ----------
STATUS_COLOR = {"開催中": RED, "まもなく終了": RED, "開催予定": INK, "予想": GRAY}


def render_info_card(card: dict, footer: str, out_path: Path) -> Path:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    y = _header(d, card.get("label", "楽天のお得カレンダー"), card.get("title", "これからの楽天イベント"))
    events = card.get("events", [])[:5]
    bottom = H - 250
    row_h = min(260, (bottom - y) // max(len(events), 1))
    big = row_h >= 230  # 件数が少ないときは文字を大きくして余白を埋める
    s_name, s_period, s_note = (50, 48, 32) if big else (42, 40, 28)
    for ev in events:
        status = ev.get("status", "")
        color = STATUS_COLOR.get(status, INK)
        x = _tag(d, PAD, y + 8, status, color, 28 if big else 26) + 18 if status else PAD
        d.text((x, y), ev["name"], font=_fit(d, ev["name"], s_name, W - PAD - x, min_size=28), fill=INK)
        period = ev.get("period", "")
        py = y + s_name + 26
        d.text((PAD, py), period, font=_fit(d, period, s_period, W - PAD * 2, min_size=26),
               fill=RED if status in ("開催中", "まもなく終了") else INK)
        if ev.get("note") and row_h >= 170:
            d.text((PAD, py + s_period + 20), ev["note"],
                   font=_fit(d, ev["note"], s_note, W - PAD * 2, bold=False, min_size=20), fill=GRAY)
        y += row_h
        _line(d, y - 22)
    _bottom(d, card.get("cta", ""), footer)
    return _save(img, out_path)


# ---------- 夜の比較：商品一覧のような並び ----------
def render_roundup_card(card: dict, footer: str, out_path: Path) -> Path:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    y = _header(d, card.get("label", ""), card.get("title", ""), card.get("subtitle", ""))
    items = card.get("items", [])[:3]
    bottom = H - 250
    row_h = min(300, (bottom - y) // max(len(items), 1))
    f_name = _font(34)
    for i, it in enumerate(items):
        # 番号（黒丸に白文字）
        d.ellipse([PAD, y + 2, PAD + 48, y + 50], fill=INK)
        n = str(i + 1)
        d.text((PAD + 24, y + 26), n, font=_font(30), fill=WHITE, anchor="mm")
        tx = PAD + 68
        ny = y
        for line in _wrap(d, it.get("name", ""), f_name, W - PAD - tx)[:2]:
            d.text((tx, ny), line, font=f_name, fill=INK)
            ny += 46
        py = y + 104
        right = _price(d, tx, py, it.get("price", ""), 76, 520) if it.get("price") else tx
        if it.get("unit_price"):
            d.text((right + 20, py + 40), it["unit_price"], font=_font(28, bold=False), fill=GRAY)
        if it.get("rating"):
            ry = py + 96
            _star(d, tx + 14, ry + 18, 15, GOLD)
            d.text((tx + 36, ry), f"{it['rating']}（{it.get('reviews', '')}件）", font=_font(28, bold=False), fill=GRAY)
        y += row_h
        _line(d, y - 20)
    _bottom(d, card.get("cta", ""), footer)
    return _save(img, out_path)


# ---------- お得ワザ：チェックリストのメモ ----------
def render_tips_card(card: dict, footer: str, out_path: Path) -> Path:
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    y = _header(d, card.get("label", "お得ワザ"), card.get("title", ""), card.get("subtitle", ""))
    points = card.get("points", [])[:4]
    bottom = H - (250 if card.get("cta") else 150)
    row_h = min(240, (bottom - y) // max(len(points), 1))
    f_head = _font(38)
    f_body = _font(30, bold=False)
    for p in points:
        # チェックボックス（四角＋レ点）
        d.rounded_rectangle([PAD, y + 4, PAD + 40, y + 44], radius=6, outline=RED, width=4)
        d.line([PAD + 8, y + 24, PAD + 18, y + 35, PAD + 34, y + 12], fill=RED, width=5)
        tx = PAD + 64
        d.text((tx, y), p.get("head", ""), font=_fit(d, p.get("head", ""), 38, W - PAD - tx, min_size=28), fill=INK)
        by = y + 58
        for line in _wrap(d, p.get("body", ""), f_body, W - PAD - tx)[:3]:
            if by + 34 > y + row_h - 24:
                break
            d.text((tx, by), line, font=f_body, fill=(60, 60, 60))
            by += 42
        y += row_h
        _line(d, y - 18)
    _bottom(d, card.get("cta", ""), footer)
    return _save(img, out_path)
