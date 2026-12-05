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

點選網站建議視為原組字結束；網站選定的內容屬於宿主，之後輸入應另起組字。測試頁須先核對這個交接前提，不能將人工改寫 DOM 值直接當成已完成組字交接。

iOS 26.5 Safari 的指定 fixture 曾出現輸入框「你好天氣你」、鍵盤「你好你」的不同步；目前 1.5.5 重跑亦觀察到相同狀態。但 fixture 的按鈕只執行 JavaScript 欄位賦值、重新聚焦、設定選取及自行派發網頁 `input` 事件，沒有先確認原組字已結束。`testSafariInlineReplacementDoesNotReuseOldTail` 的失敗先歸類為待校正的測試頁情境，保留診斷證據，不列為已確認的 Safari／KeyKey 產品缺陷或發布阻擋條件。尚無真正搜尋網站同條件的產品缺陷證據；不因此擴大產品修改範圍。

Google 搜尋的連續空白誤刪已列為下方完整驗收項目 `MOBILE-WEB-01`；iOS 已完成此案例的修正與 Safari 回歸，Android 尚待同條件實測。

原生中文 marked text 與立即結束的 marked transaction 曾用於同一 fixture 的診斷，未採用於正式接合；該測試情境尚未校正，不能以這些試驗要求產品改動。真正網站、測試頁、模擬器與實機的證據分開記錄。

## 完整驗收項目 MOBILE-WEB-01：搜尋後續打與連續空白換字

這是往後手機完整驗收的固定項目，不是只驗證 helper 的字串差異。原始規格只維護於本節，iOS Simulator、TestFlight 與 Android AVD 完整計畫引用同一案例。外部 Google 網頁案例保留為手動計畫，不接進日常預設 CI；完整驗收時仍須實際執行，未執行或網站無法使用記為未完成。

### 前置條件與完整步驟

- 使用與待驗收產品相同來源的 App／extension 或 APK，記錄 commit、實際版本、OS／runtime、瀏覽器版本與網頁模式。
- 好打注音、標準鍵位、省略聲調開啟。Android 另外分別驗證虛擬鍵盤及實體雙排；雙排須關閉浮動候選窗。
- 每案開啟新的真正 Google 首頁；先完成搜尋，再從結果頁的網頁搜尋欄接續輸入。不可只預填整句、停留在首頁建議、或改用 Safari／Chrome 網址列代替。
- 下表的 `␠` 各代表一個空白；`座␠␠票價` 必須有兩個連續空白。單一空白是必要對照，不能替代雙空白主案例。

| 步驟 | 操作 | 必須成立的結果 |
|---|---|---|
| 1 | 輸入「高鐵南港␠自由」 | App 欄位已顯示完整中文；仍可在鍵盤組字。 |
| 2 | 確認組字，再執行搜尋 | 真正到達 Google 搜尋結果；查詢仍是「高鐵南港␠自由」，舊組字已結束。 |
| 3 | 點結果頁搜尋欄末尾，補打「座␠␠票價」，保持未確認 | App 是「高鐵南港␠自由座␠␠票價」；本輪可改尾段為座、空白、空白、票、價。 |
| 4 | 點本輪「座」開候選，選「作」 | App 是「高鐵南港␠自由作␠␠票價」；「自由」、兩個空白及「票價」完整，鍵盤與 App 相符。 |
| 5 | 再將「作」選回「座」 | App 回到「高鐵南港␠自由座␠␠票價」；不可少「由」或「自」。 |
| 6 | 再重複兩輪「座 → 作 → 座」 | 前文與尾段不累積刪字、不重複、不多空白；游標回到本輪尾端，仍可續打。 |
| 7 | 確認文字，再執行搜尋 | 確認不重送已有文字、不提早搜尋；下一次才搜尋一次，送出內容包含完整前文與尾段。網站送出後自行正規化空白的結果另記。 |

同流程以一個空白重跑。主案例的手機網頁與「要求桌面網站」分開驗證並記錄實際頁面模式；修正範圍若涵蓋一般好打模式，另關閉省略聲調做相鄰回歸。實機 iPhone／Pixel 與模擬器結果分列，不互相代替。

### 證據與目前涵蓋

每步保存欄位原始值、Unicode scalars、鍵盤組字、候選目標、選取／游標範圍（可取得時）、截圖與實際搜尋送出次數。原始空白種類須保留；判斷可見文字時可將 U+00A0 與 U+0020 對照，但空白數量必須完全相同，不能壓縮空白後宣稱通過。

| 平台／層級 | 現況 |
|---|---|
| iOS 26.5 Simulator，Safari 真正 Google，省略聲調開啟 | 修正前雙空白改回座會多刪「由」；修正後手機頁單／雙空白、桌面頁雙空白皆通過步驟 1–7。三輪換字、回句尾續打、退格、確認與再次搜尋均保留完整中文字；編輯期間原有 U+0020／U+00A0 後綴不重寫，網站搜尋後自行正規化的空白另列原始值。桌面模式以實際 Safari user agent 記錄核對。 |
| iOS 自動化入口 | `KeyKeySearchAutocomplete` 的 `testSafariGoogleCandidateChangeWithOneSpace`／`testSafariGoogleCandidateChangeWithTwoSpaces` 涵蓋步驟 1–7，另確認初始七字仍可編輯及換字後在句尾續打。Swift 接合測試驗證最小範圍、Unicode 字素、空白表示、首次上下文、候選長度與擠字所有權。 |
| Android Chrome，虛擬／實體雙排 | 本案例尚未實測；不能由一般 `InputConnection` 或其他瀏覽器案例通過推定無此問題。 |
| iPhone 16 Plus／Pixel 11 實機 | iPhone 已有使用者回報；修正後須以最終來源重新驗證。Pixel 尚無本案例的通過或失敗證據。 |

兩個現有 iOS 案例須分別用 `-only-testing` 執行；每案之前先以 `xcrun simctl openurl SIMULATOR_UUID "https://www.google.com/?hl=zh-TW"` 開啟新的 Google 首頁。沿用已搜尋同一查詢的頁面可能未重新載入結果，不能當成搜尋送出前置條件已成立。

## iOS 連續空白換字的實作與驗收

iOS 已採用最小變動範圍；Android 尚未修改，也尚無本案例的同條件實測結果。範圍限 frontend 的宿主替換交易，中文即時顯示、鍵盤內暫時注音、組字邊界及兩階段 Enter 維持原有契約。

### 編輯範圍與空白

`TouchSmartHostTextState` 以共同前綴與共同後綴產生刪除字數、插入文字及保留後綴。「座␠␠票價 → 作␠␠票價」只替換座／作，兩個空白與票價維持原有宿主文字；已搜尋及已擠出的前文不在替換範圍內。

controller 使用公開 `adjustTextPosition(byCharacterOffset:)` 移到變動範圍末端，刪／插變動文字後回本輪句尾。游標 offset 取自當下宿主實際保留後綴的 UTF-16 長度，字串差異以 Swift Character 分界；單元驗證包含補充平面漢字、Emoji／ZWJ 與組合字素。Safari 回歸實際核對中文及單／雙空白的游標返回與續打。[Apple API](https://developer.apple.com/documentation/uikit/uitextdocumentproxy/adjusttextposition(bycharacteroffset:))

U+0020 與 U+00A0 只在已核對的尾段內視為空白表示差異，保留原始字元與空白數量；已送出前文、欄位後文與選取的變動仍屬外部變更。

### 宿主核對與所有權

先在複本產生新尾段，操作前核對可刪範圍，操作後比對文件身分及預期上下文，吻合才接受新狀態。首次上下文尚未提供時，只有未刪改舊文字的純插入可依新取得的實際尾段建立所有權；無法核對則停止本地組字與後續舊尾段替換，保留宿主目前文字。

iOS proxy 沒有每次操作的成功 Boolean，此核對依公開 proxy 實際提供的上下文。先前人工直接替換欄位的 fixture 尚未核對組字結束的前提，按上節歸類為測試頁待校正；不將其失敗當成已確認產品缺陷，也不由本次 Google 雙空白通過推定所有外部換字情境均已驗收。

### Android 後續驗證

Android 現行以一次 `deleteSurroundingText(count, 0)` 指定 Java UTF-16 code unit 範圍，與 iOS 的多次刪除鍵路徑不同。[Android API](https://developer.android.com/reference/android/view/inputmethod/InputConnection#deleteSurroundingText(int,%20int))

下一步用隔離 API 35 AVD 的 Chrome 跑完整 `MOBILE-WEB-01`，分手機／桌面網站、虛擬／實體雙排，另核對是否因空白表示不同而清空組字或令選字失效。原生 EditText、可控網頁、實際 Chrome 與記憶體 IC 證據分開；只有真正 Google 流程通過才可記該項完成。若通過保留現有流程並加入回歸；若失敗依 Android 宿主證據規劃 FE 修正。

修正後 iPhone 16 Plus／Pixel 11 的實機驗收仍須各自記錄，安裝成功不等於已完成實機輸入驗收。外部網站不可用、來源不符或步驟未完成，都不能記為通過。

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
