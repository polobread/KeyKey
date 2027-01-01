# 好打注音 Unigram／Bigram 保留規則與重訓套用說明

目前離線建模、補詞、刪減與回歸的統一 Python 入口為 [`Source/Cooker/chichi77/build.py`](../Source/Cooker/chichi77/build.py)，設定、擴充方式與 log 見 [模型建置流程](KEYKEY_MODEL_PIPELINE.md)。本文件的凍結腳本、雜湊與數字保留作歷史規則及遷移比對；不表示正式 CI 或正式 DB 已切換。

本文件記錄截至「句首刪減 764 筆保留版」的完整決策、規則順序、估分方法、失敗方案與重驗入口。用途是讓後續重訓能重新計算相同規則，不依賴這台機器上的舊 SQL 列號或對話。這是**隔離候選的規則保存**，不是正式模型發布或重建流程已整合的聲明。

## 1. 保存狀態及適用範圍

| 對象 | Unigram 列 | Bigram 列 | 狀態 |
|---|---:|---:|---|
| 正式共用 DB | 126,199 | 871,383 | 未換用本候選 |
| PR 178 隔離重建基底 | 142,753 | 828,219 | 本批實驗起點，與正式 DB 不是同一基底 |
| 日常 Unigram 精煉保留版 | 155,247 | 828,219 | 新增 12,494 Unigram，沒有新增 Bigram |
| 五階段 Bigram 刪減保留版 | 155,247 | 722,024 | 從上一列累計刪 106,195 Bigram，僅隔離保留 |

正式 DB SHA-256：`4d6a1a8b702022d7d8b33999879f5e85276f7f31f8728f3a10cc1b4b10be4bf2`。
最終隔離候選 SHA-256：`d612925e50be08d945acd448c30b81fd1748e7524f3031051de001d95f10982b`。
不能用正式 DB 與最終候選的筆數相減，宣稱那些全是本次刪除／新增的資料；兩者的建模起點不同。

固定 131 篇的計分總動作為正式 **316,885**、候選 **317,027（+142）**，超過最多 +30 的採用門檻。因此保留規則與研究成果，不更新正式 DB、manifest、平台模型快取識別，也不讓 CI 自動套用。

### 版控內容

| 檔案 | 用途 |
|---|---|
| [Unigram 規則 JSON](SMART_MANDARIN_MODEL_RULES/action-combination-rules.json) | schema 5；完整動作、物件、語意類別、關係、參數，保留原檔 |
| [Unigram 生成器快照](SMART_MANDARIN_MODEL_RULES/unigram-generator.snapshot.py) | 原始生成／校準／日常篩選 logic 的逐位元快照；有原 checkout 與基底相依性，見第 8 節 |
| [Bigram 政策 JSON](SMART_MANDARIN_MODEL_RULES/bigram-pruning-policy.json) | 數字保護字元、單位表、五階段順序、採用門檻與限制 |
| [唯讀 Bigram 選取器](SMART_MANDARIN_MODEL_RULES/select_bigram_rows.py) | 對指定離線 DB 重算待刪清單及完整詞風險；不修改 DB |
| [隔離模型重建主程式](SMART_MANDARIN_MODEL_RULES/rebuild_isolated_model.py) | 串接 Unigram 重新生成與五階段刪減，僅接受凍結 AI 基底、只寫新隔離目錄 |
| [凍結回放驗證器](SMART_MANDARIN_MODEL_RULES/verify_rule_replay.py) | 以已知 DB 雜湊驗證歷次逐筆清單；不是新訓練筆數門檻 |
| [來源身分及對帳](SMART_MANDARIN_MODEL_RULES/provenance.json) | 原始檔、核心、引擎、各階段 DB／選取列號雜湊、已知回歸結果 |

原始隔離核心版本是 `9f9b3b5802c9ce9764d7a1d948532bbca53badb5`；目前工作分支的核心與正式 cooker 不等於該隔離 checkout。尤其數詞／單位分支的分析對應該版本的 `number_unit.rs`，不能只拿表格就推定目前或未來核心行為相同。本次沒有搬移核心、改搜尋或重訓正式模型。

## 2. 共同資料、讀音與建模界線

1. 生成與跨文章證據僅使用 `typing-articles-v2.jsonl`、`v3.jsonl`、`v4.jsonl`，合計 2,300 篇。正文姓名標記 `〖…〗`／`⟦…⟧` 先換成換行，禁止跨姓名接 Bigram 或計算搭配。
2. v5 固定 131 篇、Project Key、自然文章及專項診斷只供驗證，不讀入生成器、調詞頻或逐篇補詞。已使用的文章是回歸資料，不能再稱盲測。
3. 沿用既有文字與 cooker 的 qstring 讀音鍵。Unigram 以「完整讀音鍵＋文字」核對；Bigram 以「左讀音鍵、右讀音鍵、前詞文字、後詞文字、原始列」核對。一般 qstring 每音節兩個編碼字元，Bigram 兩個詞的鍵以空格分開，完整詞鍵是直接拼接。
4. 每個 Bigram 端點必須有相同讀音及文字的 Unigram。**有同文字完整 Unigram，不代表有該 Bigram 拼接讀音的完整 Unigram**；多音字的其他讀音也不等於錯資料，應看慣用語境及實際分數。
5. 不改既有 Unigram 的讀音、詞頻、backoff，不刪既有同音候選。只新增獲准的完整詞；新增詞同音時保留較低順位，供選字與學習。
6. 後續人工新增一般詞仍遵守 [資料庫重建流程](KEYKEY_DATABASE_WORKFLOW.md) 與 AGENTS 的單一來源分類 TSV 規範；這份隔離生成規則不取代一般詞條來源，也不直接寫正式 DB。

### 原始證據位置

本機完整資料在 `Installer/local-builds/action-combinations-v1/`，以下稱 `EVIDENCE_ROOT`。資料庫、完整 trace、逐篇／逐字報告、產物 TSV、原生執行檔與效能日誌不提交進 Git。各版保留標記、`STATUS.md` 及 `cancellation.json` 仍維持原狀。

需要查歷次細節時，使用 `common-unigram-review-11/`、`eos-pruned-review-13/`、`whole-unigram-review-14/`、`fallback-reading-review-15/`、`context-pruning-review-16/`、`bos-pruning-review-17/`；可靠的 DB 相對路徑與內容雜湊以 `provenance.json` 為準。缺少本機證據時仍可閱讀完整規則、對新 DB 產生唯讀計畫，但不能聲稱已重放舊候選。

## 3. Unigram：先產生候選池，再保留常見完整搭配

### 3.1 生成範圍與去重

最後保留的參數含 160 個動作根、43 個原始物件類別、144 個日常框架、70 個普通體貌根、35 個普通獨立形式、11 組方向映射。語意精煉另有 61 個物件語意類別、95 條動作關係、24 個普通延伸動作形式；完整內容以 JSON 為準，不能只抄文件中的例子。

- 動作根是一個既有漢字；動作形式必須以該根開頭，詞根讀音須在基底詞庫存在，不能自行合成未核對讀音。物件限既有且可輸入的詞；缺端點只列診斷，不生成新物件或猜讀音。
- 使用物件類型相容的動作形式、體貌及方向規則，禁止所有動詞乘所有名詞。物件長度至多 7 字、原始搭配至多 10 字、最終完整 Unigram 至多 7 字。
- 本地分類來源、小麥、既有補詞表、基底 DB、正式 DB 同文字查重；模型已有詞保留原值。單一文字有多種拆法時，合成一個新增詞，保留所有適用分數上限。
- 原程式的 `covered` 還包含既有 Bigram 的文字拼接，用來避免重複擴展與計算新覆蓋；**不表示它已是完整 Unigram**。所以新增 12,494 列與 `coverage=11,682` 是不同統計，不能混用。
- 原始 `--minimum-coverage=200000` 是候選池探索的覆蓋檢查，不是最終收錄量。完整 300,133 筆新增版已取消，最後只留其中 12,494 筆，排除 287,639 筆，新增 Bigram 固定為 0。

使用者提到的「80%」已更正為「高機率會出現的常見搭配」；不是保留八成，也不是經統計校準的 0.8 機率閾值。日常程度是語意規則與訓練證據的保守判斷，不能把未收錄者一概說成不通順。

### 3.2 兩種跨文章證據須分開

`D_surface`：同一篇正文中出現相同完整字串只算一次，多次出現不累加；用於估分上限與診斷。這不是詞頻、分詞轉移次數或自然使用機率。

`D_boundary(A,B)`：以**未改動基底**的 `DatabaseLexicon` 分詞，必須同時有字串起點、A／B 內詞界、字串終點三個邊界；一篇只算一次。掃描同一起點的所有候選長度，不用只保留最長匹配的 regex；分詞失敗另記、不算證據。它用於常見程度准入，避免把「查看線上」的片段當成「看線」。兩者不可互相替代。

### 3.3 常見搭配准入是多條合法途徑的聯集

只在原已生成、已校準的候選中篩選；篩選器不另加組合，也不調高留下者的分數。任一合法途徑成立即可保留：

1. 經審閱的日常動作框架：指定動作形式與相容物件。
2. 普通生產性體貌／方向形式，以及普通獨立動作形式。
3. 至少 **5 篇完整詞界證據**，且動作根與物件都屬既有日常詞彙。
4. 動作形式與物件語意類別相容，且滿足下列額外證據條件。

語意途徑中新生成的雙字詞至少要 5 篇完整詞界證據；非普通延伸動作形式至少要 2 篇。某些較寬關係另要求 5 篇，例如廣義修理簡單工具。這些是語意途徑的條件，不能寫成覆蓋其他合法途徑的全域排除。

物件類別允許原始類別、明列成員、完整匹配 pattern、排除成員，以及基底類別的聯集／差集。繼承只容許一層，衍生類別不能再引用衍生類別，故不依 JSON 順序。相同「動作形式、物件類別」有多條合法關係時，採其中最小的最低證據要求，不能因迴圈最後覆寫造成誤刪。

### 3.4 過度生成的通用語意修正

| 原問題 | 通用修正 | 結果例子，不是完整詞黑名單 |
|---|---|---|
| 可閱讀內容混成實體物件 | 分開閱讀內容、實體書本文書、可攜文件、可傳送內容；擺／疊接實體，收／送接內容，挑／選可接非實體 | 不自動加「擺郵件、疊簡訊」；保留「收電子郵件、送訊息」 |
| 工具都被當成日常維修品 | 電動工具與簡單手工具分流，寬義維修保留跨文章證據入口 | 不自動加「修榔頭」；保留「修手機、修電腦、修電鑽」 |
| 借還衣物的小清單漏同義物 | 繼承完整 wardrobe 類再扣貼身衣物類 | 保留「借校服、借褲子、借運動褲」；不自動加「借內褲」 |
| 借用與歸還用途混淆 | 借可表示單次使用用品；還以可重複用品／容器為主，由原類別減一次性包裝類 | 保留「借毛巾」；不自動加「還垃圾袋」 |
| 布品與填充物混淆 | 可折布製品與枕頭等填充物分流，納入被子同義物 | 保留「折被子」；不自動加「折枕頭」 |
| 主動裝置與被動電池混淆 | 開／關接主動裝置，寬義關係須證據 | 不自動加「開充電電池」 |

早期日常篩選只剩 1,017 筆，漏了「用電鍋、吃魚皮」等合理搭配；擴充通用語意類別後保留 12,638，再以上述用途差異裁剪 144，最後 12,494。最後篩選只刪新增詞，沒有改留下者的讀音、機率或 backoff；不把所有排除字串宣稱為永遠不合理。

## 4. Unigram：估分、同音保護與後文延續上限

以下分數皆為 log10；分數越高越容易勝出。估計等效次數不是訓練實際詞頻。

設正式 manifest 的 `unigram_total_count=N`，單次計數基準 `p1=log10(1/N)`。文章支持數 D 的上限：

```text
equivalent(D) = min(1, 0.1 × (1 + D))
ceiling(D)    = p1 + log10(equivalent(D))
```

從既有完整詞與其拆詞的正合併增益取中位數：動作形式 bonus 限制在 `[0.3,1.25]`，完整搭配 bonus 在 `[0.3,1.5]`；沒有正證據直接失敗，不憑空指定高分。

```text
formEstimate(root+suffix)
  = min(ceiling(D_form), P(root)+P(suffix)+BO(root)+formBonus)

leftComponent(L)
  = P(L)                                              # 原根
  = max(P(L), P(root)+P(suffix)+BO(root)+formBonus)     # 延伸形式

compoundEstimate(L+R)
  = min(ceiling(D_pair), leftComponent(L)+P(R)+BO(L)+bonus)
```

若該完整讀音已有不同文字同音詞，再取上限：**所有既有同音詞中最低分 −2.0**。不是只比第一名低一點，更不是為了讓新詞勝出而改舊詞。新增列 backoff 為 0。

### 為什麼只補很多詞改善有限

完整詞存在不代表它的路徑會贏：還要比較原拆詞分數、同音順位、左右上下文、EOS、核心組字邊界及新詞分數上限。Bigram 只能影響仍在組字區內約 9～10 個字；不能靠後文無限修回已固定的字。大量低分詞可以提供選字候選，未必改善首輪預設輸出。

例如「沾醬油、沾甜辣醬」要看完整詞與拆詞路徑，不能只因有生成列就說已修好。「找針」不為搶高順位再加高分整詞，保留普通單字「針」供選字；「找真人客服」屬常見完整搭配。這些是規則意圖，不是把某次候選順位鎖成未來的硬編碼。

### 完整後文延續路徑保護

只保護在訓練至少 2 篇出現的既有較長詞。逐個語意邊界檢查所有能延長右側讀音前綴、但文字不是以預期 R 開頭的長詞；視窗至多 10 音節，且原凍結路徑實際輸出該長詞才設上限。

```text
continuationCap = 原完整路徑分數 − 強制使用新前綴後的尾段分數 − margin
margin          = 0.021189299069938092
```

尾段不含新詞自身機率，故可解出新詞上限。動作形式依賴本身也檢查。相同新詞由多種合法拆法產生時，取各成分估計的最大值，再取**所有延續上限的最小值**；後處理的拆法不能推翻前面得到的保護上限。

快照的 `FrozenModel` 模擬普通節點選字、first-predecessor 查詢／cache 與 reading alias，但不包含數詞單位加分或人工 override，單一注入前綴比較也不是全路徑等價證明。仍須原生引擎完整重播，不能以 Python 分數驗證代替核心／frontend 行為。

## 5. Bigram：共同分數定義與禁止的簡化

一列記作 `A --(qA qB, Pbi)--> B`。同查詢鍵、同前詞文字的條件組為 `(qA qB, A)`：

```text
Top(q)        = 相同讀音最高分的 Unigram，維持原 rowid 同分順序
F(A,qA,qB)    = P(Top(qB)) + BO(qA,A)
Head(qA qB,A) = 同條件組最高分 Bigram，維持原 rowid 同分順序
NodeBest      = Head，僅當 Head.score > F；否則使用 Top(qB) 及 F
```

「低於 fallback」比較的是**同讀音第一順位 Unigram**，不是這列 B 自己的 Unigram。這也正是任意字形篩選可能讓被刪列重新有用的原因。

- 嚴格較弱條件用 `< Head.score`，保留同分 tie；已被 fallback 蓋過的 tie 可以另外依 `<= F` 分支判定。
- 不重算刪減後的轉移分母、Unigram、機率或 backoff；否則就不是這批已驗證的純刪列規則。
- 不因低頻、只出現在標題／結構標籤、重切結果不同、完整詞讀音不同，或同文字有完整 Unigram，就直接刪除。
- 「最後／一刻」是合理搭配。本批以共用數字字元保護涵蓋「一刻」，其相關 74 列及原讀音全部保留；不是加入專屬例外再逐詞擴展。
- Bigram 端點已有讀音，是正常資料結構。不能從「Bigram 有作用」推論「Unigram 沒對到讀音」；完整詞替代必須再查拼接讀音、競爭路徑與後文。

## 6. 五階段刪減規則，必須依序且各只一輪

順序固定為 EOS → 完整同讀音 Unigram → fallback 多讀音 → 普通條件冗餘 → BOS。每一輪都從上一輪物化完成、關閉寫入的隔離 DB 重新分析；不得全部對最初 DB 算完後聯集刪除，也不反覆迭代到無法再刪。列數是凍結證據，不是下一次必須湊到的配額。

| 階段 | 輸入 Bigram | 刪除 | 輸出 Bigram |
|---|---:|---:|---:|
| EOS（13） | 828,219 | 24,977 | 803,242 |
| 完整同讀音 Unigram（14） | 803,242 | 868 | 802,374 |
| fallback 多讀音（15） | 802,374 | 63,271 | 739,103 |
| 普通條件冗餘（16） | 739,103 | 16,315 | 722,788 |
| BOS（17） | 722,788 | 764 | 722,024 |

所有階段保留全部 155,247 Unigram、讀音、backoff、schema、其他表、未刪 Bigram 的內容與原 rowid。歷史實作只在新副本刪列並整理空頁；不能對正式 DB 或前一已保留副本原地操作。

### 6.1 EOS：24,977 筆

要求 EOS Unigram 唯一且為 `q='$', word='', P=0, BO=0`。前詞非空、右詞為空且右讀音 `$` 的列，同時滿足：

```text
Pbi <= P(EOS)+BO(qA,A)
Pbi <= P(EOS)+BO(unknown)
```

才刪。保留 unknown fallback 下的保守界線，不能改成「所有 EOS 全刪」。本階段普通節點選字與浮點分數逐位一致。

### 6.2 完整同讀音 Unigram：868 筆歷史保留規則

令 `W=A+B, qW=qA+qB`。必須有完全同文字、同拼接讀音的 Unigram，W 是 qW 第一順位、B 是 qB 第一順位；兩端非句界、文字不含保護數字、qA／qB／qW 不與政策單位讀音重合。

建立原庫**所有 Bigram 列**的 incoming 上界，並排除能以高於 fallback 的分數改選整詞同音詞的 incoming／outgoing 衝突。目標列須是同條件組 head；刪除後不會露出另一個仍高於 fallback 的競爭列。

```text
IncomingBound(qA,A) = max_X [ Pbi(X→A) − BO(X) ]
margin = P(qW,W)
         − max(P(qA,A), IncomingBound(qA,A))
         − max(Pbi(A→B), F(A,qA,qB))
         + min(BO(qW,W), BO(unknown))
```

`margin >= 0` 才列為候選。若沒有 incoming 列，其上界是負無限，故退回 A 自身分數。

這是**歷史保留版的篩查**，不是任意後文的全域路徑證明。本階段確實改變 868 組局部節點狀態，不能宣稱也與其他四階段一樣局部等價；當時是靠完整首輪／動作回歸支持隔離保留。新模型不得只憑此式直接刪，還要第 7 節的後文風險及原生驗證。

原先將全部 10,957 筆「已有同讀音完整 Unigram」試刪，固定 131 篇相較 EOS 基底多 114 次動作、48 篇退步，Project Key 多 24 錯字，**未採用**。不要將這個診斷方案誤存成正式刪除規則。

### 6.3 fallback 多讀音：63,271 筆

只處理非句界、兩詞不含保護數字，且 qA／qB 都不與單位讀音重合者。同一文字詞對 `(A,B)` 必須至少保留一筆原始讀音，其 `Pbi > F`。這一階段的文字詞對保留證據來自**任一原始列**，不是只看 head。

在上述保護下，刪掉 `Pbi <= F` 的多讀音展開。只刪無法勝過該讀音預設 Unigram 的條件列，並不刪詞彙或把整組搭配定為錯誤。

### 6.4 普通條件冗餘：16,315 筆

兩端非句界且文字不含保護數字。同一文字詞對必須有另一筆在其條件組居首且 `head.score > F` 的有效原讀音，保留整組合理搭配；比前階段的任一原始列證據更保守。

- 分支 A：`Pbi <= F`，15,032 筆由預設 Unigram fallback 承接。
- 分支 B：`Pbi < Head.score`，1,283 筆由較強的既有 Bigram 承接，不能稱為 Unigram 取代。

本階段不再只因「與單位同音」保護整組：凍結核心的數詞單位另選分支只在前詞**實際文字是數量**，或已有提交數字前綴時啟動；後者原本即關閉此資料庫上下文查詢。所有可能的數詞前詞均含政策保護字元，其列與組存在性原樣保留。選中 15,373 列雖與單位同音，仍通過實際文字與分數檢查。

這個縮小保護範圍的依據綁定已驗證核心版本；若新核心條件不同，必須重審，不能只沿用「非數字文字」一條件。

本階段 728,768 組查詢／前詞的普通 Node::best 輸出與分數逐位相同，全部 481,621 組文字詞對仍存在。

### 6.5 BOS：764 筆

僅限 `previous=''`、qA=`!`、右側非空且不含保護數字。右側相同讀音的 Unigram 必須存在：

- `Pbi <= P(Top(qB))+BO(BOS)`：321 筆由 Unigram fallback 承接。
- 否則 `Pbi < Head.score`：443 筆由較強既有句首 Bigram 承接，同分保留。

句首是一種條件，不要求為每個詞留一筆不起作用的 BOS。普通詞界 706,792 列、467,307 組普通搭配逐欄保留；所有被移除 BOS 的詞與讀音仍在 Unigram。

句首列 15,996 → 15,232；含句界文字詞對 481,621 → 481,212，減少的 409 組全是 BOS 條件。本階段 715,293 組查詢／前詞的普通 Node::best 輸出與浮點分數逐位相同。

## 7. 後續完整詞檢查：9,830 筆全部保留

最終候選仍有 9,830 列 Bigram 對應同讀音完整 Unigram。較局部的順位、incoming 與合併分數篩查留下 40 列，但右側 B 本身還能連接後文，不能只比較 A／B 與 W 當下的分數。

後續較保守的檢查使用有效 conditional head 建 incoming 界線，並檢查：

1. 完整詞 W 的 incoming／outgoing 是否可能改選同音詞。
2. 右詞 B 的 outgoing 是否能改變下一個同音詞；為保守起見跨 B 的讀音合併查風險。
3. 右詞可取得的最大後續分數優勢：

```text
outgoingUplift(B) = max(BO(B), BO(unknown),
                       max_C [ P(head(B→C)) − P(Top(qC)) ])
stricterMargin   = localEnvelopeMargin − outgoingUplift(B)
```

若存在右詞改選後文風險，或 `stricterMargin < 0`，就不刪。40 列全部未通過，因此 9,830 列全部保留。這是「不足以證明可刪」，不是實測刪掉一定退步；也沒有逐詞試刪再挑回歸分數較好的子集。

`whole-audit` 只輸出 `review.tsv`，即使通過靜態條件也不自動列刪除。這個後續檢查沒有回頭覆寫歷史 868 列保留成果；兩者是不同時間、不同篩查，工具刻意保留此差異供追溯。

## 8. 重訓時的套用方式與工具限制

### 8.1 Unigram 快照是原碼保存，不是放在 docs 就可直接執行

快照逐位元保留，SHA-256：`dcc7f6ce4a637331b5c19547141ba154c1f9c0758619a1a0a52dd58c9b184d4b`；規則 JSON 為 `10f30114cc0b09d9c057755e7081263af72657b1317eccf34657ca636dc86309`。

它依賴原來 `DataSource/AISyntheticBigram/` 位置計算 ROOT，讀取 cooker 的 `phrase_unigram_supplement`、`build-search-trend-unigram.py` 分詞器、`walker.rs` alias、分類來源、manifest、v2/v3/v4 及 `review/gpt-cut-isolated/inputs.json` 中的 approved table hashes。最後一項不是目前正式重建工具的通用輸入，也未包含於本保存包。

原執行介面是 `--base DB --output NEW_DIRECTORY --rules JSON --minimum-coverage N`，限定新的 `Installer/local-builds/` 輸出目錄，拒用正式 DB 作基底、拒用與核准快照不符的 Unigram／Bigram 表。使用 Python 3.11+ 與 Unix `resource`。

**不要直接執行快照、刪基底檢查，或只換舊雜湊就宣稱新 DB 可用。** 第 8.5 節的主程式已為凍結 AI 基底提供受控的 checkout 路徑適配：讀取版控快照，載入核對過的 cooker，明確指定原來源目錄，不改原 checkout。任意新重訓基底仍須另行移植、核准來源身分並完整驗證；正式 `rebuild-keykey-db.py` 沒有自動套用這批規則。

### 8.2 Bigram 選取器可對離線 cooked DB 直接產生唯讀計畫

Python 3.10+、標準函式庫即可。輸入須是已關閉寫入、完成 checkpoint 的獨立 SQLite DB，不含未合併 WAL；不要分析仍在產生中的候選或使用者資料庫。

```sh
python3 -B docs/SMART_MANDARIN_MODEL_RULES/select_bigram_rows.py \
  --database /path/to/new-isolated-base.db \
  --stage eos \
  --output Installer/local-builds/rule-plans/eos

# 完整詞後文風險檢查，僅報告，不刪除
python3 -B docs/SMART_MANDARIN_MODEL_RULES/select_bigram_rows.py \
  --database /path/to/new-isolated-base.db \
  --stage whole-audit \
  --output Installer/local-builds/rule-plans/whole-audit
```

`--stage` 可為 `eos`、`whole`、`fallback`、`context`、`bos`、`whole-audit`；政策預設讀旁邊 JSON。每次輸出目錄必須尚不存在。只以 SQLite read-only／query-only 開 DB；檢查有限分數、唯一 Unigram 鍵、完整端點讀音，輸出帶原始列、分數、fallback／head 證據的 TSV 與 `summary.json`。執行前後檢查 DB SHA-256；非完整詞刪減還檢查普通節點狀態無變化。

這是選取器，**不物化刪減 DB、不修改來源或正式 DB、不更新 manifest、不採用、不 commit**。對新模型請先產生與 review 計畫；尤其 `whole` 是歷史篩查，不能把輸出直接當核准清單。

### 8.3 新模型完整操作順序

1. 固定當次 Git seed、來源 TSV／語料／manifest、cooker、核心、evaluator、讀音政策及政策 JSON 雜湊。先確認當次核心的 fallback、tie、alias、數詞單位與 glyph filter 行為是否仍符合本文件。
2. 從固定 seed 在新目錄重建基底，移植並重算 Unigram 生成、讀音去重、估分上限及日常准入。不得在前次候選反覆累加補償；記錄已有詞、採用詞、排除詞與所有證據。
3. 依五階段順序產生計畫。每階段的刪除操作另在新的隔離副本完成，先核對輸入 DB 雜湊及 TSV 每列的全部原值，再按**該次** rowid 刪除。不同 DB 的 rowid 不可沿用；舊筆數與列號雜湊只能驗證凍結歷史。
4. 純刪列時保留其他所有表、Unigram／backoff、未刪 Bigram／rowid／schema，檢查數字、正常搭配、讀音及 tie；整理空頁後保存新 DB 雜湊及逐表保留證據。不能為使選取器通過而重新估分。
5. 每階段以核准讀音跑原生首輪與完整回歸，完整詞候選另做後文風險檢查。獨立重做一次，對帳候選、清單、來源證據與表 digest。任何新增回歸先分析整批分布，不看單篇補單詞或放寬預期。
6. 通過第 9 節並取得維護者採用同意後，才另外整合正式建模來源／抑制規則，避免重訓再次產生已移除列。同步正式 DB、manifest、來源雜湊、採用／碰撞清單、v5 最新結果及 Android 快取識別；平台接合驗證按實際影響安排。這些整合並未由本次規則保存自動完成。

### 8.4 凍結歷史回放

完整舊證據還在本機時：

```sh
python3 -B docs/SMART_MANDARIN_MODEL_RULES/verify_rule_replay.py \
  --evidence-root Installer/local-builds/action-combinations-v1
```

驗證器先核對快照與每階段輸入／輸出 DB 的已知 SHA，再重算刪除列、筆數與 canonical rowid digest（排序後每個十進位列號接一個 LF，以 ASCII 作 SHA-256）。會驗證五階段及最終完整詞 9,830／40／0 的結果；任何一項不符直接失敗，且不修改 DB。這只證明保存 logic 與既有證據一致，不能取代對新模型重跑原生回歸。

### 8.5 從 AI 切詞基底一次重建保留版

`rebuild_isolated_model.py` 是凍結 profile 的重現入口，使用 Python 3.11+／Unix，呼叫本目錄保存的生成器與選取器；不讀取舊刪除 TSV，也不複製舊最終候選來冒充重建。需要既有核准 AI 基底、原來源 checkout、訓練正文與 approved metadata；這些 DB／本機證據不隨程式提交。

```sh
python3 -B docs/SMART_MANDARIN_MODEL_RULES/rebuild_isolated_model.py \
  --source-root Installer/local-builds/action-combinations-v1/source \
  --base Installer/local-builds/action-combinations-v1/pr178-baseline/KeyKey.db \
  --reference Installer/local-builds/action-combinations-v1/bos-pruning-candidate-17/candidate.db \
  --output Installer/local-builds/model-rules-replay-01
```

輸出目錄每次必須換新名稱。輸入基底固定 SHA `259cdddd…`，不是正式 DB。`--reference` 可省略，省略時最終整份檔案 SHA 必須與凍結版完全相同，不能只靠筆數／刪除列號就宣稱重現。提供時須為已保留的最終版，僅用於**重建完成後**的內容比對，絕不作生成／選取來源。

主程式會：

1. 在建立輸出前核對 AI 基底、原來源 Git revision、核心／分詞器／訓練相依檔、生成器、規則與 approved metadata 雜湊，拒絕未 checkpoint 的 WAL／journal、既有輸出或來源 checkout 內的輸出。
2. 子程序載入原始 Unigram 快照與核對過的 cooker，由固定來源重新生成常見補充詞；既有表須保留，新增 Bigram 必須為 0。快照本身逐位元不改，原基底表守門仍執行。
3. 每階段從剛產生的隔離 DB 重算選取列，核對凍結 profile 的 canonical rowid digest。舊筆數／digest 是重現驗收，並非選取條件；不同基底直接拒絕，不會增刪資料湊數。
4. 將該階段輸入複製到新 DB，逐列核對 qstring、前後詞與機率後只刪選中列。每階段都驗證 schema、未刪資料及原 rowid／浮點值逐位相同，完成 `integrity_check` 後才進下一階段。
5. 重算完整詞後文審閱但不額外刪除，輸出最終 `candidate.db`。若提供 reference，比對全部 11 表及 schema，而不只比較 Unigram／Bigram 筆數。
6. 核對所有受保護輸入前後雜湊；輸出 `inputs.json`、Unigram 生成證據、各階段 `selected.tsv`／`preservation.json`、完整詞審閱及 `summary.json`。所有產物留在隔離目錄。

SQLite 檔案標頭／整理方式不同可能造成檔案 SHA 不同，因此同時記錄 `matches_historical_file_bytes` 與 `reference_content_identical`；前者不符時不能宣稱檔案相同，後者必須仍逐表／逐列／rowid／浮點／schema 核對，不能放寬成筆數相同。

若任何核對失敗，程式非零退出，留下失敗前的隔離證據；不碰正式 DB、不更新保留標記、不把半成品標為完成。此主程式不更新 manifest、分類詞庫、Android 快取、CI，不 commit／push，也不代表正式採用通過。

原生固定回歸另執行下列命令；它使用與原成果相同的鎖定引擎，兩個模型都在新目錄重跑，沒有使用本機安裝的輸入法：

```sh
GUANYINMA_TYPING_ENGINE="$PWD/Installer/local-builds/action-combinations-v1/rust-target/release/examples/typing-cost" \
python3 -B Installer/local-builds/action-combinations-v1/source/DataSource/AISyntheticBigram/benchmark-bigram-structure.py \
  "formal=$PWD/Source/Distributions/Takao/CookedDatabase/KeyKey.db" \
  "candidate=$PWD/Installer/local-builds/model-rules-replay-01/candidate.db" \
  --reference-db "$PWD/Source/Distributions/Takao/CookedDatabase/KeyKey.db" \
  --exclude-person-names --exclude-characters 她他時十 --jobs 6 \
  --output "$PWD/Installer/local-builds/model-rules-replay-01/fixed-131"
```

文章、evaluator、讀音政策與引擎都要核對雜湊。這是對凍結 profile 的可重現性檢查；即使產出 155,247／722,024，既有相較正式 DB +142 的採用限制仍成立。

此入口已完成有 reference 的生成及不提供舊最終 DB 的獨立生成；兩次最終檔案 SHA 均為 `d612925e50be08d945acd448c30b81fd1748e7524f3031051de001d95f10982b`。重新執行正式／候選各 131 篇，逐篇完整報告與保留基準一致，動作為 316,885／317,027。這是既有成果的可重現驗證，沒有新增模型改善或平台驗收宣稱。

## 9. 必要驗證、既有結果與未採用方案

### 原生驗證設定

- 每篇文章／每個模型啟動新引擎程序；關閉 user table、Bigram learning、candidate override，不跨篇共享記憶。
- 動作模型固定 5 音節穩定、10 音節組字範圍、每頁 8 候選。注音鍵、確認、點字開候選、選字、翻頁全部計入，輸出總動作、額外修正、修正字與個別成本。
- 固定 131 篇使用 v5-seed 的 `tw-corpus-0001.md` 至 `0131.md`，排除 chat；依正文姓名標記及「她、他、時、十」排除其注音與專屬修正。一次選字同時修計分字則整次計分，完整未排除動作另外診斷。
- 比較正式 DB 與候選在同批文章的計分總動作，增加至多 30 才可採用。核心 83 字、前 100 字、101～1,000 字、題材、逐篇／逐字差異完整列出；這些是診斷，不另增硬門檻，也不能用總分隱藏退步。
- Project Key 固定 5,700 句、80 篇既有自然文章、所有先前保留診斷、兩種慣用讀音／一刻、數字新值／不同位數／詞界／詞義碰撞、組字邊界都要比較首輪。新規則正式採用另須新完整自然文章 holdout；既有資料不能再稱盲測。
- 只有 DB、引擎、文章／讀音、evaluator／設定雜湊完全相同才可重用舊基準 trace；新候選要實跑。重切或自動預設讀音不能冒充語境固定讀音。

### 已保留成果的真實界線

| 項目 | 正式 DB | 最終隔離候選 |
|---|---:|---:|
| 131 篇計分總動作 | 316,885 | 317,027（+142，未通過） |
| 131 篇額外修正動作 | 6,056 | 6,198 |
| 未排除完整動作 | 332,866 | 333,050 |
| 未排除修正動作 | 9,752 | 9,936 |

PR 178 隔離基底為 317,030，最後相較它只少 3，不能換基準就宣稱正式採用成功。從最後保留的日常 Unigram 版開始，五階段 Bigram 刪減的固定 131 篇完整報告、Project Key 與 80 篇非計時狀態均維持。

最終 Project Key 完整正確 3,015 句、錯字 4,826，235 rejected／18 residual 診斷仍保留；80 篇共 47,598 動作、787 修正動作。「用電鍋」獨立詞仍可能出「用電郭」，較長句與 Project Key 原句可正確；沒有將「存在 Unigram」寫成「所有首輪都修好」。

語意裁剪 144 詞雖未使上述整體回歸變差，被移除搭配的專項確有代價：上下文診斷正確 53→46、獨立詞 49→46。這些不是必須出錯的負例，不可用「被排除」來忽略實際退步。刻意餵入多音組合的專項也不是自然使用正確率。

### 限制與不應再次套用的方案

1. 已取消的大量生成／Bigram 擴展不因保存原始候選生成 logic 而恢復；最後規則是 Unigram 優先、新增 Bigram=0，沒有 20 萬最終收錄目標。
2. 不恢復只剩 1,017 詞的過窄日常清單，也不取消後續完整類別繼承、借還分流與完整詞界證據。
3. 不將全部 10,957 個完整詞 Bigram 試刪方案採用；不重啟已取消的「一刻」個別讀音試驗。「最後一刻」等正常搭配保留。
4. 普通 Node::best 等價與回歸適用於預設候選篩選、關閉學習。刪除列可能仍高於**自身文字** fallback；若字形篩選去掉較高同音詞或 head，該列可能重新有用。這是已知局部分數反例，不等於已測得所有被刪列都造成平台輸出退步。
5. 未完成六平台 frontend 的字形篩選、學習／override、UI／實機驗收；不能以單一核心重播推定全面等價。此限制與 +142 門檻是正式換用前仍待解決的事項。
6. 省列不等於輸入變快。效能需記錄實際 DB／表／索引 bytes、冷熱查詢、峰值 RSS、相同 SQL 與原生工作量。既有測法為一般 2,000 SQL 查詢、400 原生輸入、每模型 3 輪；新連線首輪／同連線第二輪未清 OS cache，不是磁碟冷啟動。BOS 最後只實省 32 KiB，尚未證明整體穩定加速。

## 10. 原規則保存階段的驗證範圍

本次以保存的唯讀選取器重算五個凍結基準：24,977、868、63,271、16,315、764 列的 canonical rowid SHA-256 全部與原清單一致；完整詞後文審閱重現 9,830／40／0。EOS、fallback、普通條件、BOS 的普通節點狀態變化均為 0；完整詞歷史階段為 868，按原規則如實保留此差異。

原規則保存階段（`a1b6a920`）沒有生成新候選或改動模型，因此不宣稱當時重新完成 131 篇／平台驗收。正式與最終保留 DB 的身分核對、工具拒絕不合法輸入／覆寫既有輸出檢查、Python 語法與文件連結／diff 檢查屬於本次保存驗證；既有原生模型數字來自上列凍結證據。

保存當下，主工作區既有分類來源尚有未提交修改，`verify-smart-mandarin-db.py` 與 `verify-shared-database-wiring.py` 因來源與模型／拒用證據不一致而拒絕；本次未修正或收錄那些來源修改。相同正式 DB 在原鎖定隔離來源的 DB 與五 frontend 接線驗證均通過。規則保存的正確性與主工作區正式來源同步是兩項檢查，不能把前者通過寫成後者通過。
