"""コマンド入口: python -m bot <コマンド>"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import pipeline, sources
from .config import load_config


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bot", description="スレッズ×楽天アフィリエイト自動投稿")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("prepare", help="下書きを作る")
    sp.add_argument("--slot", required=True)
    sp.add_argument("--offline", action="store_true", help="AI を使わず定型文で作る（動作確認用）")

    sp = sub.add_parser("publish", help="下書きを投稿する")
    sp.add_argument("draft_id", nargs="?")
    sp.add_argument("--auto", action="store_true", help="承認不要の下書きをすべて投稿")
    sp.add_argument("--wait-minutes", type=int, default=0,
                    help="公開時間がこの分数以内に始まる下書きがあれば、始まるまで待ってから投稿")

    sub.add_parser("drafts", help="承認待ちの下書きを一覧表示")
    sub.add_parser("insights", help="投稿の数字を集めて週次レポートを作る")
    sp = sub.add_parser("refresh-token", help="長期トークンを延長する（既定はスレッズ）")
    sp.add_argument("--instagram", action="store_true", help="インスタのトークンを延長する")
    sub.add_parser("links-page", help="プロフィール用のリンク集ページ（docs/index.html）を作り直す")
    sp = sub.add_parser("check-rakuten", help="楽天APIの接続確認")
    sp.add_argument("--keyword", default="お米 5kg")

    args = p.parse_args(argv)
    config = load_config()

    if args.cmd == "prepare":
        try:
            d = pipeline.prepare(args.slot, config, offline=args.offline)
        except LookupError as e:
            # ネタがないときは失敗扱いにせず、投稿を見送る
            print(f"見送り: {e}")
            return 0
        print(json.dumps(d, ensure_ascii=False, indent=2))
    elif args.cmd == "publish":
        if args.auto:
            try:
                done = pipeline.publish_auto(config, wait_minutes=args.wait_minutes)
            except pipeline.PublishFailed as e:
                # 投稿できた分の記録はファイルに残っている。実行は失敗にして気づけるようにする
                print(f"一部失敗: {e}")
                return 1
            print(f"{len(done)} 件投稿しました")
        elif args.draft_id:
            try:
                d = pipeline.publish(args.draft_id, config)
            except pipeline.Deferred as e:
                # 失敗ではない。承認済みの印を保存して、朝の自動投稿で出す
                print(e)
                return 0
            print(f"投稿しました: {d['media_id']}")
        else:
            p.error("draft_id か --auto を指定してください")
    elif args.cmd == "drafts":
        for d in pipeline.list_drafts():
            print(f"=== {d['id']}（{d['kind']} / {'自動' if d['auto'] else '要承認'}）")
            print(d["text"])
            for r in d["replies"]:
                print(f"--- リプ欄:\n{r}")
            print()
    elif args.cmd == "insights":
        print(f"レポートを書きました: {pipeline.collect_insights(config)}")
    elif args.cmd == "refresh-token":
        client = pipeline.make_instagram_client(config) if args.instagram else pipeline.make_client(config)
        if client is None:
            p.error("INSTAGRAM_ACCESS_TOKEN が設定されていません")
        data = client.refresh_token()
        # トークンは画面に出さず、GitHub Actions の出力ファイルにだけ書く
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as f:
                f.write(f"token={data['access_token']}\n")
        print(f"延長しました（有効期限: {data.get('expires_in')} 秒）")
    elif args.cmd == "links-page":
        print(f"リンク集を書きました: {pipeline.update_links_page(config)}")
    elif args.cmd == "check-rakuten":
        items = sources.rakuten_search(config["rakuten"], args.keyword, os.environ["RAKUTEN_APP_ID"],
                                       os.environ["RAKUTEN_ACCESS_KEY"], os.environ["RAKUTEN_AFFILIATE_ID"])
        print(json.dumps(items[:3], ensure_ascii=False, indent=2))
        print(f"{len(items)} 件取得")
    return 0


if __name__ == "__main__":
    sys.exit(main())
