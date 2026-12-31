# AGENTS.md — 開發指引

此檔只記錄目前仍適用的規則、模型決策與驗證入口。逐日進度、舊版測試數字及已完成的除錯紀錄在 [歷史交接紀錄](docs/AGENTS_HISTORY.md)，不能當成現況或發布驗收。開始工作時先看目前分支、程式碼、`CHANGELOG.md` 與相關平台文件。

工作分支以 `git status --short --branch` 的實際結果為準。正式支援 Windows、macOS、iOS、Android、Linux 與 FreeBSD 六大平台。六平台產品原始碼版號為 `1.5.7`。六平台 1.5.1 的發布準備集中於 `docs/CROSS_PLATFORM_V1_5_1_RELEASE.md`；GitHub Release／CDN 資產、商店上架及更新公告仍須依各平台流程核對，不能由文件版號推定已發布。FreeBSD 沿用 Linux-IME 的版本來源，透過 ports／pkg 安裝，套件庫版本可能較晚上架；舊版 1.3.7 曾在 FreeBSD 15.1-RELEASE-p3 amd64、Xfce／X11、LightDM、Fcitx 5 與 Mousepad／GTK 3 驗證，不能當成 1.5.1 的原生驗收。共用好打注音模型為 **1.5.3**。README 與平台指南按各平台版號整理下載入口與支援範圍；舊版截圖、歷史更新紀錄與驗收來源保留實際版號。各平台仍須依各自流程建置與驗證；原始碼、建置產物、已安裝版本及實機行為是不同層級，不可互相代替。

## 好打注音模型決策

- 本儲存庫五個 frontend 共用預先產生的 `Source/Distributions/Takao/CookedDatabase/KeyKey.db`；平台建置只驗證及複製，不得自行 cooker。正式資料庫有 **126,199 筆 Unigram、871,383 筆 Bigram**，SHA-256 為 `4d6a1a8b702022d7d8b33999879f5e85276f7f31f8728f3a10cc1b4b10be4bf2`。
- Bigram 建模固定使用 `typing-articles-v2.jsonl`、`v3.jsonl`、`v4.jsonl` 共 **2,300 篇**。 正文內嵌 `〖姓名〗`，重建直接讀正文並在姓名位置切斷 Bigram。正式驗證固定使用 `typing-articles-v5-seed/tw-corpus-0001.md` 至 `0131.md` 共 **131 篇**，排除 `chat.md`，計分直接讀取驗證文章正文的 `〖姓名〗`；訓練與驗證沒有相同文章或 20 字以上相同段落。800／750／750 只屬已結束的 unigram 實驗分割，不再作為目前 Bigram 的建模或驗證依據。
- 每篇文章、每個模型都啟動全新引擎程序，關閉 user table、Bigram learning 與 candidate override，測試間不得共享記憶。正式動作模型採 5 音節穩定、10 音節組字範圍、每頁 8 個候選；注音鍵、確認、點字開候選、選字及翻頁都計入。輸出須包含總動作、額外修正動作、修正字及各自成本。正式門檻比較目前共用 DB 與候選在同一批文章的計分總動作，排除已標註人名及「她、他、時、十」的注音鍵和專屬修正動作。同次選字若也修正計分字，整次動作仍計分。完整動作另列診斷。
- Bigram 約只能影響仍在組字區內的 9～10 個字，不能期待後文完全救回前面的同音字。優先降低核心 83 字、前 100 名基本字與第 101～1,000 名一般字的修正；第 1,001～1,500 名、未排名罕字、專業詞及專有名詞只列診斷，不決定基礎模型是否採用，這些內容可由使用者學習改善。
- 調整前先分析整批錯誤分布，再訂一條適用全體的規則並重跑完整驗證。不得看一篇修一篇、對單一 Bigram 邊加補丁，或只用總分掩蓋基本字、題材或個別文章的退步。隨機 50 篇可作快速探索，不能取代目前固定 131 篇驗收。
- v1.3.1 以 McBopomofo unigram 為基準，只依 2,300 篇的跨文章證據調整既有 Bigram；122 個基本／常用字的 191 個讀音保留基準 Bigram，共保護 208,222 筆。另收錄經整體驗證的 7 個常用詞補充，以及搜尋熱門詞 550 詞去除 393 個既有詞後的 157 詞保守補充。
- 固定 130 篇結果為總動作 **331,619 → 331,062（-557）**、額外修正動作 **11,000 → 10,443（-557）**；97 篇改善、19 篇相同、14 篇退步，節省 623、增加 66。搜尋熱門詞層另少 6 次動作，3 篇改善、127 篇相同、0 篇退步。v1.3.1 的建模細節在 `DataSource/AISyntheticBigram/SMART_MANDARIN_MODEL_V1_3_1.md` 與 `DataSource/AISyntheticArticles/typing-articles-v5-manifest.json`。
- 自建 unigram、全域混合、剪枝、字級先驗及順位校準雖曾降低總動作，但在基本字分布、跨題材穩定性或外部驗證門檻失敗，因此都未取代正式基準。直接 unigram 順位問題主要集中於「做／作、新／心、裡／理、向／像」；「在／再、是／事、時／十」多數是上下文、多字候選或斷詞問題，應由整體語料與 Bigram 處理。既有 3,000 份外部提示已全部用過，下一次採用新規則需要新的完整自然文章 holdout，不能再宣稱舊資料是盲測。
- 慣用讀音先依本地詞庫與臺灣輸入習慣判斷，可先請 ChatGPT 分析；只有仍有疑義或本地資料互相衝突時才個別查教育部辭典，不批次查詢。破音字須依文章語境固定實際慣用讀音。

- `bigram` 分支另依使用者指定加入完整詞「舊的」的 Unigram 補償；「新的」保留既有詞頻。130 篇由 331,062 降至 331,058 動作，2 篇改善、128 篇相同、0 篇退步，基本字不變。明確詞條補充只經固定回歸驗證，不是新的盲測。全域 Bigram 候選尚未採用，詳見 `docs/SMART_MANDARIN_BIGRAM_LEARNING_REVIEW.md`。
- 歷史完整匯入（已由後續來源重建取代）：使用者曾要求匯入 29 份分類詞庫並接受當次回歸：中文化後新增 4,765 詞，1,745 筆已有詞及 50 筆重複跳過。當時新增詞一律詞頻 1，既有詞與 Bigram 不改。固定 130 篇總動作 331,058 → 331,068，1 篇改善、122 篇相同、7 篇退步，基本字「裡」多修 2 次。後續採用依使用者指定的 30 次計分總動作門檻。逐筆清單見 `DataSource/AISyntheticBigram/COLLECTION_UNIGRAM_IMPORT.md`。

## 國字數字與 Bigram 共用規則

- 國字數字以共用規則辨識個位、十、百、千、萬及更高位值，也處理年份等逐位書寫。數詞後的「月、杯、箱、日、元、個、個月、點、點半」及其他量詞、日期、時間、金額和度量單位採同一套組合方式。使用原注音與原字形，容許「二／兩」「零／〇」等既有寫法。可用「一／九／九／九／年」「三／點／半／下／樓」「一／位／九／歲」或等效的數詞及單位邊界表達，禁止為每個數值、斷詞或後續動詞排列新增專屬 Bigram。每個格式的規則或權重數量不得隨數值位數、數值數量或周邊動詞數量成長。
- 盤點按原 Bigram 文字詞對、讀音鍵和原始列對帳；辨識規則覆蓋後，從建模來源抑制已由共用規則處理的數字搭配，避免重建時再次產出。格式內詞界、與周邊詞相接的詞界、句界、含歧義或只命中片段的詞界要分開查證。保留普通字詞、獨立有義的搭配、必要的既有讀音與詞義，例如「有一點冷」「三元里」「百貨」及「一杯茶」；後者可共用數詞接量詞的規則，茶等名詞與上下文依原有方式排序。只有確認新規則保留實際輸出後才移除對應資料列。數字格式在正文中的切詞模式亦須規則化，避免同樣的專屬組合由訓練回寫。
- 補詞以完整語意及原文詞界為依據。「一份／逐」涉及「逐筆」時，收完整詞「逐筆」；「逐／分鐘」截出的「逐分」、「追逐／最」截出的「逐最」及「追逐／聲」截出的「逐聲」屬誤切，不列為補詞。既有同詞、舊讀音與詞頻依新增詞條流程保留。數字搭配不靠擴充這類一般詞條來處理。
- 正式採用前，在關閉學習下比較正式 DB 與隔離候選的首輪輸出，涵蓋未出現在語料的新數值、不同位數與切法、日期時間、量詞連接、詞義歧義、平台組字邊界，以及固定 131 篇和 Project Key 5,700 句。另以新自然文章做題外驗證。記錄刪除與新增的實際列數、DB 與索引大小、冷熱查詢與峰值記憶體；預估頁面或查詢資料量分開標示。依既有 131 篇計分門檻及本次約定的首輪回歸驗收，取得維護者同意後才換用正式 DB。

## 模型維護

- 三份 `phrase.people-*.tsv` 及「人名…」分類的新詞在 Bigram 訓練完成後才加入 Unigram；普通人名詞頻至多 1，動漫／碰撞人名至多 0.01。即使人名也出現在搜尋來源，仍排除於訓練；已存在小麥的同文字詞保留原模型處理。

- 自訂詞以小麥正詞頻詞為主體，僅同文字去重；完整同音詞保留低順位候選供選字學習。雙方連續兩字同音異字列診斷：新詞只有兩字時降權，三字以上詞不因部分碰撞刪除或額外降權。動漫新詞及需降權的碰撞詞不參與 Bigram 訓練，詞頻至多 0.01 且低於既有完整同音詞，不強制低於拆詞路徑。使用者指定固定 131 篇計分總動作增加 **至多 30 次可採用、超過 30 次不採用**，文章與基本字差異列診斷、不另設硬門檻。超標時保留原 DB、只 commit 候選清單與拒用原因；最新結果見 `DataSource/AISyntheticBigram/rebuild-review/latest.json`。
- 自訂詞來源合併進 master 後由 `.github/workflows/rebuild-keykey-db.yml` 重建；來源界線、固定 Git 基底與本機入口見 `docs/KEYKEY_DATABASE_WORKFLOW.md`。重建產物與拒用報告須在工作分支提交，再以 PR 合併，不另存 DB artifact。workflow 產物只推送工作分支並建立 PR，不直接回存 master；計分總動作增加超過 30 次時僅提交拒用報告，DB 維持原版。`collection-unigram.tsv` 是產物，修改原始分類詞庫及覆寫表；不可對同一 DB 反覆累加補償。
- 不直接改 `DataSource/McBopomofo/phrase.occ` 或 `BPMFMappings.txt`；專案補充詞、讀音覆寫及語料放在 `DataSource/AISyntheticBigram/`。
- 變更模型時同步更新正式 DB、`smart-mandarin-model-manifest.json`、目前 131 篇驗證結果及內容雜湊。不能只看資料列數判斷新舊；所有字級／文章差異需明列，採用依使用者指定的 30 次計分總動作門檻。
- 量測工具入口與動作定義見 `DataSource/AISyntheticBigram/TYPING_COST.md`。`measure-typing-cost.py ARTICLE VERSION` 量單篇；批次工具先固定樣本、完整分析，再比較全域候選。模型調整程式不得覆寫來源 DB。
- `verify-smart-mandarin-db.py` 驗證固定雜湊、完整性、資料列與首音節；`verify-shared-database-wiring.py` 驗證本儲存庫五個 frontend 都使用同一份 DB。iOS archive、Android asset、macOS App、Windows 打包目錄及 Linux 安裝後改名檔仍須各自核對。
- Android 私有 DB 檔名是更新快取邊界；換模型時必須變更檔名或加入內容校驗。Windows 的 `keykey_database_deploy` 必須在 DB 更新但 DLL 未重新連結時同步打包目錄。

## 新增詞條的標準流程

- **詞條只維護一個來源。** 一般分類新詞加到 `DataSource/chichi77Collection/phrase.*.tsv` 的對應分類；台灣用語固定用 `phrase.taiwan.tsv`。沿用檔案既有四欄順序：`詞\t來源詞頻\t注音\t分類`，欄位以 Tab 分隔，音節以空白分隔。不因同一詞跨平台使用而在各 frontend 或多份補詞表重複加入。
- **先查重再新增。** 用 `rg` 查分類來源、小麥來源及既有補詞表，再唯讀查共用 DB 的 `unigrams.current`，核對文字與讀音。同詞已存在時回報位置、讀音與詞頻並保留原值；使用者另有明確要求才改讀音或詞頻，不再補一筆，也不把原本已有的詞算成這次新增。不同文字的同音詞依既有碰撞規則處理，不自行刪除。
- **詞頻依現有尺度推算。** 先參考同分類、相近用途與長度的既有詞頻；說明是估算還是訓練語料的實際次數。台灣／港澳／中國普通新增詞使用來源 TSV 詞頻，其餘分類及人名／動漫／碰撞詞沿用前述限制。不以驗證文章調詞頻，不對單字或個別文章逐筆補模型。讀音先查本地資料，有疑義才個別查教育部辭典。
- **不要另造來源或說明檔。** 一般新詞不再抄到 `common-unigram-supplement.tsv`、`common-phrase-unigram.tsv`、`search-trend-unigram-source.txt` 或 `collection-unigram-overrides.tsv`；這些表只用於各自既定用途。不改 McBopomofo 原檔，不直接編輯 `collection-unigram.tsv` 或用 SQL 改正式 DB。幾個新詞的推算依據、已有詞與回歸摘要寫在 PR 說明；不另建單次加詞專用的詞頻推算或 review 文件，不把測試日誌提交進 repository。
- **來源與產物分清楚。** 手動新增詞只改上述來源；要讓新詞進入本版共用 DB，使用 `docs/KEYKEY_DATABASE_WORKFLOW.md` 的 `rebuild-keykey-db.py`，從固定 seed 在全新輸出目錄重建，不在前次候選 DB 上累加。來源雜湊改變後，不能只改 TSV 卻宣稱原 DB 已同步；目前驗證器會核對來源與 manifest。合併後的 workflow 仍依既有規則執行，不以等待 workflow 為由略過 PR 必要驗證。
- **採用須有完整證據。** 使用相同鎖定 Rust 評測引擎，比較修改前正式 DB 與候選的固定 131 篇回歸；計分總動作增加至多 30 次才可採用。通過後才套用新 DB、manifest、採用／碰撞清單、回歸報告、v5 最新紀錄及 Android 快取識別；超標只保留拒用證據，正式 DB 不換。所有產物由重建工具產生，不手動拼裝或改數字。
- **只提交實際變動的既定產物。** 按該次 `generated-files.json` 逐檔檢查及加入；`rebuild-review/` 是既有工具保存最近候選／拒用證據的目錄，與正式清單部分重複，不代表要再手動加一次詞。重建暫存、benchmark 執行檔與完整日誌留在輸出／建置目錄。一般加詞不連帶升產品或模型版號，也不修改無關平台設定；另有使用者授權的升版須在 PR 中分開說明。
- **提交前驗證與交接。** 執行既有 `verify-smart-mandarin-db.py`、`verify-shared-database-wiring.py` 與 `git diff --check`；依實際改動補必要接合檢查，不為幾個詞新增版號或字串比對測試。PR 列出新增／已存在詞、讀音、採用詞頻與推算依據、DB 雜湊、131 篇動作差及實際完成的驗證，讓 reviewer 可辨認哪些是來源、哪些是自動產物。詞頻、Bigram、碰撞與採用門檻仍以前述模型規則為準。

## 所有平台與環境的變更範圍及事前同意

本專案已是正式 production 產品。以下規則適用 Windows、macOS、iOS、Android、Linux、FreeBSD，以及本機、模擬器、VM、實機、CI、測試與發布環境；涵蓋 UI、輸入行為、核心、詞庫、設定、安裝／更新、建置腳本、CI、測試及文件，不限手機 UI。不得因為變更看似很小、可回復或只是整理，就省略說明與同意。本節及後述 commit／push／建立 PR 的授權規則，優先於本檔其他段落的日常流程或自動化安排；流程敘述本身不是使用者授權。

- **先說明清楚、取得同意，才修改。** 修改前先唯讀調查並提出具體方案；在使用者了解本次會改到什麼並明確同意後，才修改檔案或執行會改變環境狀態的操作。同意前只能唯讀調查、整理方案或保存證據；既有測試僅能在隔離環境、不改產品檔案、使用者資料或正式環境的前提下執行。
- **動手前提出本次變更清單。** 用短清單說明受影響平台、環境、檔案／元件、修改前後的具體差異、保留不動的項目及驗證方式。UI 須列明涉及的畫面／輸入模式、文案、位置、格數、尺寸、排列、顯示時機或切換動作；共用程式須列明可能連帶影響的平台與行為。涉及部署、資料或相容性時，也要交代風險及回復方式，不能只說「修好」「恢復原樣」或「不影響其他功能」。
- **同意只涵蓋已說明的項目。** 必須在上述說明後取得使用者明確同意，才能實作該清單。概括的功能要求、先前其他工作的同意、rollback／重寫要求，都不是新增變更的授權；有歧義先確認。已說明並獲同意的清單內不重複詢問，但新增項目須另外取得同意。
- **未列入且未獲同意的部分保留原樣。** 不順手重構、整理、重排、美化、統一平台或修正其他疑似問題。只指定某平台不自動套用其他平台；只要求 UI 文案不連帶改排列、事件、設定預設值、核心或詞庫。不能因共用 renderer、layout、geometry、事件入口或建置流程而默默改到其他功能。
- **需要擴大範圍時先停下相關修改。** 先回報原因、重現步驟／證據、預期與實際結果，以及新增的具體變更清單，取得同意後再改。可以繼續唯讀調查及原核准範圍的驗證；不得先做再補說明，也不得為了讓測試通過而自行改變產品行為或放寬預期結果。
- **完成後按核准清單交代。** 列出實際改動、涉及檔案、保留項目的驗證結果及尚未確認的限制；UI 呈現有變更時提供可檢視的原生畫面或前後對照。若實際 diff 超出清單，先說明並取得同意，不隱藏在提交中。只與某個舊版檔案相同、建置成功或部分測試通過，不能當作其他功能沒被改動或 production 已驗收的證據。

## 工作區與提交

- 調查或測試中新發現疑似問題時，先向使用者提出重現步驟、預期／實際結果、證據與不確定性，確認問題並討論是否修改；取得使用者明確同意後，才修改產品碼或新增／調整相關測試。討論前可做唯讀調查、執行既有測試及保存證據，不得僅憑自動化異常直接修正。使用者已明確授權的實作，仍依原授權範圍進行，不重複詢問。
- 獲准進行 UI 操作時，開始與結束（含暫停）都要通知使用者。自動送鍵與實體鍵盤結果不同時，先確認輸入來源、模式及修飾鍵按放等工具因素，不直接判定為產品缺陷。
- 不得直接在 `master` commit，也不得直接 push 到 `master`。使用者當次明確要求提交／推送時，所有變更（包括修正、文件與 CI workflow）都只能在工作分支 commit 和 push，再依使用者要求建立 PR，由使用者 review／merge 合併到 `master`。同步 `master` 時在工作分支拉取 `origin/master`；拉取不代表可以直接在 `master` 提交。
- **commit、push、建立 PR 都必須由使用者當次主動提出後，才能執行對應動作。** 同意修改、測試、建置或安裝，不等於要求提交、推送或建立 PR；僅要求其中一項，不得自行補做其他項目。使用者可一次明確要求多項動作，但未被要求時只交付本機修改、diff 與驗證結果，等待使用者提出，不把提交／推送／建立 PR 當成預設收尾流程。
- **Git／PR 授權是當次、短時間、指定範圍的一次性授權。** 只涵蓋當時已說明的那一批變更及接續處理的短時間操作；當次動作完成、變更範圍改變、長時間中斷、跨日或切換任務後，不得沿用。是否仍屬當次授權有疑義時，先停下確認，不能把過往的「同意」解讀成長期或常態性授權。上述限制同樣適用任何 CLI、API、瀏覽器、腳本、自動化或其他代理方式，不得間接繞過。
- PR 必須由使用者親自 review 和 merge；agent 不得自行合併 PR、啟用 auto-merge 或繞過使用者審查。
- macOS 正式版發布成功後，自動驗證原包與簽章並建立更新 feed 工作分支／PR；Linux 正式 Release 的 CI／套件發布成功後，自動核對來源、套件生命週期、版本／架構與 GitHub／CDN 校驗資料，再建立 Linux／FreeBSD stable 公告 PR。兩者都保留手動補救入口；其他平台由維護者請 AI 準備 feed PR。所有 feed PR 仍須由使用者親自 review／merge，不直接回存 master 或部署 CDN；merge master 後才由 Actions 同步 CDN。保留 SHA-256 內容位址副本，不覆蓋已發布的 beta 安裝包。Linux／FreeBSD 共用 `update/CHANNEL/unix-fcitx5.xml`，每週檢查並同步公告；不延後 FreeBSD 公告，不檢查 ports/pkg 可用性、不新增排程，須提示透過 ports/pkg 更新且套件可能較晚上架。
- 使用者文件與更新紀錄按正式產品版號整理，不記錄 beta 輪次與逐次測試／除錯過程。`CHANGELOG.md` 以版號識別版本，不加「未發布」標示；實際發布狀態另於 README、安裝指南及平台文件維護。發布工具需要的測試頻道規格使用通用 `X.Y.Z-betaN` 格式，不綁定某次測試版或公告時間。
- 開發計畫、測試規劃與開發評估文件集中於根目錄 `docs/`；集中後的檔名須包含可辨識的平台或功能前綴。根目錄保留 README、安裝／建置指南、更新紀錄、重要宣告與 AGENTS；搬移時同步修正連結、CI、封裝與文件產生器路徑。
- 此流程配合 Certum 本機簽章、人工發布核准與變更審查要求；原始碼、建置腳本及 CI 設定都納入審查。角色與簽章流程見 [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md)。
- 先執行 `git status --short --branch`，保留使用者既有修改。只逐檔 `git add` 本次內容，不用 `git add .` 或 `git add -A`。
- 提交前檢查 diff、`git diff --check` 與測試結果。提交身分沿用儲存庫設定，不加入工具署名或 `Co-Authored-By`。
- 建置目錄、`.typing-cache/`、`typing-benchmarks/`、`Installer/local-builds/`、影片、API 請求與執行紀錄是產物，不提交。不要提交 API 金鑰。
- 授權範圍以 [LICENSING.md](LICENSING.md) 為準；Yahoo 舊碼與衍生修改保留 BSD 3-Clause 標頭，原創 frontend 與第三方資料維持各自授權。

## 平台架構

| 平台 | 好打注音執行路徑 | 語言模型來源 |
|---|---|---|
| macOS | `OSX-IMK` 與 Guanyinma Rust core | 共用 `KeyKey.db` |
| Windows | `Windows-TSF` 與 Guanyinma Rust core | 共用 `KeyKey.db` |
| iOS | `iOS-Keyboard/KeyKeyEngine` Swift adapter 與 Guanyinma Rust core | 鍵盤 extension 內的共用 `KeyKey.db` |
| Android | `Android-IME` Java／JNI adapter 與 Guanyinma Rust core | APK asset 內的共用 `KeyKey.db`，安裝時複製到私有目錄 |
| Linux／FreeBSD | `Linux-IME` 的 Fcitx 5 adapter 與 Guanyinma Rust core | 共用 DB 安裝時改名為 `smart-mandarin.db` |

六平台固定使用 Guanyinma 單核心，不提供舊輸入引擎選擇或失敗回退。各 FE 的設定、事件與宿主交易仍有差異；修改詞頻、Bigram、backoff、候選排序或 9／10／11 音節邊界時，核心在各目標無 UI 驗證，受影響 FE 分別做接合檢查，不能從單一平台推定其他平台。

## 輸入行為界線

- 「中文模式忽略 Caps Lock（微軟新舊注音）」在 Windows 一般設定預設開啟，涵蓋四種中文輸入法；英文模式保留 Caps Lock 大小寫功能。其他平台若日後實作同選項，預設須關閉。
- 桌面與實體鍵盤保留最多十個已完成音節，第十一音節完成時擠出最前方完整詞段並固定下一詞段。固定回歸句為「請假要去哪裡玩呢去海邊因為那裡有比基尼」；檢查第 10、11、19 音節及全文無漏字或重複字。詳見 `docs/SMART_MANDARIN_PHYSICAL_KEYBOARD_HANDOFF.md`。
- iOS、Android 虛擬好打注音及 Android 實體雙排選字，無論是否省略聲調，使用單排中文組字格，中文及核心提供的中文預覽即時同步至 App，仍可逐字修改；未完成注音／拼音留在鍵盤，不寫入 App。擠出的前段不再由組字選字或退格修改。虛擬 Enter 加寬並保留原排列位置。有組字時 Enter 只確認，空組字時才執行 App 動作。另經使用者授權的共用核心末音節一聲／真正空格的判斷與讀音快照範圍見 `docs/SMART_MANDARIN_SPACE_BEHAVIOR.md`；模型不變。範圍及驗證見 `docs/MOBILE_LOCAL_SMART_COMPOSITION.md`。
- iOS 與 Android 一般觸控好打注音維持九／十音節邊界。iOS 與 Android 的標準注音、漢語拼音及許氏觸控鍵盤開啟「好打注音省略聲調」時，組字列改為十一格，第十二音節擠出最前面的完整詞段。已擠出的前段不可被後續選字或 Backspace 修改。句中選字只改候選目標，後續輸入仍接在句尾。候選窗開關、切換 App／輸入法、未完成讀音及生命週期重複回呼都須另測。
- Android 實體鍵盤的「啟用好打注音雙排選字」預設關閉，僅在未使用浮動候選窗時生效；啟用後沿用觸控好打注音的九／十音節與即時中文同步流程，上排 9 格組字區及 Emoji、ㄅ／英、▼。下方固定保留既有數字鍵列，候選覆蓋同一列、不動態增高；數字符號鍵選項控制是否另保留符號列。一般實體模式仍依前述十／十一音節規則；切換模式須先保留舊組字。
- iOS extension 不接收一般 USB／藍牙鍵盤事件；實體鍵盤編輯器只存在容器 App 前景。引擎測試不能代替 App、extension、模擬器或實機驗證。
- Linux 的 unit、staged install、X11 與 GNOME Wayland 是不同證據層級；Windows TSF 必須在 Windows 文字宿主驗證。詳細平台差異見 `Source/Loaders/Linux-IME/docs/` 與各 frontend README。

- 手機數字九宮格使用獨立的四排輸入鍵資料與幾何，只替換數字模式新頁的輸入區；鍵帽樣式、字級及鍵帽設定沿用原鍵盤，底部控制列與右側 Shift／刪除鍵保留原元件、尺寸、位置與行為，不改舊頁的版面或繪製計算。「數字模式使用九宮格」預設開啟，「使用電腦數字鍵盤」預設關閉，位於「外觀與操作」，保留既有設定。新頁 Shift 只切換指定符號，電話／電腦數字順序只由次開關決定。Android 虛擬按鍵震動預設 1 ms、實體面板震動預設關閉、整合底部控制鍵預設開啟，已有儲存值保留；整合底部控制鍵與系統控制區的既有規則保留；iOS 不新增開關。切回舊鍵盤須保留原有呈現、狀態列、支持提示與 Shift 行為，驗證入口見 `docs/MOBILE_NUMERIC_KEYPAD.md`。

## 建置與驗證入口

```sh
# 共用模型，只驗證、不重建
make -C Source/Distributions/Takao/DatabaseCooker
python3 Source/Distributions/Takao/DatabaseCooker/verify-smart-mandarin-db.py \
  Source/Distributions/Takao/CookedDatabase/KeyKey.db
python3 Source/Distributions/Takao/DatabaseCooker/verify-shared-database-wiring.py

# macOS
python3 update/prepare.py fetch macos
bash update/test-macos.sh
(cd Source && xcodebuild -project Takao.xcodeproj \
  -target 'Takao (Loader OSX-IMK)' -configuration Release \
  -xcconfig Takao-macOS.xcconfig build)

# macOS 符號表（隔離 AppKit 初始化順序，不連已安裝 IMK）
python3 Source/Loaders/OSX-IMK/Tests/run-symbol-controller-tests.py

# iOS 引擎
bash Source/Guanyinma/tools/test-ios-swift-package.sh

# Android
(cd Source/Loaders/Android-IME && ./gradlew lintDebug testDebugUnitTest assembleDebug)

# Linux（需 Fcitx 5 開發依賴）
(cd Source/Loaders/Linux-IME && ci/build-and-test.sh)
```

完整依賴與發布流程見 [BUILDING.md](BUILDING.md)。Windows 使用 `Source/Loaders/Windows-TSF` 的 CMake presets。
Windows 建置前準備 `python update/prepare.py fetch windows`。桌面自動更新檢查預設開啟，保留使用者既有關閉設定；所有桌面版按上次嘗試時間每 7 天檢查一次，更新程式啟動後至少等 10 分鐘；未到期直接排至滿 7 天，不逐分鐘輪詢，保留上次嘗試與關閉設定。beta 頻道仍預設關閉，
key／feed 未設定時不得連網；正式啟用與各平台簽章驗收見 [update/README.md](update/README.md)。
Windows／macOS／Linux 的排程檢查只通知新版，不預先下載安裝包或自動安裝；使用者按下更新後才下載與安裝。Linux／FreeBSD 維持官方下載頁及套件管理器流程。
macOS preinstall 退出舊行程後，系統仍可能在 payload 覆蓋完成前重啟 IMK；postinstall 須比較執行中詞庫 descriptor 與安裝位置的 device／inode，只正常退出持有已替換詞庫的固定位置行程。安裝器不自動註冊或恢復啟用狀態；全新、手動升級與程式內更新完成後可返回桌面，不要求立即登出或重開機；使用新版前，由使用者儲存工作，自行登出再登入或重新開機。升級保留原有來源，不以移除重加通過驗收。
手動同版本下載入口只有使用者明確按下「重新安裝目前版本…」時才查詢官方 Release，
不依賴自動更新 key／feed；只開啟相同版號／架構的下載頁，不自行下載或啟動安裝器。
Windows stable 在 Authenticode 尚未就緒時可逐版明確宣告 `unsigned-transition`，仍須
Ed25519 安裝包簽章、HTTPS、review／tag／版本驗證與不可變資產；無效或不受信任簽章不得
降級成 unsigned。日後 signed EXE 使用更高版號，沿用原 stable feed 與 Ed25519 金鑰。

### Windows ARM64 首版後續更新

- Windows ARM64 首個正式版 1.5.6 的設定程式內嵌正式 Ed25519 公鑰，stable 與 beta feed 網址皆為空。第一版維持原發行包，已安裝的使用者須手動覆蓋升級一次，才能收到後續更新通知。CDN 公告上線後，1.5.6 仍無法執行自動檢查或「立即檢查更新」。「重新安裝目前版本…」只會開啟 1.5.6 的下載頁。
- ARM64 stable feed 可以先公告原版 1.5.6 已簽安裝包。能讀取 feed 的同版客戶端會判定目前已是最新版本。1.5.6 首版客戶端的網址為空，須先完成前述手動升級。[1.5.6 stable 公告 PR](https://github.com/polobread/KeyKey/pull/169)
- 下次開始 Windows 正式發布前，依[改版號清單](#改版號清單)核對最新 Release，取得維護者同意的版號。在 `update/config.json` 設定 `windows_arm64_feed_url` 為 `https://download.aws.polobread.com/keykey/update/stable/windows-arm64.xml`，沿用正式公鑰。將此變更納入新 tag 的來源，從同版 GitHub Actions 取得 ARM64 待簽包，再依既有流程完成本機簽章。
- 在 ARM64 正式建置的產物驗證中，從打包用的 `KeyKeySettings.exe` 讀取內嵌的 `KeyKey.UpdateConfig`。stable 網址空白、與正式 ARM64 CDN 網址不符，或公鑰與正式設定不符時，停止產出待簽包。驗收以實際建置產物為準。
- 在 Windows 11 ARM64 上用最終已簽安裝包從正式 1.5.6 直接覆蓋升級。確認輸入法仍可使用，設定、自訂詞與學習資料完整保留。使用隔離的已簽更新候選驗證手動檢查及自動通知，並確認使用者原先關閉的自動檢查仍關閉。通過後依既有 GitHub Release 與 stable feed 流程發布，在 1.5.6 Release 說明與 Windows 安裝指南標明已裝 1.5.6 的 ARM64 使用者須手動更新一次。[Windows 簽章與發布](docs/WINDOWS_CERTUM_RELEASE.md)

### macOS 安裝程式的 VM 實測

- 修改 macOS 安裝 helper、`preinstall`／`postinstall`、Distribution 或封裝腳本時，必須用可恢復的 VM 快照完成實際安裝與中文輸入驗證，不能只以單元測試、建置成功、安裝前置評估或 receipt 版號判定通過。
- 快照 a 是已備妥中文字型、尚未安裝 KeyKey 的乾淨系統；快照 b 須先安裝可全新安裝的正式 1.3.1，再升級至正式 1.3.7，確認原有輸入法已啟用且可輸入中文。保留兩份基準快照，每個情境各自建立工作副本。
- 三條必測路徑：快照 a 全新安裝最新版；快照 b 以最新版 PKG 手動安裝升級；快照 b 從 1.3.7 輸入法內下載更新並按「安裝並重新啟動」。程式內更新須實際走下載、驗章、管理員授權及安裝，不能以 CLI 安裝代替。
- 三條路徑使用與最終提交來源相同的安裝包，記錄來源 commit、SHA-256、已安裝 App／receipt 版本、安裝日誌、啟用狀態及實際中文組字、候選、選字與提交結果；另記錄是否需登出再登入或重新開機。含未提交修正的測試包，不能當成 PR 相同來源已驗收。
- **僅修改 GitHub Actions workflow 時，不要求為該次 workflow 變更額外跑 VM**；按 workflow 的實際變更做相應檢查。若同時修改安裝程式，安裝程式部分仍須完成上述 VM 實測。
- 建置環境、字型補齊、關機快照與還原、三條驗收路徑及注意事項見 [macOS 安裝器 VM 操作指南](docs/MACOS_INSTALLER_VM_TESTING.md)。

### Windows 日常開發測試範圍

- 開始修改前依實際 diff 分類：`tsf` 輸入／候選／原生視窗、`settings` 設定介面／儲存、
  `deployment` 安裝／移除／遷移、`updater` 更新客戶端／feed／簽章、`package` 封裝／CI、
  `docs` 文件。先簡述本次類型與必要驗證，再執行；跨類型只取實際受影響項目的聯集。
- 只建置受影響 target、跑對應測試；TSF 也用 `ctest -R` 選出受影響功能，不預設全套。
  updater 的 feed、發布工具、客戶端分別驗證，不因更動其中一項就全跑三項。
- 日常先驗證目前開發架構（通常 x64）；只有 bitness、ABI、P/Invoke、SDK、平台條件或
  架構打包受影響時才加 x86。既有原生後端未變時可供設定 UI 回歸使用，不重建 TSF。
- 純文件只檢查 diff／連結；單純搬移路徑只檢查引用與必要建置，不重跑功能全套。
  測試通過後，沒有相關新修改、失敗或未解疑慮就不重跑；不要重複執行 CTest 已涵蓋的
  dotnet 測試，也不為 Windows 專屬改動跑其他平台、模型或 release-assets 全套。
- 只有明確進入發布驗收才跑 Windows 完整矩陣；不為了結束一次開發修改就打包／安裝。
  共用引擎或模型變更仍按前述跨平台／模型規則驗證。各類命令與必要擴充條件見
  [Windows 開發型態與測試](Source/Loaders/Windows-TSF/README.md#windows-日常開發型態與測試)。

## Guanyinma 核心與 Rust 遷移行為基準

- Guanyinma 正式 Rust 程式碼的無 UI 行涵蓋率維持 **96% 以上**，CI 以 `tools/test-coverage.py` 在原生 Windows x64／bundled SQLite 的量測為準，排除測試與依賴，僅補有價值的行為測試、不強追 100%，門檻只接在 `guanyinma-core.yml`。六平台 Rust workflow 接線與不編譯核心的發布／同步流程界線見 `Source/Guanyinma/README.md` 的測試分工表；macOS 正式打包固定連入 Rust、只跑少量 integration FE 接合測試。

- **核心測試範圍**：Guanyinma 核心專注無 UI 的公開介面與行為契約測試，以 Rust unit／整合、真實 C consumer 與無 UI 的原生對照，涵蓋四法、候選排序、選字學習、組字邊界、設定／語意操作、快照／effects、字型接受回呼及資料生命週期。核心在各支援平台編譯時都要有足夠的無 UI 測試可執行；交叉編譯成功只算編譯，必須在相應原生 runner／無視窗模擬器執行才算測試通過。
- **六平台 FE 分工**：各平台另測設定與事件映射、座標／宿主交易、原生字型／儲存接合；不要在每個 FE 重跑整套核心演算法矩陣。UI 僅保留少量（數十個）的自動化冒煙案例，於該 FE 接合或修改時執行。核心工作不以大量 FE／實機端到端驗收作完成門檻，不操作使用者桌面或反覆切換其系統輸入法，也不要求使用者逐項代打測試；完整 FE／安裝驗收另行處理。

- 產品全名為 **chichi77 KeyKey／琦琦輸入法**，英文簡稱 **KeyKey**。**Guanyinma（觀音嬤）** 取自臺語對觀世音菩薩的稱呼，是六平台唯一 Rust 共用核心，已取代各平台產品中的舊輸入引擎；原生 frontend 負責各平台接合。Guanyinma 屬於 KeyKey 的核心模組，目錄固定為 `Source/Guanyinma`；局部 Rust／C ABI 驗證見該目錄 README，分階段範圍見 `docs/GUANYINMA_IMPLEMENTATION_PLAN.md`。

- 核心演算法疑義以 macOS Manjusri／Formosa／OpenVanilla 為主要來源；其他平台既有核心與六平台 frontend 作接合及差異參考。核心按互動行為與狀態分類，不新增 OS 專屬演算法分支。平台預設值、實體事件辨識與宿主操作留在 frontend。
- Guanyinma 已提供四種輸入法的共用 session；好打注音組句、候選排序、選詞及整詞擠字以 macOS Manjusri 為準。組字音節上限由 FE 設定 **10～20**，到達或超過上限才擠字由 `shift_at_limit` 行為設定；使用者詞庫及學習使用獨立 Guanyinma DB，按 FE 行為設定啟用；reset 保留自訂詞，舊資料只明確唯讀異檔匯入，不覆寫唯一副本。macOS 四法直接由 Guanyinma package 建立 session，不編譯 Manjusri／Generic 輸入核心，不提供核心選單、建置開關或失敗回退。FE 設定變更等待組字、候選及待送 commit 完成；不重播事件。詞庫管理固定使用 GuanyinmaUserData.db，舊 backend token 必須拒絕；既有舊檔不自動開啟、改寫或刪除。建置與原生隔離測試見 `docs/GUANYINMA_MACOS_ADAPTER.md`；IMK 宿主及各平台最終產物仍須依各自文件驗收。macOS 可匯入舊 MJSR 並輸出完整 Guanyinma JSON 備份；容器解碼留在 FE，共用 `UserArchive`／`import_user_data` 先驗證再原子提交，備份不匯入 generation／revision，不覆蓋唯一舊副本。`behaviors` 可開關忽略 Caps Lock 與數字鍵盤直接送字；主鍵盤不能因全域 NumLock 被誤判。單按 Shift 沿用 frontend 判定，再送共用中英切換操作。普通 Rust unit／整合／C ABI 測試驗證實作契約，不讀取遷移基準。
- 快捷鍵辨識及綁定留在 FE；核心提供 `set_full_width(enabled: true/false)`／`toggle_full_width` 與 `set_english(enabled: true/false)`／`toggle_english` 等語意操作。同值 setter 冪等，核心不綁 Shift+Space 或角括號翻頁。macOS 設定／事件覆蓋見 `docs/GUANYINMA_MACOS_BEHAVIOR_COVERAGE.md`；真正 TIS／IMK 宿主與隔離還原流程見 `docs/GUANYINMA_MACOS_IMK_HOST_TEST.md`，不能用 unit 或 mock client 代替。
- 六平台候選可顯示性由 FE 經 `CandidateFilter`／`guanyinma_session_open_with_candidate_filter` 提供；四種輸入法在候選、前綴上限、分頁與好打 graph 之前過濾，不在 UI 另刪候選。macOS 沿用既有字型／編碼服務，iOS 接上原生 CoreText 判斷，Android 接上原生 Paint 字型判斷，Windows 接上 DirectWrite fallback／字集判斷；Linux 共用 Fcitx 5 frontend 已加入 PangoFT2／Fontconfig 與既有注音字集 callback；FreeBSD 原生接合與各桌面宿主驗證仍各自記錄。政策固定於 session，變更時在安全邊界重新建立；不寫入使用者備份。
- **iOS Guanyinma 單核心**：鍵盤 extension 與 App 實體鍵盤編輯器共用 `KeyboardInputEngine`，固定使用 Rust，不建置舊 Swift 解析／walker／排序／學習引擎，不提供核心切換或失敗回退。Swift 僅保留 FE 型別、事件與宿主效果接合。App Group 的 `SharedPhrasePublication` 只由 App 寫入，extension 唯讀同步至私有 `GuanyinmaUser.db`，維持不要求完整取用；詞庫發布沒有學習演算法。舊詞庫與學習檔不自動改刪，保留明確 MJSR 自訂詞交換。接合與建置入口見 `docs/GUANYINMA_IOS_ADAPTER.md`；host smoke、iOS 編譯與真正宿主驗證分開記錄。
- **Android Guanyinma 單核心**：同一 IME service／FE 固定使用 Rust，不建置舊 Java 解析／walker／排序／學習引擎，不提供核心切換或失敗回退。觸控與實體雙排用 touch 行為，一般實體鍵盤用 desktop 行為。只有原 `InputConnection` 接受本次宿主效果後才 acknowledge，無宿主／拒絕操作不重播，於真正新宿主邊界明確 abandon。App／IME 在同沙箱共用 `GuanyinmaUser.db`；舊 Java 資料不自動改刪，保留明確 MJSR 自訂詞交換的薄轉換。JNI 使用標準 UTF-8、明確所有權及原生字型 callback，Android 使用私有 bundled SQLite，不連結平台私有 SQLite。建置及少量 host JNI smoke 見 `docs/GUANYINMA_ANDROID_ADAPTER.md`；不得把 host JNI 或交叉編譯稱為 Android runtime／實機驗收。
- **核心 CI 權責與增量方式**：`.github/workflows/guanyinma-core.yml` 只在 Windows x64 執行完整 Guanyinma Rust unit／整合與 C ABI，和 96% 行涵蓋率共用同一次執行。其他核心目標只實跑原生 smoke 和平台專屬案例；零項執行視同失敗。各 FE workflow 依鎖定工具鏈與 `Cargo.lock` 編譯及連結核心，保留少量原生接合。Xcode Cloud Default 在 master 封存前實跑 iOS 核心 smoke。macOS core smoke、FE 測試、Archive、Developer ID 簽章、公證與原生驗證由 macOS Cloud workflow 負責，Ubuntu 工作啟動／接收／發布成品，設定與首次實跑驗收見 `docs/MACOS_XCODE_CLOUD_RELEASE.md`。選用 runner 的依據見 `docs/CI_PULL_REQUEST_VALIDATION.md`。新增接合採小幅增量，保留既有平台建置、封裝與發布 workflow 的結構；本機核心開發仍可使用獨立測試入口。
- **Linux／FreeBSD Guanyinma**：Fcitx 5 frontend 只使用 Guanyinma Rust 核心，不再建置 Legacy C++ walker、排序或可寫學習庫，也不提供核心切換或失敗回退。C++ 僅保留 Fcitx／原生字型、關聯詞、繁簡輸出及資料轉換接合。Rust 是必要建置依賴；`linux-release` 與無視窗 `engine-only` 均使用同一核心。設定參考 macOS／Windows 桌面偏好；關聯詞只使用 `[AssociatedPhrases]` Boolean 分組，建置與 CLI 不提供核心選擇相容參數。使用者資料固定 `guanyinma-user.db`，CLI 預設操作 Guanyinma；不再支援舊 Linux C++ 使用者資料庫的讀寫、匯入或相容命令，既有舊檔不自動刪除。FE 設定變更仍等待組字、候選及待送效果完成；不重播宿主效果。完整核心矩陣不在 Linux FE workflow 重跑。FreeBSD 與 GNOME Wayland 原生驗收各自記錄，不能由 Linux X11 推定通過。建置與設定見 `docs/GUANYINMA_LINUX_ADAPTER.md`。
- **Windows Guanyinma 單核心**：同一 TSF FE 的四種輸入法固定使用 Guanyinma，不提供核心切換、舊核心建置或失敗回退；舊 `InputCore` 偏好與 v3 快照欄位不影響核心選擇。Rust 使用 `GuanyinmaUserData.db`；完整 JSON 備份及明確唯讀匯入舊 Windows 詞庫均經 C ABI，舊檔不自動修改。DirectWrite fallback／字集 callback 在核心排序前過濾。x64／x86 的 Rust 與原生 FE 共用鎖定 bundled SQLite／靜態 CRT，不混用 WinSQLite 的 x86 stdcall ABI。設定及宿主 retained effects 仍沿用既有有序交易邊界，不重播。入口與驗證界線見 `docs/GUANYINMA_WINDOWS_ADAPTER.md`。
- `tests/run_core_functional.py` 與 `tests/fixtures/core-functional/` 僅供 Rust 重寫／升級時手動擷取和比較現有行為；不得加入日常驗證、預設 CTest、CI gate 或發布驗收。一般測試維持既有入口。
- 基準分別保存各核心的四種輸入法、完整候選順序與選字學習；既有平台差異及已觀察到的不穩定排序也保留，不將其自動統一成新產品規則。重新擷取不得自動覆寫，須明確指定並審查差異。使用方式及邊界見 `docs/CROSS_PLATFORM_CORE_FUNCTIONAL_TESTS.md`。

## 桌面正式發布流程

1. **先核對正式 Release 與來源。** 查 GitHub 最新已發布版本、目標平台原始碼版號及已合併的 `origin/master`。同時對照上一版成功的 Actions run、build-info 與目前 workflow 的觸發條件。原始碼若需升版，依下節取得同意。從已由維護者 review／merge 的提交選定發布來源，使用同版號的 `vX.Y.Z` tag 與單一 GitHub Release。確認 tag 指向該提交，既有發布 tag 不移動。Release 說明取自該提交的 `CHANGELOG.md` 桌面版條目。
2. **Windows 先從 GitHub Actions 取得本版待簽包。** x64／x86 用 `package-windows.yml`，ARM64 用 `package-windows-arm64.yml`。先查有無同一來源與版號的成功官方非 PR run。若沒有，從對應 `master` 或已固定的 tag 手動執行待簽建置。兩個 profile 各自核對 run／attempt、來源 SHA、測試與 artifact 雜湊。前一版、其他提交、PR 或本機測試安裝包都不能作為正式簽章來源。
3. **tag、Windows 待簽包與本機乾淨 checkout 必須指向同一提交。** 用 `Release-Windows.ps1` 分別執行預設 desktop 與 `-Profile arm64`。維護者透過 SimplySign 授權，驗證 Authenticode 與 RFC 3161 時間戳。desktop 產出 x64 EXE 與 x64／x86 ZIP，ARM64 產出獨立 EXE／ZIP，兩者各有校驗檔與 build-info。用最終已簽產物完成分架構的 VM／原生驗收，再請維護者核准發布。簽章、正式上傳與 feed 推進各依自己的核准流程。[Windows Certum 簽章與發布](docs/WINDOWS_CERTUM_RELEASE.md) · [Windows ARM64](docs/WINDOWS_ARM64_TSF.md)
4. **GitHub Publish release 是 macOS、Linux 的正式建置入口。** 維護者核准後發布與同一 tag 綁定的 GitHub Release。macOS 由 Ubuntu 的 `start-macos-cloud.yml` 啟動同一 tag 的正式 Xcode Cloud workflow，Cloud 完成原生驗證、簽章及公證後交給 `publish-macos-cloud.yml` 核對並發布；原 `package-macos.yml` 保留為停用的手動補救入口。Linux 沿用 `linux-ci.yml` 建置與上傳。Cloud 首次實跑與最終安裝驗收須分別完成，詳見 `docs/MACOS_XCODE_CLOUD_RELEASE.md`。單獨推 tag 或儲存草稿不觸發這兩條正式發布流程。Windows 的兩條待簽建置各有自己的 Actions 入口。將已核准的已簽 Windows 產物上傳至同一 Release，再核對 GitHub／CDN。FreeBSD 透過 ports／pkg 提供套件。各平台的更新公告依既有 feed PR 流程辦理。[桌面封裝與發布](BUILDING.md#github-actions-封裝)

## 改版號清單

- **任何升版都須先核對 Release 並取得使用者明確同意。** 適用各平台產品、共用模型、設定快照、資料格式及通訊協定。先核對受影響平台最近已發布的正式版本及該版本實際使用的格式或協定版號，再向使用者列出已發布版號、目前開發版號、擬升版號、升版理由與相容性影響。取得同意後才修改版號。
- 同一批尚未正式發布的開發變更，預設沿用現有開發版號。新增欄位可納入同一個尚未發布的格式版本，保留對已發布格式的讀取相容性。一般功能、修正或設定變更本身不構成升版授權。

程式、封裝與測試不得另行寫死產品版號，一律讀取各平台既有版號來源；測試需要版號時也沿用該來源，不新增專門驗證版號解析、字串或同步傳遞的案例，不因升版重跑這類測試。

`README.md` 按各平台版號維護，實際 Release／商店可取得狀態另行核對；封裝與測試讀取各平台版號來源，不解析 README。macOS 封裝從 IMK plist 讀取版本並核對四份產品 plist；Windows 封裝從 TSF `CMakeLists.txt` 讀取版本，Android 封裝從 `Android-IME/app/build.gradle.kts` 讀取版本，iOS 封裝從 Xcode project 的 `MARKETING_VERSION` 讀取版本。個別平台升版時不可連帶修改其他平台或模型版號。升版時同步檢查：

| 平台 | 版號來源 |
|---|---|
| macOS | 四份產品 plist 的 `CFBundleVersion`、`CFBundleShortVersionString` |
| Windows | TSF `CMakeLists.txt` 為唯一來源；封裝、設定組件與可見 footer 自動取用，升版時核對產物 |
| iOS | Xcode project 的 App／extension `MARKETING_VERSION` |
| Android | `build.gradle.kts` 的 `keyKeyVersionName`、`keyKeyVersionCode` |
| Linux | `Linux-IME/CMakeLists.txt`、支援矩陣及版本化套件／測試腳本 |

再核對文件範例、打包後的實際版本及發行流程；GitHub Release、App Store、Google Play 的現況不能由原始碼版號推定。

## 專題文件

- [CHANGELOG.md](CHANGELOG.md)：各平台版本變更。
- `DataSource/AISyntheticBigram/SMART_MANDARIN_MODEL_V1_3_1.md`：v1.3.1 建模與固定 130 篇歷史結果。現行 1.5.3 模型來源與雜湊見[模型 manifest](DataSource/AISyntheticBigram/smart-mandarin-model-manifest.json)。
- `DataSource/AISyntheticBigram/TYPING_COST.md`：動作數工具與可重現評估方式。
- [Linux／FreeBSD Guanyinma 接合](docs/GUANYINMA_LINUX_ADAPTER.md)：現行桌面偏好、使用者資料及聚焦驗證。
- [歷史交接紀錄](docs/AGENTS_HISTORY.md)：舊版逐日紀錄與已完成除錯細節。
