# スレッズ×楽天アフィリエイト 自動投稿ボット

楽天のお得情報（食品・日用品・ふるさと納税）を、スレッズに1日3回投稿します。
GitHub Actions で動くので、パソコンを付けっぱなしにする必要はありません。

## 何をするか

| 時刻（日本時間） | 枠 | 内容 | 承認 |
|---|---|---|---|
| 7:37 | morning | セール日程や締切を画像カードにまとめた投稿。エントリーページへのリンクはリプ欄に付ける | 不要（自動投稿） |
| 12:23 | noon | 読者に問いかける投稿（リンクなし） | 不要（自動投稿） |
| 21:07 | night | 商品3つを比べた画像カード。商品リンクはリプ欄に付ける | **必要**（下書きで止まる） |
| 19:07 | travel | 楽天トラベルのお得情報（content/travel.yaml）。リンクはリプ欄に付ける | **必要**（下書きで止まる） |

- 投稿文は AI（Claude）が書きます。`content/` にある事実だけを使い、体験談や誇張は書かないようにしています。禁止表現が入った文章は自動ではじきます
- リンクを付ける投稿には、自動で【PR】を付けます
- 毎週月曜に、自分の投稿の数字（表示回数・いいね・リプ）を集めて `reports/` にレポートを作ります。いいねが多かった投稿は、次に AI が文章を書くときの参考にします

## 最初のセットアップ（1回だけ）

### 1. GitHub にリポジトリを作る
1. GitHub のアカウントを作る（無料）
2. 新しいリポジトリを **Public（公開）** で作り、このフォルダの中身をすべてアップロードする
   - 画像カードを公開URLにしてスレッズに読み込ませるため、公開にしています
   - 公開されるのは、プログラム・下書き・投稿記録です。API キーは Secrets に入れるので公開されません
3. `config.yaml` の `image_base_url` を次の形に書き換える
   `https://raw.githubusercontent.com/<GitHubユーザー名>/<リポジトリ名>/main/public`

### 2. Claude の API キーを取る
1. console.anthropic.com でアカウントを作り、クレジットを購入する
2. API キーを発行する
- 費用の目安: 1日3投稿で、月に数百円程度

### 3. スレッズ API のアクセストークンを取る
1. Meta for Developers でアプリを作る（用途は「Threads API にアクセス」）
2. 権限に `threads_basic` `threads_content_publish` `threads_manage_replies` `threads_manage_insights` を追加する
3. 自分のスレッズアカウントをテスターに追加し、スレッズアプリの設定画面で招待を承認する
4. トークンを発行し、長期トークン（60日有効）に交換する

### 4. GitHub の Secrets にキーを登録する
リポジトリの Settings → Secrets and variables → Actions → New repository secret で、次の名前で登録します。

| 名前 | 中身 | 必須 |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude の API キー | 必須 |
| `THREADS_ACCESS_TOKEN` | スレッズの長期トークン | 必須 |
| `THREADS_USER_ID` | スレッズのユーザーID（空なら `me` を使う） | 任意 |
| `GH_PAT` | トークンを自動延長したいとき用 | 任意 |
| `RAKUTEN_APP_ID` / `RAKUTEN_ACCESS_KEY` / `RAKUTEN_AFFILIATE_ID` | 楽天 API が使えるようになったら | 任意 |

### 5. 楽天アフィリエイトのリンクを入れる
- `content/events.yaml` の各イベントの `link:` に、楽天アフィリエイトで作ったリンク（エントリーページなど）を貼る
- `content/products.yaml` に、紹介したい商品とアフィリエイトリンクを追加する

### 6. 試しに動かす
Actions タブ → `post` → Run workflow → 枠（morning など）を入れて実行します。

## ふだんの運用

- **夜の下書きを承認する**: `drafts/` フォルダで中身を確認し、Actions → `approve` → Run workflow に下書きのID（ファイル名から `.json` を除いたもの）を入れて実行します。スマホの GitHub アプリからもできます。投稿したくない下書きは、そのまま放置すれば投稿されません
- **月に1回くらい**: `content/events.yaml` に次のセールの日程を追加し、終わったイベントを消す
- **トークンの期限**: スレッズのトークンは60日で切れます。`GH_PAT` を登録していれば毎週自動で延長されます。登録していない場合は、50日ごとに貼り替えてください
- **週次レポート**: `reports/` に毎週月曜に追加されます

## 楽天 API について（2026年12月時点）

楽天ウェブサービスは2026年に API が新しくなり（`openapi.rakuten.co.jp`、`accessKey` が必須）、さらに2026年11月9日から管理画面がメンテナンス中で、新しいキーを発行できません（復旧時期は未定）。
そのため、今は `content/products.yaml` に商品を手で入れる運用にしています。キーが取れたら次の手順で切り替えます。

1. Secrets に楽天のキー3つを登録する
2. 手元で `python -m bot check-rakuten` を実行し、商品が取れることを確かめる（新しい API の仕様は公式ドキュメントで確認できていないため）
3. `config.yaml` の `rakuten.enabled` を `true` にする

## 手元で動かすとき

```powershell
py -m pip install -r requirements.txt
py -m pytest -q                                   # テスト
py -m bot prepare --slot morning --offline        # AI を使わず下書きを作る
py -m bot drafts                                  # 承認待ちの下書きを見る
```

## 運用の注意

- スレッズは、同じような宣伝投稿を機械的に繰り返すと表示が減ったり制限を受けたりすることがあります。投稿数は1日3回までにして、ときどき自分の言葉の投稿も混ぜてください
- 実際に使った商品の感想は、あなた自身が書いて投稿してください（AI には書かせていません）
- 価格やポイントは変わるので、`products.yaml` の数字はこまめに見直してください
