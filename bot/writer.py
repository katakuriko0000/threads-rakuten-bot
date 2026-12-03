"""投稿文を作る（Claude API）＋ルールチェック"""
from __future__ import annotations

import json
import re

SYSTEM_PROMPT = """\
あなたは Threads（スレッズ）で「楽天のお得情報（食品・日用品・ふるさと納税・楽天トラベル）」を発信するアカウントの投稿担当です。
読者は20〜40代の、楽天で日用品や食品をまとめ買いする人です。

# 伸びる投稿の型（実際のスレッズの分析から）
- 1行目で手を止めさせる。感情や意外さから入る（例:「え、まだエントリーしてない？」「知らないと損するやつ」）。値段やスペックから書き始めない
- 1文を短く、改行を多めに。全体は短めにする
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
    "info": "画像カードに日程をまとめてあるので、本文は「保存しておくと便利」と思わせる紹介にする。日程を全部本文に並べる必要はない。開催中や終了間近のものがあれば、それを優先して触れる。",
    "question": "読者が思わずコメントしたくなる問いかけ投稿にする。宣伝はしない。選択肢（①②③）を出すと答えやすい。",
    "roundup": "『季節』があれば、その時期の話題（大掃除・年越しなど）から自然に入る。画像カードに商品をまとめてある。本文では「どういう人に向いているか」「比べるポイント」を事実だけで書く。リンクはリプ欄にあると最後に一言添える。価格は「価格の確認日」時点のもので、変わることがある点も短く触れる。",
}

KIND_INSTRUCTIONS["travel"] = (
    "楽天トラベルのお得情報を紹介する。予約前の人が「知りたい」と思う情報（割引率、クーポン、期限、条件）を整理する立場で書く。"
    "1行目は驚きや『知らないと損』で始める（例:「え、楽天トラベルでこれ半額以下？」）。誇張はせず、事実にある数字だけを使う。"
    "料金を書くときは、必ず人数（◯名利用時の1人あたりなど）と食事の条件と『日程で変わる』を同じ投稿の中に書く（楽天トラベルの規約）。"
    "場所・距離・アクセス（『徒歩圏』『駅近』『目の前』など）は、事実に書いてある言葉だけを使い、自分で言い換えたり足したりしない。"
    "『必ず書く条件』はすべて本文に入れる。最後は『口コミと料金をチェックしてみて』のように、リプ欄のリンクで確認したくなる一言と、"
    "『年末年始どこ行く？』のような問いかけで締める。泊まった・行った体験は書かない。"
)

KIND_INSTRUCTIONS["tips"] = (
    "楽天で得するための豆知識を紹介する。画像カードに要点をまとめてあるので、本文では『知らないと損する』と思わせる1行目と、"
    "いちばん大事な1〜2点だけを書き、『保存しておくと便利』と添える。内容は事実にあることだけ。言い換えで意味を変えない"
    "（例: 『原則として対象外』を『絶対に対象外』にしない）。数字・期限・上限は事実の通りに書く。商品の宣伝はしない。"
    "最後は『みんなは知ってた？』のような問いかけで締める。"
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


class RuleViolation(ValueError):
    pass


def check_text(text: str, rules: dict) -> list[str]:
    """投稿文のルール違反を列挙する（空なら OK）"""
    problems = []
    max_chars = int(rules.get("max_chars", 450))
    if len(text) > max_chars:
        problems.append(f"{max_chars}文字を超えている（{len(text)}文字）")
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


def add_pr_label(text: str) -> str:
    """アフィリエイトリンクを付ける投稿には、本文の先頭に【PR】を付ける"""
    return text if text.startswith("【PR】") else f"【PR】\n{text}"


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
        feedback = check_text(result["text"], rules)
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
            "text": f"これ、知らないと損かも。\n\n{facts.get('見出し', '')}\n・{first.get('head', '')}：{first.get('body', '')}\n\n画像にまとめたので保存しておくと便利📌\nみんなは知ってた？",
            "card_title": facts.get("見出し", "")[:16],
        }
    if kind == "travel":
        cond = "\n".join(f"・{c}" for c in facts.get("必ず書く条件", []))
        return {
            "text": f"え、これ知ってた？\n\n{facts.get('title', '')}\n\n{cond}\n\n詳しい条件と口コミはリプ欄から👇\n冬休み、どこ行く？",
            "card_title": facts.get("title", "")[:16],
        }
    return {
        "text": "比べてみると、選び方が見えてきます。\n\n気になるものはリプ欄にリンクを置いておきます👇",
        "card_title": "",
    }
