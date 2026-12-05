# 手機好打注音：即時中文同步

## 範圍與輸入行為

iOS／Android 虛擬好打注音及 Android 實體雙排選字恢復單排中文組字格，中文即時顯示於 App，並可由鍵盤逐字改選。未完成注音／拼音留在鍵盤，不傳入 App。一般 Android 實體單排／浮動候選、iOS App 實體編輯器及其他輸入法維持各自宿主接合。

- 普通模式從核心 segments 取得中文；省略聲調時也包含核心 phonetic grid 提供的中文預覽。不得將 reading／visible text 當成宿主中文，也不在 frontend 解析注音或拼音。
- 移除獨立讀音列；普通及省略聲調模式尚未對應中文字的尾端讀音，依核心 `local_readings` 分段顯示在單排組字區下一個空格。例如組字框「ㄑ → 去」、「你ㄑ → 你去」，App 則維持「空白 → 去」、「你 → 你去」。暫時注音不開選字，也不傳入 App。
- 中文以普通宿主文字同步，`TouchSmartHostTextState` 追蹤仍可修改的尾段，只替換改變的部分。Enter 確認時不重複插入 App 已有的中文。
- 觸控普通模式維持九／十音節邊界，虛擬省略聲調維持十一格／第十二音節擠字，Android 實體雙排維持九格／第十音節擠字。已擠出的完整詞段不再被後續組字退格或改選修改。
- Enter 維持有組字先確認、空組字才執行搜尋／送出／換行。虛擬 Enter 加寬，保留列尾位置；標準、對齊、分離版面各自套用寬度。
- 中文已在 App 中，不依賴切換系統英文鍵盤時才補送整段文字。生命週期仍須核對沒有重送、刪除現有中文或將舊尾段帶入新欄位。

此次為 frontend 中文同步與版面修改，不改模型、排序、詞頻、學習策略或音節上限。核心原始讀音快照仍保留供其他接合使用。

## 瀏覽器自動完成與宿主所有權

即時中文會產生正常的輸入事件，網站可以更新搜尋建議。宿主 DOM 與 input／composition 事件都不得包含琦琦輸入中的原始注音／拼音。

- 只重繪建議或回寫相同欄位內容：保留中文組字與候選。
- 可辨識的欄位換字、游標／選取移動或新欄位：放棄舊組字所有權，保留 App 目前文字，避免舊尾段的刪除或補字寫回網站的新關鍵字。
- 自有寫入保存新錨點，延遲的自有回呼不得清掉新組字。
- Android 使用有界 SurroundingText／前後文與選取核對。初始位置未知時沿用既有中文 marked anchor 探測；只有中文可進入該暫時範圍，實際位置回報後轉為普通宿主文字。
- iOS 在按鍵、候選操作及文字回呼時核對有界 proxy 上下文。上下文缺少時不允許替換已顯示的舊尾段；普通文字仍留在 App。

iOS 26.5 Safari 的指定 fixture 仍有未解決的換字邊界：先輸入「你好」，保持組字，點網站建議「你好天氣」後再輸入「你」，App 可顯示「你好天氣你」，但鍵盤仍保留舊的「你好你」組字範圍。診斷未收到網站換字的文字／選取回呼，proxy 仍回傳舊上下文；因此後續改選可能使用錯誤的舊尾段。`testSafariInlineReplacementDoesNotReuseOldTail` 保留為失敗回歸，尚未通過，不以其他瀏覽器案例通過取代。

Google 搜尋另有連續空白的誤刪案例：省略聲調開啟，先搜尋「高鐵南港 自由」，再補打「座␠␠票價」（␠ 各代表一個空白），選字「座 → 作 → 座」。iOS 26.5 Simulator 的真正 Safari／Google 頁面中，一個空白可保留全文；兩個空白時，第二個空白曾以 U+00A0 回報，換字後變為兩個 U+0020，改回「座」時原已送出的「由」被多刪，鍵盤仍保留正確的五格尾段。這是宿主文字與本地組字不同步的已重現案例，尚未修正；尚不能由此斷定單次刪除多刪的內部原因。手動搜尋計畫的 `testSafariGoogleCandidateChangeWithOneSpace`／`testSafariGoogleCandidateChangeWithTwoSpaces` 保存每步欄位值、Unicode scalars、組字格與截圖，雙空白案例維持失敗回歸，不加入預設功能測試。兩案須分別用 `-only-testing` 執行，每案之前先以 `xcrun simctl openurl SIMULATOR_UUID "https://www.google.com/?hl=zh-TW"` 開啟新的 Google 首頁；沿用已搜尋同一查詢的頁面可能未重新載入結果，不能作為此前置條件。

原生中文 marked text 與立即結束的 marked transaction 試驗也未通過同一案例，未採用於正式接合。中文即時同步解決文字只存在鍵盤的前提，但不能宣稱 Safari 的無回呼直接換字已修復。實際瀏覽器與手機證據須獨立記錄。

## 驗證入口

Swift／真 C ABI 測試驗證普通及省略聲調的中文預覽同步、退格、確認不重複，以及尾段／上下文所有權。Android JVM／真 JNI 驗證核心接合，`LocalSmartCompositionInstrumentedTest` 直接走正式 service 交易，核對虛擬與雙排、省略聲調開關的即時中文、零原始讀音、確認不重送、第二次 Enter 才搜尋，以及移除注音列後的高度。

iOS `KeyKeyFunctional` 的 `testSmartChineseAppearsImmediatelyWithoutRawPhonetics` 核對真正 extension 的 App 欄位。舊有編輯案例的 `visibleSmartOutput` 直接讀宿主值，不再把鍵盤中文字加一次。

瀏覽器 fixture 仍為 `tests/mobile-smart-browser/serve.py`，只監聽 loopback：

```sh
python3 tests/mobile-smart-browser/serve.py
# Android: http://10.0.2.2:8877/?client=android&live=1
# iOS: http://127.0.0.1:8877/?client=ios&live=1
```

`desktop=1` 使用桌面寬度，`kind=textarea` 使用多行欄位，`controlled=1&delay=650` 模擬延遲同值回寫。`KeyKeyLocalSmartBrowser`、`KeyKeyWebPageEditing` 與 `KeyKeySearchAutocomplete` 是手動瀏覽器計畫，不加入預設 CI。電腦版網站要核對實際 User-Agent、寬度與縮放；測試頁、真正搜尋網站、模擬器與實機是不同證據層級。

```sh
xcodebuild test -project Source/Loaders/iOS-Keyboard/KeyKeyiOS.xcodeproj \
  -scheme 'chichi77 KeyKey' -testPlan KeyKeyWebPageEditing \
  -destination 'platform=iOS Simulator,id=SIMULATOR_UUID'
```

測試日誌、截圖及 xcresult 留在 `Installer/local-builds/`，不提交。建置或無 UI 接合通過不代表真實瀏覽器、iPhone／Pixel 實機或商店產物已驗收。
