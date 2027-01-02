# chichi77 Python 模型建置流程

離線建模、Unigram／Bigram 修正、通用生成與刪減、SQLite 驗證及固定文章回歸，統一由 `Source/Cooker/chichi77/build.py` 執行。第一個位置參數是動作；每次都讀取 JSON 設定。建模不呼叫 Rust Bigram builder、Ruby 或舊 Takao cooker，也不 import 舊 cooker 模組。實際試打使用鎖定的 Guanyinma Rust `typing-cost`，每篇、每個模型都是新程序並停用學習。

這個入口只產出隔離候選。正式語料、共用 DB、平台快取與發布 CI 不由此工具修改，也不執行 Git commit、push 或建立 PR。舊正式 CI 尚未切換；採用與發布仍須另外核准。

## 動作與單一入口

既有 DB cooker 動作需要 Python 3.11+，使用標準函式庫，不需要 pip；可選的語境模型動作另見下節。all／validate 自動準備 Rust 評測工具或驗證指定的既有工具；check 只檢查來源、工具鏈並列出準備需求，不下載或編譯。build 不需要 Rust。引擎只負責評測。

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

`--config` 預設讀 `config/pipeline.json`。`--engine`、`--output`、`--source-root`、`--jobs`、`--database` 都是明確覆寫，不必每次傳入；`--database` 適用 `validate`，也可作語境模型動作的唯讀影子評測基準。沒有動作參數時顯示用法，不會默默開始建模。一次呼叫選一個動作。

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

## 從零訓練同音字語境模型

`train-context` 與 `eval-context` 是同一入口的可選動作，預設讀 `config/context-model.json`。這兩個動作需要獨立安裝 `requirements-context.txt`；一般 `all/build/check/validate/train-source` 仍不需要 PyTorch。模型只產出本機隔離權重與評測，不修改、安裝或發布 DB，也不接入 Guanyinma 核心。

從 repository 根目錄準備隔離環境，例如使用 Python 3.13：

```sh
python3.13 -m venv Installer/local-builds/context-env
Installer/local-builds/context-env/bin/python -m pip install \
  -r Source/Cooker/chichi77/requirements-context.txt
Installer/local-builds/context-env/bin/python -B Source/Cooker/chichi77/build.py train-context \
  --output Installer/local-builds/context-run
Installer/local-builds/context-env/bin/python -B Source/Cooker/chichi77/build.py eval-context \
  --context-run Installer/local-builds/context-run \
  --output Installer/local-builds/context-evaluation
```

上例沒有 Open Data 也能執行。有原文時，在隔離 JSON 子設定的 `context_model.source_corpus` 填入相對路徑、`context_model.corpus_revision` 填入固定 Git commit，再以 `--config` 指定；也可以使用 `--source-corpus`、`--corpus-revision` 覆寫。入口核對原文、GPT 切詞、排除表與 Git blob，不把公開的聚合 TSV 當作神經模型文章。Open Data 目前沿用既有已審閱的 1,500 篇匯入器；不同資料集需另加來源適配器。未提供原文時只使用登記的 AI 文章，不能宣稱包含 Open Data。

`context_model.source_corpus/input_run` 仍按宣告它們的設定檔目錄解析，繼承不改變父設定的路徑基準。`--database`／`runtime.candidate_database` 在這兩個動作中只增加一份唯讀的影子評測基準；正式 DB 也會評測。原生工具沿用既有自動建置與 SHA-256 驗證流程，外部 `--engine` 仍需要設定 `validation.engine_sha256`。

流程與模組：

| 模組 | 處理內容 |
|---|---|
| `context_data.py` | 原文與切詞核對、姓名／公司／混合字詞邊界、整篇文章分割、讀音篩選、中心字遮罩、重複前後文診斷 |
| `context_network.py` | 字元詞彙表、隨機初始化的小型 CNN、分組輸出頭、安全的權重載入 |
| `context_train.py` | 訓練、開發集 checkpoint 選擇與補償門檻凍結，不使用測試集或 131 篇選參數 |
| `context_calibration.py` | 逐組先驗強度／溫度共同搜尋、逐字逐視圖召回保護與完整開發集試算 |
| `context_metrics.py` | 分組準確率、假設錯字情境、改善／誤改分開統計、門檻與不確定性 |
| `context_shadow.py` | 每篇／每個 DB 啟動新原生程序，只觀察實際組字快照，不套用 AI 建議 |
| `context_benchmark.py` | 全新 CPU 程序量測逐次推論延遲、匯入／載入時間與 RSS |
| `context_workflow.py` | 動作、隔離目錄、完整 log／路徑清單與一條龍報告 |

預設只訓練「的／得／地、在／再、心／新、就／舊」四組；其他組可在 `groups` 擴充，但須另行確認採用範圍與證據。目標讀音依序為 `ㄉㄜ˙、ㄗㄞˋ、ㄒㄧㄣ、ㄐㄧㄡˋ`，不把「土地、目的、得到」等其他讀音當成同一題。整詞的合理輸入異讀仍可使用；無法支持目標讀音的資料列待判斷統計。這些是既有讀音詞庫推得的標籤，並非逐字人工校對。對 GPT 明確切成單字、整詞切分也保持單字且詞庫確有輕聲異讀者，`standalone_neutral_alias` 可提供弱標籤；不覆蓋已辨識完整詞的其他讀音。這仍可能含單字詞義歧義，樣本與測試須按 `reading_evidence` 分列，不能當成人工語法標註。

網路權重完全隨機初始化，不載入預訓練模型、教師模型或外部字向量。字元詞彙表只由訓練分割建立，中間目標字永遠替換為遮罩；最多使用前後各四個已提供的字，沒有未來文字查詢。訓練時也隨機縮短左右文，以涵蓋即時輸入的短組字範圍。姓名、已審閱公司與非中文完整 token 都是邊界，不能切出片段後跨越串接。

文件以固定 seed／正文雜湊分成 80%／10%／10%，相同正文不跨分割；另列測試中未出現在訓練或開發集的相同遮罩前後文子集。既有 DB 曾使用全部訓練來源，因此這是針對新神經模型的文章 holdout，不是整套輸入法的全新盲測。固定 131 篇也只稱已知回歸；入口沿用既有 89 處隔離驗證修正，正式文章不改。

舊單模型路徑的校準只使用開發集的未見前後文，假設原輸出錯字率 5%、限制每組及各正解字的「初始正確」情境誤改率至多 0.5%；5% 是選門檻的假設，不能當成實測錯誤率。若證據不足或沒有安全門檻，該組停用補償。測試集另列乾淨原文分類與假設初始錯字情境；影子評測才使用引擎真正輸出的文字，分列原本錯→改對、原本對→改錯、錯改成另一個錯字與保留。

影子觀察在字齡達既有 settle 邊界、整詞擠出前或最後一字輸入時執行；只看當時的組字範圍，姓名位置切斷前後文；「她、他、時、十」仍保留作語境而只排除目標計分，明確選字與 shift 後固定詞不自動提議。每個位置只取第一次符合時機的快照。是否提議以當下輸出字及原注音判定，不以正解字是否在分組內篩掉案例；第三個同音字造成的錯→錯改動也須列入。既有人工修正照原評測流程進行，AI 不回寫，所以報告中的改善是獨立字次，不能換算為實際省下的選字動作，也不能當作六平台整合驗收。

`review.json` 彙整資料、模型、holdout、影子與效能；`training.json` 保存每輪 loss、開發集門檻試算；`shadow-results.json` 列出所有改動、各文章結果與其他混淆字；`model.pt` 綁定資料 SHA-256、詞彙表、網路、選取輪次與凍結門檻。`eval-context` 必須核對原資料雜湊與分組／視窗，不能悄悄換資料重用權重。`run.log/files.jsonl/files.json/run.json` 保存 Python 檔案稽核、路徑、輸入雜湊與狀態；外部程序的命令與產物另明列，這不是作業系統層的所有原生檔案存取追蹤。

效能報告使用全新程序、CPU 單執行緒，計入單筆編碼、forward、softmax 與門檻判斷，列 p50/p95/p99、模型檔大小、載入時間、匯入前後與峰值 RSS。Python/PyTorch 常駐成本必須列出，不能以權重檔大小代表實際記憶體，也不能直接推定手機原生延遲。

所有原文衍生樣本、權重、快照與完整 log 都留在忽略的 `Installer/local-builds/`，可能包含私人來源段落；不提交、不散布。既有 127 筆特別修正、五輪 Bigram 刪減、來源政策、正式 DB 與 frontend 完全保留。這個實驗沒有自動採用、核心載入或打包步驟。

### 樣本平衡與原生錯字語境實驗

預設 `train-context` 現在依序執行標籤證據分層、原生組字快照、預先宣告的重校正／訓練候選、開發集凍結選擇、相同測試／131 篇比較與效能量測。`noise.enabled` 關閉時保留單模型路徑。`label_rules`、`baseline_run`、`prior_reference_run` 都是登記路徑，依各自設定檔目錄解析。原版與前一輪權重只讀；重校正另存新副本，不覆寫舊檔。

`context_labels.py` 與 `rules/context-labels.json` 集中處理角色證據。完整詞讀音支持為優先，單字「地／得」不能只因詞庫有輕聲異讀便加入。跨 token 的正反詞音證據都須對齊完整邊界，不截取相鄰詞的半個字串。未知黏合 token 的「修飾語＋地＋謂語」或「動詞＋得＋補語」，只有兩側獨立角色皆成立時才收；未知 token 開頭的「地」不能借用前一個修飾語變成助詞。完整來源詞的非輕聲詞義與內部詞義前綴仍保留否決。跨 token 的動詞＋得若與其他詞義同形，須另外有動詞／補語證據；不讓跨界詞庫查詢單獨覆蓋這項證據。程度標記、重複修飾語、補語與謂語等規則適用整批資料，不保存詞句白名單或排除表。完整詞音先核對原始 McBopomofo 映射；一般分類補詞或模型內自動展開不自動作為助詞詞性金標。角色線索只從去重後的訓練文章取得跨文章支持；開發、測試與 131 篇不能參與角色發現。姓名、公司及混合 token 邊界仍保留。

可靠詞音與語法推得的標籤分層計權；證據不足列待判斷，不宣稱都不合理，也不為增加筆數強行標為助詞。`label-decisions.jsonl` 保存每個目標位置的保留／待判斷理由，`label-role-evidence.json` 保存訓練集角色支持。這仍是自動推定資料，不是人工語音或語法金標。

`context_noise.py` 使用同一鎖定原生工具、唯讀正式 DB，每篇新程序、學習關閉，不進行依原文選字的 oracle 修正。快照取自當時真正輸出的錯字，中央字遮罩，保留最多前後各四個已輸入字；已擠出／固定的詞不列可修目標。原文只供目標標籤及離線錯字統計，`context_errors` 不進模型。訓練分割的快照才用於梯度更新；開發分割只供選 checkpoint、機率校準與門檻；測試分割只評測。

原生工作預設八個獨立 worker；獨立段落沒有目標讀音時略過，最後一個目標已達觀察時機後停止無關尾段，保留每個輸出快照原本的歷程，工作輸入、輸出 shard、文章進度與 worker log 在當次隔離目錄。完整原文重播可能比神經網路訓練花更多時間，console 每十篇更新進度。`noise-summary.json` 綁定文章輸入、讀音規則、DB、引擎與產生器雜湊；無法產生有效讀音的段落列入診斷。

`context_train.py` 的類別權重只根據唯一的乾淨訓練目標與證據權重計算，不把噪音副本或保留文章當作新頻率。預設逆頻率冪次 0.75，組內相對倍率上限 16；每個分組再正規化，弱語法證據權重為 0.7。這個上限是組內類別相對倍率，分組正規化不代表全域絕對 loss 係數都小於 16。乾淨／噪音訓練視圖預設各占一半權重，沒有再疊加重採樣補償。

每個 epoch 都先在開發集共同選擇分組先驗強度 α 與溫度 T，再用同一組參數計算視圖／分組／字別平均 NLL，選 checkpoint 後不再另做自然頻率 NLL 校準。推論為 (raw logits − α × log(class weight)) / T；網格由 `probability_calibration.prior_scales/temperatures` 讀取，預設 α 為 0、0.25、0.5、0.75、1，T 為 0.75、1、1.5、2、3。必須包含 α=0、T=1 的原輸出保底。每個分組、每種 clean/noisy 視圖、每個字的開發集判對數均不得低於 raw logits；只在滿足此條件的組合中最小化平均 NLL。這是通用規則，沒有為「得／地」指定特例。完整網格、被拒組合及選定參數保存於 `training.json.probability_calibration`，權重保存原始及實際套用 bias、α、T；重載後再次驗證逐字判對數。舊權重沒有新欄位時仍維持原輸出，網路層與四組字元類別不變。

`context_metrics.py` 的新門檻使用開發集實際組字快照，保留原本對→改錯及錯→另一錯字；不以正解是否在分組內篩掉案例。預設每組各字至少 20 個原本正確的開發快照、誤改率至多 0.5%，證據不足仍停用。開發集效用為修對 − 5×誤改 − 錯改另一錯字；5 是明列的訓練選擇成本，不是自然語料的錯字率。舊路徑的 5% 假設錯字率只保留作舊方法診斷，這輪不拿它代替實際快照。

`context_experiment.py` 先依宣告產生候選，再依開發集效用凍結選擇，最後才讀測試與 131 篇結果。預設包含「樣本／平衡改善」與「再加入噪音」兩版；提供 `prior_reference_run` 時另產生凍結 backbone、只重校正先驗／溫度與決策門檻的候選。重校正前後逐一比對 state_dict tensors，另存新權重及來源 checkpoint SHA，不進行梯度更新。比較保留 `baseline_run` 原版與 `prior_reference_run` 前一版的原輸出；風險預算仍以 baseline_run 為準。新標籤政策可能改變測試收錄，因此所有版本同跑當次共同測試樣本，另列舊樣本交集、可信子集、乾淨及有錯字鄰文；不能直接用不同樣本總準確率宣稱進步。

每版的 `comparison-*.json` 保存四組、字別、文章、改善／誤改與效能。`experiment.json` 保存所有版本，`selection.json` 明列選擇時間與依據；根目錄的 `model.pt`、`training.json`、`dataset.jsonl` 與 `review.json` 是選定版本的穩定重載介面，`eval-context` 仍需驗證資料雜湊。資料副本增加只能稱訓練視圖，不能宣稱增加了同等數量的新原始文章。

固定 131 篇沿用原讀音、姓名遮罩、人工修正政策與組字範圍；正式與候選 DB 的基準動作須逐篇與上一輪核對。AI 仍只做影子判斷，不把結果寫回核心，所有改善僅為獨立字次，沒有正式採用或平台接合聲明。

預設啟用 `calibration.bound_to_baseline_dev` 時，若提供 `baseline_run`，先在同一批未見前後文的開發快照評估上一版，再把各正解字原本正確→誤改的實際次數設為新候選的上限；原本的樣本支持與 0.5% 限制仍同時適用。這是開發集限制，不保證測試集或實際輸入不退步。沒有提供上一版時不暗中依賴本機舊檔，使用明列的通用門檻。`baseline-dev-risk.json` 與 `derived-calibration.json` 保存實際衍生預算。

校正的逐字召回保護只約束開發分類表現，不保證測試表現，也不取代原本安全門檻。每字 20 筆是原本正確的獨立開發快照支持，不把 clean/noisy 副本相加湊數；任一字不足時整組停用，不以只開放部分字的方式繞過。所有校正只作用於神經模型 logits，沒有改動 Unigram／Bigram 詞頻。

可設定相對路徑 `context_model.noise_cache` 明確重用已完成的快照。重用先核對原文／讀音輸入、規則、核心與 DB 雜湊、原產生器來源及 snapshot AST、相關 helper 和完整資料雜湊；不執行快取中的程式。只有等價的快照契約才允許重用，不符即報錯。新輸出仍重新驗證原始來源、重算標籤與資料分割；根目錄的 `noise-generator.py`、`noise-cache-receipt.json` 與 `noise-summary.json` 記錄實際來源、原生產生時間及此次載入時間，不把重用稱為重新產生。

`dataset-summary.json` 的 `examples` 是乾淨原始目標數，`total_views` 包含噪音視圖，`novel_views` 再按來源視圖與分割列出。兩版模型各自只用其訓練視圖建立字彙表，可能有少量參數差異；比較屬整條訓練流程，不能宣稱只改了一個完全受控的變數。

### 讀音來源與完整評測漏斗

同一個 train-context 入口會將來源讀音、助詞／同音組重播讀音與原生觀察分開記錄。每個目標的 reading metadata 保存 original_query/original_reading、normalized_query/normalized_reading、actual_query/actual_reading、normalization_changed、證據與視圖。原文沒有真人按鍵標註，這些讀音與詞性仍為自動推定，不能稱為真人錯字率。

context_diagnostics.py 產生 evaluation-funnel.json 與逐位置 evaluation-funnel.jsonl，從原始目標、可信標籤、乾淨樣本、原生捕捉、字組可用、原生正確到未見語境正確逐階段對帳，零值明列。每個階段另列獨立文章與位置；相同位置的 clean/noisy 視圖不能相加湊安全支持。資料列保存訓練匹配的獨立位置／文章與正解分布，以說明新語境排除。

native-outcomes.jsonl 與 worker ledger 保存每個已接受目標的 captured、fixed_after_shift 或未觀察原因，原本五音節觀察、十音節範圍及固定詞保護均保留。噪音快取的新 schema 同時驗證結果 ledger；舊快取缺少來源與結果紀錄時拒絕重用。

設定 diagnostics.original_reading_control 時，模型選擇凍結後才另以原詞庫推定讀音重播開發／測試文章。reading-control.jsonl、reading-control-outcomes.jsonl 與 reading-control-summary.json 只作讀音覆蓋對照，sample_weight 為 0、shadow_eligible 為 false；不加入 dataset.jsonl、字彙、梯度、novelty signature 或安全分母。combine、漏斗及原生安全校準會拒絕混入對照視圖。一般預設不依賴本機舊產物。

可用相對路徑 audit_reference_run 指定上一版做完整訓練候選對帳。diagnostics.review_reasons 只決定要顯示的舊訓練待判斷集合，沒有用作規則白名單；所有規則仍一體套用於各分割。training-candidate-review.jsonl 列出每個舊位置的新證據／待判斷原因，JSON 摘要核對參考檔雜湊與總數。這個參考的凍結模型也列為 previous_adaptive 比較，不覆寫它。

角色證據額外檢查完整詞界的程度修飾與融合切詞的 A的方式等結構。新增角色需跨至少兩篇訓練文章，或一篇明確程度證據加另一篇方式結構；方式結構單獨不能把名詞或動作當作形容詞。已知完整詞不拆作程度前綴（例如既有地名），比較式僅組合已授權的詞幹，AABB 重疊也需可靠詞幹。未知詞內的地仍保留原詞義／詞界否決，沒有依詞句列例外。

context_metrics.py 只新增 failure_reasons 與來源字×建議字×正解的 transitions，allowed 條件、每字 20 筆、誤改率 0.5%、舊版逐字風險預算及全組停用不改。支援不足明列不足，不當作零風險。holdout 同時列全部／未見原生快照、風險轉移與信心可靠度分層；原讀音對照永遠不能替代同音組安全分母。

這批沿用既有文章，沒有新增自然文章，不能稱為新盲測。固定 131 篇保留原文、原讀音與原動作政策，與上述同音讀音來源分流各自核對。新來源仍須先固定收集規格、整篇切分與防重疊；有足夠獨立新語境支持後才能依既有門檻討論採用。


### Rust 原生同音字模型實驗與閉環評測

仍使用 `python3 Source/Cooker/chichi77/build.py train-context --config CONFIG`，
重播既有權重使用 `eval-context --context-run RUN`。設定繼承與所有輸入／輸出路徑的
相對基準不變。`context_model.native_context` 指定 `enabled`、`crate`、`cache_root`、
`features: ["context-model-experiment"]`、`example: "typing-context"`、`offline`、`workers`。
Cargo 使用固定 toolchain／lockfile，cache、target、暫存和產物只在隔離目錄。
離線模式要求 cache 已備齊鎖定依賴；乾淨環境可以關閉 offline，讓既有 builder 下載至隔離 Cargo home。

`context_export.py` 匯出 `chichi77-context-v1` JSON，包含 float32 張量／shape、字表、
群組／原讀音鍵、視窗、先驗校正、溫度、開發集凍結門檻及來源 checkpoint／dataset SHA。
manifest 保存匯出檔 SHA-256、大小與參數數。Python 在執行前後對帳，Rust 嚴格檢查 schema、
維度、有限值、字表、群組與身份字串；Rust 不另宣稱驗證 JSON 本身的 SHA。
不帶入 PyTorch、不下載模型、不更新 DB。`context_support.py` 以群組 ID、完整字組與讀音
核對舊版能力；舊四組不支援「以／已」時完全不介入，分類報告排除不支援組並列 coverage，
共同四組另列同一分母。不以虛構分類結果替舊版新增 head，不擴張舊 checkpoint 重校正。

Guanyinma 的 `context_model.rs` 實作 embedding、兩支 CNN、GELU、線性層、校正與 softmax。
`context-model-experiment` 預設關閉；只有隔離 `typing-context` example 使用，六平台 FE／C ABI
沒有載入或啟用入口。單一 Python 入口透過既有 builder 編譯 Rust 並保存來源／binary receipt。
原生模型先對照分層樣本，機率絕對誤差至多 1e-4 且門檻決策必須完全一致；這是數值實作容差，
不是放寬任何補償安全門檻。資料與門檻仍只由訓練／開發集決定。

原生控制器在五音節成熟、十音節擠出前及尾端確認前，以當時已輸入的組字產生遮蔽視窗。
只能選取 graph 已有且原注音一致的候選，替換目標字後其他字須完全相同；不能創造詞條。
人工選字、shift 已固定的後繼詞、人名邊界及已擠出的文字受保護；不寫入使用者學習。
模型偏好在 graph 的獨立實驗欄位保存，shift 也會使用它，不以只改顯示文字冒充閉環。
後續模型決策真正看前面已套用的組字；有 oracle 的付費選字仍依原打字成本政策計算，
模型完全收不到評測正解。舊版與新版都用同一原生控制器、同一 DB、每篇全新程序比較。

`native-context/` 保存匯出／manifest、原生引擎身份、數值 parity、逐字事件與逐文章閉環報告。
固定 131 篇含正式 DB／隔離 DB 的原計分遮罩；無模型的原生 evaluator 必須逐文章重現凍結 baseline。
來源 dev／test 使用獨立 Han 段，已在來源切開姓名與公司，動作總數不含標點及 literal 成本，
不可和完整 131 篇總數混用。開發集另診斷未見語境的逐字風險，不回頭以 holdout 調參。
原生延遲以 Rust 計時，原生 process RSS 另量，不能拿 Python/PyTorch RSS 當部署記憶體。
原生峰值含 JSON 載入與批次回應，單一樣本推論不含 IPC；目前只驗證本機 CPU，非六平台上線驗收。

「的／得／地、在／再、心／新、就／舊、以／已」全由群組設定與通用規則處理。
每字至少 20 筆原生起始正確未見 dev、每組至少 100 筆、條件誤改率 0.5% 及舊版逐字風險預算不變；
證據不足整組停用，不分割啟用、不用個別詞白名單。新原生閉環若出現額外退步或風險，
只列隔離 review，不取代上一版、不採用到正式語料／DB／安裝版。


### 依實際輸入讀音分流的共享字組

目前的助詞補償分成 `ㄉㄜ˙ → 的／得` 與 `ㄉㄧˋ → 的／地`，兩組分別訓練、
校準與判斷安全支持，不再以輕聲三字組的「地」支持不足停用的／得。
`context_groups.py` 用 `(query, character)` 路由；同一文字可出現在不同讀音群組，
同一讀音仍只能對應一組。來源詞義／讀音與模擬按鍵讀音分開保存。
正常的土地、地點等 ㄉㄧˋ 用法作為保留地的正常標籤；既有語法規則仍保存給原分組相容，
不將普通名詞全部當作助詞。

`reading_confusion.enabled` 另產生 shared-character 的輸入讀音旋轉視圖。
原文、標籤及文章 split 不變，只切換該目標的實際輸入 query；非共享字及其他位置不任意換音。
每個輸入條件重新啟動原生引擎。`input_view` 與 reading metadata 明列來源／模擬，
不作神經網路特徵。漏斗依來源位置、群組與輸入條件對帳；clean/noisy 不重複計安全支持。
源讀音 control 只對 source 視圖執行，仍不參與訓練／安全計數。
除了原有每字 0.5%／逐字 harm 預算外，每個 input_view 也獨立檢查風險，
防止大量模擬樣本稀釋正常輸入的誤改。所有最低支持數與全組停用政策保留。

共享字匯出使用 `chichi77-context-v2`，Rust 保留讀取 v1；v1 的全域字元唯一限制仍生效，
v2 改為組內字元唯一、query 唯一。新舊群組不相同時，只能略過舊模型已停用的群組，
活躍群組不相容直接報錯。分類與效能對照都按語義相同的群組重映射，不依整數位置假定相同。
正常來源的 131 篇與 dev/test 成本，以及模擬錯讀音 dev/test 的 Han 成本各自列出。
`completed-replays.jsonl` 保存每次已完成閉環結果，最後另產生逐篇與總計報告。


共享字的來源讀音須先在完整原始 source token 內推定。全句詞典切分若截取前一詞尾端與
後一個單字，該片段不能當作目前詞義的證據。`source_aligned_piece` 只對跨讀音共享字
採用這項對齊，其他讀音／語法修正沿用原規則。reading metadata 另存
`lexicon_initial_query/reading`、`source_token_aligned` 與 `source_token_reading_corrected`，
保留初始詞典推定及修正後來源讀音，原文及正式詞庫不改。不以個別詞白名單或排除表判斷。


日常打字以實際輸入讀音分組：輕聲的／得，以及真正 ㄉㄧˋ 詞義的的／地。
預設 `reading_confusion.enabled` 為 false，不因唱歌或朗讀變音，將普通輕聲的產生為
ㄉㄧˋ 訓練／驗證樣本。目的、標的等原有詞義讀音依完整來源 token 推定保留；
不建立目的專用白名單。錯讀音視圖程式只保留供日後明確指定的隔離實驗，這個設定不啟用。

### macOS 的模型資源

目前已評測的模型可由 macOS 好打注音載入，預設開啟並提供
「啟用小模型判斷（實驗）」供關閉。Python 訓練／評測動作仍只產生新的隔離目錄，
不會自動更新隨包權重、正式語料或 DB。模型、manifest 與 NOTICE 的隨包來源固定在
`Source/Guanyinma/models/context-small/`；替換須另外 review 模型證據與來源雜湊。
原生接合、開關與打包驗證見 [macOS adapter 文件](GUANYINMA_MACOS_ADAPTER.md#小模型語境判斷)。
