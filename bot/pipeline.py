"""下書き作成 → 投稿 → 記録 の流れ"""
from __future__ import annotations

import json
import os
import random
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

from . import cards, instagram, linkspage, memo_cards, sources, writer
from .config import DATA_DIR, DRAFTS_DIR, PUBLIC_DIR, ROOT, now, tz
from .threads import ThreadsClient, ThreadsError

WEEKDAYS = "月火水木金土日"
HISTORY = DATA_DIR / "history.jsonl"
INSIGHTS = DATA_DIR / "insights.json"
ACCOUNT = DATA_DIR / "account.json"          # 日ごとのフォロワー数（週次の集計で記録）
PROGRESS_FILE = None                          # 楽天アフィリエイトの数字（content/progress.yaml）。テストで差し替える
LINKS_PAGE = ROOT / "docs" / "index.html"


# ---------- 小物 ----------
def fmt_dt(dt: datetime) -> str:
    return f"{dt.month}/{dt.day}({WEEKDAYS[dt.weekday()]}) {dt:%H:%M}"


def unit_price(price, unit: str | None) -> str | None:
    """「1kgあたり◯円」のような単価を出す（unit が '5kg' '12ロール' などのとき）"""
    if not price or not unit:
        return None
    m = re.match(r"^\s*([\d.]+)\s*(.+)$", str(unit))
    if not m or float(m.group(1)) == 0:
        return None
    per = float(price) / float(m.group(1))
    return f"1{m.group(2)}あたり約{per:,.0f}円"


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def best_examples(kind: str, n: int = 3) -> list[str]:
    """過去の同じ種類の投稿から、いいねが多かったものを返す（AI への参考例）"""
    metrics = json.loads(INSIGHTS.read_text(encoding="utf-8")) if INSIGHTS.exists() else {}
    rows = [h for h in read_jsonl(HISTORY) if h.get("kind") == kind and h.get("media_id") in metrics]
    rows.sort(key=lambda h: metrics[h["media_id"]].get("likes", 0), reverse=True)
    return [h["text"] for h in rows[:n]]


# ---------- 種類ごとのネタ作り ----------
def build_info(config: dict, at: datetime) -> tuple[dict, list[dict], list[str]]:
    events = sources.pick_events(sources.load_events(tz(config)), at)
    if not events:
        raise LookupError("近いイベントがない（content/events.yaml を更新してください）")
    facts = {"今日": fmt_dt(at), "events": []}
    rows, links = [], []
    for e in events:
        status = e.status(at)
        label = {"ongoing": "開催中", "upcoming": "開催予定"}[status]
        hours_left = (e.end - at).total_seconds() / 3600
        if status == "ongoing" and hours_left <= 48:
            label = "まもなく終了"
        facts["events"].append({
            "name": e.name, "start": fmt_dt(e.start), "end": fmt_dt(e.end),
            "status": label, "確定": e.confirmed, "points": e.points,
        })
        rows.append({
            "head": f"{fmt_dt(e.start)}〜{fmt_dt(e.end)}" + ("" if e.confirmed else "（予想）"),
            "body": f"{e.name}【{label}】",
            "note": " / ".join(e.points[:2]),
        })
        if e.link:
            links.append(f"▼{e.name}\n{e.link}")
    replies = ["\n\n".join(links) + "\n\n※楽天アフィリエイトのリンクです"] if links else []
    facts["_card"] = {"type": "info", **info_card(events, at, has_links=bool(links))}
    return facts, rows, replies


def info_card(events: list, at: datetime, has_links: bool) -> dict:
    """朝の日程カードの中身。一番「今見てほしい」イベントを先頭にする"""
    items = []
    for e in events:
        status = e.status(at)
        if not e.confirmed:
            label = "予想"
        elif status == "ongoing":
            label = "まもなく終了" if (e.end - at).total_seconds() <= 48 * 3600 else "開催中"
        else:
            label = "開催予定"
        period = f"{fmt_dt(e.end)}まで" if status == "ongoing" else f"{fmt_dt(e.start)}〜{fmt_dt(e.end)}"
        soon = status == "upcoming" and (e.start - at).total_seconds() <= 7 * 24 * 3600
        # 優先度: まもなく終了 → 7日以内に始まる → 開催中 → それ以降 → 予想
        prio = {"まもなく終了": 0, "開催中": 2, "開催予定": 1 if soon else 3, "予想": 4}[label]
        items.append((prio, e.start, {"name": e.name, "period": period, "status": label,
                                      "note": " / ".join(e.points[:2])}))
    items.sort(key=lambda x: (x[0], x[1]))
    return {
        "label": "楽天のお得カレンダー",
        "title": "これからの楽天イベント",
        "events": [x[2] for x in items],
        "cta": "エントリーページはリプ欄のリンクから" if has_links else "",
    }


def build_question(config: dict, at: datetime, rng=random) -> tuple[dict, list[dict], list[str]]:
    topics = sources.load_topics()
    # 毎日出すので、直近2週間ほど（4枠×14日）に使ったネタは避ける
    used = {h.get("topic") for h in read_jsonl(HISTORY)[-56:]}
    fresh = [t for t in topics if t not in used] or topics
    return {"topic": rng.choice(fresh), "今日": fmt_dt(at)}, [], []


def recently_used_urls(at: datetime, days: int) -> set[str]:
    """ここ days 日に投稿したリンクと、承認待ちの下書きのリンク"""
    used = set()
    for h in read_jsonl(HISTORY):
        published = h.get("published_at")
        if not published:
            continue
        try:
            when = datetime.fromisoformat(published)
        except ValueError:
            # 手で直した記録などで時刻が崩れていても、日付だけで判断する（読めなければ最近扱い）
            try:
                when = datetime.fromisoformat(published[:10]).replace(tzinfo=at.tzinfo)
            except ValueError:
                when = at
        if (at - when).days < days:
            used.update(h.get("link_urls") or [])
    for d in list_drafts():
        used.update(d.get("link_urls") or [])
    return used


def build_roundup(config: dict, at: datetime, rng=random) -> tuple[dict, list[dict], list[str]]:
    products = sources.load_products()
    rcfg = config.get("rakuten", {})
    if rcfg.get("enabled"):
        kw = rng.choice(rcfg.get("keywords") or [""])
        products += sources.rakuten_search(rcfg, kw, os.environ["RAKUTEN_APP_ID"],
                                           os.environ["RAKUTEN_ACCESS_KEY"], os.environ["RAKUTEN_AFFILIATE_ID"])
    if not products:
        raise LookupError("商品がない（content/products.yaml に追加するか、楽天APIを有効にしてください）")
    # 最近投稿した商品と、承認待ちの下書きに入っている商品は使わない（同じ3品が続かないように）
    days = int(config.get("rules", {}).get("product_cooldown_days", 7))
    used = recently_used_urls(at, days)
    products = [p for p in products if p["affiliate_url"] not in used]
    pool, season = sources.seasonal_pool(products, tz(config), at, rng=rng)
    picked = sources.pick_products(pool, set(), n=3, rng=rng) if pool else []
    if len(picked) < 2:
        raise LookupError(f"ここ{days}日に投稿していない商品が足りない（content/products.yaml に商品を足してください）")
    facts, rows, lines = {"products": []}, [], []
    if season:
        facts["季節"] = season["name"]
    marks = "①②③④⑤"
    checked = sorted(str(p["checked_at"]) for p in picked if p.get("checked_at"))
    for i, p in enumerate(picked):
        per = unit_price(p.get("price"), p.get("unit"))
        # 「ふるさと納税で日用品」「ふるさと納税でお米」も寄付額として出す
        is_furusato = str(p.get("category") or "").startswith("ふるさと納税")
        price_label = ""
        if p.get("price"):
            price_label = ("寄付 " if is_furusato else "") + f"{int(p['price']):,}円" + ("〜" if p.get("price_from") else "")
        f = {k: p.get(k) for k in ("name", "category", "unit", "point_rate", "review_count", "review_average")}
        f["価格"] = price_label or None
        f["単価"] = per
        facts["products"].append({k: v for k, v in f.items() if v not in (None, "")})
        note = []
        if p.get("review_average"):
            note.append(f"レビュー{p['review_average']}（{int(p.get('review_count') or 0):,}件）")
        if p.get("point_rate") and int(p["point_rate"]) > 1:
            note.append(f"ポイント{p['point_rate']}倍")
        head = f"{marks[i]} {price_label}" if price_label else marks[i]
        rows.append({"head": head + (f" / {per}" if per else ""), "body": p["name"], "note": " / ".join(note)})
        lines.append(f"{marks[i]}{p['name']}\n{p['affiliate_url']}")
    if checked:
        d = datetime.fromisoformat(checked[0])
        facts["価格の確認日"] = f"{d.month}/{d.day}"
    replies = ["\n\n".join(lines) + "\n\n※楽天アフィリエイトのリンクです。価格は変わることがあるので、商品ページで確認してください"]
    category = picked[0].get("category") or "楽天のお得まとめ"
    word = "寄付額" if str(category).startswith("ふるさと納税") else "価格"
    facts["_card"] = {
        "type": "roundup",
        "label": season["label"] if season else category,
        "title": f"{category}を比べてみた",  # AI の見出しがあれば prepare で置き換える
        "subtitle": f"{len(picked)}つを比較｜{word}は{facts.get('価格の確認日', '登録')}時点",
        "items": [{
            "name": p["name"],
            "price": f.get("価格", ""),
            "unit_price": f.get("単価", ""),
            "rating": f"{float(p['review_average']):.2f}" if p.get("review_average") else "",
            "reviews": f"{int(p.get('review_count') or 0):,}" if p.get("review_count") else "",
        } for p, f in zip(picked, facts["products"])],
        "cta": "商品リンクはリプ欄から",
    }
    return facts, rows, replies


def build_travel(config: dict, at: datetime, rng=random) -> tuple[dict, list[dict], list[str]]:
    """楽天トラベルのお得情報。最近使っていないネタを1つ選ぶ"""
    deals = sources.load_travel_deals(tz(config), at)
    if not deals:
        raise LookupError("使える楽天トラベルのネタがない（content/travel.yaml を更新してください）")
    recent = [u for h in read_jsonl(HISTORY)[-30:] for u in h.get("link_urls", [])]
    # 使ったことがないもの → 一番昔に使ったもの の順で選ぶ
    unused = [d for d in deals if d["link"] not in recent]
    deal = rng.choice(unused) if unused else min(deals, key=lambda d: max(i for i, u in enumerate(recent) if u == d["link"]))
    facts = {
        "title": deal["title"],
        "内容": [{k: r[k] for k in ("head", "body", "note") if r.get(k)} for r in deal.get("rows", [])],
        "必ず書く条件": deal.get("conditions", []),
        "確認日": (lambda c: f"{c.month}/{c.day}" if hasattr(c, "month") else str(c))(deal.get("checked_at", "")),
        "今日": fmt_dt(at),
        "_card": deal.get("card"),  # 画像カード用（AI には渡さない）
    }
    rows = [{"head": r.get("head", ""), "body": r.get("body", ""), "note": r.get("note", "")} for r in deal.get("rows", [])]
    replies = [f"▼{deal.get('link_label', '詳しくはここ')}\n{deal['link']}\n\n"
               "※楽天アフィリエイトのリンクです。料金・クーポンは日程・人数・在庫で変わるので、予約前に確認してね"]
    return facts, rows, replies


def build_tips(config: dict, at: datetime, rng=random) -> tuple[dict, list[dict], list[str]]:
    """お得ワザ・豆知識。最近使っていないネタを1つ選ぶ"""
    tips = sources.load_tips(tz(config), at)
    if not tips:
        raise LookupError("使えるお得ワザがない（content/tips.yaml を更新してください）")
    recent = [h.get("topic") for h in read_jsonl(HISTORY)[-30:]]
    unused = [t for t in tips if t["title"] not in recent]
    tip = rng.choice(unused) if unused else min(
        tips, key=lambda t: max(i for i, x in enumerate(recent) if x == t["title"]))
    c = tip.get("checked_at", "")
    card = tip["card"]
    facts = {
        "topic": tip["title"],
        "見出し": card.get("title", ""),
        "補足": card.get("subtitle", ""),
        "内容": card.get("points", []),
        "確認日": f"{c.month}/{c.day}" if hasattr(c, "month") else str(c),
        "_card": {"type": "tips", **card, "cta": card.get("cta", "") if tip.get("link") else ""},
    }
    replies = []
    if tip.get("link"):
        replies = [f"▼{tip.get('link_label', '詳しくはここ')}\n{tip['link']}\n\n※楽天アフィリエイトのリンクです"]
    return facts, [], replies


KIND_LABELS = {"info": "セール日程", "question": "問いかけ", "roundup": "商品まとめ",
               "travel": "旅行", "tips": "お得ワザ", "progress": "運営記録"}


def _published(h: dict, zone) -> datetime | None:
    try:
        return datetime.fromisoformat(h.get("published_at") or "")
    except ValueError:
        try:
            return datetime.fromisoformat(h["published_at"][:10]).replace(tzinfo=zone)
        except (KeyError, ValueError):
            return None


def build_progress(config: dict, at: datetime, rng=random) -> tuple[dict, list[dict], list[str]]:
    """週1回の運営記録。投稿の数字（insights.json）・フォロワー数（account.json）・楽天の数字（content/progress.yaml）から作る。
    数字はすべて実際に取れたものだけを使う"""
    zone = tz(config)
    history = [h for h in read_jsonl(HISTORY) if h.get("kind") != "progress"]
    metrics = json.loads(INSIGHTS.read_text(encoding="utf-8")) if INSIGHTS.exists() else {}
    dated = [(d, h) for h in history if (d := _published(h, zone))]
    if not dated:
        raise LookupError("まだ投稿の記録がない")
    start = min(d for d, _ in dated)
    week_ago, two_weeks_ago = at - timedelta(days=7), at - timedelta(days=14)
    week = [(h, metrics[h["media_id"]]) for d, h in dated if week_ago <= d <= at and h.get("media_id") in metrics]
    if len(week) < 3:
        raise LookupError("今週の数字が3投稿分そろっていない（週次の集計のあとに作る）")

    def total(rows, key):
        return sum(m.get(key, 0) for _, m in rows)

    # 返信は、リンクを付けた投稿だと自分のリプが1件入っているので除く
    replies = sum(max(0, m.get("replies", 0) - (1 if h.get("link_urls") else 0)) for h, m in week)
    by_kind: dict[str, list[int]] = {}
    for h, m in week:
        by_kind.setdefault(h["kind"], []).append(m.get("views", 0))
    best_kind = max(by_kind.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))
    best_post, best_m = max(week, key=lambda hm: hm[1].get("views", 0))
    facts = {
        "開始からの日数": (at.date() - start.date()).days + 1,
        "今週": {"投稿数": len(week), "表示": total(week, "views"), "いいね": total(week, "likes"),
                 "返信（自分のリンクを除く）": replies},
        "いちばん見られた種類": {"種類": KIND_LABELS.get(best_kind[0], best_kind[0]),
                                 "1投稿あたりの表示": round(sum(best_kind[1]) / len(best_kind[1]))},
        "いちばん見られた投稿": {"種類": KIND_LABELS.get(best_post["kind"], best_post["kind"]),
                                 "書き出し": writer.strip_pr(best_post["text"]).splitlines()[0][:40],
                                 "表示": best_m.get("views", 0)},
    }
    last = [(h, metrics[h["media_id"]]) for d, h in dated
            if two_weeks_ago <= d < week_ago and h.get("media_id") in metrics]
    if len(last) >= 3:
        facts["先週"] = {"投稿数": len(last), "表示": total(last, "views"), "いいね": total(last, "likes")}
    followers = json.loads(ACCOUNT.read_text(encoding="utf-8")) if ACCOUNT.exists() else {}
    if followers:
        latest = max(followers)
        facts["フォロワー"] = followers[latest]
        before = [d for d in followers if d <= (at - timedelta(days=7)).date().isoformat()]
        if before:
            facts["フォロワー（1週間前）"] = followers[max(before)]
    progress_path = PROGRESS_FILE or sources.CONTENT_DIR / "progress.yaml"
    rak = (sources.load_yaml(progress_path).get("rakuten") or {}) if progress_path.exists() else {}
    as_of = rak.get("as_of")
    if as_of and (at.date() - (as_of if hasattr(as_of, "year") else datetime.fromisoformat(str(as_of)).date())).days <= 9:
        facts["楽天アフィリエイト（直近7日）"] = {k: rak[k] for k in ("クリック", "売上件数") if k in rak}
    facts["topic"] = f"運営記録{at:%Y%m%d}"
    return facts, [], []


BUILDERS = {"info": build_info, "question": build_question, "roundup": build_roundup,
            "travel": build_travel, "tips": build_tips, "progress": build_progress}


def choose_kind(scfg: dict, at: datetime) -> list[str]:
    """枠の種類を決める。type がリストなら日ごとに順番に回し、使えないときは次の候補へ"""
    kinds = scfg["type"] if isinstance(scfg["type"], list) else [scfg["type"]]
    start = at.timetuple().tm_yday % len(kinds)
    return kinds[start:] + kinds[:start]


# ---------- 画像 ----------
def render_card(card: dict | None, rows: list[dict], card_title: str | None, footer: str, image_path: Path,
                style: str = "memo") -> None:
    """画像カードを描く。style: memo（明細・メモ風。既定）/ banner（紺地のバナー風。以前のデザイン）"""
    mod = memo_cards if style == "memo" else cards
    if card and card.get("type") == "info":
        mod.render_info_card(card, footer, image_path)
    elif card and card.get("type") == "tips":
        mod.render_tips_card(card, footer, image_path)
    elif card and card.get("type") == "roundup":
        mod.render_roundup_card(card, footer, image_path)
    elif card:
        mod.render_travel_card(card, footer + "。宿の写真は規約により掲載していません", image_path)
    else:
        cards.render_card(card_title or "楽天のお得まとめ", rows, footer, image_path)


def instagram_variant(draft: dict, kind: str, card: dict | None, rows: list[dict], card_title: str | None,
                      footer: str, config: dict) -> dict | None:
    """インスタ用の画像（JPEG）とキャプションを作る。画像のない投稿は対象外"""
    icfg = config.get("instagram", {})
    if not icfg.get("enabled") or not draft.get("image") or kind not in icfg.get("kinds", []):
        return None
    # 画像の「リプ欄から」を「プロフィールのリンクから」に変える
    if card and card.get("cta"):
        card = {**card, "cta": instagram.to_instagram_text(card["cta"])}
    png = PUBLIC_DIR / "ig" / f"{draft['id']}.png"
    render_card(card, rows, card_title, footer, png, config.get("cards", {}).get("style", "memo"))
    jpg = png.with_suffix(".jpg")
    with Image.open(png) as im:
        im.convert("RGB").save(jpg, "JPEG", quality=92)  # インスタは JPEG のみ
    png.unlink()
    tags = icfg.get("hashtags", {})
    return {
        "image": jpg.relative_to(PUBLIC_DIR).as_posix(),
        "caption": instagram.make_caption(draft["text"], bool(draft.get("replies")),
                                          list(tags.get("common", [])) + list(tags.get(kind, []))),
        "status": "pending",
    }


# ---------- 下書き ----------
def clean_topic_tag(tag) -> str | None:
    """スレッズのトピックタグに使えない文字（ピリオド・&・空白・先頭の#）を除く。50字まで"""
    if not tag:
        return None
    tag = re.sub(r"[.&\s]", "", str(tag).lstrip("#"))[:50]
    return tag or None


def topic_tag_for(kind: str, facts: dict, config: dict) -> str | None:
    """投稿に付けるトピックタグ。商品まとめはカテゴリ別の指定を優先する"""
    tags = config.get("threads", {}).get("topic_tags") or {}
    category = ((facts.get("products") or [{}])[0] or {}).get("category")
    return clean_topic_tag((tags.get("categories") or {}).get(category) or tags.get(kind))


def prepare(slot: str, config: dict, offline: bool = False, at: datetime | None = None) -> dict:
    """投稿の下書き（本文・画像・リンク用リプ）を作って drafts/ に保存する"""
    at = at or now(config)
    scfg = config["slots"][slot]
    last_error = None
    for kind in choose_kind(scfg, at):
        try:
            facts, rows, replies = BUILDERS[kind](config, at)
            break
        except LookupError as e:  # ネタがなければ次の種類へ
            last_error = e
    else:
        raise last_error

    # links: false の枠はリンク（リプ欄）を付けない。【PR】付きの投稿を1日1〜2件に抑えるため
    if scfg.get("links") is False and replies:
        replies = []
        facts["リプ欄のリンク"] = "なし（本文でリプ欄やリンクに触れない）"
        if facts.get("_card"):
            facts["_card"]["cta"] = ""

    # 朝の日程は、画像ありと文字だけを日替わりで出して比べる（text_only: alternate）
    variant = "image"
    if kind == "info" and scfg.get("text_only") == "alternate" and at.timetuple().tm_yday % 2 == 1:
        variant = "text"
        facts.pop("_card", None)
        rows = []
    write_kind = "info_text" if variant == "text" else kind

    if offline:
        result = writer.write_offline(write_kind, facts)
    else:
        result = writer.write_with_claude(write_kind, facts, config, examples=best_examples(kind))
    text = result["text"]
    problems = writer.check_text(text, config.get("rules", {}), write_kind)
    if kind == "travel":
        problems += writer.check_travel_text(text)
    if not replies and "リプ欄" in text:
        problems.append("リンクがないのに本文でリプ欄に触れている")
    if problems:
        raise writer.RuleViolation(" / ".join(problems))
    if replies:
        text = writer.add_pr_label(text)

    draft_id = f"{at:%Y%m%d-%H%M}-{slot}"
    image_rel, card, footer = None, None, ""
    if rows or facts.get("_card"):
        if kind == "info":
            footer = "保存しておくと見返せます　※（予想）は楽天の発表前"
        elif kind == "tips":
            footer = f"※{facts.get('確認日', '')}時点の楽天公式ページ（よくある質問・キャンペーン詳細）で確認。条件は変わることがあります"
        elif kind == "travel":
            footer = f"※{facts.get('確認日', '')}時点の公式情報。料金は日程・人数で変わります"
        else:
            footer = f"※価格は{facts.get('価格の確認日', '確認日')}時点。最新は商品ページで"
        image_path = PUBLIC_DIR / "cards" / f"{draft_id}.png"
        card = facts.get("_card")
        if card and card.get("type") == "roundup" and result.get("card_title"):
            card = {**card, "title": result["card_title"]}
        render_card(card, rows, result.get("card_title"), footer, image_path, config.get("cards", {}).get("style", "memo"))
        image_rel = image_path.relative_to(PUBLIC_DIR).as_posix()

    draft = {
        "id": draft_id, "slot": slot, "kind": kind, "created_at": at.isoformat(),
        "text": text, "image": image_rel, "replies": replies,
        "link_urls": re.findall(r"https?://\S+", "\n".join(replies)),
        "topic": facts.get("topic"),
        "topic_tag": topic_tag_for(kind, facts, config),
        "auto": not (scfg.get("require_approval", False) or kind in scfg.get("require_approval_for", [])),
        "status": "pending",
        "variant": "image" if image_rel else "text",
    }
    ig = instagram_variant(draft, kind, card, rows, result.get("card_title"), footer, config)
    if ig:
        draft["instagram"] = ig
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    (DRAFTS_DIR / f"{draft_id}.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    return draft


def list_drafts(status: str = "pending") -> list[dict]:
    drafts = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(DRAFTS_DIR.glob("*.json"))]
    return [d for d in drafts if d.get("status") == status]


def make_instagram_client(config: dict) -> instagram.InstagramClient | None:
    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN")
    if not token:
        return None
    return instagram.InstagramClient(token, os.environ.get("INSTAGRAM_USER_ID") or "me",
                                     config.get("instagram", {}).get("api_base", "https://graph.instagram.com/v27.0"))


def make_client(config: dict) -> ThreadsClient:
    # Secrets を登録していないと空文字が渡るので、空なら "me" を使う
    return ThreadsClient(os.environ["THREADS_ACCESS_TOKEN"], os.environ.get("THREADS_USER_ID") or "me",
                         config.get("threads", {}).get("api_base", "https://graph.threads.net/v1.0"))


# ---------- 投稿 ----------
class Deferred(RuntimeError):
    """今は公開せず、承認済みとして後の自動投稿に回した"""


class QuietHours(Deferred):
    """夜中なので公開しなかった（下書きは次の自動投稿で出る）"""


class OutsideWindow(Deferred):
    """枠の公開時間（publish_window）の外なので、その時間の自動投稿に回した"""


class NotYet(Deferred):
    """公開日（publish_on）より前なので、その日の自動投稿に回した"""


def before_publish_on(draft: dict, at: datetime) -> bool:
    """下書きに公開日（publish_on: YYYY-MM-DD）があり、まだその日になっていないか"""
    day = draft.get("publish_on")
    return bool(day) and at.date().isoformat() < str(day)


def publish_window(config: dict, draft: dict) -> list[int] | None:
    """枠ごとの公開時間（例: [20, 21] … 20:00〜20:59）。指定がなければ None"""
    return (config.get("slots", {}).get(draft.get("slot")) or {}).get("publish_window")


def in_window(window: list[int] | None, at: datetime) -> bool:
    return not window or window[0] <= at.hour < window[1]


def in_quiet_hours(config: dict, at: datetime | None = None) -> bool:
    """rules.quiet_hours（例: [0, 7] … 0:00〜6:59）のあいだなら True。夜中の投稿はほとんど見られないため"""
    hours = config.get("rules", {}).get("quiet_hours")
    if not hours:
        return False
    start, end = hours
    h = (at or now(config)).hour
    return start <= h < end if start <= end else (h >= start or h < end)


def publish(draft_id: str, config: dict, client: ThreadsClient | None = None,
            ig_client: instagram.InstagramClient | None = None) -> dict:
    path = DRAFTS_DIR / f"{draft_id}.json"
    draft = json.loads(path.read_text(encoding="utf-8"))
    if draft["status"] != "pending":
        raise ValueError(f"{draft_id} は {draft['status']} なので投稿しない")
    if in_quiet_hours(config) and not draft.get("media_id"):
        # 承認済みとして残し、次の自動投稿（朝の枠）で出す
        draft["auto"] = True
        path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        raise QuietHours(f"{draft_id} は夜中なので、次の自動投稿（朝）で出します")
    if not draft.get("media_id") and before_publish_on(draft, now(config)):
        draft["auto"] = True
        path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        raise NotYet(f"{draft_id} は {draft['publish_on']} に出す下書きなので、その日の自動投稿で出します")
    window = publish_window(config, draft)
    if not draft.get("media_id") and not in_window(window, now(config)):
        draft["auto"] = True
        path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
        raise OutsideWindow(f"{draft_id} は {window[0]}:00〜{window[1]}:00 に出す枠なので、その時間の自動投稿で出します")
    client = client or make_client(config)
    base = config.get("threads", {}).get("image_base_url", "").rstrip("/")

    def save():
        path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

    # 本体は投稿できたのにリプで失敗したときは、次の実行で本体を出し直さず、残りのリプだけ付ける
    media_id = draft.get("media_id")
    if not media_id:
        if draft.get("image") and base:
            media_id = client.post_image(draft["text"], f"{base}/{draft['image']}",
                                         topic_tag=draft.get("topic_tag"))
        else:
            media_id = client.post_text(draft["text"], topic_tag=draft.get("topic_tag"))
        draft.update(media_id=media_id, reply_ids=[], published_at=now(config).isoformat())
        save()
    reply_ids = draft.setdefault("reply_ids", [])
    for r in draft.get("replies", [])[len(reply_ids):]:
        reply_ids.append(client.post_text(r, reply_to_id=media_id))
        save()

    draft.update(status="published")
    path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    append_jsonl(HISTORY, {k: draft.get(k) for k in
                           ("id", "slot", "kind", "variant", "text", "topic", "link_urls", "media_id", "published_at")})

    # インスタにも同じ内容を出す（失敗してもスレッズの投稿記録は残す）
    if draft.get("instagram"):
        publish_instagram(draft, config, ig_client)
        path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    if draft.get("link_urls"):
        update_links_page(config)
    return draft


def publish_instagram(draft: dict, config: dict, ig_client: instagram.InstagramClient | None = None) -> None:
    ig = draft["instagram"]
    ig_client = ig_client or make_instagram_client(config)
    base = config.get("threads", {}).get("image_base_url", "").rstrip("/")
    if ig_client is None or not base:
        ig["status"] = "skipped"
        print("インスタ: トークンか画像URLの設定がないので見送り")
        return
    try:
        ig["media_id"] = ig_client.post_image(f"{base}/{ig['image']}", ig["caption"])
        ig["status"] = "published"
        print(f"インスタにも投稿しました: {ig['media_id']}")
    except instagram.InstagramError as e:
        ig["status"] = "failed"
        ig["error"] = str(e)
        print(f"インスタへの投稿が失敗（スレッズは投稿済み）: {e}")


def update_links_page(config: dict) -> Path:
    """投稿済みの下書きから、プロフィール用のリンク集ページを作り直す"""
    drafts = sorted(list_drafts("published"), key=lambda d: d.get("published_at", ""), reverse=True)
    base = config.get("threads", {}).get("image_base_url", "")
    title = config.get("instagram", {}).get("links_page_title", "楽天お得情報のリンク集")
    return linkspage.render(drafts, base, title, LINKS_PAGE)


class PublishFailed(RuntimeError):
    """一部の下書きが投稿できなかった（投稿できた分は記録済み）"""


def wait_for_window(config: dict, minutes: int, sleep=time.sleep) -> None:
    """公開時間がもうすぐ始まる下書きがあれば、始まるまで待つ（最大 minutes 分）。
    GitHub の定時実行は遅れがちなので、少し早めに起動して時間ちょうどに出すため"""
    at = now(config)
    starts = []
    for d in list_drafts():
        window = publish_window(config, d)
        if d.get("auto") and window:
            start = at.replace(hour=window[0], minute=0, second=0, microsecond=0)
            if at < start <= at + timedelta(minutes=minutes):
                starts.append(start)
    if starts:
        wait = (min(starts) - at).total_seconds()
        print(f"公開時間まで {wait / 60:.0f} 分待つ")
        sleep(wait)


def publish_auto(config: dict, client: ThreadsClient | None = None, wait_minutes: int = 0,
                 sleep=time.sleep) -> list[dict]:
    """承認不要（または承認済み）の下書きをすべて投稿する。1つ失敗しても残りは投稿し、最後にまとめて失敗を知らせる。
    公開時間（publish_window）が決まっている枠は、その時間の外なら次の実行に回す"""
    done, failed = [], []
    if in_quiet_hours(config):
        print("夜中なので投稿しない（次の実行で出す）")
        return done
    if wait_minutes:
        wait_for_window(config, wait_minutes, sleep)
    for d in list_drafts():
        if not d.get("auto"):
            continue
        if not d.get("media_id") and before_publish_on(d, now(config)):
            print(f"{d['id']} は {d['publish_on']} に出すので、今回は見送る")
            continue
        window = publish_window(config, d)
        if not d.get("media_id") and not in_window(window, now(config)):
            print(f"{d['id']} は {window[0]}:00〜{window[1]}:00 に出すので、今回は見送る")
            continue
        try:
            done.append(publish(d["id"], config, client))
        except ThreadsError as e:
            print(f"投稿できなかった: {d['id']}: {e}")
            failed.append(d["id"])
    if failed:
        raise PublishFailed(f"{len(done)} 件投稿、{len(failed)} 件失敗: {', '.join(failed)}")
    return done


# ---------- 分析 ----------
def collect_insights(config: dict, client: ThreadsClient | None = None, report_dir: Path | None = None) -> Path:
    """投稿ごとの数字を集めて、週次レポート（Markdown）を書く"""
    client = client or make_client(config)
    history = read_jsonl(HISTORY)[-100:]
    metrics = json.loads(INSIGHTS.read_text(encoding="utf-8")) if INSIGHTS.exists() else {}
    for h in history:
        if h.get("media_id"):
            metrics[h["media_id"]] = client.insights(h["media_id"])
    INSIGHTS.parent.mkdir(parents=True, exist_ok=True)
    INSIGHTS.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    # フォロワー数を日ごとに残す（運営記録で「1週間で何人増えたか」に使う）
    followers = client.followers_count() if hasattr(client, "followers_count") else None
    if followers is not None:
        account = json.loads(ACCOUNT.read_text(encoding="utf-8")) if ACCOUNT.exists() else {}
        account[now(config).date().isoformat()] = followers
        ACCOUNT.write_text(json.dumps(account, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")

    lines = [f"# 週次レポート {now(config):%Y-%m-%d}", "", "## 種類・時間帯ごとの平均", "",
             "| 枠 | 種類 | 画像 | 投稿数 | 表示 | いいね | リプ |", "|---|---|---|---|---|---|---|"]
    groups: dict[tuple, list[dict]] = {}
    for h in history:
        m = metrics.get(h.get("media_id") or "")
        if m:
            groups.setdefault((h["slot"], h["kind"], h.get("variant") or "-"), []).append(m)
    label = {"image": "あり", "text": "なし", "-": "-"}
    for (slot, kind, variant), ms in sorted(groups.items()):
        avg = lambda k: sum(m.get(k, 0) for m in ms) / len(ms)  # noqa: E731
        lines.append(f"| {slot} | {kind} | {label.get(variant, variant)} | {len(ms)} | {avg('views'):.0f} | "
                     f"{avg('likes'):.1f} | {avg('replies'):.1f} |")
    top = sorted((h for h in history if h.get("media_id") in metrics),
                 key=lambda h: metrics[h["media_id"]].get("likes", 0), reverse=True)[:5]
    lines += ["", "## いいねが多かった投稿 TOP5", ""]
    for h in top:
        m = metrics[h["media_id"]]
        first = writer.strip_pr(h["text"]).splitlines()[0]
        lines.append(f"- いいね{m.get('likes', 0)} / 表示{m.get('views', 0)}（{h['kind']}）: {first}")
    out_dir = report_dir or ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"weekly-{now(config):%Y%m%d}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
