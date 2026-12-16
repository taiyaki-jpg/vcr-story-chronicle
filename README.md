# VCR STORY Chronicle — 複数配信ストーリー追跡ビューア

VCR STORY 参加配信者のアーカイブ見どころを、**職業・組織・Day別・マルチPOV事件カード・推し★フィルター**で横断して追えるまとめアプリです。  
外部APIキー不要で動作し、**友達への配布**にも **GitHub Pagesでのそのまま公開** にも対応しています。

## 1. とりあえず今すぐ見る（一番かんたん）

1. このZIPを展開します。
2. **一覧・検索・YouTubeジャンプだけ使う場合**：`index.html` をそのままダブルクリック（`data/summary_data.js` を自動読み込みします）。
3. **ページ内でYouTube/Twitchを埋め込み再生したい場合（エラー153対策）＆ リアルタイム同接レーダーを使う場合**：
   - **Windows**：`start_vcr_viewer.bat` をダブルクリック
   - **Mac**：`start_vcr_viewer.command` をダブルクリック（初回のみ右クリック→「開く」）
   - ローカルのライブレーダーサーバー（`tools/live_radar_server.py`・APIキー不要）が起動し、自動で `http://localhost:8765/index.html` が開きます。上部タブの **「発見・ライブ」** から、配信中レーダー・視聴者大移動フロー・ネタバレなし途中合流3行サマリー・気分ガチャ・おすすめ視点診断・他視点の推し逆引き・勢力ロスター・伏線メモが使えます（ライブレーダー以外は GitHub Pages 上でもそのまま動作します）。

## 2. 自分の「推し」に合わせてカスタマイズする

### ブラウザ上で推しを設定（コード編集なし）
- 左サイドバーの各配信者カード右上にある **★ボタン** を押すと「★ 推し（ピン留め）」に固定されます。
- 目のアイコンを押すと、その配信者を非表示（ミュート）にできます。
- クイックフィルターの **「★ 推し関連のみ」** を押すと、推しの視点＋他視点で推しが絡んだシーンだけを抽出できます。
- これらの個人設定は各自のブラウザ（`localStorage`）に別枠で保存されるため、データを更新しても消えません。

### 監視する配信者を自分で増やす・入れ替える（`config.json`）
1. `config.json` をメモ帳やVS Codeで開きます。
2. `streamers` リストに公式チャンネルURLを確認した配信者を追加します（共有データの `is_oshi` は全員 `false` のままにします）。
3. 初回のみコマンドプロンプトで必要ライブラリをインストールします：
   ```bash
   pip install -r requirements.txt
   ```
4. `run_update.bat`（内部で `summarize_streams.py` を実行）は **未検証候補用** であり、日次正本 `data/summary.json` を上書きせず `work/candidates_summary.json` へ書き出します。正本の生成には使いません。

## 3. GitHub Pages で友達に公開する手順

1. GitHub で新しいリポジトリを作成し、このフォルダの中身をそのままプッシュ（アップロード）します。
2. リポジトリの **Settings → Pages** を開きます。
3. **Branch** で `main`（フォルダ `/ (root)`）を選んで **Save** を押します。
4. 数分で `https://<ユーザー名>.github.io/<リポジトリ名>/` が公開されます。
   - GitHub Pages（HTTPS）上では **YouTubeエラー153が出ずにページ内埋め込み再生** が動作します。
   - 毎日 `data/summary.json` を更新してプッシュすれば、URLを開いた友達の画面へ最新正本（訂正・削除を含む）が自動反映され、**友達それぞれの推し★・ミュート・視聴済み・ブックマーク・メモ・ネタバレ設定は各自のブラウザに残ります**。

## 4. 毎朝の自動更新

正本は全Day累積の `data/summary.json` で、`data/summary_data.js` は `python3 tools/sync_summary_js.py` で生成します。無人実行の手順は `automation/DAILY_TASK.md`、初回確認は `automation/SETUP_TASK.md`、候補・字幕・文字起こし補助は `tools/source_probe.py`、構造検証は `tools/validate_summary.py` です。

`summarize_streams.py` / `run_update.bat` はメタデータ・チャプター・ヒートマップ由来の **未検証候補用** の旧収集器で、日次正本の生成には使いません。既定では `work/candidates_summary.json` に出力し、`data/summary.json` / `data/summary_data.js` の上書きをガードで防止します。
