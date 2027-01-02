# chichi77 Python 模型建置流程

離線建模、Unigram／Bigram 修正、通用生成與刪減、SQLite 驗證及固定文章回歸，統一由 `Source/Cooker/chichi77/build.py` 執行。第一個位置參數是動作；每次都讀取 JSON 設定。建模不呼叫 Rust Bigram builder、Ruby 或舊 Takao cooker，也不 import 舊 cooker 模組。實際試打使用鎖定的 Guanyinma Rust `typing-cost`，每篇、每個模型都是新程序並停用學習。

這個入口只產出隔離候選。正式語料、共用 DB、平台快取與發布 CI 不由此工具修改，也不執行 Git commit、push 或建立 PR。舊正式 CI 尚未切換；採用與發布仍須另外核准。

## 動作與單一入口

需要 Python 3.11+，使用標準函式庫，不需要 pip。all／validate 自動準備 Rust 評測工具或驗證指定的既有工具；check 只檢查來源、工具鏈並列出準備需求，不下載或編譯。build 不需要 Rust。引擎只負責評測。

從 repository 根目錄執行：

```sh
python3 -B Source/Cooker/chichi77/build.py check
python3 -B Source/Cooker/chichi77/build.py all
python3 -B Source/Cooker/chichi77/build.py build
python3 -B Source/Cooker/chichi77/build.py validate \
  --database Installer/local-builds/某次建模輸出/candidate.db
```

| 第一參數 | 行為 | 輸出與界線 |
|---|---|---|
| `all` | 訓練文章 → 詞庫 → Bigram → 修正 → Unigram 生成 → 五輪刪減 → 完整性 → 原生回歸 → 報告 | 產出隔離 `candidate.db` 及 +30 門檻判斷，不自動採用 |
| `build` | 同一套建模與規則，執行到完整性檢查及報告 | 產出隔離 `candidate.db`，明列 `not-evaluated`；沒有通過動作門檻的聲明 |
| `validate` | 唯讀檢查指定候選，再與正式 DB 跑共同凍結讀音的回歸 | 只輸出評測報告，不重建、不修改或複製指定 DB；不需要訓練文章／roster |
| `check` | 檢查設定、階段依賴、來源清單、檔案、引擎及整份修正表 | 保存檢查報告，不建模、不執行評測 |

`--config` 預設讀 `config/pipeline.json`。`--engine`、`--output`、`--source-root`、`--jobs`、`--database` 都是明確覆寫，不必每次傳入；`--database` 僅適用 `validate`。沒有動作參數時顯示用法，不會默默開始建模。一次呼叫選一個動作。

## 設定檔與相對路徑

預設設定內使用相對路徑，沒有綁定開發者電腦的絕對路徑。已登記的輸入、規則與 runtime 路徑皆以**宣告該值的 JSON 檔所在目錄**為基準。繼承時先解析各檔自己的路徑，再深度合併；子設定搬到其他目錄不會改變父設定路徑。字典逐層合併、陣列整份取代，循環繼承會失敗。

```json
{
  "runtime": {
    "source_root": "../../../..",
    "output_root": "../../../../Installer/local-builds/chichi77",
    "engine": null,
    "candidate_database": null,
    "jobs": 8
  }
}
```

未指定 `--output` 時，在 `runtime.output_root` 下建立含 UTC 時間、動作與隨機識別的全新目錄，console 第一行會列出完整位置。輸出仍限制在本 repository 的 `Installer/local-builds/` 內；拒絕覆寫與符號連結跳出範圍。CLI 路徑覆寫以執行時工作目錄為準；設定內路徑不受工作目錄影響。所有實際使用路徑以絕對路徑寫入 log。

保留 `${repo}`、`${source}`、`${cooker}` 作既有自訂設定的明確根目錄變數；預設設定不用這些變數。`--source-root` 只重定位已登記的訓練與詞庫來源，不移動正式 reference、驗證文章或 cooker 自己的 roster／規則。額外 plugin 的輸入放在頂層 `paths` 字典，透過 `env.path(env.config['paths']['名稱'])` 取得，同樣享有繼承、預檢與路徑紀錄；plugin 的任意 `options` 不猜測哪些字串是路徑。

`resolved-config.json` 保存合併後設定與 `_invocation` 的實際動作、來源、引擎、輸出及並行數；設定繼承檔都納入輸入雜湊。

## master 來源與乾淨 clone

master 已保存 2,300 篇訓練切詞文章（v2/v3/v4 為 1,650／350／300 篇），沿用既有目錄，不另存語料副本。工作分支尚未包含來源時，可從固定 master revision 匯出 DataSource 與 Source/DataTables 至全新隔離目錄，再用 --source-root 指定。原稿和切詞文章均取自 Git，不用工作區 symlink 或未提交目錄替代。

例如在 repository 根目錄匯出既有來源（先核對並記錄 origin/master 的 commit；輸出目錄須為全新目錄）：

    mkdir -p Installer/local-builds
    mkdir Installer/local-builds/master-source
    git archive origin/master DataSource Source/DataTables Source/Guanyinma Source/Shared | tar -x -C Installer/local-builds/master-source
    python3 -B Source/Cooker/chichi77/build.py all --source-root Installer/local-builds/master-source

--source-root 只換訓練／詞庫來源，正式 reference DB 和驗證正文仍按原設定。已同步 master 來源時直接執行 all。這是使用 Git 中既有資料，不修改正式語料。

## 原生評測工具準備

預設 runtime.engine 為 null。native_engine.crate 指向 Source/Guanyinma，native_engine.cache_root 指向 Installer/local-builds/chichi77-native，兩者仍以宣告設定檔為路徑基準，不隨訓練來源覆寫移動。features 預設空陣列，沿用 system SQLite。

需先安裝 rustup、rust-toolchain.toml 宣告的版本，以及平台連結器／編譯工具和 SQLite 開發環境。入口不自動安裝全域工具鏈或系統套件；缺少時列出實際命令與錯誤。Cargo 初次需網路下載 Cargo.lock 鎖定依賴。CARGO_HOME、CARGO_TARGET_DIR 與編譯暫存均在 repository 的隔離快取，不使用既有全域 Cargo 產物。

all／validate 核對 Rust 來源、build.rs 及兩份 shared Cangjie header、Cargo.lock、工具鏈、host、feature 和準備程式身分，再選擇快取。未命中時使用已安裝工具鏈的真實 cargo／rustc，以 --locked --release --example typing-cost 建置；不經由會自動安裝工具鏈的 shim 編譯。console 串流顯示 Cargo 訊息、等待進度、來源及快取產物路徑。

receipt.json 綁定完整來源身分及 binary SHA-256；使用前驗證，binary 或紀錄異常會報錯，不默默覆寫。新來源產生不同快取鍵。共用快取以鎖目錄序列化；程序異常留下鎖時，先確認無執行中編譯，再由使用者移除報錯路徑。編譯失敗不發布成功 receipt。

check 不建立快取，可報告 build-required 或 cache-hit。指定 --engine／runtime.engine 時，必須提供 validation.engine_sha256，仍驗證檔案及雜湊；外部 binary 的來源需另行固定。來源建置模式的當次 binary SHA 與來源身分保存在 native-engine.json、summary.json 及評測 identity。

訓練 --source-root 不改變評測核心。重播既有基準時，native_engine.crate 必須指向該基準使用的已提交核心快照；不同核心版本的動作數要分開標示，不能直接當成模型退步或改善。

例如上述快照同時匯出 Guanyinma／Shared 後，可在 Installer/local-builds/master-evaluator.json 使用此設定，再以 --config 選取：

    {
      "extends": "../../Source/Cooker/chichi77/config/pipeline.json",
      "native_engine": {"crate": "master-source/Source/Guanyinma"}
    }

這只選擇隔離評測來源，不修改產品核心。receipt 與評測 identity 保存實際使用的原始碼、工具鏈和 binary SHA；比較回歸時先核對這些身分。

本機 SDK／系統 SQLite 仍是原生執行環境。來源與產物可核對，不代表跨作業系統產生相同 binary SHA。

## 從頭重建的來源與階段

`all`／`build` 從 `raw_lexicon` 登記的原始詞頻、讀音、CIN、搜尋及分類詞庫建立當次 Unigram。正常執行不讀保存的 `inputs/unigrams.tsv.gz`，也不讀正式 manifest 的總詞頻；roster 和分母皆為輸出產物。沒有 Rust Bigram builder、Ruby、舊 Takao cooker 或本機歷史實驗腳本的執行期依賴。

流程：原始詞庫／CIN與文章 → source CIN 校準 → 基礎 Unigram 與來源合併 → 訓練詞界補詞／上下文讀音／詞素展開及審閱 → Bigram → 訓練後人名、動漫、碰撞詞與審閱權重 → 127 筆特別修正 → 日常 Unigram 生成 → 五輪 Bigram 刪減 → 完整性與回歸。

原始輸入包括 `phrase.occ`、`BPMFMappings.txt`、`bpmf-ext.cin`、`supplemental-lexicon.tsv`、`numeric-unit-lexicon.tsv`、搜尋原清單及讀音覆寫、分類來源與中文化覆寫、既有常用詞／完整詞補充，以及已審閱的組字權重。分類檔名及來源原列順序決定優先序，不把同詞來源次數累加。人名、動漫與碰撞詞維持訓練後加入；完整詞補充的保留鍵是「文字＋完整讀音」，不連帶排除同文字的其他正常讀音。

整字次數只按文字計入總分母一次，不因多讀音倍增。一般分數為 `log10(word_count/N)+log10(reading_weight)`；多音單字保留既有詞組讀音證據及 1,000／0.85 上限。CIN 校準直接由原始 CIN／整字次數重算，沿用 Decimal 與 0.9 規則，指定字音取代原估計且不重新分配其他讀音。當次總量與逐詞來源寫入 `sources/unigram-metadata.json`、`sources/word-sources.jsonl`。

訓練補詞從登記文章的明確詞界重算文件支持、原句讀音、已知詞素及同音上限。既有的直接審閱讀音、詞義群、其他詞義排除、字形變體與單音節可輸入支持都在規則資料，沒有保存完整 scored roster 作替代。未知讀音列待審；新文章不自動呼叫外部 AI。歷史字形／讀音資料只記錄先前已審閱的範圍，沒有新增數值窮舉。

正式 DB 既有路徑只唯讀提供 schema／非模型表及評測基準，候選模型表全部清空重建。日常 Unigram 生成只用當次來源與候選去重，不再從正式模型取詞或 Bigram 集合。其他輸入法與服務表維持 seed；這個範圍沒有改六平台或正式發布 CI。

`inputs/unigrams.tsv.gz` 和其 provenance 保留作外部遷移對照，退出正常輸入，沒有自動回退。詞音鍵、分數、backoff、順序、資料列數與原生結果都須對帳；142,683／722,024 不是強制收斂目標。新增或刪除來源、改詞頻、更新 CIN 都可能產生可檢視差異，不能從快照留下已刪詞。

## 設定與規則位置

| 位置 | 維護內容 |
|---|---|
| `config/pipeline.json` | 階段、訓練／分類來源、驗證資料、引擎身分、分數參數與 runtime 路徑 |
| `config/retained.json` | 繼承完整來源設定，配合明確的固定來源副本作對照，不載入凍結 roster |
| `rules/corrections.tsv` | 70 筆新增 Unigram、2 筆 Unigram 調分、55 筆 Bigram 調分及後續已審閱修正 |
| `rules/actions.json` | 完整詞生成、Unigram 分流、估分、同音／後文保護、日常語意篩選 |
| `rules/pruning.json` | EOS、完整詞、fallback、context、BOS 順序與保護範圍 |
| `rules/numbers.json`、`rules/geography.json` | 數詞／單位／接續及地名抑制政策 |
| `rules/lexicon.json`、`rules/reading-aliases.json` | 詞庫尺度、訓練後人名／動漫／碰撞詞與已驗證讀音 alias |
| `rules/validation-corrections.json` | 已核准 89 處語句修訂，只套用輸出目錄內驗證副本，43 處待判斷保留 |
| `inputs/provenance.json` | 舊 roster 的外部對帳身分，不作正常輸入 |
| `raw_lexicon` 設定 | 原始次數、映射、CIN、搜尋／分類／補充及審閱來源，相對路徑沿宣告檔解析 |
| `rules/unigram.json` | 來源讀音分配、CIN 比例、文件支持估分、字形變體與既有明確詞的原始推導 |
| `rules/training-readings.json` | 既有直接讀音、詞義限制、詞素展開審閱與可輸入支持，不含整份固定分數模型 |

一般新增詞仍只維護 `DataSource/chichi77Collection/phrase.*.tsv`。同文字既有詞保留；分類別名沿用 `collection-unigram-overrides.tsv`。普通人名、動漫與需降權碰撞詞於 Bigram 訓練後加入，不參與訓練；完整同音、兩字部分碰撞及長詞診斷依既有政策分流。修正表已聲明新增的詞保留給指定階段，留下 `reserved-reviewed-correction` 記錄。

## 增加訓練文章

在 `training_sources` 登記來源，或加入確定要納入的既有 glob。訓練沒有固定 2,300 篇上限，722,024 也是歷史對帳結果，不是強制目標。

```json
{
  "id": "new-daily-articles",
  "role": "training",
  "glob": "../../../../DataSource/MyTraining/*.md"
}
```

Markdown 需有明確空白詞界；標題不計，標點切句，`〖姓名〗`／`⟦姓名⟧` 切斷訓練連接且不造出假的 BOS／EOS。有原稿可登記 `original_directory` 核對切詞不改字，以及提供含 `prompt_id`、`text` 的 `prose_jsonl`。沒有原稿配對則以移除切詞空白的正文作 Unigram 證據。

來源 ID、文章 ID 或檔案重複會失敗；`role` 必須為 training，`tw-corpus-*` 不得混入訓練。建模會核對與驗證相同正文或 20 字片段；相同正規化行及姓名位置只計一次。raw observation、cap 後 count、document support、完整詞界 support 分開記錄。缺詞庫端點／讀音只列抑制統計，不猜讀音或跨接。

## 特別修正與套用對帳

`rules/corrections.tsv` 必填 `id`、`action`、`phase`、`qstring`、`previous`、`current`、`probability`、`reason`；可填 `expected_probability`，新增 Unigram 可填 `backoff`（預設 0）。

- action：`add-unigram`、`set-unigram`、`remove-unigram`、`add-bigram`、`set-bigram`、`remove-bigram`。
- phase：`pre-training`、`post-training`、`post-generation`、`post-pruning`。
- Unigram 用完整讀音鍵＋文字，Bigram 用兩側讀音鍵與前後文字；新增須不存在，修改／刪除須精確命中一列。
- 開跑前檢查**整份表**：未知階段／動作、重複 ID、同階段同鍵衝突、不完整欄位及非有限分數直接失敗，即使錯誤位於另一個階段也不跳過。
- `all`／`build` 的階段計畫須涵蓋所有修正；套用後逐 ID 對帳，漏套或重複套用會失敗。`check` 只檢查計畫，`validate` 只查表是否合法、明列不套用任何修正。
- 輸出每筆 before／after／理由及 `correction-coverage.json`，不能只靠總筆數宣稱沒有漏搬。人名、動漫及碰撞詞仍不得在訓練前加入。

一般加詞用分類來源；只有已審閱特別修正才用此表。刪除詞庫端點卻未處理相關 Bigram，完整性檢查會失敗。

## 擴充模組

各 stage 接受 `Context` 與 `options`，回傳可 JSON 序列化結果。新模組放 `keykey_model/plugins/`，用 `@stage('名稱', requires=('前置類型',))` 註冊，在設定 `plugins` 明列完整 package 名，並於 `stages` 指定 id、type、options。輸入路徑放 `paths` 登記。未知 type、重複 ID、前置依賴或順序錯誤會中止，不用任意 eval 或 shell 字串。

來源層包括 `raw_lexicon`、`cin_sources`、`lexical_sources`、`training_vocabulary`、`reading_policy`、`phrase_supplements`、`reviewed_weights`。現有模組包括 `configuration`（設定／路徑）、`preflight`（動作輸入）、`pipeline`（階段／動作）、`corpus`、`lexicon`／`collisions`、`corrections`、`bigram`／`numbers`、`unigram_generation`／`calibration`／`commonness`、`evidence`／`segmentation`／`frozen_paths`、`pruning_rules`、`database`、`readings`／`names`／`reading_frequencies`、`replay`／`scoring`／`metrics`／`validation`、`logging`。

## Log、路徑與隔離

Console 顯示動作、輸出完整位置、各階段 BEGIN／END、耗時、進度、新增／刪減數及所有流程檔案路徑。讀取、建立、寫入、刪除、改名、執行分別記錄；相同操作／路徑去重，總清單保留存取次數。

- `run.log`：console 同內容；錯誤含 traceback、階段及路徑。
- `files.jsonl`、`files.json`、`run.json`：檔案事件、彙整、輸入 SHA-256、成功／失敗及動作。
- `resolved-config.json`、`input-checks.json`：解析後設定、實際覆寫、來源清單及規則計畫。
- `corpus/`、`stages/`：當次訓練正文、詞對、各階段候選、逐筆修正／刪減與證據。
- `validation-corpus/`、`benchmark/`：隔離修訂文章、共同凍結讀音、正式／候選完整 trace 及逐篇／逐字差異。
- `summary.json`、`REVIEW.md`：依動作明列 checked、not-evaluated、within-threshold 或 rejected，沒有自動採用。

Python 寫入限輸出目錄及原生準備期間明確開放的隔離快取，可寫 SQLite 仍限輸出目錄；輸入唯讀並核對前後雜湊；SQLite journal／temp store 使用記憶體。最終建模候選 VACUUM 前後比較 schema、所有表、rowid 與浮點值。Rust 的執行檔及資料輸入先明確登記，其系統動態函式庫存取不是 Python audit hook 的 OS 追蹤範圍。失敗保存 manifest，已出現的最終產物改名 failed-*，不宣稱完成。


來源產物另包括：

- `sources/cin-character-reading-frequencies.tsv`、`cin-report.json`：當次從原始 CIN 重算的字音權重與去重。
- `sources/base-unigrams.tsv.gz`、`training-unigrams.tsv.gz`、`unigrams.tsv.gz`：來源基礎、訓練詞彙與修正後 roster，gzip 使用固定時間戳，不依賴輸出目錄名稱。
- `sources/training-unigrams.json`、`training-readings-rejected.json`、`training-words-deferred.json`：每筆來源、文件支持、讀音方法與待審／拒用原因。
- `source_build`：最終報告記錄分母及當次 CIN 權重雜湊。獨立 `validate` 優先驗證並使用候選旁的相同權重；候選或權重過期就中止。沒有這份來源報告的外部候選，使用明確設定的 reference 讀音表。

已審閱組字權重的 Unigram 層按新總量重算；其歷史基準 Bigram 分數不貼回新的 GPT Bigram，現行 Bigram 仍由已保留建模規則與特別修正表產生。審閱的來源前置條件過期時報錯，不自動提高詞頻或放寬門檻。

## 重現與驗證

```sh
python3 -B Source/Cooker/chichi77/build.py all \
  --config Source/Cooker/chichi77/config/retained.json \
  --source-root Installer/local-builds/action-combinations-v1/source \
  --output Installer/local-builds/chichi77-retained-001

PYTHONPATH=Source/Cooker/chichi77 python3 -B -m unittest discover \
  -s Source/Cooker/chichi77/tests -v
```

兩個 profile 都從原始來源重算。固定來源對照使用獨立來源副本；工作區設定讀目前來源。舊 roster、DB、rowid 與歷史數量只作外部對帳，不當訓練目標。

`bigram.math_backend` 明列 `pow`（Python 預設）或系統 `exp10`，沒有隱藏回退；Python／libm 與 SQLite 布局可能造成位元差異。須比較鍵、rowid、分數、schema、其他表與原生重播，不從舊 DB 抄回分數湊一致。

固定 131 篇：settle=5、buffer=10、每頁 8 候選；排除標記姓名與「她、他、時、十」的專屬輸入／修正，混合修正保留整次成本，完整動作另列。文章已審閱，是回歸而非新盲測。動作增加超過 30 次標示 rejected 並保留隔離證據；即使通過也不代表已採用正式 DB。

乾淨驗證涵蓋：預設 TMPDIR 的全部測試；空快取 all 自動建置與完整回歸；後續 validate 重用快取且不編譯；正式 DB 和 Git 來源雜湊不變；候選仍留隔離；repository .gitignore 能排除 Installer/local-builds，無須本機 .git/info/exclude。提交前使用相同內容快照驗證，提交後從該 commit 的乾淨 clone 核對內容與入口。

原創／移植程式沿用 MIT 著作權說明；詞庫、AI 文章及衍生資料沿用 `LICENSING.md` 和各來源授權。


## OpenData 的固定來源統計

Open Data 是可選訓練來源，由設定檔明確選用；目錄存在與否不會自動切換模式。

| 設定檔 | 訓練輸入 | Open Data 需求 |
|---|---|---|
| 預設 `config/pipeline.json` | 既有 2,300 篇 AI 切詞文章與原始詞庫 | 不讀取 Open Data；沒有 `DataSource/OpenData/` 也能建置 |
| `config/opendata.json` | 相同 AI 文章／詞庫，加上 1,500 篇 Open Data 的凍結聚合統計 | 讀取 repository 內 `DataSource/OpenData/unigram.tsv` 與 `bigram.tsv` |

兩種模式使用同一支 Python 入口、既有 127 條修正、Unigram 生成、Bigram 語境讀音與五輪刪減規則。從 repository 根目錄執行：

```sh
# 不加入 Open Data；不需要 Open Data 檔案或私有原文
python3 -B Source/Cooker/chichi77/build.py build

# 加入 repository 提供的 Open Data 聚合統計
python3 -B Source/Cooker/chichi77/build.py build \
  --config Source/Cooker/chichi77/config/opendata.json
```

第一參數換成 `check` 可檢查相同設定；換成 `all` 會完整重建並執行固定 131 篇回歸。兩種模式都只寫入全新的隔離輸出，console 與報告列出實際輸入、規則及產物路徑。

隨 repository 提供的兩份 Open Data 統計使用來源政策第 2 版，固定於 KeyKeyTools revision `c7b33de0a760141335618e3e522f5cb43e1d514a`。乾淨 clone 後選用 `opendata.json` 即可讀取，不需要開發者電腦上的歷史輸出、私有原文或重新呼叫 AI。明確選用此 profile 時，缺少任一 TSV、版本過舊或來源／規則雜湊不符都會報錯；不會改成只用 AI 語料繼續執行。

### 更新 Open Data 聚合統計

`train-source` 為可選來源訓練動作，不執行完整 DB 建置。它讀取私有 KeyKeyTools 中固定 commit 的 1,500 篇 JSON `gpt-cut-text` 與 `gpt-cut-exclusions.json`，核對 Git blob、原文投影、切詞／查核雜湊與原文位置；不依賴未提交 checkpoint 或外部 AI。使用唯讀 reference Unigram、既有讀音覆寫及字音頻率，並以同一 raw source builder 實際重建的單字／讀音端點過濾，從同一段語境固定讀音，再映回 GPT 詞界；不以字典分詞改寫 GPT 詞界。這不是新增人工讀音金標。

```sh
python3 -B Source/Cooker/chichi77/build.py train-source \
  --source-corpus /path/to/KeyKeyTools/DataSource/OpenData \
  --corpus-revision c7b33de0a760141335618e3e522f5cb43e1d514a \
  --private-report-root /path/to/KeyKeyTools/DataSource/OpenData/cooker-training \
  --output Installer/local-builds/opendata-source
```

輸出與私有報告目錄都必須是全新目錄。產出兩份 TSV 在隔離輸出目錄，`report.json` 與 `deferred.tsv` 僅在私有報告目錄。公開 `DataSource/OpenData/` 只放通過讀回核對的 `unigram.tsv`、`bigram.tsv`，不放原文、逐篇記錄、例句或待審明細。

每檔首行 `# chichi77-corpus-statistics` 是同一份 JSON metadata，記錄固定來源、訓練程式、讀音與規則雜湊、公開來源／授權、131 篇 holdout 身分及兩份 payload SHA-256。正式資料列由第二行 TSV header 之後起算。匯入端驗證兩檔同屬一個 bundle、payload 雜湊、欄位、讀音鍵、次數、文件支持、唯一鍵及端點；原始讀音來源、數字／地理／Unigram 規則或 holdout 身分改變時須重訓。

- `unigram.tsv`：`qstring、word、reading、count、documents、word_documents、ordinary_count、ordinary_documents、ordinary_word_documents、unigram_only_count、unigram_only_documents、unigram_only_word_documents`。同詞不同讀音分列；per-reading 與 per-text 文件支持分開，避免同篇多讀音重複算文件。count 是實際保留的詞次數，ordinary 與 company 次數加總等於 count。
- `bigram.tsv`：`qstring、previous、current、count、documents、pair_documents`。只記實際相鄰的 GPT 詞對及真實標點／換行邊界，含 `!`／`$` 的句首／句尾。文件支持另有不分讀音的詞對欄位。來源端依既有共用數字／單位及地理規則抑制搭配；估分仍使用 cooker 的 prior、cap、平滑與 backoff。

來源統計按每篇保留的 GPT 詞與詞對逐次計數，文件支持每篇最多一次；沒有跨文章去重相同短行。既有 AI Markdown 來源仍依原規則去重相同行，兩者在報告分列。原始來源雜湊完全重複與同固定驗證 20 字片段重疊會拒絕訓練；匯入時 holdout 身分改變須重新訓練來源。

公司每次出現單獨處理，保留完整詞作 Unigram，兩側 Bigram 切斷；同字串另有普通語義時仍可形成正常詞對。人名與諧音整個 `〖…〗`／`⟦…⟧` 區間皆不計；排除、公司、未知讀音及超長詞位置不跨接，也不製造 BOS／EOS。超過目前 7 字上限、含英數／遮字或無法編碼的公司名稱，完整列入私有待審，先不進公開 TSV。普通未知詞同樣列待審。原字形不正規化、不拆公司名猜讀音。

核對後放置產物，再選用新 profile：

```sh
mkdir -p DataSource/OpenData
cp Installer/local-builds/opendata-source/unigram.tsv DataSource/OpenData/unigram.tsv
cp Installer/local-builds/opendata-source/bigram.tsv DataSource/OpenData/bigram.tsv
python3 -B Source/Cooker/chichi77/build.py check \
  --config Source/Cooker/chichi77/config/opendata.json
python3 -B Source/Cooker/chichi77/build.py build \
  --config Source/Cooker/chichi77/config/opendata.json
```

`opendata.json` 合併既有 AI 訓練文章與兩份來源統計，預設 profile 保留原行為。一般詞依原訓練補詞尺度加入；只有新來源觀測的 Bigram 限於其已凍結讀音，既有 AI 詞對讀音展開維持。僅由本來源公司觀測帶入的新詞不參與詞彙／Bigram 訓練與生成，於 pruning 後的 `company_unigrams` 階段才補缺少的完整 Unigram 鍵；既有同鍵分數保留，該階段逐列核對 Bigram 不變。

這兩份 TSV 是可合併的來源統計，沒有各自計算不同分母的模型分數。`build` 只產生隔離候選與完整性結果，不宣稱已通過 131 篇回歸；正式 DB 採用、平台快取、版號與發布仍依原流程另行核准。


### 來源政策第 2 版：完整詞界與經檢查的讀音

來源會先保留完整 GPT token，再判斷是否可編碼。混寫、未知讀音及超長詞整段切斷觀測，不能抽出漢字片段，也不把省略位置當成句首／句尾。完整 token 政策用於 Open Data 匯入；既有 AI Markdown 已審閱詞界維持原解析，以保留既有修正表的來源前置條件。讀音檢查與有效組件路徑回退仍由共用模組處理。

自動語境讀音先經既有 training-readings.json 詞義規則檢查。原始詞庫、分類詞庫及人工覆寫的完整讀音維持可信來源；自動觀測不加入 exact 來豁免規則。讀音被拒絕時，共用 reading_paths 模組從現有詞彙組件尋找有效路徑，依最少有效組件、原有分數及固定排序選擇，沿用最多讀音路徑限制。無有效路徑則列待審並切斷觀測，不猜讀音、不改 GPT 詞界。

訓練補詞也在選組件前檢查完整詞的讀音；原選擇全部遭拒絕時，重新尋找有效的較短組件路徑。新增語料帶來不適用的長組件時，不應讓仍有有效路徑的完整詞消失。回退不複製先前候選詞條，也不新增逐詞補償。

metadata 的 source_policy_version 目前為 2，另含既有詞義規則及可信讀音來源的雜湊。舊政策統計須重新執行 train-source，不能僅改 metadata 版本號。

後續更新來源或讀音規則時，先在全新隔離目錄執行 train-source，以隔離設定覆寫 corpus_statistics.unigram/bigram 指向新產生的兩份 TSV，再執行 check/all；經 review 同意後，才更新 repository 內的兩份聚合統計。來源讀音修正／拒絕明細只存私有報告；公開 metadata 只記聚合身分與雜湊。更新來源統計不等於採用候選模型，正式 DB 仍須另依既有門檻及核准流程處理。

來源格式控制字（Unicode Cf）只在衍生詞界視圖中略過，原文與切詞原檔保持完整；排版橫線視為分隔，數字條列後的句點與小數／網址內句點分開辨識。這些規則不剝除網址、混寫品牌或產品前綴來造詞。source_policy_sha256 另核對實際解析／讀音程式內容，只有版本號相同但實作已改變的舊統計也必須重新訓練。

### Bigram 成對語境讀音限制

單一入口的 `all`／`build` 會在 Unigram 生成完成後、既有五輪精簡之前執行成對讀音限制。原 Bigram 平滑分數、文字觀測分母與 backoff 計算保留，Unigram 生成也先使用原來的計分模型；限制階段只刪 Bigram，逐列指紋確認 Unigram 與其他資料表完全相同。不能為了減少 Bigram，連帶刪除 Unigram 的其他必要讀音或調整詞頻。

`keykey_model/bigram_readings.py` 從 AI 訓練文章取得成對讀音。參考詞庫固定為原始詞庫重建、一般補詞及前置修正完成後、訓練讀音展開之前的快照；不讓本次產生的交叉讀音反過來決定訓練讀音。沿用原 AI 詞界、姓名遮罩和重複行規則，在完整詞段上投射讀音，再經既有詞義檢查與有效組件回退。無法解析或讀音鍵不在原 Bigram 端點 Unigram 中時切斷該觀測，不跨越、不補句首或句尾。

Open Data 使用已凍結統計中的成對讀音。相同文字詞對若在多處出現不同讀音，可保留各處實際推定的成對組合；不能把兩端分別觀測到的讀音重新交叉配對。只有一種可用端點讀音的原詞對直接保留，既有人工 Bigram 修正的鍵另行保留並列明理由；修正表的原有鍵、分數前置條件及完整套用檢查不放寬。只有確認同文字詞對至少有一組可用讀音時才精簡其他讀音；完全沒有可用投影時，原組合保留並列待審，不因推定失敗而刪光合理搭配。

通用句型設定集中在 `rules/bigram-readings.json`，由設定檔的 `rules.bigram_readings` 以相對路徑讀取。目前可辨識 `A 不 A`，從原始完整詞條的「很 A／太 A」取得一致的詞義讀音，套回兩個 A。只有來源讀音一致、完整目標讀音已在原 Unigram 中且未與既有完整詞讀音衝突時才使用；來源有歧義或缺少必要讀音時不猜，也不新增逐詞覆寫。後續句型應在共用模組及規則設定擴充，不能加入單篇文章或單一 Bigram 排除表。

輸出保存在隔離目錄：`sources/bigram-context-evidence.tsv` 列讀音組合、AI 觀測次數與文章／行號，`bigram-context-deferred.json` 列無法解析的觀測，`bigram-reading-suppressed.tsv` 列刪除的原始 rowid、詞對與讀音鍵，`bigram-reading-unresolved-pairs.json` 列未能取得可用投影、因而保留原組合的文字詞對。`bigram-reading-gate.json` 保存刪除／保留理由與資料保留驗證，既有五輪精簡的逐列清單與完整 console／檔案路徑紀錄繼續保留。

這是由來源詞庫與語境推定的讀音，仍不等同人工語音標註，也不能據此保證整份語料的詞義都正確。候選仍須比較固定 131 篇、Project Key、基本字與個別文章的改善／退步及效能，達到既有門檻並經維護者採用後才能更換正式 DB。

### 詞義與合理輸入異讀的界線

`reading_families.py` 在同一條成對讀音限制流程中處理輸入異讀，設定仍集中於 `bigram-readings.json`。有成對上下文證據後，也可保留同一詞義的合法讀音族；模組只比對原模型已存在的 Bigram，不建構新詞對、不修改 Unigram、原 Bigram 分數或 backoff。

完整詞異讀必須同時在原始詞庫／分類來源中明列，且符合既有讀音別名，或已有審閱支持的輕聲語法族。輕聲不一律視為同義：沒有既有審閱證據，或同一位置存在多個不同本調詞義時不合併，避免把「東西」等不同詞義混在一起。完整詞的讀音選擇保留相關性，即使原始詞庫的一個詞跨越 GPT 詞界，也不能把不同完整讀音拆成逐字組合。

原別名表亦只作讀音候選證據，不能直接證明同詞義。新階段另要求語法角色或該詞既有的詞義審閱成立；同詞面但不同動作的「倒下」等不因兩個讀音同在評分別名組就合併。來源別名角色包括名詞後綴、量詞語素、疑問語素及補語標記，依位置與必要語素限制使用，仍須完整來源異讀已存在；不新增詞對白名單，也不更改原別名檔或驗證計分。

詞義審閱錨點亦須對齊來源詞的完整邊界；不能讓「我和」從「我／和平」或「自我／和解」中截出半個詞。來源投射無法完成時才依原 GPT 完整詞界保守處理，不把任意子字串當成詞義證據。

語法角色規則涵蓋既有一／不變調、句末語氣詞、句首／重複感嘆詞及明確詞義觸發。連接詞可由區分詞義的讀音，單向允許既有審閱過的合理輸入族；不能從泛用讀音反向推定詞義，也不能把規則套到其他義的完整詞。語氣詞只在相應詞界／句界處理同音節的輕聲；詞內的「嗎啡、酒吧」等不因最後一字相同就當作語氣詞。重複感嘆詞以整個重複形式保留一致讀音，不獨立展開每個字。

AI 訓練與已凍結 Open Data 詞對使用同一個完整詞讀音族模組。輸出 `sources/bigram-sense-family-evidence.jsonl` 保存成對詞界、相關的讀音片段選項與來源位置，`bigram-sense-family-summary.json` 保存各類證據數量。片段選項是完整詞讀音在該詞對上的投影，不枚舉各位置的笛卡兒積；無法辨認詞義的讀音不宣稱已是同義異讀。既有人工修正及保守保留、五輪精簡與最終品質門檻仍照常執行。
