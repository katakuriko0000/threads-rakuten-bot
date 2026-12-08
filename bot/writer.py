"""投稿文を作る（Claude API）＋ルールチェック"""
from __future__ import annotations

import json
import re

SYSTEM_PROMPT = """\
あなたは Threads（スレッズ）で「楽天のお得情報（食品・日用品・ふるさと納税・楽天トラベル）」を発信するアカウントの投稿担当です。
読者は20〜40代の、楽天で日用品や食品をまとめ買いする人です。

# 伸びる投稿の型（実際のスレッズの分析から）
- 1行目で手を止めさせる。感情や意外さから入る（例:「え、まだエントリーしてない？」「知らないと損するやつ」）。値段やスペックから書き始めない
- 本文は2〜4行。【PR】を除いて120文字くらいまで（伸びている投稿は1〜3行が多い）
- 数字・条件・商品名の一覧は画像カードとリプ欄にあるので、本文では繰り返さない
- 本文に箇条書きを使わない（行頭の「・」「☑」「✅」「①②③」「1.」など）。箇条書きの投稿は伸びが約半分だった。言いたいことは文でつなぐ
- 話し言葉で、見つけた人の驚きや「メモしておいた」感覚で書く（体験談にはしない）
- 最後は読者が答えやすい問いかけで締める（「みんなは何にした？」など）
- 絵文字は1〜3個まで

# 必ず守ること
- 数字・日付・商品名・倍率は、ユーザーから渡された「事実」にあるものだけを使う。推測で数字を足さない
- 自分が使った・食べた・買ったという体験談は書かない（「使ってみた」「愛用」「リピ買い」「我が家では」などは禁止）
- 「絶対」「必ず得する」「最安」など、言い切れない誇張はしない
- URL は本文に書かない（リンクはリプ欄に別で付ける）
- 「PR」の表記は本文に書かない（プログラムが自動で付ける）
- ハッシュタグは使わない
"""

KIND_INSTRUCTIONS = {
    "info": "画像カードに日程をまとめてあるので、本文は日程を並べない。開催中や終了間近のものがあれば1つだけ触れ、「保存しておくと便利」と思わせる。",
    "info_text": (
        "今日は画像なしの文字だけで、楽天のイベント日程をメモ風に並べる（スレッズで一番伸びた形）。"
        "1行目は短い一言（例:「危な…！12月の楽天、メモしておいた」）。そのあと1イベント1行で「日程　イベント名」を並べる"
        "（例:「〜12/11(金)1:59　楽天スーパーSALE」）。開催中・まもなく終了は行末に（開催中）などと付け、確定していないものは"
        "（予想）と書く。日程は事実の start / end をそのまま使う。最後に短い一言か問いかけで締める。"
    ),
    "question": (
        "読者が思わずコメントしたくなる問いかけ投稿にする。宣伝はしない。"
        "答えが一人ひとり違う、自由に答えられる質問にする（例:「買うときは高いと思ったのに、もっと早く買えばよかったもの教えてください」"
        "「みんな、楽天スーパーセールで何買うの？」）。はい・いいえで終わる質問や、①②③の選択肢から選ばせる形にはしない。"
        "本文は1〜4行で短く。前置きは1行までにして、すぐ質問に入る。"
    ),
    "roundup": "『季節』があれば、その時期の話題（大掃除・年越しなど）から自然に入る。画像カードに商品をまとめてある。商品名・価格・レビューは画像にあるので本文では並べない。本文は「比べるポイント」か「どういう人向けか」を1つだけ、事実の範囲で書き、リンクはリプ欄にあると一言添える。",
}

KIND_INSTRUCTIONS["travel"] = (
    "楽天トラベルのお得情報を紹介する。予約前の人が「知りたい」と思う情報（割引率、クーポン、期限、条件）を整理する立場で書く。"
    "1行目は驚きや『知らないと損』で始める（例:「え、楽天トラベルでこれ半額以下？」）。誇張はせず、事実にある数字だけを使う。"
    "料金と条件（人数・食事・日程で変わる）は画像カードに書いてあるので、本文には料金を書かない。"
    "どうしても料金を書くなら、人数（◯名利用時の1人あたりなど）と食事の条件と『日程で変わる』を必ず添える（楽天トラベルの規約）。"
    "場所・距離・アクセス（『徒歩圏』『駅近』『目の前』など）は、事実に書いてある言葉だけを使い、自分で言い換えたり足したりしない。"
    "最後は『空いてる日はリプ欄から』のように、リプ欄のリンクで確認したくなる一言と、"
    "『年末年始どこ行く？』のような問いかけで締める。泊まった・行った体験は書かない。"
)

KIND_INSTRUCTIONS["tips"] = (
    "楽天で得するための豆知識を紹介する。画像カードに要点をまとめてあるので、本文では『知らないと損する』と思わせる1行目と、"
    "いちばん大事な1点だけを書き、『保存しておくと便利』と添える。内容は事実にあることだけ。言い換えで意味を変えない"
    "（例: 『原則として対象外』を『絶対に対象外』にしない）。数字・期限・上限は事実の通りに書く。商品の宣伝はしない。"
    "最後は『みんなは知ってた？』のような問いかけで締める。"
)

KIND_INSTRUCTIONS["progress"] = (
    "週1回の運営記録。楽天アフィリエイトや楽天ROOMを始めたばかりの仲間に向けて、このアカウントの正直な数字を報告する。"
    "1行目は『しょうかいマン、開始◯日目の記録📝』のように、事実の『開始からの日数』を使う。"
    "事実の数字（今週の投稿数・表示・いいね・返信・フォロワー・楽天のクリックや売上）から2〜3個を選び、文でつないで書く（箇条書きにしない）。"
    "数字が小さくても0でも、そのまま書く。盛らない、言い訳しない。"
    "事実の『いちばん見られた種類』や『いちばん見られた投稿』から、わかったことを1つだけ短く書く。"
    "最後は同じように頑張っている人への問いかけで締める（例:『同じく始めたばかりの人、今週どうだった？』）。"
    "商品の宣伝やリンクの話はしない。商品を使った・買った話はしない。本文は5行・200文字くらいまで。"
)

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "投稿本文"},
        "card_title": {"type": "string", "description": "画像カードの見出し（16文字以内）"},
    },
    "required": ["text", "card_title"],
    "additionalProperties": False,
}


# 行頭の箇条書きの記号（・☑✅■●◆▶ ①〜⑩ 「1.」「1)」）
BULLET_LINE = re.compile(r"(?m)^\s*(?:[・☑✅■●◆▶▪︎]|[①-⑩]|\d{1,2}[.)）])")


class RuleViolation(ValueError):
    pass


def body_limit(kind: str, rules: dict) -> int:
    """本文の目安の上限（【PR】を除く）。日程を並べる文字だけの投稿は長めにしてよい"""
    if kind == "info_text":
        return int(rules.get("body_max_chars_list", 400))
    if kind == "progress":
        return int(rules.get("body_max_chars_progress", 250))
    return int(rules.get("body_max_chars", 150))


def check_text(text: str, rules: dict, kind: str | None = None) -> list[str]:
    """投稿文のルール違反を列挙する（空なら OK）"""
    problems = []
    max_chars = int(rules.get("max_chars", 450))
    if len(text) > max_chars:
        problems.append(f"{max_chars}文字を超えている（{len(text)}文字）")
    if kind:
        body = strip_pr(text)
        limit = body_limit(kind, rules)
        if len(body) > limit:
            problems.append(f"本文が長い（{len(body)}文字）。{limit}文字以内、2〜4行に短くする")
    if BULLET_LINE.search(text):
        problems.append("本文に箇条書きがある（行頭の・☑✅①②③ 1. など）。文でつなぐ")
    if re.search(r"https?://|a\.r10\.to|room\.rakuten", text):
        problems.append("本文に URL が入っている")
    for phrase in rules.get("banned_phrases", []):
        if phrase in text:
            problems.append(f"禁止表現「{phrase}」が入っている")
    if not text.strip():
        problems.append("本文が空")
    return problems


def check_travel_text(text: str) -> list[str]:
    """楽天トラベルの規約: 料金を書くなら条件（人数・日程）を省かない"""
    problems = []
    if re.search(r"\d[\d,]*円", text):
        if not re.search(r"\d名|名利用|人あたり|1人", text):
            problems.append("料金を書いているのに人数の条件がない")
        if "日程" not in text and "日にち" not in text:
            problems.append("料金を書いているのに『日程で変わる』の注意がない")
    for phrase in ("泊まってみた", "泊まりました", "泊まった", "行ってきた", "宿泊した"):
        if phrase in text:
            problems.append(f"体験談の表現「{phrase}」が入っている")
    return problems


# 広告の表示。1行目は読者の手を止める一言に使いたいので、本文の最後の行に置く。
# 投稿は数行と短く、最後の行も開かずに見えるので、ステマ規制の「分かりやすい表示」は保てる。
# 最後に置く分、何の広告かまで書いておく
PR_LABEL = "【PR】リプ欄は楽天アフィリエイトのリンクです"


def strip_pr(text: str) -> str:
    """本文から広告の表示を取り除く（文字数の確認や見出しの取り出し用）。先頭に付けていた昔の形にも対応"""
    lines = [line for line in text.splitlines() if not line.strip().startswith("【PR】")]
    return "\n".join(lines).strip()


def add_pr_label(text: str) -> str:
    """アフィリエイトリンクを付ける投稿には、本文の最後の行に広告の表示を付ける"""
    if "【PR】" in text:
        return text
    return f"{text.rstrip()}\n\n{PR_LABEL}"


def build_user_prompt(kind: str, facts: dict, examples: list[str], feedback: list[str]) -> str:
    parts = [
        f"# 今回の投稿の種類: {kind}",
        KIND_INSTRUCTIONS[kind],
        "# 事実（ここにある情報だけを使う）",
        json.dumps({k: v for k, v in facts.items() if not k.startswith("_")}, ensure_ascii=False, indent=2, default=str),
    ]
    if examples:
        parts.append("# このアカウントで反応が良かった過去の投稿（雰囲気の参考。内容は真似しない）")
        parts.extend(f"---\n{e}" for e in examples)
    if feedback:
        parts.append("# 前回の案はルール違反だったので直すこと")
        parts.extend(f"- {f}" for f in feedback)
    return "\n\n".join(parts)


def write_with_claude(kind: str, facts: dict, config: dict, examples: list[str] | None = None, client=None) -> dict:
    """Claude に投稿文を書かせる。ルール違反なら1回だけ書き直させる"""
    import anthropic

    client = client or anthropic.Anthropic()
    rules = config.get("rules", {})
    ccfg = config.get("claude", {})
    feedback: list[str] = []
    for _ in range(3):  # ルール違反なら最大2回書き直させる
        response = client.beta.messages.create(
            model=ccfg.get("model", "claude-opus-5-5"),
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": ccfg.get("effort", "low"),
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_prompt(kind, facts, examples or [], feedback)}],
        )
        if response.stop_reason == "refusal":
            raise RuleViolation("Claude が作成を断った")
        if response.stop_reason == "max_tokens":
            feedback = ["出力が長すぎて途中で切れた。もっと短く"]
            continue
        raw = next(b.text for b in response.content if b.type == "text")
        result = json.loads(raw)
        feedback = check_text(result["text"], rules, kind)
        if kind == "travel":
            feedback += check_travel_text(result["text"])
        if not feedback:
            return result
    raise RuleViolation("ルール違反が直らなかった: " + " / ".join(feedback))


def write_offline(kind: str, facts: dict) -> dict:
    """API キーなしで動作確認するための定型文"""
    if kind == "info":
        names = "・".join(e["name"] for e in facts.get("events", []))
        return {
            "text": f"これ、保存しておくと便利です📌\n\nこれからの楽天のイベントをまとめました。\n{names}\n\nどれで買う予定？",
            "card_title": "これからの楽天イベント",
        }
    if kind == "question":
        return {"text": f"ちょっと聞きたい！\n\n{facts.get('topic', '')}\n\nコメントで教えて〜", "card_title": ""}
    if kind == "tips":
        first = (facts.get("内容") or [{}])[0]
        return {
            "text": f"これ、知らないと損かも。\n\n{facts.get('見出し', '')}、いちばん大事なのは「{first.get('head', '')}」。\n\n画像にまとめたので保存しておくと便利📌\nみんなは知ってた？",
            "card_title": facts.get("見出し", "")[:16],
        }
    if kind == "info_text":
        lines = []
        for e in facts.get("events", []):
            tag = "" if e.get("確定", True) else "（予想）"
            if e.get("status") in ("開催中", "まもなく終了"):
                tag += f"（{e['status']}）"
            lines.append(f"{e['start']}〜{e['end']}　{e['name']}{tag}")
        return {"text": "楽天のイベント、メモしておいた📝\n\n" + "\n".join(lines) + "\n\nどれで買う予定？", "card_title": ""}
    if kind == "progress":
        week = facts.get("今週", {})
        best = facts.get("いちばん見られた種類") or {}
        lesson = f"いちばん見られたのは{best['種類']}の投稿でした。" if best else ""
        return {
            "text": f"しょうかいマン、開始{facts.get('開始からの日数', '?')}日目の記録📝\n\n"
                    f"今週は{week.get('投稿数', 0)}投稿で、表示は合計{week.get('表示', 0)}回、いいねは{week.get('いいね', 0)}でした。{lesson}\n\n"
                    "同じく始めたばかりの人、今週どうだった？",
            "card_title": "",
        }
    if kind == "travel":
        return {
            "text": f"え、これ知ってた？\n\n{facts.get('title', '')}\n\n条件と口コミは画像とリプ欄に👇\n冬休み、どこ行く？",
            "card_title": facts.get("title", "")[:16],
        }
    return {
        "text": "比べてみると、選び方が見えてきます。\n\n気になるものはリプ欄にリンクを置いておきます👇",
        "card_title": "",
    }
