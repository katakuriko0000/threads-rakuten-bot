"""投稿のネタ（イベント日程・商品・問いかけ）を集める"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from .config import CONTENT_DIR, load_yaml


@dataclass
class Event:
    name: str
    start: datetime
    end: datetime
    confirmed: bool
    link: str = ""
    points: list[str] = field(default_factory=list)

    def status(self, at: datetime) -> str:
        """開催前 / 開催中 / 終了 を返す"""
        if at < self.start:
            return "upcoming"
        if at <= self.end:
            return "ongoing"
        return "ended"


def _parse_dt(value, zone: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.strptime(str(value).strip(), "%Y-%m-%d %H:%M")
    return dt if dt.tzinfo else dt.replace(tzinfo=zone)


def load_events(zone: ZoneInfo, path=None) -> list[Event]:
    data = load_yaml(path or CONTENT_DIR / "events.yaml")
    events = []
    for e in data.get("events", []):
        events.append(
            Event(
                name=e["name"],
                start=_parse_dt(e["start"], zone),
                end=_parse_dt(e["end"], zone),
                confirmed=bool(e.get("confirmed", False)),
                link=e.get("link") or "",
                points=list(e.get("points") or []),
            )
        )
    return events


def pick_events(events: list[Event], at: datetime, days_ahead: int = 21) -> list[Event]:
    """開催中と、days_ahead 日以内に始まるイベントを開始順に返す"""
    limit = at + timedelta(days=days_ahead)
    picked = [e for e in events if e.status(at) != "ended" and e.start <= limit]
    return sorted(picked, key=lambda e: e.start)


def load_products(path=None) -> list[dict]:
    data = load_yaml(path or CONTENT_DIR / "products.yaml")
    return [p for p in (data.get("products") or []) if p.get("name") and p.get("affiliate_url")]


def load_travel_deals(zone: ZoneInfo, at: datetime, path=None) -> list[dict]:
    """楽天トラベルのネタのうち、期限が切れていないものを返す"""
    deals = []
    for d in load_yaml(path or CONTENT_DIR / "travel.yaml").get("deals") or []:
        if not (d.get("title") and d.get("link")):
            continue
        if d.get("valid_until") and _parse_dt(d["valid_until"], zone) < at:
            continue
        deals.append(d)
    return deals


def load_tips(zone: ZoneInfo, at: datetime, path=None) -> list[dict]:
    """お得ワザのうち、期限が切れていないものを返す"""
    tips = []
    for t in load_yaml(path or CONTENT_DIR / "tips.yaml").get("tips") or []:
        if not t.get("card"):
            continue
        if t.get("valid_until") and _parse_dt(t["valid_until"], zone) < at:
            continue
        tips.append(t)
    return tips


def load_seasons(zone: ZoneInfo, at: datetime | None = None, path=None) -> list[dict]:
    """季節ネタ（content/seasons.yaml）を返す。at を渡すと、その時期に当てはまるものだけ"""
    p = path or CONTENT_DIR / "seasons.yaml"
    if not p.exists():
        return []
    out = []
    for s in load_yaml(p).get("seasons") or []:
        if at is None or _parse_dt(s["from"], zone) <= at <= _parse_dt(s["to"], zone):
            out.append(s)
    return out


def seasonal_pool(products: list[dict], zone: ZoneInfo, at: datetime, rng=random) -> tuple[list[dict], dict | None]:
    """季節に合わせて商品の候補を絞る。

    - seasons.yaml に載っているカテゴリは、その季節の期間中しか使わない
    - 期間中の季節があれば、7割の確率でその季節のカテゴリから選ぶ（上に書いた季節ほど優先）
    戻り値: (候補の商品, 使った季節 or None)
    """
    all_seasonal = {c for s in load_seasons(zone) for c in s.get("categories", [])}
    active = load_seasons(zone, at)
    active_cats = {c for s in active for c in s.get("categories", [])}
    usable = [p for p in products if p.get("category") not in all_seasonal or p.get("category") in active_cats]
    if active and rng.random() < 0.7:
        for s in active:
            in_season = [p for p in usable if p.get("category") in s.get("categories", [])]
            if len(in_season) >= 2:
                return in_season, s
    return usable, None


def load_topics(path=None) -> list[str]:
    return list(load_yaml(path or CONTENT_DIR / "topics.yaml").get("topics") or [])


def pick_products(products: list[dict], used_urls: set[str], n: int = 3, rng=random) -> list[dict]:
    """同じカテゴリの商品を最大 n 件選ぶ（比べやすくするため）。

    最近使っていない商品が多いカテゴリを優先する。
    """
    by_cat: dict[str, list[dict]] = {}
    for p in products:
        by_cat.setdefault(p.get("category") or "その他", []).append(p)
    fresh_count = {c: sum(p["affiliate_url"] not in used_urls for p in ps) for c, ps in by_cat.items()}
    best = max(fresh_count.values())
    category = rng.choice(sorted(c for c, k in fresh_count.items() if k == best))
    pool = by_cat[category]
    fresh = [p for p in pool if p["affiliate_url"] not in used_urls]
    used = [p for p in pool if p["affiliate_url"] in used_urls]
    # 最近使っていないものから先に入れ、足りなければ使ったもので埋める
    picked = rng.sample(fresh, min(n, len(fresh)))
    picked += rng.sample(used, min(n - len(picked), len(used)))
    return picked


def rakuten_search(cfg: dict, keyword: str, app_id: str, access_key: str, affiliate_id: str) -> list[dict]:
    """楽天市場 商品検索API で商品を取得し、products.yaml と同じ形に変換する。

    注意: 2026年の移行後の仕様は、楽天の管理画面とドキュメントが止まっていて公式に確認できていない。
    キーを取得したら `python -m bot check-rakuten` で実際の応答を確かめてから使う。
    """
    params = {
        "applicationId": app_id,
        "accessKey": access_key,
        "affiliateId": affiliate_id,
        "keyword": keyword,
        "format": "json",
        "formatVersion": 2,
        "hits": 10,
        "sort": "-reviewCount",
    }
    r = requests.get(cfg["search_endpoint"], params=params, timeout=30)
    r.raise_for_status()
    items = r.json().get("Items", [])
    out = []
    for it in items:
        item = it.get("Item", it)  # formatVersion=1 の入れ子にも対応
        if int(item.get("reviewCount") or 0) < int(cfg.get("min_review_count", 0)):
            continue
        url = item.get("affiliateUrl") or item.get("itemUrl")
        if not url:
            continue
        out.append(
            {
                "name": item.get("itemName", "")[:60],
                "category": keyword,
                "price": item.get("itemPrice"),
                "point_rate": item.get("pointRate"),
                "review_count": item.get("reviewCount"),
                "review_average": item.get("reviewAverage"),
                "affiliate_url": url,
            }
        )
    return out
