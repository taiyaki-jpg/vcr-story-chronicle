# 初回セットアップ＆パイロット検証レポート

- 実施日時: 2026-12-14 21:20 JST
- 対象リポジトリ: `taiyaki-jpg/vcr-story-chronicle` (`main`)
- 実行環境: Remote Linux VM (Ubuntu 24.04 / 2 vCPU / 7 GiB RAM / Python 3.12 / Node 22 / Google Chrome)

---

## 1. 実装修正のまとめ

1. **ビューア自動同期の正本優先化 (`index.html`)**
   - 旧 `mergeExternalPayload` を `applyCanonicalPayload` に置き換え、HTTP(S) の `./data/summary.json` および `file://` の `data/summary_data.js` (`window.SUMMARY_DATA`) 取得時に `roles` / `events` / `streams` を正本で置換するよう修正。
   - 個人設定レイヤー（`oshiChannels`、`mutedChannels`、`bookmarks`、`watched`、`watchedEvents`、`memos`、`spoilerShield`、`pinnedStreams`）は保持。
   - 選択中配信や埋め込み再生中配信、フィルター値が正本から消えた場合のみ安全にフォールバック。
   - 手動 JSON インポート (`applyImport`) は差分マージ／完全上書きのまま自動同期と分離し、モーダルに「次回読み込み時は正本で自動同期される」旨の注記を追加。
2. **実ブラウザ自動同期テストの追加 (`tests/browser_sync_test.py`)**
   - Headless Chrome (Playwright) で古い `localStorage` と個人設定を事前投入し、HTTP・`file://`・実リポジトリデータの3シナリオで **37/37 PASS** を確認。
   - 既存トピックの訂正（見出し＋秒数）、削除トピック・削除配信・削除事件の消滅、消えた選択中配信の安全な再選択、個人設定のバイト一致保持とDOM表示（推し★・ミュート非表示・ネタバレマスク・メモ）を実地検証。
3. **旧収集器のガードと候補補助ツール (`summarize_streams.py` / `run_update.bat` / `README.md` / `tools/source_probe.py`)**
   - `summarize_streams.py` の既定出力を `work/candidates_summary.json` / `work/candidates_summary_data.js` に変更し、`data/summary.json` / `data/summary_data.js` への書き込みは終了コード `2` で拒否するガードを追加（`--out-json data/summary.json` でガード発動を実測確認）。
   - `summarize_streams.py` のヘルプ・docstring、`run_update.bat`、`README.md` に「未検証候補用で日次正本の生成には使わない」旨を明記。
   - 日次照合専用の補助CLI `tools/source_probe.py`（`meta` / `captions` / `window` / `transcribe` / `chatstart`）を追加。全出力を `.gitignore` 済みの `work/` に隔離し、正本には一切触れない。
4. **`config.json` への公式チャンネル追加**
   - Day 1 実アーカイブの `yt-dlp` メタデータから公式チャンネルURLを確認できた4名（ボドカ、イブラヒム、千燈ゆうひ、渋谷ハル）を `is_oshi: false` で追加（15名→19名）。
5. **再現可能なRemote環境設定 (`.agents/environment.json`)**
   - 新規Remoteセッションでも `ffmpeg`、`yt-dlp>=2025.1.0`、`faster-whisper` と `~/.local/bin` の `PATH` が自動復元されるよう設定し、2回連続実行で冪等性を確認。

---

## 2. Remote環境・情報源ごとの実地確認結果

ログイン回避・Cookie持ち込み・アクセス制限の迂回は一切行っていません。

| 情報源 / 機能 | 判定 | 実測結果・制約 | 代替案・精度への影響 |
|---|---|---|---|
| **Web検索 (`google_search`)** | **読めた** | `#VCRSTORY`、切り抜き、参加者まとめサイト（`ckworks.jp`、`streamerjournal.com`、`johotaxi.com` 等）を取得可能。 | 候補発見・参加者把握に十分機能。 |
| **公開ページ閲覧 (`google:browse`)** | **読めた** | `https://ckworks.jp/vinforadar/label/VCR_STORY` から配信一覧・時間・タイトル・再生数を取得可能。 | Xの代わりに当日の話題・配信候補の網羅に有効。 |
| **X (x.com) 公開検索・プロフィール** | **読めなかった** | `google_search` の `site:x.com` は 0件、`google:browse` の `x.com/search`・`x.com/room_vault` はログイン要求／ブロックで閲覧不可。 | **代替**: Web検索（YouTube切り抜き、`ckworks.jp`、`streamerjournal.com` 等）と公式チャンネル一覧で話題発掘を行う。X特有のリアルタイム短文ネタは拾い漏れ得るが、元配信照合の精度には影響しない。 |
| **YouTube メタデータ・チャプター・自動字幕** | **ほぼ読めた（開始時刻に制約あり）** | `yt-dlp` でタイトル・チャンネルID/URL・長さ (`duration`)・チャプター・日本語自動字幕 (`ja.json3`) を取得可能（Kamito 9h19m・ローレン 8h57m の全文字幕を数秒で取得）。ただし匿名リクエストでは `watch` ページが bot 確認 (`LOGIN_REQUIRED`) となり `release_timestamp` が `None` になる。 | **代替 (`start_iso`)**: `tools/source_probe.py chatstart` で `live_chat` リプレイ先頭数千件の `timestampUsec - videoOffsetTimeMsec` 中央値から開始時刻を秒単位（誤差数秒）で復元可能（Kamito: `17:42:00+09:00`、ローレン: `18:05:30+09:00` を実測）。丸い時刻の推測は不要。 |
| **Twitch VOD メタデータ・本人文字起こし** | **読めた（ローカルASRで本人文字起こし可能）** | `yt-dlp` で柊ツルギ VOD (`2957474270`) の正確な開始時刻 (`2026-12-13T18:03:16+09:00`) と長さ (`08:02:01`) を取得可能。Twitch自体には字幕なし。`tools/source_probe.py transcribe` で対象時間窓の `Audio_Only` のみを切り出し、`faster-whisper (small/int8)` で日本語文字起こしを実行したところ、**5分間（300秒）の音声を約4〜5分（CPU約1倍速）で高精度に文字起こしできた**。 | 本人文字起こし (`own_transcript`) が直接可能。さらに同席YouTube視点がある場合は、3点以上の短い窓（各30〜60秒）をASRして `verified_offset` を確定すれば、長尺配信でも高速かつ高精度にカバー可能。 |
| **`tools/sync_summary_js.py` / `tools/validate_summary.py`** | **動作OK** | `sync_summary_js.py` 実行後、`validate_summary.py --day 1` は `PASS: 0 errors, 0 warning(s)`。パイロット台帳 `reports/setup-pilot.evidence.json` を使った `--evidence` 検証もサブセットJSONで PASS を確認。 | 毎朝の品質ゲートとしてそのまま運用可能。 |
| **GitHub push 権限（既定ブランチ含む）** | **push可能** | `gh auth status` で `taiyaki-jpg` ログイン済み。`permissions.push=true` / `admin=true`、`main` ブランチ保護なし、`git push --dry-run origin main` 成功。本セットアップのコミットで実pushおよび GitHub Pages 反映を確認。 | 毎朝の無人pushに対応可能。 |

---

## 3. パイロット照合結果（Day 1 実アーカイブ）

照合台帳: `reports/setup-pilot.evidence.json`（既存 Day 1 JSON の未検証タイムスタンプは変更せず、確認済み4シーンのみを台帳化）。

### Kamito（`yt_aph73rRZXxI` / 本人YouTube自動字幕 `own_captions`）

| Topic ID | JSON秒数 | 照合窓 | 直接確認した本人字幕の要旨 | 判定 |
|---|---|---|---|---|
| `kamito_d1_03` | `3601` (`01:00:01`) | `3560..3670s` | `3601s`「いって。これ死ねえんじゃねえのかよ。またシャかさんだ」→ `3613s` 自動蘇生 → `3623s`「プール清掃まで送ってくれませんか?」→ `3657s` 番号交換 | **一致** |
| `kamito_d1_10` | `12004` (`03:20:04`) | `11990..12100s` | `12004s` 警察がATM強盗通知で到着 → `12042s`「ドリルで思いきり壊しちゃってて」→ `12057s`「画面から手が離れないです」 | **一致** |
| `kamito_d1_13` | `17902` (`04:58:22`) | `17880..17940s` | `17907s`「おい、ガスが漏れて。ガス漏れだ。やばい」→ `17917s` ヘルス減少 → `17922s` エレベーター退避 → `17926s` ノリアキ呼びかけ | **一致** |

### 柊ツルギ（`tw_2957474270` / 本人Twitch音声窓ASR `own_transcript` ＋ ローレン視点5点オフセット照合）

| Topic ID | JSON秒数 | 照合窓 | 直接確認した本人音声ASRの要旨 | 判定・所見 |
|---|---|---|---|---|
| `tsurugi_d1_14` | `20763` (`05:46:03`) | `20640..20940s` | `20724s` ボドカ出血ダウン → `20741s`「ロウさん、ケツのとこにいる」→ `20764s`「収束してない」→ `20771s`「発砲してる発砲許可」→ `20847s〜20929s` ローレンへのツッコミと言い訳茶番 | **内容一致（ただし実測オフセットは +138s）** |

**重要な実測発見（Day 1 配布データのオフセット乖離）**:
- 柊ツルギ Twitch VOD の公式開始時刻は `2026-12-13T18:03:16+09:00`（長さ `08:02:01`）。Day 1 配布JSONの `18:30:00` / `08:00:00` は丸い値。
- ローレン YouTube VOD (`yt_b7bsBqCWZjQ`) の `live_chat` 由来開始時刻は `2026-12-13T18:05:30+09:00`。
- 同一シーン内の共通発言 **5点** で比較した結果、`ツルギ秒数 - ローレン秒数` は **+137s〜+141s（中央値 +138s）** だった（`20540→20681`, `20603→20741`, `20626→20764`, `20709→20847`, `20725→20862`）。
- 引き継ぎメモ記載の `+195s` とは約57秒ずれているため、Day 2 以降は必ず `tools/source_probe.py` で当日のアーカイブ同士を毎回新規に3点以上照合するか、Twitch音声窓を直接ASRする運用を徹底する。

---

## 4. 毎朝 06:10 JST 自動化の有効化判定と運用調整

### 判定: **条件付きで有効化してよい（ブロッカーなし）**

ビューアの正本同期、旧収集器ガード、YouTube字幕・`chatstart`、TwitchローカルASR、検証スクリプト、GitHub `main` 直接push のすべてが実地で動作した。

### 残る制約と推奨する運用調整

1. **X (x.com) は無人取得不可**
   - 話題発掘は `google_search`（YouTube切り抜き検索）、`ckworks.jp/vinforadar/label/VCR_STORY`、登録チャンネルの最新アーカイブ一覧で代替する。
2. **CPU上でのTwitch ASR時間と目標件数の現実的な目安**
   - 2 vCPU 環境では `faster-whisper (small/int8)` が約1倍速（5分窓で約4〜5分）。
   - したがって、**Kamito（YouTube字幕で高速照合）は目標通り 15〜20シーン**を十分確保できる。
   - **柊ツルギ（Twitch）** は、①同席YouTube視点（ローレン等）がある日は短いASR窓3〜4本（計2〜3分音声＝処理2〜3分）で3点オフセットを確定＋重要シーンを直接ASRすることで **10〜15シーン**、②完全ソロ回で同席YouTube視点がない日は時間制約から **5〜8シーン** を現実的な下限目安とし、未検証のまま件数合わせをしない。
   - 全体目標も、初回数日は **12〜20配信・50〜80シーン・6〜10事件** 程度を現実的な着地ラインとし、常に「正確さ＞件数」を優先する。
3. **YouTube `start_iso` の取得**
   - `yt-dlp` の `release_timestamp` が `None` になるため、新規YouTube配信は必ず `python3 tools/source_probe.py chatstart <URL>` で実開始時刻を取得する（丸い時刻を入れない）。
