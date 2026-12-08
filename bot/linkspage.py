"""インスタのプロフィールに置く「リンク集」ページ（GitHub Pages 用の docs/index.html）を作る

インスタは投稿文のリンクを押せないので、最近の投稿のリンクをここにまとめる。
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from .writer import strip_pr

URL_RE = re.compile(r"^https?://\S+$")


def extract_links(replies: list[str]) -> list[tuple[str, str]]:
    """リプ欄の文から（見出し, URL）の組を取り出す。URL の直前の行を見出しにする"""
    out = []
    for reply in replies:
        prev = ""
        for line in (x.strip() for x in reply.splitlines()):
            if URL_RE.match(line):
                out.append((prev.lstrip("▼").strip() or "リンク", line))
                prev = ""
            elif line:
                prev = line
    return out


def headline(text: str) -> str:
    for line in strip_pr(text).splitlines():
        if line.strip():
            return line.strip()
    return "お得情報"


def render(drafts: list[dict], image_base: str, title: str, out_path: Path, limit: int = 20) -> Path:
    """投稿済みの下書き（新しい順）からリンク集を書き出す"""
    cards = []
    for d in drafts[:limit]:
        links = extract_links(d.get("replies", []))
        if not links:
            continue
        when = datetime.fromisoformat(d["published_at"]) if d.get("published_at") else None
        img = ""
        if d.get("image") and image_base:
            img = f'<img src="{html.escape(image_base.rstrip("/") + "/" + d["image"])}" alt="" loading="lazy">'
        items = "".join(
            f'<a class="btn" href="{html.escape(u)}" rel="sponsored noopener" target="_blank">{html.escape(label)}</a>'
            for label, u in links)
        date = f"{when.month}/{when.day}" if when else ""
        cards.append(f'<section class="card">{img}<div class="body"><p class="date">{date}</p>'
                     f'<h2>{html.escape(headline(d.get("text", "")))}</h2>{items}</div></section>')
    body = "\n".join(cards) or '<p class="empty">まだリンクはありません</p>'
    page = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{html.escape(title)}</title>
<style>
  body {{ margin: 0; background: #f7f1e8; color: #1f2a44; font-family: "Hiragino Sans", "Noto Sans JP", sans-serif; }}
  header {{ background: #1f2a44; color: #fff; padding: 20px 16px; text-align: center; }}
  header h1 {{ margin: 0; font-size: 20px; }}
  header p {{ margin: 8px 0 0; font-size: 12px; opacity: .85; }}
  main {{ max-width: 560px; margin: 0 auto; padding: 16px; }}
  .card {{ background: #fff; border-radius: 16px; margin-bottom: 16px; overflow: hidden; box-shadow: 0 2px 6px rgba(0,0,0,.06); }}
  .card img {{ width: 100%; display: block; }}
  .body {{ padding: 14px 16px 16px; }}
  .date {{ margin: 0; font-size: 12px; color: #888; }}
  h2 {{ font-size: 16px; margin: 4px 0 12px; }}
  .btn {{ display: block; background: #e8604c; color: #fff; text-decoration: none; padding: 12px; border-radius: 999px;
          text-align: center; font-weight: bold; margin-top: 8px; font-size: 14px; }}
  .empty {{ text-align: center; color: #888; }}
  footer {{ font-size: 11px; color: #888; text-align: center; padding: 8px 16px 32px; }}
</style>
</head>
<body>
<header><h1>{html.escape(title)}</h1><p>【PR】このページのリンクは楽天アフィリエイトのリンクです</p></header>
<main>
{body}
</main>
<footer>価格・ポイント・クーポンは変わることがあります。購入・予約の前に楽天のページで確認してください。</footer>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return out_path
