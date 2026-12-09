"""ボットの主要な動きのテスト（ネットワークには出ない）"""
import json
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from bot import instagram, linkspage, pipeline, sources, writer
from bot.config import load_config
from bot.threads import ThreadsClient, ThreadsError

JST = ZoneInfo("Asia/Tokyo")


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """下書き・画像・記録の保存先を一時フォルダに差し替える"""
    monkeypatch.setattr(pipeline, "DRAFTS_DIR", tmp_path / "drafts")
    monkeypatch.setattr(pipeline, "PUBLIC_DIR", tmp_path / "public")
    monkeypatch.setattr(pipeline, "HISTORY", tmp_path / "data" / "history.jsonl")
    monkeypatch.setattr(pipeline, "INSIGHTS", tmp_path / "data" / "insights.json")
    monkeypatch.setattr(pipeline, "LINKS_PAGE", tmp_path / "docs" / "index.html")
    monkeypatch.setattr(pipeline, "ACCOUNT", tmp_path / "data" / "account.json")
    monkeypatch.setattr(pipeline, "PROGRESS_FILE", tmp_path / "progress.yaml")
    return tmp_path


@pytest.fixture(autouse=True)
def daytime(monkeypatch):
    """いつテストを動かしても「夜中は公開しない」「夜は20時台」に引っかからないよう、今の時刻を 20:30 にしておく"""
    monkeypatch.setattr(pipeline, "now", lambda config: datetime(2026, 12, 8, 20, 30, tzinfo=JST))


# ---------- 投稿文のチェック ----------
def test_check_text_ok():
    rules = load_config()["rules"]
    assert writer.check_text("え、まだエントリーしてない？\n\nみんなは何買う？", rules) == []


@pytest.mark.parametrize("text,keyword", [
    ("このお米、実際に使ってよかった", "実際に使って"),
    ("詳しくは https://a.r10.to/abc", "URL"),
    ("あ" * 451, "文字を超えている"),
])
def test_check_text_ng(text, keyword):
    problems = writer.check_text(text, load_config()["rules"])
    assert any(keyword in p for p in problems)


def test_pr_label():
    # 1行目は読者の手を止める一言に使うので、広告の表示は最後の行に置く
    labeled = writer.add_pr_label("え、これ知ってた？\nみんなは何買う？")
    assert labeled.splitlines()[0] == "え、これ知ってた？"
    assert labeled.splitlines()[-1] == writer.PR_LABEL
    assert writer.add_pr_label(labeled).count("【PR】") == 1  # 二重に付けない
    assert writer.strip_pr(labeled) == "え、これ知ってた？\nみんなは何買う？"
    assert writer.strip_pr("【PR】\n本文") == "本文"  # 先頭に付けていた昔の形も取り除ける


# ---------- ネタ選び ----------
def test_pick_events_skips_ended_and_far_future():
    at = datetime(2026, 12, 3, 9, 0, tzinfo=JST)
    events = sources.load_events(JST)
    picked = [e.name for e in sources.pick_events(events, at)]
    assert picked[0] == "楽天ふるさと納税 今年分の締切"  # 開始が早い順
    assert "楽天スーパーSALE" in picked
    later = datetime(2027, 1, 5, tzinfo=JST)
    assert sources.pick_events(events, later) == []


def test_unit_price():
    assert pipeline.unit_price(8800, "5kg") == "1kgあたり約1,760円"
    assert pipeline.unit_price(8800, None) is None


def test_pick_products_prefers_unused():
    products = [{"name": str(i), "affiliate_url": f"u{i}"} for i in range(5)]
    picked = sources.pick_products(products, {"u0", "u1"}, n=3, rng=random.Random(1))
    assert {p["affiliate_url"] for p in picked} == {"u2", "u3", "u4"}


def test_pick_products_keeps_one_category():
    products = sources.load_products()
    for seed in range(10):
        picked = sources.pick_products(products, set(), n=3, rng=random.Random(seed))
        assert len({p["category"] for p in picked}) == 1


def test_registered_products_have_valid_links():
    for p in sources.load_products():
        assert p["affiliate_url"].startswith("https://a.r10.to/")
        assert p.get("category") and p.get("checked_at")


# ---------- 下書き作成 ----------
def test_prepare_info_makes_card_and_link_reply(sandbox):
    config = load_config()
    config["slots"]["morning"]["links"] = True  # リンクを付ける設定にしたとき
    at = datetime(2026, 12, 4, 7, 30, tzinfo=JST)  # 年の338日目（偶数）→ 画像ありの日
    d = pipeline.prepare("morning", config, offline=True, at=at)
    assert d["kind"] == "info" and d["auto"] is True and d["variant"] == "image"
    img = Image.open(sandbox / "public" / d["image"])
    assert img.size == (1080, 1350)
    # リンクのあるイベントはリプ欄に付き、本文には【PR】が付く
    assert d["text"].endswith(writer.PR_LABEL)
    assert "https://a.r10.to/hPQTOp" in d["replies"][0]


def test_prepare_info_without_links_has_no_pr(sandbox, monkeypatch):
    events = sources.load_events(JST)
    for e in events:
        e.link = ""
    monkeypatch.setattr(sources, "load_events", lambda zone: events)
    d = pipeline.prepare("morning", load_config(), offline=True, at=datetime(2026, 12, 3, 7, 30, tzinfo=JST))
    assert d["replies"] == [] and not d["text"].endswith(writer.PR_LABEL)


def test_prepare_roundup_needs_approval_and_has_links(sandbox, monkeypatch):
    products = [{"name": f"商品{i}", "price": 1000 * (i + 1), "unit": "2kg",
                 "affiliate_url": f"https://a.r10.to/x{i}"} for i in range(4)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    d = pipeline.prepare("night", load_config(), offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    assert d["auto"] is False
    assert d["text"].endswith(writer.PR_LABEL)
    assert len(d["link_urls"]) == 3
    assert "https://a.r10.to" not in d["text"]


def _furusato(n):
    return [{"name": f"返礼品{i}", "price": 9000, "category": "ふるさと納税", "affiliate_url": f"https://a.r10.to/f{i}"}
            for i in range(n)]


def test_roundup_labels_donation_for_furusato_subcategories(sandbox, monkeypatch):
    # 「ふるさと納税でお米」なども、価格ではなく寄付額として出す
    rice = [{"name": f"お米{i}", "price": 6000, "price_from": True, "category": "ふるさと納税でお米",
             "affiliate_url": f"https://a.r10.to/r{i}"} for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: rice)
    facts, rows, _ = pipeline.build_roundup(load_config(), datetime(2026, 12, 7, 22, tzinfo=JST))
    assert all(p["価格"] == "寄付 6,000円〜" for p in facts["products"])
    assert "寄付額は" in facts["_card"]["subtitle"]


def test_roundup_does_not_repeat_recent_products(sandbox, monkeypatch):
    # 12/5 に投稿した3品は、12/7 の夜には出さない（実際に同じ3品が続いた）
    monkeypatch.setattr(sources, "load_products", lambda: _furusato(6))
    pipeline.append_jsonl(pipeline.HISTORY, {"id": "old", "link_urls": [f"https://a.r10.to/f{i}" for i in range(3)],
                                             "published_at": "2026-12-05T22:00:00+09:00"})
    d = pipeline.prepare("night", load_config(), offline=True, at=datetime(2026, 12, 7, 22, tzinfo=JST))
    assert set(d["link_urls"]) == {f"https://a.r10.to/f{i}" for i in range(3, 6)}


def test_roundup_skips_when_only_recent_products_are_left(sandbox, monkeypatch):
    monkeypatch.setattr(sources, "load_products", lambda: _furusato(4))
    pipeline.append_jsonl(pipeline.HISTORY, {"id": "old", "link_urls": [f"https://a.r10.to/f{i}" for i in range(3)],
                                             "published_at": "2026-12-05T22:00:00+09:00"})
    with pytest.raises(LookupError, match="投稿していない商品が足りない"):
        pipeline.prepare("night", load_config(), offline=True, at=datetime(2026, 12, 7, 22, tzinfo=JST))
    # 1週間たてば、また使える
    d = pipeline.prepare("night", load_config(), offline=True, at=datetime(2026, 12, 13, 22, tzinfo=JST))
    assert len(d["link_urls"]) >= 2


def test_broken_published_at_does_not_crash(sandbox):
    # 実際の記録に「2026-12-03T22:0x+09:00（approve #5。…）」という崩れた時刻がある
    pipeline.append_jsonl(pipeline.HISTORY, {"id": "a", "link_urls": ["u-broken"],
                                             "published_at": "2026-12-03T22:0x+09:00（メモ）"})
    pipeline.append_jsonl(pipeline.HISTORY, {"id": "b", "link_urls": ["u-garbage"], "published_at": "不明"})
    assert pipeline.recently_used_urls(datetime(2026, 12, 8, 22, tzinfo=JST), 7) == {"u-broken", "u-garbage"}
    assert pipeline.recently_used_urls(datetime(2026, 12, 20, 22, tzinfo=JST), 7) == {"u-garbage"}


def test_roundup_avoids_products_in_pending_drafts(sandbox, monkeypatch):
    # 承認待ちの夜の下書きがあるうちに次の夜の下書きができても、同じ商品にしない
    monkeypatch.setattr(sources, "load_products", lambda: _furusato(6))
    config = load_config()
    first = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 6, 22, tzinfo=JST))
    second = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 7, 22, tzinfo=JST))
    assert not set(first["link_urls"]) & set(second["link_urls"])


def test_prepare_roundup_without_products_is_skipped(sandbox, monkeypatch):
    monkeypatch.setattr(sources, "load_products", lambda: [])
    with pytest.raises(LookupError):
        pipeline.prepare("night", load_config(), offline=True)


def test_info_card_puts_urgent_event_first():
    at = datetime(2026, 12, 3, 7, 30, tzinfo=JST)
    events = sources.pick_events(sources.load_events(JST), at)
    card = pipeline.info_card(events, at, has_links=True)
    # 翌日始まるスーパーSALE が、開催中のふるさと納税より先に来る
    assert [e["name"] for e in card["events"]][:2] == ["楽天スーパーSALE", "楽天ふるさと納税 今年分の締切"]
    assert card["events"][-1]["status"] == "予想"
    assert card["events"][1]["period"].endswith("まで")  # 開催中は「◯まで」


def test_info_card_ending_soon_is_first():
    at = datetime(2026, 12, 10, 12, 0, tzinfo=JST)  # スーパーSALE 終了まで約14時間
    events = sources.pick_events(sources.load_events(JST), at)
    card = pipeline.info_card(events, at, has_links=True)
    assert card["events"][0] == {**card["events"][0], "name": "楽天スーパーSALE", "status": "まもなく終了"}


# ---------- お得ワザ・季節ネタ ----------
def test_tips_expire_after_sale():
    during = [t["title"] for t in sources.load_tips(JST, datetime(2026, 12, 5, tzinfo=JST))]
    after = [t["title"] for t in sources.load_tips(JST, datetime(2026, 12, 12, tzinfo=JST))]
    assert len(during) == 5
    assert after == ["ふるさと納税はポイント対象外", "5と0のつく日"]  # 期限なしのものだけ残る


def test_noon_is_question_every_day(sandbox):
    config = load_config()
    kinds = {pipeline.prepare("noon", config, offline=True, at=datetime(2026, 12, d, 12, 23, tzinfo=JST))["kind"]
             for d in (4, 5, 6)}
    assert kinds == {"question"}


def test_tips_draft_needs_approval_and_has_card(sandbox):
    config = load_config()
    draft = pipeline.prepare("tips", config, offline=True, at=datetime(2026, 12, 5, 12, 23, tzinfo=JST))
    assert draft["kind"] == "tips"
    assert draft["auto"] is False  # お得ワザは承認制
    assert (sandbox / "public" / draft["image"]).exists()


def test_question_stays_auto(sandbox):
    config = load_config()
    draft = pipeline.prepare("noon", config, offline=True, at=datetime(2026, 12, 5, 12, 23, tzinfo=JST))
    assert draft["kind"] == "question"
    assert draft["auto"] is True and draft["image"] is None


def test_bullets_in_body_are_rejected():
    rules = load_config()["rules"]
    for text in ("チェックはこの3つ\n・エントリー\n・クーポン", "どれ派？\n①5kg\n②10kg", "手順\n1. エントリー"):
        assert any("箇条書き" in p for p in writer.check_text(text, rules)), text
    # 日程を1行ずつ並べる文字だけの投稿は箇条書きではない
    ok = "楽天のイベント、メモしておいた📝\n\n12/4(木)20:00〜12/11(木)1:59　楽天スーパーSALE（開催中）\n\nどれで買う予定？"
    assert not any("箇条書き" in p for p in writer.check_text(ok, rules, "info_text"))


def test_out_of_season_category_is_excluded():
    products = sources.load_products()
    pool, season = sources.seasonal_pool(products, JST, datetime(2027, 1, 10, tzinfo=JST), rng=random.Random(0))
    cats = {p["category"] for p in pool}
    assert season is None
    assert not cats & {"年越しそば", "大掃除", "ふるさと納税"}  # 季節が終わったカテゴリは出ない
    assert {"お米", "トイレットペーパー"} <= cats


def test_in_season_category_is_preferred():
    products = sources.load_products()
    at = datetime(2026, 12, 20, tzinfo=JST)

    class Always:  # 7割の抽選を必ず当てる
        def random(self):
            return 0.0

    pool, season = sources.seasonal_pool(products, JST, at, rng=Always())
    assert season["name"] == "年越し・お正月"
    assert {p["category"] for p in pool} == {"年越しそば", "おせち"}


# ---------- 楽天トラベル ----------
def test_travel_deals_skip_expired():
    at = datetime(2026, 12, 29, 12, 0, tzinfo=JST)  # スーパーSALE 終了後
    titles = [d["title"] for d in sources.load_travel_deals(JST, at)]
    assert titles == ["ふるさと納税で旅行クーポン", "冬旅しまね宿泊キャンペーン", "ゆるり平日、周遊えひめ割"]


def test_travel_deals_have_links_and_conditions():
    deals = sources.load_travel_deals(JST, datetime(2026, 12, 3, 19, tzinfo=JST))
    assert len(deals) == 9
    for d in deals:
        assert d["link"].startswith("https://a.r10.to/")
        assert d.get("conditions") and d.get("checked_at")


@pytest.mark.parametrize("text,ok", [
    ("71%OFFで6,900円〜！\n2名1室利用時の1人あたり・食事なし、日程で変わるよ", True),
    ("71%OFFで6,900円〜！", False),               # 条件なしの料金は規約違反
    ("最大35%OFFのクーポン、エントリーしてね", True),  # 料金を書いていなければ OK
    ("ここ泊まったけど最高", False),
])
def test_check_travel_text(text, ok):
    assert (writer.check_travel_text(text) == []) is ok


def test_travel_cards_render_and_keep_conditions(tmp_path):
    """全ネタの画像カードが作れて、料金を出すカードには人数と日程の条件がある"""
    from bot import cards
    for i, d in enumerate(sources.load_travel_deals(JST, datetime(2026, 12, 3, 19, tzinfo=JST))):
        c = d["card"]
        out = cards.render_travel_card(c, "※テスト", tmp_path / f"{i}.png")
        assert Image.open(out).size == (1080, 1350)
        if "円" in c.get("price", ""):
            assert writer.check_travel_text(c["price"] + c.get("price_label", "") + c["price_note"]) == []


def test_ai_prompt_hides_internal_fields():
    prompt = writer.build_user_prompt("travel", {"title": "x", "_card": {"secret": 1}}, [], [])
    assert "_card" not in prompt and "secret" not in prompt


def test_prepare_travel_draft(sandbox):
    d = pipeline.prepare("travel", load_config(), offline=True, at=datetime(2026, 12, 3, 19, tzinfo=JST))
    assert d["kind"] == "travel" and d["auto"] is False
    assert d["text"].endswith(writer.PR_LABEL)
    assert d["link_urls"][0].startswith("https://a.r10.to/")
    assert "日程・人数" in d["replies"][0]
    assert (sandbox / "public" / d["image"]).exists()


# ---------- スレッズ投稿（偽のサーバーで確認） ----------
class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.text = data, status, json.dumps(data)

    def json(self):
        return self._data


class FakeSession:
    def __init__(self):
        self.calls = []
        self.n = 0

    def request(self, method, url, params, timeout):
        self.calls.append((method, url, dict(params)))
        if url.endswith("/threads"):
            self.n += 1
            return FakeResponse({"id": f"c{self.n}"})
        if url.endswith("/threads_publish"):
            return FakeResponse({"id": f"m-{params['creation_id']}"})
        if "fields" in params:
            return FakeResponse({"status": "FINISHED"})
        return FakeResponse({"error": {"message": "unknown"}}, 400)


def test_publish_posts_main_then_link_reply(sandbox, monkeypatch):
    products = [{"name": f"商品{i}", "price": 1000, "affiliate_url": f"https://a.r10.to/x{i}"} for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    config = load_config()
    config["threads"]["image_base_url"] = "https://example.com/public"
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))

    fake = FakeSession()
    client = ThreadsClient("TOKEN", session=fake, sleep=lambda s: None)
    done = pipeline.publish(d["id"], config, client)

    creates = [c for c in fake.calls if c[1].endswith("/threads")]
    assert creates[0][2]["media_type"] == "IMAGE"
    assert creates[0][2]["image_url"] == f"https://example.com/public/{d['image']}"
    assert creates[1][2]["reply_to_id"] == done["media_id"]  # リンクはリプ欄
    assert "a.r10.to" in creates[1][2]["text"]
    assert pipeline.read_jsonl(pipeline.HISTORY)[0]["media_id"] == done["media_id"]
    with pytest.raises(ValueError):  # 二重投稿しない
        pipeline.publish(d["id"], config, client)


MEDIA_NOT_FOUND = {"error": {"message": "The requested resource does not exist", "type": "OAuthException",
                             "code": 24, "error_subcode": 4279009, "error_user_title": "Media Not Found"}}


class FlakyPublishSession(FakeSession):
    """公開を最初の何回か「Media Not Found」で断る（12/5 昼に実際に起きた失敗）"""

    def __init__(self, fail_times=1):
        super().__init__()
        self.fail_left = fail_times

    def request(self, method, url, params, timeout):
        if url.endswith("/threads_publish") and self.fail_left > 0:
            self.calls.append((method, url, dict(params)))
            self.fail_left -= 1
            return FakeResponse(MEDIA_NOT_FOUND, 400)
        return super().request(method, url, params, timeout)


def test_publish_retries_when_media_not_found():
    waits = []
    client = ThreadsClient("T", session=FlakyPublishSession(fail_times=2), sleep=waits.append)
    assert client.post_text("こんにちは") == "m-c1"
    assert waits[-2:] == [10, 20]  # 10秒、20秒と待ってやり直した


def test_publish_gives_up_after_retries():
    client = ThreadsClient("T", session=FlakyPublishSession(fail_times=9), sleep=lambda s: None)
    with pytest.raises(ThreadsError, match="Media Not Found"):
        client.post_text("こんにちは")


def test_other_publish_errors_are_not_retried():
    class Bad(FakeSession):
        def request(self, method, url, params, timeout):
            if url.endswith("/threads_publish"):
                return FakeResponse({"error": {"message": "Invalid OAuth access token"}}, 401)
            return super().request(method, url, params, timeout)

    waits = []
    with pytest.raises(ThreadsError, match="Invalid OAuth"):
        ThreadsClient("T", session=Bad(), sleep=waits.append).post_text("hi")
    assert 10 not in waits


def _two_auto_drafts(config):
    a = pipeline.prepare("noon", config, offline=True, at=datetime(2026, 12, 5, 12, 23, tzinfo=JST))
    b = pipeline.prepare("noon", config, offline=True, at=datetime(2026, 12, 6, 12, 23, tzinfo=JST))
    return a, b


def test_publish_auto_continues_after_a_failure(sandbox):
    config = load_config()
    a, b = _two_auto_drafts(config)

    class FailFirstDraft(FakeSession):
        def request(self, method, url, params, timeout):
            if url.endswith("/threads") and params.get("text") == a["text"]:
                return FakeResponse({"error": {"message": "temporary"}}, 500)
            return super().request(method, url, params, timeout)

    with pytest.raises(pipeline.PublishFailed, match="1 件投稿、1 件失敗"):
        pipeline.publish_auto(config, ThreadsClient("T", session=FailFirstDraft(), sleep=lambda s: None))
    status = lambda d: json.loads((pipeline.DRAFTS_DIR / f"{d['id']}.json").read_text(encoding="utf-8"))["status"]
    assert status(a) == "pending" and status(b) == "published"  # 1つ目が失敗しても2つ目は投稿された


def test_failed_reply_does_not_repost_main(sandbox, monkeypatch):
    products = [{"name": f"商品{i}", "price": 1000, "affiliate_url": f"https://a.r10.to/x{i}"} for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    config = load_config()
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))

    class ReplyFails(FakeSession):
        def request(self, method, url, params, timeout):
            if url.endswith("/threads") and params.get("reply_to_id"):
                return FakeResponse({"error": {"message": "temporary"}}, 500)
            return super().request(method, url, params, timeout)

    with pytest.raises(ThreadsError):
        pipeline.publish(d["id"], config, ThreadsClient("T", session=ReplyFails(), sleep=lambda s: None))
    saved = json.loads((pipeline.DRAFTS_DIR / f"{d['id']}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "pending" and saved["media_id"]  # 本体は投稿済みとして残る

    fake = FakeSession()
    done = pipeline.publish(d["id"], config, ThreadsClient("T", session=fake, sleep=lambda s: None))
    creates = [c for c in fake.calls if c[1].endswith("/threads")]
    assert len(creates) == 1 and creates[0][2]["reply_to_id"] == saved["media_id"]  # 本体は出し直さない
    assert done["status"] == "published" and len(done["reply_ids"]) == 1


def test_empty_user_id_falls_back_to_me(monkeypatch):
    # GitHub Actions は未登録の Secret を空文字で渡す
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "x")
    monkeypatch.setenv("THREADS_USER_ID", "")
    assert pipeline.make_client(load_config()).user_id == "me"


def test_threads_error_is_raised():
    class Bad(FakeSession):
        def request(self, method, url, params, timeout):
            return FakeResponse({"error": {"message": "Invalid OAuth access token"}}, 401)

    with pytest.raises(ThreadsError, match="Invalid OAuth"):
        ThreadsClient("x", session=Bad()).post_text("hi")


# ---------- インスタ ----------
class FakeIgSession:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def request(self, method, url, params, timeout):
        self.calls.append((method, url, dict(params)))
        if self.fail:
            return FakeResponse({"error": {"message": "Application request limit reached", "code": 4}}, 400)
        if url.endswith("/media"):
            return FakeResponse({"id": "igc1"})
        if url.endswith("/media_publish"):
            return FakeResponse({"id": f"igm-{params['creation_id']}"})
        if params.get("fields") == "status_code":
            return FakeResponse({"status_code": "FINISHED"})
        return FakeResponse({"error": {"message": "unknown"}}, 400)


def test_instagram_caption():
    text = "【PR】\nお米まとめ\nリンクはリプ欄から https://a.r10.to/x"
    cap = instagram.make_caption(text, True, ["楽天", "#お得"])
    assert cap.startswith("【PR】") and cap.count("【PR】") == 1
    assert "リプ欄" not in cap and "プロフィールのリンク集から" in cap
    assert "https://" not in cap  # インスタではリンクを押せないので消す
    assert cap.endswith("#楽天 #お得")
    assert instagram.make_caption("問いかけ", False, []) == "問いかけ"


def _roundup_config(monkeypatch):
    products = [{"name": f"商品{i}", "price": 1000, "affiliate_url": f"https://a.r10.to/x{i}"} for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    config = load_config()
    config["threads"]["image_base_url"] = "https://example.com/public"
    config["instagram"]["enabled"] = True
    return config


def test_prepare_makes_instagram_jpeg(sandbox, monkeypatch):
    config = _roundup_config(monkeypatch)
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    ig = d["instagram"]
    assert ig["image"].endswith(".jpg") and ig["status"] == "pending"
    with Image.open(sandbox / "public" / ig["image"]) as im:
        assert im.format == "JPEG" and im.size == (1080, 1350)  # 4:5 はインスタの範囲内
    assert "#楽天" in ig["caption"] and "【PR】" in ig["caption"]


def test_question_has_no_instagram(sandbox, monkeypatch):
    config = load_config()
    config["instagram"]["enabled"] = True
    d = pipeline.prepare("noon", config, offline=True, at=datetime(2026, 12, 4, 12, tzinfo=JST))
    if d["kind"] == "question":
        assert "instagram" not in d


def test_instagram_disabled_by_default(sandbox, monkeypatch):
    config = _roundup_config(monkeypatch)
    config["instagram"]["enabled"] = False
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    assert "instagram" not in d


def test_publish_also_posts_to_instagram_and_links_page(sandbox, monkeypatch):
    config = _roundup_config(monkeypatch)
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    ig_fake = FakeIgSession()
    ig_client = instagram.InstagramClient("IGTOKEN", session=ig_fake, sleep=lambda s: None)
    done = pipeline.publish(d["id"], config, ThreadsClient("T", session=FakeSession(), sleep=lambda s: None), ig_client)

    create = [c for c in ig_fake.calls if c[1].endswith("/media")][0]
    assert create[2]["image_url"] == f"https://example.com/public/{d['instagram']['image']}"
    assert done["instagram"]["status"] == "published" and done["instagram"]["media_id"] == "igm-igc1"
    page = (sandbox / "docs" / "index.html").read_text(encoding="utf-8")
    assert "https://a.r10.to/x0" in page and "【PR】" in page and 'rel="sponsored' in page


def test_instagram_failure_keeps_threads_record(sandbox, monkeypatch):
    config = _roundup_config(monkeypatch)
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    ig_client = instagram.InstagramClient("IGTOKEN", session=FakeIgSession(fail=True), sleep=lambda s: None)
    done = pipeline.publish(d["id"], config, ThreadsClient("T", session=FakeSession(), sleep=lambda s: None), ig_client)
    assert done["status"] == "published" and done["instagram"]["status"] == "failed"
    assert "request limit" in done["instagram"]["error"]
    assert pipeline.read_jsonl(pipeline.HISTORY)[0]["media_id"] == done["media_id"]


def test_instagram_skipped_without_token(sandbox, monkeypatch):
    monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN", raising=False)
    config = _roundup_config(monkeypatch)
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    done = pipeline.publish(d["id"], config, ThreadsClient("T", session=FakeSession(), sleep=lambda s: None))
    assert done["instagram"]["status"] == "skipped"


def test_extract_links():
    replies = ["▼楽天スーパーSALE\nhttps://a.r10.to/a\n\n▼ふるさと納税\nhttps://a.r10.to/b\n\n※楽天アフィリエイトのリンクです",
               "①お米 5kg\nhttps://a.r10.to/c"]
    assert linkspage.extract_links(replies) == [
        ("楽天スーパーSALE", "https://a.r10.to/a"), ("ふるさと納税", "https://a.r10.to/b"), ("①お米 5kg", "https://a.r10.to/c")]


# ---------- 明細・メモ風の画像と短い本文 ----------
def test_morning_text_only_day_lists_events(sandbox):
    """奇数日は画像なしで、日程を1行ずつ並べた文字だけの投稿になる"""
    d = pipeline.prepare("morning", load_config(), offline=True, at=datetime(2026, 12, 3, 7, 30, tzinfo=JST))
    assert d["variant"] == "text" and d["image"] is None
    assert "楽天スーパーSALE" in d["text"] and "（予想）" in d["text"]
    assert not d["replies"] and "【PR】" not in d["text"]  # 朝はリンクなし


def test_variant_is_recorded_in_history(sandbox, monkeypatch):
    config = load_config()
    d = pipeline.prepare("morning", config, offline=True, at=datetime(2026, 12, 3, 7, 30, tzinfo=JST))
    pipeline.publish(d["id"], config, ThreadsClient("T", session=FakeSession(), sleep=lambda s: None))
    assert pipeline.read_jsonl(pipeline.HISTORY)[0]["variant"] == "text"


def test_body_length_rule():
    rules = load_config()["rules"]
    head = "え、これ知ってた？\n"  # 1行目は短い一言（1行目の長さは別のテストで見る）
    assert writer.check_text("【PR】\n" + head + "あ" * 130, rules, "roundup") == []
    assert writer.check_text(head + "あ" * 200, rules, "roundup")  # 長すぎる
    assert writer.check_text(head + "あ" * 300, rules, "info_text") == []  # 日程を並べる投稿は長くてよい
    assert writer.check_text(head + "あ" * 200, rules) == []  # 種類を指定しなければ全体の上限だけ


def test_offline_texts_are_short(sandbox, monkeypatch):
    config = load_config()
    rules = config["rules"]
    for slot, at in (("travel", datetime(2026, 12, 4, 19, tzinfo=JST)), ("night", datetime(2026, 12, 4, 21, tzinfo=JST)),
                     ("tips", datetime(2026, 12, 4, 12, tzinfo=JST)), ("morning", datetime(2026, 12, 4, 7, tzinfo=JST))):
        d = pipeline.prepare(slot, config, offline=True, at=at)
        assert len(writer.strip_pr(d["text"])) <= rules["body_max_chars"], slot


@pytest.mark.parametrize("style", ["memo", "banner"])
def test_card_styles_render(sandbox, style):
    config = load_config()
    config["cards"]["style"] = style
    d = pipeline.prepare("travel", config, offline=True, at=datetime(2026, 12, 4, 19, tzinfo=JST))
    with Image.open(sandbox / "public" / d["image"]) as im:
        assert im.size == (1080, 1350)
        # メモ風は白い背景
        assert (im.convert("RGB").getpixel((5, 5)) == (255, 255, 255)) == (style == "memo")


# ---------- 【PR】を減らす・夜中に出さない・トピックタグ（12/8 の分析から） ----------
def test_morning_has_no_links_and_no_pr(sandbox):
    for day in (3, 4):  # 画像ありの日・文字だけの日の両方
        d = pipeline.prepare("morning", load_config(), offline=True, at=datetime(2026, 12, day, 7, 30, tzinfo=JST))
        assert d["replies"] == [] and d["link_urls"] == []
        assert "【PR】" not in d["text"] and "リプ欄" not in d["text"]


def test_links_off_rejects_text_that_mentions_reply(sandbox, monkeypatch):
    monkeypatch.setattr(writer, "write_offline", lambda kind, facts: {"text": "日程はリプ欄に置いておきます"})
    with pytest.raises(writer.RuleViolation, match="リプ欄"):
        pipeline.prepare("morning", load_config(), offline=True, at=datetime(2026, 12, 4, 7, 30, tzinfo=JST))


def test_pr_posts_are_at_most_two_a_day():
    config = load_config()
    linked = [s for s, c in config["slots"].items() if s != "tips" and c.get("links") is not False and c["type"] != "question"]
    assert sorted(linked) == ["night", "travel"]


def test_topic_tag_is_sent_with_main_post_only(sandbox, monkeypatch):
    products = [{"name": f"商品{i}", "category": "ふるさと納税", "price": 1000, "affiliate_url": f"https://a.r10.to/x{i}"}
                for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    config = load_config()
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    assert d["topic_tag"] == "ふるさと納税"  # カテゴリ別の指定が優先
    fake = FakeSession()
    pipeline.publish(d["id"], config, ThreadsClient("T", session=fake, sleep=lambda s: None))
    creates = [c for c in fake.calls if c[1].endswith("/threads")]
    assert creates[0][2]["topic_tag"] == "ふるさと納税"
    assert "topic_tag" not in creates[1][2]  # リンクのリプには付けない


def test_topic_tag_by_kind_and_cleaning(sandbox):
    d = pipeline.prepare("noon", load_config(), offline=True, at=datetime(2026, 12, 5, 12, 23, tzinfo=JST))
    assert d["topic_tag"] == "楽天"
    assert pipeline.clean_topic_tag("#楽天 お得.&情報") == "楽天お得情報"
    assert pipeline.clean_topic_tag("") is None


def test_quiet_hours():
    config = load_config()
    assert pipeline.in_quiet_hours(config, datetime(2026, 12, 8, 0, 58, tzinfo=JST))
    assert pipeline.in_quiet_hours(config, datetime(2026, 12, 8, 6, 59, tzinfo=JST))
    assert not pipeline.in_quiet_hours(config, datetime(2026, 12, 8, 7, 0, tzinfo=JST))
    assert not pipeline.in_quiet_hours(config, datetime(2026, 12, 8, 23, 59, tzinfo=JST))


def test_approve_at_night_waits_for_morning(sandbox, monkeypatch):
    products = [{"name": f"商品{i}", "price": 1000, "affiliate_url": f"https://a.r10.to/x{i}"} for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    config = load_config()
    config["slots"]["night"].pop("publish_window")  # 公開時間の指定がない枠として確かめる
    d = pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 3, 21, tzinfo=JST))
    assert d["auto"] is False  # 夜は承認制

    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 4, 0, 58, tzinfo=JST))
    fake = FakeSession()
    client = ThreadsClient("T", session=fake, sleep=lambda s: None)
    with pytest.raises(pipeline.QuietHours):
        pipeline.publish(d["id"], config, client)
    assert fake.calls == []  # 夜中は何も出さない
    assert pipeline.publish_auto(config, client) == [] and fake.calls == []

    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 4, 7, 40, tzinfo=JST))
    done = pipeline.publish_auto(config, client)  # 承認済みなので朝の自動投稿で出る
    assert [x["id"] for x in done] == [d["id"]]


def test_topic_tag_error_falls_back_to_no_tag():
    class RejectTag(FakeSession):
        def request(self, method, url, params, timeout):
            if url.endswith("/threads") and params.get("topic_tag"):
                self.calls.append((method, url, dict(params)))
                return FakeResponse({"error": {"message": "Invalid parameter"}}, 400)
            return super().request(method, url, params, timeout)

    fake = RejectTag()
    assert ThreadsClient("T", session=fake, sleep=lambda s: None).post_text("hi", topic_tag="楽天") == "m-c1"
    creates = [c for c in fake.calls if c[1].endswith("/threads")]
    assert creates[0][2]["topic_tag"] == "楽天" and "topic_tag" not in creates[1][2]


# ---------- 夜は 20 時台に出す ----------
def _night_draft(monkeypatch, config):
    products = [{"name": f"商品{i}", "price": 1000, "affiliate_url": f"https://a.r10.to/x{i}"} for i in range(3)]
    monkeypatch.setattr(sources, "load_products", lambda: products)
    return pipeline.prepare("night", config, offline=True, at=datetime(2026, 12, 8, 17, 50, tzinfo=JST))


def _client(fake):
    return ThreadsClient("T", session=fake, sleep=lambda s: None)


def test_night_approved_before_window_is_posted_at_eight(sandbox, monkeypatch):
    config = load_config()
    d = _night_draft(monkeypatch, config)
    fake = FakeSession()
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 8, 18, 30, tzinfo=JST))
    with pytest.raises(pipeline.OutsideWindow):  # 18:30 に承認 → まだ出さない
        pipeline.publish(d["id"], config, _client(fake))
    assert fake.calls == []
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 8, 19, 7, tzinfo=JST))
    assert pipeline.publish_auto(config, _client(fake)) == [] and fake.calls == []  # 旅行の枠の実行では出さない

    clock = [datetime(2026, 12, 8, 19, 52, tzinfo=JST)]
    monkeypatch.setattr(pipeline, "now", lambda c: clock[0])
    waits = []

    def sleep(sec):
        waits.append(sec)
        clock[0] += timedelta(seconds=sec)

    done = pipeline.publish_auto(config, _client(fake), wait_minutes=25, sleep=sleep)
    assert waits == [8 * 60]  # 20:00 まで待った
    assert [x["id"] for x in done] == [d["id"]]
    assert done[0]["published_at"].startswith("2026-12-08T20:00")


def test_night_approved_in_window_posts_now(sandbox, monkeypatch):
    config = load_config()
    d = _night_draft(monkeypatch, config)
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 8, 20, 40, tzinfo=JST))
    assert pipeline.publish(d["id"], config, _client(FakeSession()))["status"] == "published"


def test_night_approved_late_waits_for_next_day(sandbox, monkeypatch):
    config = load_config()
    d = _night_draft(monkeypatch, config)
    fake = FakeSession()
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 8, 21, 30, tzinfo=JST))
    with pytest.raises(pipeline.OutsideWindow):
        pipeline.publish(d["id"], config, _client(fake))
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 9, 7, 40, tzinfo=JST))
    assert pipeline.publish_auto(config, _client(fake)) == []  # 朝の実行では出さない
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 9, 20, 5, tzinfo=JST))
    assert [x["id"] for x in pipeline.publish_auto(config, _client(fake))] == [d["id"]]


def test_wait_is_skipped_when_window_is_far(sandbox, monkeypatch):
    config = load_config()
    d = _night_draft(monkeypatch, config)
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 8, 18, 0, tzinfo=JST))
    with pytest.raises(pipeline.OutsideWindow):
        pipeline.publish(d["id"], config, _client(FakeSession()))
    waits = []
    pipeline.wait_for_window(config, 25, waits.append)
    assert waits == []  # 2時間先なので待たない


# ---------- 週1回の運営記録 ----------
def _history_with_metrics(sandbox, days=(1, 2, 3, 4, 9, 10, 11)):
    """12/14 から見て days 日前の投稿と、その数字を作る"""
    rows, metrics = [], {}
    kinds = ["question", "info", "roundup", "travel"]
    for i, d in enumerate(days):
        mid = f"m{i}"
        k = kinds[i % 4]
        rows.append({"id": f"d{i}", "slot": "x", "kind": k, "text": f"{k}の書き出し{i}\n\n【PR】リプ欄は楽天アフィリエイトのリンクです",
                     "link_urls": ["https://a.r10.to/x"] if k != "question" else [], "media_id": mid,
                     "published_at": (datetime(2026, 12, 14, 9, tzinfo=JST) - timedelta(days=d)).isoformat()})
        metrics[mid] = {"views": 10 * (i + 1) if k == "question" else 3, "likes": 1 if k == "question" else 0,
                        "replies": 1 if k != "question" else 2}
    (sandbox / "data").mkdir(parents=True, exist_ok=True)
    pipeline.HISTORY.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    pipeline.INSIGHTS.write_text(json.dumps(metrics), encoding="utf-8")


def test_progress_facts_use_real_numbers(sandbox):
    _history_with_metrics(sandbox)
    pipeline.ACCOUNT.write_text(json.dumps({"2026-12-07": 3, "2026-12-14": 12}), encoding="utf-8")
    pipeline.PROGRESS_FILE.write_text("rakuten:\n  as_of: 2026-12-13\n  クリック: 4\n  売上件数: 0\n", encoding="utf-8")
    at = datetime(2026, 12, 14, 10, tzinfo=JST)
    facts, rows, replies = pipeline.build_progress(load_config(), at)
    assert facts["開始からの日数"] == 12  # 12/3 から数えて12日目
    assert facts["今週"] == {"投稿数": 4, "表示": 10 + 3 + 3 + 3, "いいね": 1, "返信（自分のリンクを除く）": 2}
    assert facts["いちばん見られた種類"]["種類"] == "問いかけ"
    assert facts["フォロワー"] == 12 and facts["フォロワー（1週間前）"] == 3
    assert facts["楽天アフィリエイト（直近7日）"] == {"クリック": 4, "売上件数": 0}
    assert facts["先週"]["投稿数"] == 3
    assert rows == [] and replies == []  # 画像もリンクもなし


def test_progress_skips_old_rakuten_numbers_and_needs_data(sandbox):
    _history_with_metrics(sandbox)
    pipeline.PROGRESS_FILE.write_text("rakuten:\n  as_of: 2026-11-30\n  クリック: 50\n", encoding="utf-8")
    facts, _, _ = pipeline.build_progress(load_config(), datetime(2026, 12, 14, 10, tzinfo=JST))
    assert "楽天アフィリエイト（直近7日）" not in facts and "フォロワー" not in facts
    with pytest.raises(LookupError):  # 2か月後は今週の投稿がない
        pipeline.build_progress(load_config(), datetime(2027, 2, 14, tzinfo=JST))


def test_progress_draft_has_no_pr_and_needs_approval(sandbox):
    _history_with_metrics(sandbox)
    d = pipeline.prepare("progress", load_config(), offline=True, at=datetime(2026, 12, 14, 10, tzinfo=JST))
    assert d["kind"] == "progress" and d["auto"] is False
    assert "【PR】" not in d["text"] and d["replies"] == [] and d["image"] is None
    assert "開始12日目" in d["text"] and d["topic_tag"] == "楽天アフィリエイト"


def test_insights_records_followers(sandbox):
    _history_with_metrics(sandbox)

    class Fake(FakeSession):
        def request(self, method, url, params, timeout):
            self.calls.append((method, url, dict(params)))
            if url.endswith("/threads_insights"):
                return FakeResponse({"data": [{"name": "followers_count", "total_value": {"value": 7}}]})
            if url.endswith("/insights"):
                return FakeResponse({"data": [{"name": "views", "values": [{"value": 5}]}]})
            return super().request(method, url, params, timeout)

    pipeline.collect_insights(load_config(), ThreadsClient("T", session=Fake()), report_dir=sandbox / "reports")
    assert json.loads(pipeline.ACCOUNT.read_text(encoding="utf-8")) == {"2026-12-08": 7}


# ---------- 1行目の校正 ----------
class FakeClaude:
    """Claude API の代わり。渡した JSON を順に返す"""

    def __init__(self, *payloads):
        self.payloads = list(payloads)
        self.calls = []
        self.beta = self
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        payload = self.payloads.pop(0)
        block = type("Block", (), {"type": "text", "text": json.dumps(payload, ensure_ascii=False)})()
        return type("Resp", (), {"content": [block], "stop_reason": "end_turn"})()


def test_first_line_check_rejects_weak_openers():
    rules = load_config()["rules"]
    assert writer.check_first_line("こんにちは！今日もお得情報です\n続き", rules)
    assert writer.check_first_line("【まとめ】楽天のセール\n続き", rules)
    assert writer.check_first_line("3,490円で骨取りさば1kg\n続き", rules)
    assert writer.check_first_line("あ" * 40 + "\n続き", rules)
    assert writer.check_first_line("え、まだエントリーしてない？\n続き", rules) == []


def test_polish_picks_strongest_valid_line():
    text = "楽天のセールのお知らせです\nスーパーSALEは12/11 1:59まで。\nみんな何買う？"
    fake = FakeClaude({"candidates": [
        {"line": "知らないと損、99%の人が見落とすやつ", "hook": "損得", "score": 9},  # 99 は事実にないので使わない
        {"line": "スーパーSALE、あと2日で終わるよ", "hook": "締切", "score": 8},       # 2 も事実にない
        {"line": "え、スーパーSALEもう終わるの？", "hook": "問い", "score": 7},
    ], "best": 0})
    out = writer.polish_first_line(text, "info", {"end": "12/11 1:59"}, load_config(), client=fake)
    assert out.splitlines()[0] == "え、スーパーSALEもう終わるの？"
    assert out.splitlines()[1:] == text.splitlines()[1:]  # 2行目以降は変えない


def test_polish_keeps_original_when_api_fails():
    class Broken:
        beta = messages = None

        def __init__(self):
            self.beta = self
            self.messages = self

        def create(self, **kwargs):
            raise RuntimeError("API が落ちた")

    text = "え、これ知ってた？\n続き"
    assert writer.polish_first_line(text, "info", {}, load_config(), client=Broken()) == text


def test_write_with_claude_polishes_first_line():
    draft = {"text": "楽天のイベントをまとめました\nスーパーSALEは12/11まで。\nどれで買う？", "card_title": "楽天のイベント"}
    polish = {"candidates": [{"line": "スーパーSALE、12/11で終わるって知ってた？", "hook": "締切", "score": 9}], "best": 0}
    fake = FakeClaude(draft, polish)
    result = writer.write_with_claude("info", {"end": "12/11"}, load_config(), client=fake)
    assert result["text"].splitlines()[0] == "スーパーSALE、12/11で終わるって知ってた？"
    assert len(fake.calls) == 2 and fake.calls[1]["system"] == writer.POLISH_PROMPT


# ---------- 公開日（publish_on）で翌日に回す ----------
def test_publish_on_holds_draft_until_that_day(sandbox, monkeypatch):
    config = load_config()
    d = _night_draft(monkeypatch, config)
    path = pipeline.DRAFTS_DIR / f"{d['id']}.json"
    d.update(auto=True, publish_on="2026-12-09")
    path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    fake = FakeSession()
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 8, 20, 30, tzinfo=JST))
    assert pipeline.publish_auto(config, _client(fake)) == [] and fake.calls == []  # 当日の夜でも出さない
    with pytest.raises(pipeline.NotYet):  # 手で承認しても出さない
        pipeline.publish(d["id"], config, _client(fake))
    assert fake.calls == []
    monkeypatch.setattr(pipeline, "now", lambda c: datetime(2026, 12, 9, 20, 30, tzinfo=JST))
    assert [x["id"] for x in pipeline.publish_auto(config, _client(fake))] == [d["id"]]  # 翌日の20時台に出る
