"""投稿文を作る（Claude API）＋ルールチェック"""
from __future__ import annotations

import json
import re

SYSTEM_PROMPT = """\
あなたは Threads（スレッズ）で「楽天のお得情報（食品・日用品・ふるさと納税・楽天トラベル）」を発信するアカウントの投稿担当です。
読者は20〜40代の、楽天で日用品や食品をまとめ買いする人です。

# いちばん大事: 1行目
フィードでは1行目しか読まれない。1行目で手が止まらなければ、残りは誰にも読まれない。1行目に一番力を使う。
- 1行目だけで意味が通じ、続きが気になる一言にする。25文字くらいまで（長くても28文字）
- 次のどれかの型を使う: 意外な事実や数字（事実にあるものだけ）／損得（「知らないと損」「まだ間に合う」）／読者への直接の問い（「まだエントリーしてない？」）／
  共感・本音（「スレッズって、本当に難しい…」）／対比（「安い順に並べたら、逆だった」）／締切の焦り（「あと2日で終わるやつ」）
- 読者を主語にするか、話しかける口調にする。「〜を紹介します」「お知らせです」のような説明から入らない
- あいさつ（こんにちは・おはよう）、「今日は」「本日は」、【】の見出し、値段やスペックから書き始めない
- 1行目で言い切らず、2行目以降を読みたくなる余白を残す（答えや結論は2行目以降に）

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
    "roundup": "『季節』があれば、その時期の話題（大掃除・年越しなど）から自然に入る。画像カードに商品をまとめてある。商品名・価格・レビューは画像にあるので本文では並べない。本文は「比べるポイント」か「どういう人向けか」を1つだけ、事実の範囲で書き、リンクはリプ欄にあると一言添える。"
    "画像カードの見出し（card_title）は、3つ全部に当てはまることだけにする。1つでも当てはまらない言い方はしない"
    "（例: 年内配送が2つだけなら『年内に届く3選』ではなく『年内に届くか比べた』）。",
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
    "1行目は、事実の『開始からの日数』を入れたうえで、数字か本音で手を止める一言にする"
    "（例:『開始12日目、いいねはまだ1つです…』『開始12日目、表示が初めて100を超えた』）。"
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
        "card_title": {"type": "string", "description": "画像カードの見出し（16文字以内）。並べた商品すべてに当てはまることだけを書く"},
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
    problems += check_first_line(text, rules)
    return problems


# 1行目に使わない書き出し（説明やあいさつから入ると、フィードで手が止まらない）
WEAK_OPENERS = ("こんにちは", "こんばんは", "おはよう", "今日は", "本日は", "皆さん", "みなさん", "【",
                "ご紹介", "紹介します", "お知らせ", "PR", "楽天市場で", "今回は")


def first_line(text: str) -> str:
    """広告の表示を除いた本文の1行目"""
    lines = [line for line in strip_pr(text).splitlines() if line.strip()]
    return lines[0].strip() if lines else ""


def check_first_line(text: str, rules: dict) -> list[str]:
    """1行目が、フィードで手を止める一言になっているか"""
    line = first_line(text)
    if not line:
        return []
    problems = []
    limit = int(rules.get("first_line_max_chars", 28))
    if len(line) > limit:
        problems.append(f"1行目が長い（{len(line)}文字）。{limit}文字以内の、手が止まる一言にする")
    for w in WEAK_OPENERS:
        if line.startswith(w):
            problems.append(f"1行目が「{w}」で始まっている。説明やあいさつではなく、意外さ・損得・問い・本音から入る")
            break
    if re.match(r"^[\d,]+円", line):
        problems.append("1行目が値段から始まっている。値段は2行目以降か画像に")
    return problems


# ---------- 1行目の校正 ----------
POLISH_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "string", "description": "1行目の案"},
                    "hook": {"type": "string", "description": "使った型（意外な事実/損得/問い/本音/対比/締切）"},
                    "score": {"type": "integer", "description": "手が止まる強さ 1〜10"},
                },
                "required": ["line", "hook", "score"],
                "additionalProperties": False,
            },
        },
        "best": {"type": "integer", "description": "いちばん強い案の番号（0始まり）"},
    },
    "required": ["candidates", "best"],
    "additionalProperties": False,
}

POLISH_PROMPT = """\
あなたは Threads（スレッズ）の投稿の校正担当です。仕事は1つだけ: 投稿の1行目を、フィードで指が止まる一言に磨くこと。
フィードでは1行目しか読まれない。1行目で止まらなければ、2行目以降は誰にも読まれない。

# 手順
1. 今の1行目と本文全体、事実を読む
2. 違う型で1行目の案を5つ作る。型: 意外な事実や数字／損得（知らないと損・まだ間に合う）／読者への直接の問い／本音・共感／対比（〜と思ったら逆だった）／締切の焦り
3. それぞれを「スマホのフィードで流し見している20〜40代が、思わず指を止めるか」で1〜10点で採点する。今の1行目も同じ基準で比べる
4. 今の1行目より明らかに強い案があれば、それを best にする。なければ今の1行目をそのまま候補に入れて best にしてよい

# 守ること
- 25文字くらいまで（長くても28文字）。1行目だけで意味が通じること
- 数字・日付・商品名・倍率は、事実と本文にあるものだけ。新しい数字や約束を足さない
- 2行目以降とつながること（2行目以降は変えない）。2行目と同じことを繰り返さない
- 誇張しない（「絶対」「最安」「必ず得」は使わない）。体験談にしない（使った・食べた・買った・泊まった）
- あいさつ・「今日は」・【】・値段から始めない。URL・「PR」・ハッシュタグは書かない
- 絵文字は使っても1つまで
"""

_NUMBER = re.compile(r"\d[\d,.]*")


def numbers_are_known(line: str, source: str) -> bool:
    """1行目の数字が、本文か事実に出てくるものだけか（校正で数字を作らせない）"""
    known = {n.replace(",", "") for n in _NUMBER.findall(source)}
    return all(n.replace(",", "") in known for n in _NUMBER.findall(line))


def replace_first_line(text: str, new_line: str) -> str:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() and not line.strip().startswith("【PR】"):
            lines[i] = new_line
            break
    return "\n".join(lines)


def polish_first_line(text: str, kind: str, facts: dict, config: dict, client=None) -> str:
    """書いた投稿の1行目だけを、手が止まる一言に磨き直す。ルールに合う案がなければ元のまま返す"""
    import anthropic

    client = client or anthropic.Anthropic()
    rules = config.get("rules", {})
    ccfg = config.get("claude", {})
    fact_json = json.dumps({k: v for k, v in facts.items() if not k.startswith("_")}, ensure_ascii=False, default=str)
    prompt = "\n\n".join([
        f"# 投稿の種類: {kind}",
        f"# 今の1行目\n{first_line(text)}",
        f"# 本文全体\n{strip_pr(text)}",
        f"# 事実\n{fact_json}",
    ])
    try:
        response = client.beta.messages.create(
            model=ccfg.get("model", "claude-opus-5-5"),
            max_tokens=3000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": ccfg.get("polish_effort", ccfg.get("effort", "low")),
                "format": {"type": "json_schema", "schema": POLISH_SCHEMA},
            },
            system=POLISH_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = next(b.text for b in response.content if b.type == "text")
        result = json.loads(raw)
    except Exception as e:  # 校正に失敗しても、元の投稿は出せるようにする
        print(f"1行目の校正をとばした: {e}")
        return text
    cands = result.get("candidates") or []
    best = result.get("best", 0)
    # best を先に、あとは点数の高い順に試す
    order = sorted(range(len(cands)), key=lambda i: (i != best, -int(cands[i].get("score", 0))))
    source = strip_pr(text) + fact_json
    for i in order:
        line = (cands[i].get("line") or "").strip()
        if not line or "\n" in line:
            continue
        if not numbers_are_known(line, source):
            continue
        new_text = replace_first_line(text, line)
        problems = check_text(new_text, rules, kind)
        if kind == "travel":
            problems += check_travel_text(new_text)
        if not problems:
            if line != first_line(text):
                print(f"1行目を校正: 「{first_line(text)}」→「{line}」（{cands[i].get('hook')}）")
            return new_text
    return text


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
            # 書けたら、1行目だけをもう一度磨く（フィードで読まれるのは1行目だけなので）
            if ccfg.get("polish_first_line", True):
                result["text"] = polish_first_line(result["text"], kind, facts, config, client=client)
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
