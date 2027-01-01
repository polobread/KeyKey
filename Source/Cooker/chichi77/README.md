# chichi77 Cooker

單一 Python 入口 `build.py`，第一個位置參數選動作；每次讀取設定，預設路徑皆為相對路徑。

```sh
python3 -B Source/Cooker/chichi77/build.py check
python3 -B Source/Cooker/chichi77/build.py all
python3 -B Source/Cooker/chichi77/build.py build
python3 -B Source/Cooker/chichi77/build.py validate \
  --database Installer/local-builds/某次建模輸出/candidate.db
```

`all` 完整重建與評測；`build` 只建模並標記尚未評測；`validate` 唯讀評測既有隔離 DB；`check` 檢查設定、輸入及規則。`--config` 可選其他設定，runtime 提供引擎、輸出根目錄及並行數，CLI 可明確覆寫。

首次評測需已安裝 rustup、Source/Guanyinma/rust-toolchain.toml 指定的工具鏈，以及系統 SQLite 開發／連結環境（含平台編譯工具）。all／validate 自行建置 Rust 評測 example，首次下載 Cargo.lock 鎖定依賴至隔離快取；check 只列出 build-required，不下載或編譯。build 不需要 Rust；不自動安裝全域工具鏈或系統套件。

建模不依賴舊 Takao cooker 或 Rust Bigram builder；Rust 僅提供原生評測。從原始詞頻、讀音、CIN、分類／搜尋來源及 AI 切詞文章重建 Unigram roster 和總詞頻，再接上既有修正與刪減；舊 roster 僅作外部對帳。CIN 權重也在隔離輸出重算，不自動呼叫外部 AI。正式 DB 僅唯讀提供 schema、非模型表及評測基準。

所有結果限於新的隔離目錄，console 顯示階段、進度與完整路徑，不修改正式語料／模型／DB，不執行 Git 或發布操作。

完整設定、相對路徑繼承、增加訓練文章／修正／plugin、log 與驗證，見 [Python 模型建置流程](../../../docs/KEYKEY_MODEL_PIPELINE.md)。一般新增詞仍維護既有分類 TSV。

訓練切詞來源沿用 master 已保存的 DataSource/AISyntheticArticles/gpt-cut-articles-seed。尚未同步 master 的工作分支可用 --source-root 指定從 Git 匯出的 master 來源快照；乾淨驗證不借用未提交語料。


OpenData 的可選來源訓練與匯入：`train-source` 從固定私有文章 commit 產出隔離的 `unigram.tsv`、`bigram.tsv`，待審與詳細報告只寫入私有來源目錄。`--config config/opendata.json` 讓既有流程引用已驗證的兩份統計；預設 `pipeline.json` 不引用 OpenData。公司僅進 Unigram，於 Bigram 生成及刪減後加入；人名、諧音與公司位置不跨接、不補假句首／句尾。完整命令與 TSV 欄位見根目錄 `docs/KEYKEY_MODEL_PIPELINE.md` 的 OpenData 章節。
