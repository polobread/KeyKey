# 合併 master 後重建共用詞庫

離線訓練與模型規則開發已新增 [chichi77 單一 Python 入口](KEYKEY_MODEL_PIPELINE.md)，可從訓練文章一路生成、修正、刪減並驗證隔離候選；不依賴舊 Takao cooker。下列正式重建／發布 CI 仍維持現行設定，沒有隨離線工具遷移而切換或自動採用。

現行提交規則：重建產物與拒用報告都在工作分支 commit 和 push，再以 PR 合併到
`master`。PR 由使用者親自 review 和 merge，agent 不自行合併；不得直接 commit
或 push `master`，詳見 [AGENTS.md](../AGENTS.md)。

`.github/workflows/rebuild-keykey-db.yml` 將產物提交到 `codex/keykey-db-rebuild-…`
工作分支並建立 PR；維護者親自 review／merge。不直接推送 master、不啟用 auto-merge，
也不在產物 PR 建立時部署 CDN。Actions 需允許使用 GITHUB_TOKEN 建立 PR。

Workflow：`.github/workflows/rebuild-keykey-db.yml`。
只接受 `pull_request_target.closed` 且 `merged == true`、目標分支為 `master`，並且 PR
改動至少一個下列來源。開 PR、更新 PR、關閉但未合併、直接 push 或修改其他檔案都不重建。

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
不作觸發來源，也不要直接編輯產物取代上述來源。此設計避免產物回存後再次觸發重建。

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

McBopomofo、CIN、補充詞表、v2/v3/v4、保護字、cooker 程式與本 workflow 的合併變更
也會觸發重建。回歸用的 `typing_cost.py`、Guanyinma Rust 核心、`examples/typing-cost.rs`、
Cargo 設定／鎖定檔與 Rust 工具鏈變更也適用。公式或上游詞频改動仍須通過驗證；不是保證每次來源變更都會發布。

## 驗證與回存

PR 驗證與合併後重建均先依鎖定 Rust 工具鏈及 `Cargo.lock` 編譯 Guanyinma
`typing-cost` example，透過 `GUANYINMA_TYPING_ENGINE` 指定同一個執行檔；建置失敗即停止，
不回退 C++ 回歸引擎。既有量測工具測試也使用此 Rust 執行檔；不重跑完整核心矩陣。
編譯成功才開始 cooker，後續回歸共用同一執行檔。
每次建立獨立候選，驗證 SQLite、採用清單、來源雜湊、低順位候選分數與無 Bigram 邊，
再跑完整 131 篇固定回歸。文章間不共享學習，讀音參考固定。
正式門檻以目前共用 DB 為基準。兩組都排除已標註的人名及「她、他、時、十」的注音鍵與只修正這些位置的選字成本。同一次選字若也修到其他字，照常計入整次動作。
排除後的總動作增加至多 30 次可採用。完整動作、個別文章及核心／基本字的差異保留在報告供診斷。
驗證集至少包含 0001–0131，之後加入連續編號文章也會納入；排除 chat.md。
此為固定回歸，不宣稱是新盲測。

通過門檻且符合自動開 PR 的條件時，將 DB、採用／去重／降權／部分重疊清單、來源雜湊、cooker 報告、
完整回歸結果、v5 最新紀錄、Android 快取檔名及各平台模型列數一起提交到工作分支，再開 PR 合併回 master。
只 stage `generated-files.json` 列出的檔案。一般平台 build 仍只驗證與複製共用 DB。

所有新產生的 JSON 固定依 key 排序。發布判斷會比較 JSON 內容，欄位順序不同不算新結果；
完整比較報告中，單獨的回歸引擎執行檔與量測程式雜湊變動也不觸發發布。
manifest 中對這些報告的雜湊仍須正確綁定實際 bytes，僅在比較發布內容時改以正規化後的
報告內容判斷。資料庫、來源雜湊、政策、逐篇與逐字結果仍納入產物比較。
舊報告若因已採用模型造成比較基線移動，仍保留新的回歸證據。

固定回歸的正式總動作相同且顯示 `+0` 時，workflow 完成重建與驗證，在摘要記錄略過自動發布。
此時略過建立 commit、推送分支及開 PR。仍需採用的 DB 或 manifest 變更可依本機重建的
`--apply` 流程更新，再由維護者提交審查。

沒有實質變更時，`generated-files.json` 為空清單，`--apply` 不改寫目前 checkout 的產物，
workflow 不建立 commit、推送分支或開 PR。本次執行的完整報告仍保存在指定輸出目錄，
`build-report.json` 記錄是否需要發布、判斷原因與內容指紋。

同一份發布內容使用固定的 `codex/keykey-db-rebuild-<內容指紋>` 分支。已存在的相同 PR
直接沿用；已關閉或已合併的相同內容也不重新開 PR，避免重跑造成重複審查。
新內容才建立新 PR；不覆寫既有遠端分支、不強制推送，也不自動關閉舊 run-id 分支的 PR。

計分總動作超過門檻時仍成功產生 `rebuild-review/latest.json`、完整比較、候選採用／排除清單
及 cooker 報告，僅將這些 review 檔提交到工作分支，再以 PR 合併。原 DB、manifest、正式清單、
Android cache 及平台列數不動。驗證器以拒用報告中的原 DB 雜湊與當前來源雜湊綁定
「來源已改、模型未採用」狀態，因此舊 DB 仍可建置；再改來源而未重建則驗證失敗。

只有已合併事件的 job 取得 `contents: write` 與 `pull-requests: write`，
checkout 合併後的 master，並在提交前檢查 master 沒有前進。產物只推送到新的
`codex/` 分支，再建立以 master 為目標的 PR；不直接回存 master。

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

GitHub 事件條件依 [官方 merge 事件說明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#running-your-pull_request-workflow-when-a-pull-request-merges)。

## 隔離 Unigram／Bigram 規則保存

日常完整詞的生成、同音與延續路徑估分上限、語意過度生成裁剪，以及五階段 Bigram
刪減，詳見 [好打注音模型規則與重訓套用說明](SMART_MANDARIN_MODEL_RULES.md)。
文件附完整參數、原始生成器快照、唯讀選取器及凍結回放驗證入口。

這批規則仍是隔離候選，固定 131 篇相較正式 DB 為 +142，未通過 +30 採用門檻。
Unigram 快照綁定原隔離基底與 checkout，須移植及重新驗證；本節沒有啟用正式 cooker
或 CI 自動套用，也不取代上述單一詞條來源、固定 seed、回歸與人工採用流程。
