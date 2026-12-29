# 好打注音數字 Bigram 隔離候選

此候選以 1.5.7 的正式共用詞庫為基準，彙整已驗證的數字 Bigram 刪減，並還原誤判為「零／件」的完整詞「零件」及有原文佐證的普通詞搭配。清單僅供隔離重建和審閱，未接入正式詞庫重建、平台打包或發布流程。

| 資料 | 正式 DB | 隔離候選 | 差異 |
| --- | ---: | ---: | ---: |
| Bigram | 871,383 | 847,709 | −23,674 |
| Unigram | 126,199 | 126,200 | +1 |

較早的隔離驗證累計少 1,040 筆 Bigram。最近兩輪分別刪減 21,917 筆與 1,030 筆，陸續還原 166 筆「零件」和 147 筆普通詞搭配後，隔離候選相對正式 DB 淨減 23,674 筆。先前另行保留的 69 筆仍在。候選沿用較早已驗證的獨立 Unigram「第二季」。

## 重建與逐列核對

[差異清單](../DataSource/AISyntheticBigram/review/numeric-bigram-isolated/model-delta.tsv)逐列記錄正式列號、讀音鍵、前後詞和機率。篩選 `remove-bigram` 可看目前的 23,674 筆刪減。標記 `retain-bigram` 的 166 筆是先前還原的「零件」，涵蓋 146 組文字詞對。標記 `retain-lexical-bigram` 的 147 筆是這次還原的普通詞搭配，涵蓋 59 組文字詞對。單獨的 `add-unigram` 列記錄「第二季」的原隔離版讀音鍵與分數。

從儲存庫根目錄執行，需要 Python 3.11 以上。腳本先建立正式 DB 的副本，核對雜湊與原始資料，並要求輸出檔名尚未存在。

```sh
mkdir -p Installer/local-builds/numeric-bigram-review
python3 DataSource/AISyntheticBigram/review/numeric-bigram-isolated/build-candidate.py \
  Source/Distributions/Takao/CookedDatabase/KeyKey.db \
  Installer/local-builds/numeric-bigram-review/candidate.db
```

- 正式 DB SHA-256 為 `4d6a1a8b702022d7d8b33999879f5e85276f7f31f8728f3a10cc1b4b10be4bf2`。
- 加回這 147 筆前的隔離 DB SHA-256 為 `2bbad3548c7f926f026ba86b30e59278e5cf6290114e2094498d40b082e02156`。加回後為 `ec731420ab12f0a06ca6ad7006e6d9437217a2f66b2a49108b35a83ce29806e5`。從正式基準以清單重建的副本，11 張資料表逐列核對一致。SQLite 頁面配置可隨重建方式變化，重建副本的檔案雜湊可不同。

## 同一批實測的 Guanyinma 核心

這五個 Rust 檔案與上述隔離候選的實測引擎來源一致，供共用核心的六個平台審閱。

- `number_unit.rs` 辨識國字數字、半形與全形阿拉伯數字及後接單位。`lib.rs` 註冊該模組。
- `walker.rs` 在既有組字路徑比較數字後的單位候選，也保留數字跨出組字區時的交接。
- `smart.rs` 與 `engine.rs` 把已送出的阿拉伯數字交給組字器，下一個單位可沿用同一規則。
- `KEYKEY_TRACE_NUMERIC_UNIT` 是實測引擎的選用診斷。開啟時會將命中規則的組字內容寫到標準錯誤輸出。

各平台宿主接合與發布驗收仍待執行。

## 還原前後的回歸

使用同一套 Guanyinma 無 UI 工具和固定資料，關閉學習，比較加回 147 筆前後的隔離版。

- 固定 131 篇前後皆為 316,957 個計分動作，其中 5,861 個修正動作，修正字數皆為 3,279。逐篇動作相同，零個退步段落。
- Project Key 的 5,700 句首輪輸出逐句相同，2,997 句整句正確，2,957 句嚴格正確，4,866 個字元錯誤。零句退步，「中午」8 句都正確。
- 169 個既有保護案例的輸出相同。
- 普通詞義 16 例的首輪整句正確數由 13 增至 15。「漢字一夜之間」的兩種聲調輸入都將「一頁」改為「一夜」。
- 數量用法 16 例的首輪輸出相同，首輪整句正確數皆為 7。「一度電」仍有原先的「一度店」錯誤。
