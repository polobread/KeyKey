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

Google 搜尋的連續空白誤刪已列為下方完整驗收項目 `MOBILE-WEB-01`；iOS 已重現，Android 尚待同條件實測。

原生中文 marked text 與立即結束的 marked transaction 試驗也未通過同一案例，未採用於正式接合。中文即時同步解決文字只存在鍵盤的前提，但不能宣稱 Safari 的無回呼直接換字已修復。實際瀏覽器與手機證據須獨立記錄。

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
| iOS 26.5 Simulator，Safari 真正 Google 手機頁，省略聲調開啟 | 已完成步驟 1–5 的重現：一個空白通過；兩個空白第一次改作保留全文，改回座後「由」被多刪，鍵盤仍保留五格尾段。第二個空白曾以 U+00A0 回報，換字後變為兩個 U+0020。單次刪除的內部原因尚未證實。 |
| iOS 自動化入口 | `KeyKeySearchAutocomplete` 的 `testSafariGoogleCandidateChangeWithOneSpace`／`testSafariGoogleCandidateChangeWithTwoSpaces` 已涵蓋步驟 1–5；修正時補齊步驟 6–7、桌面網站及失敗／中斷情境。目前雙空白仍為失敗回歸。 |
| Android Chrome，虛擬／實體雙排 | 本案例尚未實測；不能由一般 `InputConnection` 或其他瀏覽器案例通過推定無此問題。 |
| iPhone 16 Plus／Pixel 11 實機 | iPhone 已有使用者回報；修正後須以最終來源重新驗證。Pixel 尚無本案例的通過或失敗證據。 |

兩個現有 iOS 案例須分別用 `-only-testing` 執行；每案之前先以 `xcrun simctl openurl SIMULATOR_UUID "https://www.google.com/?hl=zh-TW"` 開啟新的 Google 首頁。沿用已搜尋同一查詢的頁面可能未重新載入結果，不能當成搜尋送出前置條件已成立。

## 連續空白換字的修正規劃

狀態：規劃中；本節不是已交付修正。範圍限手機 frontend 的宿主替換交易，維持既有中文即時顯示、鍵盤內暫時注音、組字邊界及兩階段 Enter。

### 1. 先釐清實際刪除與平台差異

- 以 `MOBILE-WEB-01` 保存 iOS 每次移動、刪除、插入前後的 proxy 上下文，並用可控 Safari 網頁記錄 DOM／input 事件，對照真正 Google。分清字串差異規劃、空白種類轉換及宿主實際處理，不能先把 U+00A0 視為唯一根因。
- Android 先用隔離 API 35 AVD 的 Chrome 執行同一完整流程，手機／桌面網站、虛擬／雙排分列。若需要定位，再以原生 EditText、可控網頁及實際 Chrome 的 `InputConnection` 對照；記憶體中的 `BaseInputConnection` 不能取代真正瀏覽器驗收。
- 目前 iOS `applyTouchSmart()` 以 Swift 字元數連續呼叫 `deleteBackward()`；Android `deleteOwnSurroundingText()` 用一次 `deleteSurroundingText(count, 0)`，長度依 Java UTF-16 code unit。兩者不能共用「一次刪除鍵等於一個預期字元」的假設。[Android API](https://developer.android.com/reference/android/view/inputmethod/InputConnection#deleteSurroundingText(int,%20int))
- Android 的宿主空白若與本地尾段不同，也可能造成改字失效或組字清除；完整案例同時檢查這些結果，不能只看有沒有多刪。此為程式碼導出的待驗證風險，不是已重現的 Android 缺陷。

### 2. 優先驗證只替換變動範圍

目前從第一個差異一路刪到句尾；例如「座␠␠票價 → 作␠␠票價」會重寫整個五字元尾段。候選方案改用共同前綴與共同後綴，形成「舊範圍、插入文字、保留後綴」的編輯計畫；本案例只替換座／作，兩個空白及票價維持原有宿主文字。

- 先以 iOS 公開 `adjustTextPosition(byCharacterOffset:)` 做宿主可行性驗證：移到變動範圍末端，只刪／插變動字，再回本輪句尾。[Apple API](https://developer.apple.com/documentation/uikit/uitextdocumentproxy/adjusttextposition(bycharacteroffset:))
- 驗證游標操作的單位、順序與 Safari 回報，不先假定 Swift 字元數等同 UIKit offset。涵蓋一般中文、補充平面漢字、Emoji／ZWJ、U+0020 與 U+00A0，不能拆開字素或代理對。
- 移動前核對目前仍擁有的尾段、欄位與選取；需要跨非同步回報時採分階段交易，取得預期位置證據後才刪改。若無法確認位置，先結束舊尾段的替換權並保留宿主文字。可行性未通過時保留原產品與失敗證據，再評估方案，不把未驗證游標移動當成修復。
- 任何編輯都以本輪尾段為邊界，已搜尋／已擠出的前文維持固定；選字後回句尾，保留續打能力。

### 3. 宿主狀態接受後才更新本地所有權

將編輯計畫與已接受狀態分開：待送操作持有原尾段及目標尾段，宿主結果確認前不先把新字串當成已寫成功。移動、文字或文件狀態不符時停止舊交易，清楚釋放所有權；不在未知位置補字。檢查延遲／重複回呼、改字中切欄位或切 App、候選取消、部分操作失敗，以及再次 Enter／收鍵盤的行為。

空白種類對照只在已核對範圍內處理，保留原始文字及長度；不對整個文件全域正規化，以免把宿主修改錯認成相同內容。

### 4. 採用與驗收順序

1. 先補 Android Chrome 的完整案例基線，與既有 iOS 證據並列，確定哪些 FE 需要修正。
2. iOS 公開 API 可行性驗證，確認替換單字時兩個空白與後文實際未被刪除／重送。
3. Swift 編輯計畫與宿主交易測試，再跑真正 Safari／Google 的完整 `MOBILE-WEB-01`。既有網站直接換字案例另外維持驗收，不由本案例通過推定一併修復。
4. Android 基線若通過，保留現有產品流程並加入回歸項目；若失敗，依其宿主證據規劃 FE 修正，不直接套用 iOS 的刪除鍵處理。
5. 受影響 FE 的帶聲調／省略聲調、候選、退格、擠字、生命週期與兩階段 Enter 精準回歸。
6. 同一最終來源安裝至 iPhone 16 Plus／Pixel 11 做實機驗收；完整發布測試須包含本案例。外部網站不可用、來源不符或步驟未完成，都不能記為通過。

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
