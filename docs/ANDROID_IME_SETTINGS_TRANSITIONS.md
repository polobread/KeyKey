# Android 鍵盤設定頁轉場

## 行為與範圍

鍵盤的「設」仍開啟原本的 `SettingsActivity`，虛擬／實體設定頁及設定儲存方式不變。

- `BopomofoImeService.openKeyboardSettings()` 保留 `finishCompositionForModeSwitch()`／`apply()` 交接，再以原有 NEW_TASK、CLEAR_TOP、SINGLE_TOP 加上 `FLAG_ACTIVITY_NO_ANIMATION` 啟動設定頁。
- 只有 `SettingsActivity` 在 manifest 設定 `enableOnBackInvokedCallback=false`，停用系統預測返回動畫；不更動其他 Activity 或 IME 的返回處理。
- 不修改按鍵、組字格、設定分組卡片的小圓角，不使用 hidden API 或直接改寫系統 Surface。

`NO_ANIMATION` 只控制啟動，不能保證跨 Task 的關閉轉場全程沒有圓角。
停用預測返回也不等於禁止所有系統關閉動畫。
因此這項變更是移除兩個可控制的動畫來源，不能當成 Pixel 持續裁切根因已定位或已修好的證明。

## 驗證入口與邊界

這次變更只涉及 Android Java 啟動旗標與 Activity manifest，不更動核心、詞庫或字體計算。
以 Android lint、Java 編譯、manifest 合併及 APK 封裝檢查為基礎；不新增只比對旗標的測試。
首個可見畫面與側邊返回仍應透過螢幕錄影檢查，Canvas 截圖或 view outline 不能代替系統合成畫面。

本次 `lintDebug`、`compileDebugJavaWithJavac`、`processDebugManifest` 與 `assembleDebug` 均通過；合併 manifest 確認設定頁屬性為 false。修改後的 debug APK 已更新安裝到 Pixel 11，但尚未執行首幀與返回動畫的修改後實機驗證。

Pixel 11／Android 17／Play 1.5.2 的本機唯讀資料與未修改 Play 版的操作紀錄位於
`Installer/local-builds/android-corners-pixel11-20261128/`（產物，不提交）。
兩次有效字體往返在系統設定搜尋欄中保持矩形；系統返回事件與側邊手勢各一次。
字體已由「特大」改為「大」再恢復「特大」，整合底部控制鍵保持原本關閉。
設定頁開著時，隱藏的 IME 系統圖層曾保留 133 px 圓角；返回後顯示中的 IME 圖層為 0 px。
這只是正常返回對照，沒有捕捉到持續裁切現場，也不是修改後的實機驗收。
後續未改字體的對照因前景切到 LINE，排除於有效結果；Perfetto 未提供可用交易事件，不推定寫入者。

## 官方契約

- [Intent.FLAG_ACTIVITY_NO_ANIMATION](https://developer.android.com/reference/android/content/Intent#FLAG_ACTIVITY_NO_ANIMATION)
- [停用預測返回動畫](https://developer.android.com/guide/navigation/custom-back/predictive-back-gesture#opt-out)
- [Activity 轉場與跨 Task 限制](https://developer.android.com/reference/android/app/Activity#overrideActivityTransition(int,int,int))
