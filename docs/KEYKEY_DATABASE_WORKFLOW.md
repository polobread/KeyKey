# 合併 master 後重建共用詞庫

離線訓練與模型規則開發已新增 [chichi77 單一 Python 入口](KEYKEY_MODEL_PIPELINE.md)，可從訓練文章一路生成、修正、刪減並驗證隔離候選；不依賴舊 Takao cooker。下列正式重建／發布 CI 仍維持現行設定，沒有隨離線工具遷移而切換或自動採用。

現行提交規則：重建產物與拒用報告都在工作分支 commit 和 push，再以 PR 合併到
`master`。PR 由使用者親自 review 和 merge，agent 不自行合併；不得直接 commit
或 push `master`，詳見 [AGENTS.md](../AGENTS.md)。

`.github/workflows/rebuild-keykey-db.yml` 在 PR 和有相關變更合併至 `master` 時，
都呼叫同一支 `build-candidate.py`。驗證使用已審閱的固定詞庫資料列，候選與核對結果留在
runner 暫存目錄。正式詞庫仍依人工審閱流程採用。

下列來源屬於本機正式詞庫 cooker 的原始輸入。

| 可編輯來源 | 用途 |
| --- | --- |
| `DataSource/chichi77Collection/phrase.*.tsv` | 分類詞庫原詞、讀音、分類與來源詞頻 |
| `DataSource/CINReadingFrequency/cin-character-reading-frequencies.tsv` | 預設啟用的 CIN 逐字讀音替代詞頻，可明確關閉 |
| `DataSource/CINReadingFrequency/standalone-composition-review.tsv`、`standalone-composition-weights.json` | 單音節指定組字的審閱權重 |
| `DataSource/AISyntheticArticles/typing-articles-v[234].jsonl` | Bigram 訓練正文，內嵌人名範圍 |
| `DataSource/AssociatedPhraseCollectionNames.tsv` | 關聯詞分類顯示名稱 |
| `DataSource/AISyntheticBigram/common-unigram-supplement.tsv` | 經審閱的常用詞補償 |
| `DataSource/AISyntheticBigram/common-phrase-unigram.tsv` | 完整詞補充，`stage` 指定訓練前或訓練後寫入 |
| `DataSource/AISyntheticBigram/search-trend-unigram-source.txt` | 搜尋詞原始清單，目前 550 詞 |
| `DataSource/AISyntheticBigram/search-trend-reading-overrides.tsv` | 搜尋詞慣用讀音 |
| `DataSource/AISyntheticBigram/collection-unigram-overrides.tsv` | 分類詞中文化／特殊讀音 |

`collection-unigram.tsv`、`search-trend-unigram.tsv`、manifest、DB 與回歸報告是產物，
由 cooker 產出，來源修改依上表維護。

## 建置範圍、去重與候選降權

每次从 McBopomofo `phrase.occ`、`BPMFMappings.txt`、來源 CIN 及既有小型補充詞表
重建 Unigram。固定 Git commit `63a5a33beb5a24a23c91cd74d5ff021c65affde2` 的 DB
只提供其他輸入法／服務資料表和固定 benchmark 讀音參考；其 Unigram、Bigram 均清空重建。
不需要舊 `c29d06c7…` 暫存 DB，也不沿用前次自訂詞，刪除來源詞不會殘留在模型中。

依序處理搜尋詞、經審閱的完整詞補充與分類詞。搜尋數量和分類檔案數量不寫死。
特殊詞先依 `collection-unigram-overrides.tsv` 中文化，再以完整詞文字去重。
小麥／既有詞優先，其次搜尋來源、分類檔名順序；既有詞不因分類來源重複而加分。
不可編碼的新讀音會使建置失敗，需在來源或覆寫表修正，不自動猜讀音。

`unigram_collisions.py` 使用小麥正詞頻、可編碼的 1–7 字詞作為碰撞基準，聲調必須相同：

1. 完整詞讀音相同、文字不同：保留為低順位候選，例如「桐人」排在「同人、同仁、瞳仁」後。
2. 雙方任意連續兩字讀音相同、文字不同：記錄衝突。新詞本身只有兩字時降權；
   三字以上完整詞只記錄片段重疊，不因片段而刪除或額外降權。
   例如「亞絲娜／亞斯」、「刀劍神域／神諭」保留完整詞，可以在完整讀音時勝過拆字組合。
3. 同字同音共用片段不算衝突；小麥詞頻 0 不納入基準。不把兩個獨立單字任意組成衝突詞。

`custom-unigram-excluded.tsv` 保存去重後未重複加入的來源列：`existing`、`duplicate`。
`custom-unigram-downranked.tsv` 保存保留且降權的同音詞；
`custom-unigram-partial-overlaps.tsv` 保存長詞的兩字部分重疊診斷。每個衝突對象各列一行，
含來源檔與行號、原詞、中文化詞、完整讀音、衝突片段位置（從 1 起算）、小麥完整詞、
讀音、片段及詞頻；因此清單行數不等於詞數。
搜尋與分類採用清單分別為 `search-trend-unigram.tsv`、`collection-unigram.tsv`。
關聯詞表仍依原分類來源維護；本過濾規則針對自動組句 Unigram。

台灣、港澳與中國用語的普通新增詞採用來源 TSV 的詞頻，其餘分類的普通新增詞使用詞頻 1。
搜尋詞頻依 2,300 篇的出現次數，範圍 1–100。
`SmartMandarinCooker.rb` 使用過濾後普通詞及 v2/v3/v4 共 2,300 篇建模，
再套用既有 document-frequency、基本字保護與常用詞補償公式。
131 篇驗證文章不參與 Bigram 建模。

正式重建直接讀取 v2／v3／v4 的 JSONL 正文。全文以全型 `〖姓名〗` 標記人名，
建模與文件頻率統計會跳過標記範圍，切斷兩側的詞語連接並保留原有句界。
既有 `⟦姓名⟧` 也可讀取。巢狀、不成對或內容空白的標記會使建置停止並顯示行號。
2,300 篇訓練文章共標記 30,081 處，131 篇驗證文章共標記 1,144 處。明德等單獨使用的名字也依上下文標記。搜尋詞的 Unigram 次數照原始正文計算，先移除起訖符號。

`common-phrase-unigram.tsv` 中的 `pre-training` 詞條沿用原有審閱規則，
「舊的」新增至訓練詞表，「新的」保留原詞頻。正式重建在 Bigram 及低順位詞處理完成後，
先套用單音節指定組字的審閱權重，再依 `post-training` 列寫入或調整「另一位」等完整詞。
這些詞按各自的 `target_count` 計分，只更新 Unigram。兩份來源皆綁入模型 manifest。

`--training-articles` 可依序指定 v2／v3／v4 替代檔案供獨立重建。
固定 131 篇的人名計分方式見[動作計分說明](../DataSource/AISyntheticBigram/TYPING_COST.md#排除人名的成本)。

動漫詞與需降權的碰撞詞於普通詞與 Bigram 都完成後才加入，不參與斷詞、讀音證據或
Bigram 邊。其詞頻最多為 0.01，且分數至少比既有完整同音詞低 2 個 log10 單位（100 倍）。
沒有完整同音詞時不設拆詞分數上限，讓「亞絲娜」「刀劍神域」可由完整讀音命中。
`target_count` 記錄最終浮點等效詞頻。低分只影響預設排序，保留候選供使用者主動選字學習。
既有小麥詞即使出現在動漫來源，也保留原詞條。

三份人名來源 `phrase.people-contemporary.tsv`、`phrase.people-oldnews.tsv`、
`phrase.people-history.tsv` 的新增詞同樣於 Bigram 完成後才加入 Unigram，
不影響訓練斷詞、讀音證據或 Bigram 邊。普通人名詞頻至多 1，碰撞／動漫人名至多 0.01。
分類為「人名…」或來源符合 `phrase.people-*.tsv` 都適用；同一人名若先從搜尋詞加入，
仍按人名規則處理。已在小麥的同文字人名保留既有詞條，不重複加分。

## 本機正式來源重建與審閱

`rebuild-keykey-db.py` 是正式來源的本機重建工具。以鎖定 Rust 工具鏈及 `Cargo.lock`
編譯 Guanyinma 的 `typing-cost`，再用 `GUANYINMA_TYPING_ENGINE` 指定回歸引擎。
每次建立獨立候選，驗證 SQLite、採用清單、來源雜湊、低順位候選分數與無 Bigram 邊，
再跑完整 131 篇固定回歸。文章間不共享學習，讀音參考固定。
正式門檻以目前共用 DB 為基準。兩組都排除已標註的人名及「她、他、時、十」的注音鍵與只修正這些位置的選字成本。同一次選字若也修到其他字，照常計入整次動作。
排除後的總動作增加至多 30 次可採用。完整動作、個別文章及核心／基本字的差異保留在報告供診斷。
驗證集至少包含 0001–0131，之後加入連續編號文章也會納入；排除 chat.md。
此為固定回歸，不宣稱是新盲測。

通過門檻時，`generated-files.json` 列出可回存的 DB、採用清單、回歸結果、
v5 紀錄及 Android 快取識別。內容超過門檻時，只列審閱報告。
維護者可以依實測人工決策，並在獨立輸出目錄用 `--max-regression-actions` 指定該次門檻。

## 已審閱的 GPT 切詞候選

PR 與合併至 `master` 的 workflow 共用同一個匯入步驟。其輸入是已實測的
**142,753 筆 Unigram、828,219 筆 Bigram**，和固定版本的其餘九張 SQLite 資料表。
兩份 `approved-*.jsonl.gz` 提供已定稿的文字、讀音鍵、`probability`、
`backoff` 與原始資料列順序。浮點值以精確的十六進位形式往返匯出及匯入。
舊的切詞統計與權重覆寫資料保留於審閱紀錄，正式候選的匯入只使用定稿資料列。

本機和 CI 使用同一個入口。

```sh
python3 -B DataSource/AISyntheticBigram/review/gpt-cut-isolated/build-candidate.py \
  --fetch-pinned-base --output /tmp/keykey-review-candidate
```

`candidate-verification.json` 核對基底、資料庫 schema、SQLite 完整性和 11 張表逐列的
完整精度雜湊。SQLite 重新排頁會改變檔案雜湊，採用依精確資料列、權重與回放對照。
工作流程產出候選供人工審閱，平台打包繼續讀取共用的正式 `KeyKey.db`。

## CIN 逐讀音詞頻來源

Ruby cooker、來源重建入口及 Actions 預設啟用
`DataSource/CINReadingFrequency/cin-character-reading-frequencies.tsv`。
它以「字＋讀音」取代估算詞頻，讓 Unigram 與 Bigram 共用同一計分權重；
不修改整字來源詞頻或總分母。finalize 前後會驗證指定詞頻沒有被覆寫。
模型 manifest、來源報告與拒用報告會綁定本次啟用的 TSV 雜湊。

使用 `--no-cin-reading-frequencies` 可沿用原算法；
`--cin-reading-frequencies PATH` 可指定 checkout 內的另一張表。
停用時不讀取或驗證該表。資料格式與限制見
[CINReadingFrequency README](../DataSource/CINReadingFrequency/README.md)。
僅完成接線不代表新模型已通過回歸或已發布。

## 本機執行

需要完整 Git 歷史、Python 3.10+、Ruby、C++17 compiler、SQLite 開發套件，
以及 `Source/Guanyinma/rust-toolchain.toml` 鎖定的 Rust 工具鏈。
必須指定尚不存在的輸出目錄：

```sh
export CARGO_TARGET_DIR="$PWD/DataSource/AISyntheticBigram/.typing-cache/guanyinma"
(cd Source/Guanyinma && cargo build --locked --release --example typing-cost)
export GUANYINMA_TYPING_ENGINE="$CARGO_TARGET_DIR/release/examples/typing-cost"

python3 -B Source/Distributions/Takao/DatabaseCooker/rebuild-keykey-db.py \
  --output /tmp/keykey-rebuild --jobs 8

# 驗證完成後才把產物更新到目前 checkout
python3 -B Source/Distributions/Takao/DatabaseCooker/rebuild-keykey-db.py \
  --output /tmp/keykey-rebuild-to-checkout --jobs 8 --max-regression-actions 30 --apply
```

也可使用 `make -C Source/Distributions/Takao/DatabaseCooker rebuild-custom OUTPUT=/tmp/keykey-rebuild`。
`--apply` 只更新 `generated-files.json` 中列出的產物，不 commit、push 或變更遠端。

## 正式重建結果

「台灣用語」收錄 1,368 筆詞條，包含 112 筆大專院校簡稱。另有 74 筆雙字常見名字，
其中 22 筆沿用既有詞條，52 筆在 Bigram 訓練完成後加入 Unigram。
「港澳用語」收錄 334 筆詞條，新增 299 筆 Unigram，35 筆沿用既有詞條。
「中國用語」以繁體收錄 427 筆，相較前一版 DB 新增 285 筆 Unigram，142 筆已收錄。
共用 DB 有 120,781 筆 Unigram、870,633 筆 Bigram，
SHA-256 為 `16af45d4da0043d3e074523f130a0322aa1c9e7eb043b65bcaf7d819ac7841dd`。

四份詞庫與補詞搬移合併後，相較 PR 115 原本的 DB，固定 131 篇正式計分由 318,423 次增為 318,425 次（+2），
通過最多增加 30 次的採用門檻。正式計分有 2 篇改善、126 篇持平、3 篇退步。第 11、30 篇各少一次「瓶」的修正，
第 47 篇多一次「記」的修正，第 48、128 篇各多一次「碼」的修正。每次修正各需 2 次操作。
完整計分由 334,772 次降為 334,560 次（−212），17 篇改善、111 篇持平、3 篇退步。
[逐篇與逐字回歸明細](../DataSource/AISyntheticBigram/collection-unigram-validation.json)

## 先前分類詞庫重建

第 131 篇由使用者新增，只供驗證，與訓練沒有整篇或 20 字以上相同段落。
舊「碰撞即刪整詞」規則造成 131 篇 +69，其中第 131 篇 +65，因此未採用。
改為保留同音低順位候選後，131 篇相對原 `573f733b…` DB 為
333,550 → 333,566（+16）；8 篇改善、116 篇相同、7 篇退步，通過 30 次門檻。
第 131 篇從原先 +65 降為 +16，剩餘差異是低分「亞絲娜」需要 8 次整詞選取，
每次點開候選與選字共 2 次動作。完整詞可選，但低分仍可能使拆字路徑成為預設。

接著將三份人名的新詞移至訓練後加入，131 篇全部不變（333,566 → 333,566）。
最終 DB 為 `1ffa53b37c8293b705d9bc0afafa24096d5ad53d35f971be1235beb17c59e2a1`，
119,159 Unigram、883,372 Bigram；分類新增 4,765 詞、搜尋新增 157 詞。
動漫新增 2,209 詞；三份人名 314 筆中 304 筆已存在，10 筆訓練後加入。
碰撞詞保留較後候選，去重與降權名單分開保存。

[最新人名調整差異](../DataSource/AISyntheticBigram/rebuild-review/latest.json)及
[第 131 篇歷次分析](../DataSource/AISyntheticBigram/rebuild-review/tw-corpus-0131-analysis.json)。
本機完成來源 cooker、固定回歸、閾值與寫檔分流測試、workflow 語法檢查；
[首次遠端重建](https://github.com/polobread/KeyKey/actions/runs/36967861944)
通過 27 項 cooker 測試，但 Ubuntu 編譯回歸引擎時誤用 Windows 標頭而中止，未回存產物。
已補上 Linux 的 POSIX 標頭與時間戳處理，並加入 cooker 前的編譯步驟。
修正已在 Ubuntu 24.04 驗證編譯、快取重用及「可以／有趣」輸入，macOS 引擎編譯也通過；
完整 131 篇回歸留給合併後的 workflow，不額外追加平台／模擬器驗證。

## 隔離 Unigram／Bigram 規則保存

日常完整詞的生成、同音與延續路徑估分上限、語意過度生成裁剪，以及五階段 Bigram
刪減，詳見 [好打注音模型規則與重訓套用說明](SMART_MANDARIN_MODEL_RULES.md)。
歷史參數、來源快照與驗證紀錄保留於該文件；目前統一入口及使用方式見
[Python 模型建置流程](KEYKEY_MODEL_PIPELINE.md)。

這些工具產出隔離候選，正式詞條來源、DB、CI 與人工採用流程依本文件維持。
