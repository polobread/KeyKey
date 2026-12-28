# 好打注音數字 Bigram 隔離候選

此候選以 1.5.7 的正式共用詞庫為基準，彙整已驗證的數字 Bigram 刪減，並還原上一輪誤判為「零／件」的完整詞「零件」。清單僅供隔離重建和審閱，未接入正式詞庫重建、平台打包或發布流程。

| 資料 | 正式 DB | 隔離候選 | 差異 |
| --- | ---: | ---: | ---: |
| Bigram | 871,383 | 847,562 | −23,821 |
| Unigram | 126,199 | 126,200 | +1 |

較早的隔離驗證累計少 1,040 筆 Bigram。最近兩輪分別刪減 21,917 筆與 1,030 筆，本次把其中 166 筆「零件」還原，這兩輪淨減 22,781 筆。上輪另行保留的 69 筆仍在。候選沿用較早已驗證的獨立 Unigram「第二季」。

## 重建與逐列核對

[差異清單](../DataSource/AISyntheticBigram/review/numeric-bigram-isolated/model-delta.tsv)逐列記錄正式列號、讀音鍵、前後詞和機率。篩選 `remove-bigram` 可看完整的 23,821 筆刪減；`retain-bigram` 是 166 筆還原列，涵蓋 146 組文字詞對，例如「電器／零件」。單獨的 `add-unigram` 列記錄「第二季」的原隔離版讀音鍵與分數。

從儲存庫根目錄執行，需要 Python 3.11 以上。腳本先建立正式 DB 的副本，核對雜湊與原始資料，並要求輸出檔名尚未存在。

```sh
mkdir -p Installer/local-builds/numeric-bigram-review
python3 DataSource/AISyntheticBigram/review/numeric-bigram-isolated/build-candidate.py \
  Source/Distributions/Takao/CookedDatabase/KeyKey.db \
  Installer/local-builds/numeric-bigram-review/candidate.db
```

- 正式 DB SHA-256 為 `4d6a1a8b702022d7d8b33999879f5e85276f7f31f8728f3a10cc1b4b10be4bf2`。
- 本機重新加入 166 筆後的隔離 DB SHA-256 為 `2bbad3548c7f926f026ba86b30e59278e5cf6290114e2094498d40b082e02156`。從正式基準以清單重建的副本，11 張資料表逐列核對一致。SQLite 頁面配置可隨重建方式變化，重建副本的檔案雜湊可不同。

## 還原前後的回歸

使用同一套 Guanyinma 無 UI 工具和固定資料，關閉學習，比較還原前後的最新隔離版。

- 131 篇共 316,957 個計分動作，其中 5,861 個修正動作。各篇動作數都相同。
- Project Key 的 5,700 句首輪輸出逐句相同，2,997 句整句正確，2,957 句嚴格正確，4,866 個字元錯誤。
- 169 個既有保護案例的輸出相同。
