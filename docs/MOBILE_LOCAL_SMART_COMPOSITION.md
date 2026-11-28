# 手機好打注音：鍵盤內組字

## 範圍與行為

1.5.3 的 iOS／Android 虛擬好打注音及 Android 實體雙排選字，無論省略聲調是否開啟，中文字與讀音都先留在鍵盤內。一般 Android 實體單排／浮動候選窗、iOS App 實體鍵盤編輯器及其他三種輸入法維持原接合。

- 組字格上方新增可橫向捲動的讀音列，預留固定列高，避免輸入中反覆改變鍵盤高度。字級跟隨原四級設定。
- 讀音直接使用核心 `local_readings` 的逐音節原始資料，交界下方以小型向上 ▲ 分隔，移除直線與大間距。模型推測的聲調不會取代原始輸入；未完成尾段另列為待輸入的一組。前端不另猜音節或重做注音解析。
- 增刪字、句中選字及前段擠出，都以同一份核心快照更新中文字與讀音；擠出的前段不再被鍵盤內退格或選字改動。
- 一般觸控保留九／十音節邊界；虛擬省略聲調保留十一格、第十二音節擠出；Android 實體雙排保留九格、第十音節擠出。
- 有組字時 Enter 由組字消耗，確認可完成文字，不同時要求 App 搜尋、送出或換行；無組字時才執行 App 動作。核心拒絕的未完成讀音不強行送入 App。
- 鍵盤內的確認、收鍵盤及設定／模式交接保留可確認文字、取消未完成讀音。iOS 使用系統地球鍵或操作網站建議前，須先以 Enter／▼ 確認。已識別的新欄位不可接收前一欄位的舊組字；真正外部游標移動依原宿主邊界清除本地狀態。

iOS 讀音列使用主文字色與 18 點 medium 字重，仍隨原字級設定等比例縮放，列高維持 28 點的同比例高度。該橫向捲動列使用實色背景並關閉自動內容 inset；iOS 26 以上透過 [`UIScrollEdgeEffect.isHidden`](https://developer.apple.com/documentation/uikit/uiscrolledgeeffect/ishidden) 停用四邊的系統捲動邊緣效果，讓這條較矮的列保持清楚。此顯示調整不改宿主輸入或讀音來源。

本次包含經使用者授權的核心空白鍵末音節判斷、原始聲調／音節快照及刪除 literal 空格時保留範圍外選字，並接上兩平台 frontend 顯示與宿主交易。正式模型、詞頻、候選排序、學習策略及音節上限不變。`local_readings` 是相容的 session JSON 快照欄位，沒有新增 C ABI 函式；較舊快照仍可由 adapter 的既有 reading codec 顯示。空白規則與範圍見[末音節一聲與真正空格的操作規則](SMART_MANDARIN_SPACE_BEHAVIOR.md)。

## 瀏覽器與搜尋建議

未確認的組字不呼叫 Android `setComposingText`／`commitText` 或 iOS `setMarkedText`／`insertText`，因此網頁不會因每個注音或鍵盤內修正收到 input／composition 事件，也不會用這些暫存讀音請求搜尋建議。確認及擠出仍會產生正常輸入事件，網站此時可以更新建議。

搜尋建議更新後，必須另驗證剩餘組字可接續增刪、選字，且自有寫入的延遲回呼不會清空或重送舊字。使用者點選建議、網站真正替換欄位或外部移動游標是獨立宿主邊界，不能把舊字重新插到新的位置。

`tests/mobile-smart-browser/serve.py` 提供僅監聽 loopback 的可重現表單，記錄欄位值、input／composition 事件、送出次數。`live=1` 會延遲並重繪搜尋建議，丟棄過期回覆；點選建議會明確替換欄位值。無外部服務或使用者資料。

```sh
python3 tests/mobile-smart-browser/serve.py
# Android emulator: http://10.0.2.2:8877/?client=android&live=1
# iOS Simulator: http://127.0.0.1:8877/?client=ios&live=1
```

iOS 在已啟用琦琦鍵盤的隔離 Simulator 中開啟上述頁面，再執行手動測試計畫：

```sh
xcrun simctl openurl SIMULATOR_UUID 'http://127.0.0.1:8877/?client=ios&live=1'
xcodebuild test -project Source/Loaders/iOS-Keyboard/KeyKeyiOS.xcodeproj \
  -scheme 'chichi77 KeyKey' -testPlan KeyKeyLocalSmartBrowser \
  -destination 'platform=iOS Simulator,id=SIMULATOR_UUID'
```

另以 `KeyKeyWebPageEditing` 驗證網頁內的 HTML `input` 與 `textarea`，不是瀏覽器網址列。先開啟指定欄位的 fixture，再執行該計畫；計畫會操作 Safari「切換為電腦版網站」，並在同一欄位依序測省略聲調關閉及開啟。

```sh
xcrun simctl openurl SIMULATOR_UUID 'http://127.0.0.1:8877/?client=ios-page&kind=input&desktop=1&live=1&controlled=1&delay=650'
# 多行框改用 kind=textarea；每次使用新的 client 以分開保存事件。
xcodebuild test -project Source/Loaders/iOS-Keyboard/KeyKeyiOS.xcodeproj \
  -scheme 'chichi77 KeyKey' -testPlan KeyKeyWebPageEditing \
  -destination 'platform=iOS Simulator,id=SIMULATOR_UUID'
```

`desktop=1` 提供固定寬度的桌面網頁；`kind=textarea` 提供會隨內容增高的窄多行框。`controlled=1&delay=650` 在延遲建議更新時回寫同一欄位值、保留選取位置，用來檢查確認後繼續組字時的網站回呼。報告另記錄實際 User-Agent、頁面寬度、縮放比例與更新時間，不能只憑 CSS 或選單操作宣稱已使用電腦版網站。

真實 Google 網頁另用 `KeyKeySearchAutocomplete` 手動計畫：先在 Safari 開啟 `https://www.google.com/?hl=zh-TW`。測試從網頁欄位確認第一段文字，等待實際關鍵字建議出現，再保持該欄位焦點繼續組字、退格、開關候選、擠字及再次確認。此計畫也不加入預設 CI，不依賴網址列的搜尋建議。

瀏覽器計畫不加入預設 CI，須先啟動 fixture。`KeyKeyFunctional` 另包含不依賴伺服器的 `testLocalSmartPreeditStaysInKeyboardUntilConfirmation`。既有觸控編輯／版面測試的 `visibleSmartOutput` 比較「已確認宿主文字＋鍵盤內中文字」；專用新測試直接核對宿主欄位，不能以合併畫面文字代替未寫入宿主的證據。

## 網站替換關鍵字的宿主狀態

本機即時建議 fixture 可重現：App 已有「你好」、鍵盤內仍有未確認的「好」時，使用者點網站建議「你好天氣」，再輸入「你」並確認。新增的防護預期只得到「你好天氣你」，而不是夾帶舊尾段的「你好天氣好你」。

Android Chrome 已完成前後對照並通過。Service 在本地好打注音按鍵／候選操作前讀取有界宿主上下文；API 31 以上優先一次 `getSurroundingText(64, 64, 0)`，較早或不支援的宿主使用有界前後文與選取文字。只有可證明的文字、選取內容或雙方已知的游標變動才清除舊組字；未知位置轉為已知位置不算變動。純預編輯仍不寫字、不設定宿主組字範圍或移動游標。自有擠字更新錨點，查詢中連線更換不重播事件，中止的實體按鍵仍消耗對應 Up。

若在尚未確認組字時就點網站建議，iOS 26.5 Safari 的原診斷案例仍無法自動辨識：網頁已換字，但 `UITextDocumentProxy` 沒提供更新的上下文或及時回呼。嘗試在下一鍵前比對 cached context 仍無法辨識；零位移刷新試驗亦已移除，不以反覆移動游標猜測宿主狀態。網站建議只是重繪、沒有改輸入欄值時，原有純鍵盤內組字及三次建議更新測試通過；「未確認組字仍存在時，網站直接替換欄位」是不同的宿主邊界，不能混稱已自動修正。使用者已選擇「先按 Enter 確認，再操作網站建議」；此操作流程已在 Safari 通過：先確認並驗證沒有多送搜尋，再點網站建議與接續輸入。

## 驗證層級

- Android JVM／真 JNI：讀音解碼、退格、兩階段 Enter、虛擬與雙排、擠出後讀音清理。
- Android instrumentation：直接使用正式 service 宿主交易方法與記錄連線，四種虛擬／雙排及聲調組合皆確認預編輯零宿主寫入、確認一次、搜尋一次；四級字體驗證讀音列不壓縮按鍵區。
- Swift／真 C ABI：相同 FE 行為及一般實體編輯器回歸。
- iOS extension／原生 UIKit 宿主：省略聲調開關兩種情況皆測退格、第一個 Enter 確認、第二個 Enter 執行欄位動作。
- Android Chrome：省略聲調開關兩種情況的實際 DOM 值與事件、兩階段搜尋；Google 真實搜尋建議另驗證前段擠出後仍可退格、重打與確認。電腦版網頁的單行及多行框另驗證延遲建議、同值回寫、增刪、擠字與後續確認；72 音節多行案例跨越有界宿主上下文長度。
- Safari／loopback fixture：實際 extension 的預編輯、兩階段搜尋與非同步建議；電腦版網頁單行、多行框各通過省略聲調開／關、連續確認、候選開關、增刪及擠字。實際 User-Agent 為 Macintosh（無 Mobile），聚焦縮放比例約 1.33；單行兩次空組字 Enter 送出兩次，多行兩次空組字 Enter 只新增換行，不送出表單。
- Safari／真實 Google 網頁：第一段確認後等實際關鍵字建議顯示，保持同欄位接續組字、退格、開關候選、擠字及再次確認通過；未確認尾段維持在鍵盤內。

模擬器、直接宿主交易、無 UI FE 測試及真實手機是不同證據層級。測試日誌、截圖與 xcresult 放在 `Installer/local-builds/`，不提交。這份文件不代表 Pixel／iPhone 實機、所有搜尋引擎、商店產物或完整發布驗收已通過。

## iOS 系統地球鍵交接：先確認再切換

在 iOS 26.5 的隔離 iPhone 17 Pro Simulator，以標準好打注音且關閉省略聲調輸入「請假要去哪裡玩呢去海」。第十音節後 App 只有已擠出的「請假」，鍵盤內保留「要去哪裡玩呢去海」。直接點系統底部地球鍵切換到原生鍵盤，舊交接測試預期整句保留，但實際 App 仍只有「請假」。

暫時診斷確認 `viewWillDisappear` 有執行，核心 `finish` 回傳完整尾段；呼叫 `insertText` 後，舊 proxy 的 context 也顯示整句，真正宿主欄位卻沒有收到。`willMove(toParent: nil)` 更晚才到，沒有提供較早的寫入時機。此診斷碼已移除；錄影、失敗 xcresult 與 trace 保存在本機 `Installer/local-builds/mobile-local-composition-20261128/`。不能把 proxy 的 context 回讀當成宿主接受的證據，也不能由單一 runtime 推定所有 iOS 裝置的行為。

鍵盤內 Enter 與「▼」可在系統切換前確認文字。系統底部地球鍵不在 extension 的觸控控制範圍；使用者已選擇維持版面，切換前先按 Enter／▼ 確認，不新增鍵盤內地球鍵。正式交接回歸依此先確認、驗證欄位收到整句，再切換並檢查沒有重送或遺失；先前直接切換的失敗證據保留為這項操作界線的依據，不宣稱系統原生地球鍵已可自動確認。
