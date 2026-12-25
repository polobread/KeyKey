# 琦琦輸入法 Windows TSF frontend

Windows 1.5.7 固定使用 Guanyinma Rust 單核心，四種輸入法直接啟用，不提供核心選擇、舊引擎或失敗回退。Rust 接合、使用者資料、建置依賴及少量冒煙入口見 [Windows Guanyinma 接合](../../../docs/GUANYINMA_WINDOWS_ADAPTER.md)。正式版本及發布狀態另依下文與安裝指南。

Windows ARM64 採獨立 EXE／ZIP、原生 ARM64 管理程式與 ARM64X TSF 入口；建置、CI、簽章 profile 及原生驗收界線見 [ARM64 開發與驗收](../../../docs/WINDOWS_ARM64_TSF.md)。既有 x64／x86 預設入口保留；ARM64 尚待原生 runner、實際宿主與安裝驗收，不代表已有正式下載。

倉頡新增可選的「即時候選」與「未打完也能選字」，兩項預設關閉；設定與分層驗證見 [桌面倉頡試用說明](../../../docs/DESKTOP_CANGJIE_PREFIX_TRIAL.md)。

倉頡與簡易的即時候選、錯碼清除及倉頡前綴候選，透過各自獨立的 TSF 全域 compartment 同步至 Windows 搜尋列等受限宿主。設定程式套用及桌面宿主讀取時發布開關；受限宿主只接收並合併至自己的設定檔，再由既有組字送出邊界套用。尚無已發布設定時保留本地值，不回寫隔離預設值；自訂詞與學習不透過此機制共享。

「注音 → 注音輸入法」提供「Esc 關閉候選窗時攔截至放開（實驗）」，預設關閉。適用傳統與好打注音的一般候選窗及送字後的關聯字視窗。開啟後，Esc 按下即關窗，同一次按鍵的重複按下與放開由 TSF 攔截。放手後再次按 Esc 時，依當時的組字狀態處理。`ConsumeCandidateEscapeUntilRelease` 透過 v7 執行階段偏好快照同步，讀取 v1～v6 時採關閉。

同類設定亦涵蓋注音配置／選字鍵／組字長度／省略聲調／空白與 Esc、候選外觀、快捷鍵與提示聲、輸入法顯示、表格字集／滿碼送出／排序開關及關聯詞來源選擇。同步採固定允許清單與有長度上限的版本化快照，以整數 compartment 傳遞；只在完整版本到達後套用，未變更時重用快照。寫入失敗或不完整資料保留原值、後續輸入重試，不放寬個人檔案權限。自訂詞、學習內容、診斷期限及更新器偏好不在此輸入設定通道內。

設定頁「好打注音進階設定 → 省略聲調」預設關閉。開啟後，使用標準注音可連打
`sucl` 組成「你好」，按 Enter 送出或按 ↓ 開啟候選，原本聲調鍵仍可使用。

自動更新沿用設定程式：啟動至少 10 分鐘後、且距上次嘗試已滿 7 天才檢查；未到期直接排至每週期限，不逐分鐘輪詢。手動檢查仍可立即執行。

「一般 → 鍵盤與輸入法」的「中文模式忽略 Caps Lock（微軟新舊注音）」在 Windows
預設開啟，既有設定檔未指定時也採用此預設。四種中文輸入法忽略 Caps Lock 的
鎖定狀態，英文模式保留大小寫功能；關閉選項恢復原有中文模式行為。設定鍵為
`IgnoreCapsLockInChinese`，透過執行階段偏好同步至受限宿主。此功能僅在 Windows
轉接層實作；若日後擴充至其他平台，該平台預設須為關閉。

其下的「Shift 輸出英文時依 Caps Lock 燈號切換大小寫」預設關閉，適用四種中文輸入法。
啟用且忽略 Caps Lock 時，Shift＋英文字母依燈號輸出：燈亮為大寫、燈滅為小寫；
未按 Shift 仍輸入中文，英文模式及 Ctrl／Alt 快捷鍵沿用原行為。上層關閉時停用此項並保留選擇。
設定鍵為 `ShiftFollowsCapsLock`；啟用時優先於好打注音既有的 Shift 固定大寫設定，關閉後沿用原設定。
原生回歸為 `KeyKeyCapsLockModes`，設定回歸為 `KeyKeyCapsLockSettingsControls`（或 `-- --caps-lock`）。

「一般 → 候選字視窗」的「候選視窗主題」預設跟隨 Windows，也可指定淺色或深色；
設定鍵 `CandidateWindowTheme` 為 `system`／`light`／`dark`。四種輸入法的直排與橫排候選窗
依主題使用整套背景、文字及反白配色，保留原有紫／綠／黃／紅色系選擇；高對比模式優先使用系統色。
切換主題會更新已開啟的候選窗，不改尺寸、格數、位置或操作。設定頁下拉選單承接 WPF Fluent 主題，
確保淺色與深色的彈出清單文字可讀。原生回歸為 `KeyKeyCandidateThemes`，包含 100／150／200% 繪圖；
設定回歸為 `KeyKeyAppearanceSettingsControls`（或 `-- --appearance`），使用隔離 WPF 視窗驗證明暗對比、
縮放與套用／重開。需原生畫面檢視時可設定 `KEYKEY_TEST_APPEARANCE_REVIEW_SECONDS`（1～60），
每個主題顯示測試視窗至指定秒數；不更動 Windows 系統主題或使用者設定。

上述兩個新設定透過 Windows 1.5.6 的 v6 執行階段偏好快照同步至受限宿主。正式版 1.5.3 使用 v5；
讀取 v1～v5 時，Shift 大小寫選項預設關閉，候選視窗主題預設跟隨 Windows。

「一般 → 快捷鍵與提示聲」提供「單按 Shift 切換中英文」（預設開啟）與「Shift最長按住時間」。
時間提供 0.3 秒（預設）、0.5 秒、1 秒、5 秒及不限；在上限內放開同側 Shift 才切換，
不限時則不檢查按住上限。搭配其他按鍵、左右 Shift 混用、失焦或切換 context 都會取消手勢。
時間是按住上限，不是延遲；設定從下一次新手勢開始使用。關閉時停用選單並保留原選擇，
Ctrl+Space、已啟用的 Ctrl+反斜線及工作列選單仍可切換中英文。
設定鍵為 `ToggleInputModeWithShift` 與 `ShiftToggleTimeoutMilliseconds`，時間使用字串
`300`／`500`／`1000`／`5000`／`unlimited`，缺少或無效時間採 0.3 秒。
兩項透過 v6 執行階段偏好同步至受限宿主；v1～v5 快照沿用啟用及 0.3 秒預設。

Shift 的局部回歸使用 `KeyKeyShiftToggleBehavior`、`KeyKeyFrontendPreferences`、
`KeyKeySharedInputMethodProcesses`／`KeyKeySharedInputMethodAppContainer` 與
`KeyKeyShiftToggleSettingsControls`。WPF 亦可沿用下方命令加 `-- --shift-toggle`，只測
五個時間選項、套用／重開、停用保留及未儲存變更提醒。原生宿主另驗證 Shift＋字母、
方向鍵、Space、滑鼠選取及組字／候選中的切換，不以隔離測試代替實際 TSF 宿主。

## Windows 日常開發型態與測試

Windows 產品版號只在 `CMakeLists.txt` 宣告；兩個封裝入口與發布 workflow 共用
`Packaging/Get-ProductVersion.ps1`，設定／部署組件透過 `WindowsProductVersion.props`
讀取同一來源，設定頁尾與關於頁再顯示組件版號。升版不需另改封裝預設值或 XAML。

每次先依實際變更選類型，再建置與測試。以下是驗證入口，不是每次都執行的清單；
同一類仍只選本次受影響功能。跨類型取所需項目的聯集，已通過的項目不重複跑。

| 類型 | 變更範圍 | 日常驗證 |
|---|---|---|
| `tsf` | `TextService`、引擎 adapter、候選、符號、工作列與原生生命週期 | 建置修改的原生 target，用 `ctest -R` 選對應案例；宿主行為修改再驗證相關 Windows 文字宿主 |
| `settings` | WPF 介面、設定讀寫、自訂詞、設定 backend | 儲存邏輯跑 `SettingsModern.Tests`；介面／草稿行為跑 `SettingsModern.UiTests`，可使用同架構既有 backend；純 XAML 外觀做必要建置與畫面檢查 |
| `deployment` | `Deployment/`、註冊、安裝／移除與舊版遷移 | `Deployment.Tests`；原生註冊／跨架構橋接改動才補相應隔離原生案例，實際安裝驗收另在明確授權後進行 |
| `updater` | `update/`、`DesktopUpdater.cs`、`WinSparkleBackend.cs` | feed 資訊只檢查 XML／網址；發布簽章工具跑 `update/test_metadata.py`；回呼與狀態跑 updater managed 回歸；SDK、P/Invoke、下載／簽章行為才加 `--native` |
| `package` | CMake／csproj、`Package-*.ps1`、NSIS、Windows CI | 腳本／路徑／target 檢查及受影響 target 建置；封裝內容變更才產生對應架構套件並驗證 manifest、PE、DB 與授權內容；只有更動共用 release-assets 工具才跑其測試 |
| `docs` | README、政策、交接與開發說明 | `git diff --check`、相關路徑／連結檢查；不編譯、不跑功能測試 |

日常預設目前開發架構（通常 x64）。修改 bitness、ABI、P/Invoke、SDK、平台條件或
架構封裝時，才擴充到 x86。同一功能經相關測試通過後，只在有新的相關修改、失敗或
未解疑慮時重跑。目錄搬移檢查引用與必要建置即可，不重跑原生功能及安裝流程。
共用引擎與模型變更仍依根目錄 AGENTS 的跨平台／模型規則驗證。

已安裝的 Windows x64 四法另通過記事本／Word 局部真實宿主冒煙，好打注音亦完成使用者手打
19 字全文核對。其餘三法以自動送鍵驗證；輸入來源、設定、手打中途證據的限制及未涵蓋項目見
[Windows 桌面宿主驗收](../../../docs/WINDOWS_DESKTOP_HOST_ACCEPTANCE.md)。

下面命令從此目錄執行；建置目錄以本機實際 preset 為準，範例使用既有 x64 Ninja。
原生 CMake／CTest 命令使用已載入 MSVC、CMake 與 Ninja 的 Developer PowerShell。
選定測試 executable target 與 CTest 名稱是兩件事。例如只修 TSF 送字：

```powershell
cmake --build out/build/x64-ninja --target KeyKeyTsfOutputBehaviorTest
ctest --test-dir out/build/x64-ninja -C Release --output-on-failure --no-tests=error `
  -R '^KeyKeyTsfOutputCommitBehavior$'
```

其他常見 TSF 範圍：候選選鍵選 `KeyKeyCandidateKeyStateMachine`、符號表選
`KeyKeySymbolPanelResourcesAndFocus`、popup 生命週期選 `KeyKeyPopupLifecycle`、
DLL 卸載選 `KeyKeyModuleLifetime`、工作列模式選 `KeyKeyTsfSystemTrayModes`。
符號表跨 App 浮動與送字另選 `KeyKeySymbolPaletteRouting`，需要可取得前景焦點的互動桌面；
受限宿主入口查找與訊息傳送選 `KeyKeySymbolTargetAppContainer`，使用暫時的隔離 AppContainer。
跨架構與實機驗收界線見[符號表浮動與送字](../../../docs/WINDOWS_SYMBOL_PALETTE.md)。
只在變更真的影響另一功能時才一起選它，不因修改 `TextService.cpp` 就全部執行。

設定儲存與設定 UI 是分開的入口，依修改內容選其一或兩者：

```powershell
dotnet run --project SettingsModern.Tests/SettingsModern.Tests.csproj --configuration Release
# 只在介面／草稿流程受影響時；需要既有同架構 SettingsBackend 與 Databases/KeyKey.db
dotnet run --project SettingsModern.UiTests/SettingsModern.UiTests.csproj --configuration Release `
  -r win-x64 --self-contained -p:KeyKeyRuntimeDirectory="$PWD/out/build/x64-ninja"
```

部署邏輯、自動更新狀態、更新發布工具也分別選用：

```powershell
# deployment
dotnet run --project Deployment.Tests/Deployment.Tests.csproj --configuration Release
# updater：客戶端狀態／回呼，預設不載入原生 SDK、不連線
dotnet run --project DesktopUpdater.Tests/DesktopUpdater.Tests.csproj --configuration Release
# updater：只在修改發布簽章／manifest 工具時，需要 OpenSSL 3；金鑰是暫存測試金鑰
$env:KEYKEY_TEST_OPENSSL = Join-Path $env:ProgramFiles 'Git/usr/bin/openssl.exe'
Push-Location ../../../update
try { python -m unittest -v test_channels test_metadata }
finally { Pop-Location }
```

只修改更新頁與草稿保護時，可在上述 WPF 命令最後加 `-- --updater`，只執行更新頁
相關回歸。重新安裝下載頁的版本／架構選擇與非同步生命週期在 updater managed 測試內，
不載入原生 WinSparkle、不連線或開啟瀏覽器。

選字鍵下拉選單與組字長度滑桿可加 `-- --phonetic-controls`，只驗證三組選字鍵、10–20
音節整數長度、未儲存保護，以及舊自訂值回復數字選字鍵的套用／重開流程。

Actions 與本機共用 Build-WindowsRelease.ps1 建置、測試與驗證 unsigned 封裝；
正式待簽 artifact 由成功的官方 CI run 產生。本機 Release-Windows.ps1 只驗證來源、簽署及重包 EXE／ZIP，再人工驗收與核准發布。
封裝／簽章工具的局部回歸見 Packaging/Test-Signing.ps1。

`Windows Build and Unsigned Inputs` 的 PR／master 自動建置只追蹤 Windows 程式、
建置設定、實際使用的共用引擎／執行資源與詞庫；路徑清單見
[workflow](../../../.github/workflows/package-windows.yml)，以平台與共用模組目錄分組。
`update/`、平台目錄外的發布／公告工具、
文件與授權說明不觸發這項完整建置；更新與發布工具使用各自的局部檢查。
Windows frontend 內的更新客戶端仍屬程式變更。可透過 `workflow_dispatch` 手動建置。

完整 TSF／NSIS、UAC、舊版升級、資料保留與 signed 憑證驗收屬發布工作，不能把
上述局部開發驗證當成已發布或已安裝的證據。

Windows **1.5.1** 提供進階設定、讀音輔助、符號表與簡體輸出。
共用好打注音模型為 1.5.3。1.5.1 的資料升級、完整矩陣及簽章交付條件見 [六平台發布準備](../../../docs/CROSS_PLATFORM_V1_5_1_RELEASE.md)。歷史實作與驗證記錄見
[Windows v1.3.2 功能驗證](../../../docs/WINDOWS_V1_3_2_FEATURE_VALIDATION.md)。

2026-10-10：依官方 TSF 契約修正模式通知、候選／符號 owner、UI 執行緒失焦、
禁用／唯讀 context 與 light dismiss 事件。宿主通知採用非同步處理，不寫回通知來源；
OPENCLOSE 與 NATIVE 的另一個欄位於通知結束後才協調。暫時失去 UI 執行緒焦點只隱藏
候選並撤銷舊定位／符號送字回呼，保留原組字及浮動符號表；重新取得焦點須符合當前 context 才還原候選。
修正只在 Windows TSF adapter，沒有修改 macOS、共用引擎或正式模型。
後續補上輸入法發布失敗回滾：原引擎與有效方法在 TSF／共用狀態寫入成功後才更換。
模式通知因換欄位或 session 取消時，於通知外重新讀取宿主最新模式；第一個按鍵前也會同步，
不採用已取消的舊快照。讀取失敗留待下一次焦點／輸入重試，停用時不再寫回模式。
TSF 模式部分寫入／回滾失敗也保留恢復目標：先延後嘗試一次，持續被拒絕時只在後續
焦點／輸入重試，不反覆送訊息。恢復略過已一致的欄位，保留其他轉換旗標；宿主新通知
取代舊恢復目標。未設定的欄位恢復為保留的邏輯模式，不清除預定義 compartment；
異常資料型態不覆寫。系統持續拒絕期間仍可能不一致，解除拒絕後由下一次活動恢復。
研究、實作範圍與實機待驗收項目見
[各 App 狀態與 TSF 用法](../../../docs/WINDOWS_TSF_APP_STATE_REVIEW.md)。

2026-10-10 記憶體安全修正：`DllCanUnloadNow` 在 loader lock 外清理三個候選／符號
視窗類別與引擎 runtime；服務成員析構完成前保留 COM 物件計數，仍有視窗、引擎 session
或有序輸入時拒絕卸載。類別與 runtime 可在清理後重新建立，DLL 重載不再留下舊 runtime。
`RangeText` 在 append 前檢查宿主回傳字元數與 65,536 字元總量上限，異常值不寫回組字。
回歸入口為 `KeyKeyModuleLifetime` 與 `KeyKeyTsfOutputCommitBehavior`；前者使用測試專用
DLL，不註冊 TIP。MSVC ASan 建置停用 DLL 卸載測試，仍驗證同一模組內的 runtime 清理。
證據與實機驗收界線見 [記憶體安全檢查](../../../docs/WINDOWS_TSF_MEMORY_SAFETY_REVIEW.md)。

「一般」新增「啟動時預設輸入模式」中文／英文，預設為中文。設定在輸入法服務下次
啟用時生效；中文沿用目前選擇的好打注音、傳統注音、倉頡或簡易，Shift 仍可切換。
切換輸入欄位不會強制還原啟動偏好。設定另以獨立 TSF compartment 提供給受限宿主；
若該宿主尚未取得桌面發布的偏好，沿用其本地設定（未設定時為中文）。

Num Lock 開啟時，右側數字鍵盤的數字與小數點直接輸入；加減乘除也直接輸入。
有組字時先送出目前顯示的文字（包含未完成注音），再插入數字或運算符並關閉候選窗。
主鍵盤數字列保留注音及選字功能，Num Lock 關閉時的導覽鍵維持原行為。
此處只修改 Windows adapter，未改動其他平台共用的注音核心。

2026-10-05：以上三項修正以 MSVC/Ninja 完成 x64、x86 建置，選定回歸分別
13/13、12/12 通過，涵蓋數字鍵盤、既有注音／倉頡／簡易、Esc、候選狀態、
候選窗延遲版面、偏好讀取、四種輸入法的啟動模式及 x64 WPF 套用／重開。
啟動模式測試使用真實 TSF compartments 與隔離設定，直接呼叫服務啟動時的模式
初始化；不註冊 TIP，也不能代替完整 ActivateEx 或實際 Firefox 驗收。
TSF 共享狀態與 WPF 測試需一般使用者環境，受限命令沙箱會拒絕狀態寫入。

2026-10-06：同一 TSF 服務的按鍵、輸入法／中英文／全半形／輸出模式切換與符號插入，
依同一佇列執行。已接受的非同步按鍵先完成，再取得切換時的組字快照；成功送出原文字、
未完成注音或字根後才切換引擎及工作列狀態。內部設定刷新保留當前中英文模式，
焦點與按鍵查詢不會把尚未發布的顯式選擇改回舊設定。宿主拒絕建立組字時不先修改引擎；
宿主已接受但送字失敗的按鍵保留結果，下一次同欄位輸入先重試，不重跑原按鍵或重複插入。
TSF 取消未執行的 session 會撤銷其待處理狀態，過期或重複回呼不影響新作業。

失焦、欄位銷毀或尚無組字的待處理按鍵期間移動游標，會取消未執行的舊按鍵；不重播到
新欄位。舊欄位仍存在時只盡力結束原組字，無法保證已銷毀欄位可寫回。導覽鍵與快捷鍵
仍交宿主處理；隔離測試不能代替 Firefox、Office 或其他實際宿主驗收。Windows 引擎
固定每個服務已生效的方法，並在佇列邊界載入指定方法的設定；共用模組欄位未做完整設定
快照隔離，送字重試也不回滾已發生的候選／學習決策。

候選窗與符號表取消時一律退役 HWND；候選保留字型，符號表另保留 emoji 快取、分類與
拖曳位置。新的候選／符號表重新建立視窗與控制項，不再保留已取消的置頂 HWND，避免其他
宿主還原或畫面合成持續使用舊視窗。明確啟用本機診斷時，顯示、隱藏、重繪、位置與銷毀狀態寫入
`%TEMP%\KeyKeyTsf.log`，只記錄 HWND、旗標、候選數、符號分類索引、控制項數與矩形，不記錄輸入文字。
使用者白框截圖與 440×430 的隱藏符號表吻合，但最初觸發事件與合成狀態仍未確認；
不能由原生生命週期測試推定實機已修好。新增修正與驗證見
[額外記憶體及符號表修正](../../../docs/WINDOWS_TSF_ADDITIONAL_MEMORY_LEAK_FIX.md)；
符號分類 hover 消字也未確認相同原因。

本輪 x64／x86 各 27 項原生回歸全數通過，包括進階設定、表格輸入、候選狀態及 popup
生命週期。每架構先在沙箱通過 25 項，再以一般使用者權限重跑被檔案／HKCU 權限阻擋的
兩項隔離測試；沒有安裝或切換使用者輸入法。完整證據與限制見功能驗證文件。

「注音」頁可設定空白開候選、選字目標在游標前方或後方，以及選字按鍵。下拉選單只提供
與 macOS 相同的 `12345678`、`asdfghjk`、`asdfzxcv` 三組選項，不再接受自訂按鍵。
原有設定不屬於這三組時（包含留空），選回 `12345678`，按「套用」後儲存。
組字區長度使用整數滑桿調整，範圍為 10–20 音節，旁邊即時顯示目前音節數。無效設定不會先儲存其他欄位。
套用後，下一次輸入先保留並送出原組字，再啟用新設定；關閉未套用視窗不更改引擎。

「自訂詞」頁輸入詞語後按「取得讀音」，優先查本地正式詞庫的完整詞讀音，
再提供逐字下拉選單供修改。多音字須按語境確認；沒有讀音的位置會標出並須手動補齊。
手動逗號分隔讀音仍可使用，編輯既有詞語不會自動覆蓋讀音。最多 64 個 Unicode 字元、
每字及完整詞最多 32 個讀音選項，不展開所有組合；查詢不修改正式詞庫。

工作列輸入法選單依序排列「半形／全形 → 簡體中文輸出 → 分隔線 → 符號表… → 輸入法設定…」。
也可按 `Ctrl+Alt+,`（使用左 Alt）開啟同一符號表，四種輸入法僅在中文模式觸發；
「一般 → 快捷鍵與提示聲」的「使用 Ctrl + Alt + , 開啟符號表（僅中文模式）」預設開啟。
關閉或切換英文模式時解除 TSF 保留鍵註冊並放行此按鍵；設定套用後回到輸入欄位即採用，
重新開啟或回到中文模式時恢復註冊。右 Alt／AltGr 不觸發；一般按鍵路徑使用同一入口，
重複觸發只保留已開啟的面板。關閉快捷鍵仍可從工作列開啟符號表；`Ctrl+,` 的既有標點輸入保持不變。
選取符號後保持置頂與開啟，可連續點選；按 × 或前景琦琦收到 Esc 才關閉。
未選中可輸入文字的區域時停用符號按鈕並提示「請先點選可輸入文字的區域」，
點回可寫欄位後自動恢復，分類、捲動和關閉仍可操作。
「符號表…」提供原有 17 個分類、807 個符號與完整顏文字，保留手機版 90 個 emoji 的
順序並加入 110 個 Windows 專用補充，共 18 個分類、1,007 項。Emoji 共 200 個，
同一分類全部列出，以右側捲軸或滑鼠滾輪瀏覽，不再分頁。
捲軸以獨立原生控制項持續顯示完整滑塊及箭頭，使用系統色彩；不套用宿主的細線 overlay
主題，滑塊位置與內容及滾輪同步。捲軸沒有 Tab stop，滑鼠操作仍保留輸入欄位焦點。
分類使用下拉選單；符號與 Emoji 使用最多十欄的格狀按鈕，顏文字以整列顯示。
字型、Emoji、格子及視窗尺寸共用「一般 → 選字窗 → 大小」設定；「跟隨 Windows」
沿用所在螢幕的縮放比例。縮放及工作區較小時會重新排列欄數，所有項目仍可捲動選取。
Emoji 使用 Direct2D／DirectWrite 的 Segoe UI Emoji 彩色字型，圖案依作業系統字型版本；
高對比模式或彩色渲染不可用時回退 GDI 單色，不下載圖片或改動手機資料。
彩色 Emoji 只繪製可見項目，最多快取 256 張圖；捲動重用控制項，重開重用字型與適用的繪圖快取，
縮放或主題改變時清除不適用的繪圖快取。首次開啟仍需初始化系統彩色字型。
視窗從滑鼠所在螢幕的工作區右側開啟，可由標題列拖曳；位置只在同一輸入服務生命週期內
記住，不跨 App 或重新啟動保存，重開及 DPI 變更時會限制於可用工作區。
以滑鼠選取後送入原輸入欄位並關閉。面板開啟時保留組字；選取時先送出原組字，再插入符號。
Esc、關閉或切換輸入欄位只關閉面板；符號保留原全半形格式，避免全形模式破壞顏文字。

「簡體中文輸出」可在工作列選單或一般設定切換，四種輸入法與關聯詞皆適用。
組字與候選維持繁體，自訂詞及選字學習保存繁體；只在送出文字時使用既有繁簡字表。
切換時以舊設定完成目前組字，後續輸入採新設定。符號中的漢字也使用同一輸出策略，
英文、數字、標點、emoji 與無對照字維持原樣。各文字宿主透過 TSF 全域 compartment
同步狀態；受限宿主採用隔離的本地設定，桌面宿主會保存其最新全域選項。

Windows 1.3.1 的兩種安裝流程稽核、舊版遷移設計與待驗收矩陣見
[Windows 安裝與舊版遷移規劃](../../../docs/WINDOWS_INSTALLATION_1_3_1_PLAN.md)。
共用安裝核心、兩種入口與文件已依規劃修改；歷代實際安裝包的 VM 升級／移除驗收仍待完成。

Windows 1.5.1 的安裝與日常操作見 [Windows 安裝與使用指南](../../../WINDOWS_INSTALL.md)；本頁記錄實作、建置與部署細節。

The standard `GUID_LBI_INPUTMODE` item exposes a menu style (without a split-button arrow):
Windows can invoke `InitMenu`/`OnMenuSelect` to switch all four methods even when
an immersive host cannot use the desktop popup. `KeyKeyTsfSystemTrayTest` checks
the item through the native TSF language-bar manager and verifies its mode menu.
Chinese/English mode synchronizes both open/close and the conversion compartment's
`NATIVE` bit, retaining width and the other conversion flags.
If a restricted Search/Store process cannot access Roaming preferences, the
frontend and engine share that process's sandboxed Temp profile. Preferences and
learning data remain private; no file permissions are expanded. The current input
method is shared through a TSF global compartment, read at activation, focus, menu,
and key dispatch. A stale profile cannot overwrite that choice on activation.
Desktop settings changes and explicit menu selections publish a new choice.
`KeyKeySharedInputMethodTest` uses a random compartment GUID and separate processes
and profiles to verify all four modes, actual composition, and reverse propagation.
Pass the other architecture's executable as its argument to test x64/x86 sharing.
`--container` creates a temporary AppContainer, gives only that SID read/execute
access to disposable executable/database copies, and runs all four child cases
with private writable profiles. The AppContainer registration is removed afterward.
Run this test in the normal user session: a restricted command sandbox cannot
write the session-wide TSF compartment and reports `E_FAIL`.
Local verification passed 15 x64 and 14 x86 tests, plus both directions of
x64/x86 mode sharing. On 2026-10-01, the user confirmed that the installed
Windows Search mode switching and menu fixes work. This is separate from
the automated AppContainer tests and from release/upgrade validation.

This directory contains the Windows 10 and 11 Text Services Framework (TSF)
frontend. It is separate from `Windows-IMM`, so the existing macOS IMK target
and its Xcode project remain unchanged.

## Current milestone

- Smart Mandarin (好打注音) sentence composition and the existing Traditional
  Mandarin mode through the OpenVanilla and PlainVanilla core
- Cangjie (倉頡) and Simplex (簡易) through the shared `OVIMGeneric` engine and
  canonical database, with Windows-specific settings and short learning transactions
- per-user phrases, candidate overrides, and contextual learning stored in
  `%APPDATA%\chichi77 KeyKey\SmartMandarinUserData.db`
- TSF composition, caret placement, commit, and candidate-window flow
- Immersive TSF registration for modern Windows text hosts such as Start/Search
- Taskbar language-bar indicators for Chinese/English (`ㄅ`/`倉`/`簡`/`英`) and
  half-/full-width (`半`/`全`) modes, with a menu section for direct Smart or
  Traditional Mandarin, Cangjie or Simplex selection
- `ITfFnConfigure` keyboard-options entry and a standalone five-page Fluent WPF
  settings app that follows the Windows light/dark preference; its native backend
  retains the existing user phrase and learning-data behavior
- vertical or horizontal candidate windows with independent Windows-style
  scaling choices and purple, green, yellow, or red highlighting; optional
  typing-error sound and `Ctrl+\` mode switching
- Standard, ETen, ETen 26, Hsu, and Hanyu Pinyin Bopomofo layouts, plus a
  switch between Big-5-only candidates and the full CNS11643 character set
- One selectable Traditional Chinese profile (`zh-TW`), disabled by default.
  All regions share this entry; users add it themselves in Settings. Upgrades
  retire both old Hong Kong/Macao definitions. Users of those old entries must
  select the shared entry in Settings; personal preferences and data are retained.
- x86 and x64 builds completed for 1.3.0; a Notepad Bopomofo smoke test passed,
  with broader application testing pending

New profiles start in Smart Mandarin. Existing profiles retain their selected
mode. The settings app's General page controls which input methods appear in
the taskbar menu; the Bopomofo page keeps layout and character-set options.
The reset-learning button removes Smart Mandarin learned bigrams and
candidate overrides while preserving user phrases and table candidate ordering.
The old IMM32 loader and Windows preference panels supply behavioral references
for Cangjie and Simplex. The old IMM32 loader is retained as historical
reference and is not linked into this DLL.

### Cangjie and Simplex

Windows includes Cangjie and Simplex. Older installed DLLs must be upgraded
to use the features in the current release.
Cangjie retains up to five radicals and queries with Space/Enter; Simplex queries
at two radicals. Number keys select candidates, Page Up/Down page, Backspace
edits radicals and Esc cancels. Cangjie supports `?` and `*` wildcard lookup.
The table settings page controls live lookup, clear-on-error and Big-5 filtering;
Cangjie also offers full-code querying, punctuation overrides and dynamic ordering.
Live lookup and clear-on-error are mutually exclusive. Dynamic ordering defaults
off, as in the old Windows preference application. Each input method uses its own
`Generic-*-cin-DynamicCandidateOrder.sqlite3` file. Learned candidates remain
subject to the current character-set restriction. Busy or unwritable learning
storage does not block text input.

The current `com.polobread` preference files take precedence over the earlier
`org.openvanilla.chichi77-keykey.windows` files. Migration now includes both table
modules and preserves the old files. The old Simplex `ComposeWhenTyping` alias
is accepted until `ComposeWhenTypingMigrated=true` records a modern setting.
Raw Yahoo IMM/MSI installation state and its different profile directory are not
automatically imported. Mode changes preserve visible text (including unfinished
radicals) before new input starts in the selected mode.

Local verification uses `KeyKeyTableInputTest` for basic input, paging, live
lookup, Windows-translated Backspace/Enter/Esc events, legacy settings, Unicode, settings reload, mode changes, and an independent
SQLite writer while an engine session remains active. Settings tests cover all
15 non-empty visibility combinations and native-backend WPF control events,
Apply and reopening. `KEYKEY_TSF_TEST_PROFILE_DIR` isolates both the engine and
settings backend. Desktop visual QA, actual TSF host input, and installer
upgrade verification remain separate acceptance steps.

## Screenshots

### First-character candidate layout investigation (2026-10-05)

A user video of Firefox's address bar shows Bopomofo by about 1.5 seconds
and the first Chinese character (`書`) by about 3 seconds, with no candidate
window during the following pause. A candidate window is visible later for
`法`. The video does not show physical key events, so the pause cannot be
reported as a measured key-to-display latency or attributed to CPU/GPU speed.

The TSF frontend used to hide and discard its candidate display state whenever
`GetTextExt` failed. It did not subscribe to `ITfTextLayoutSink`, so a host
returning `TS_E_NOLAYOUT` could finish layout without the candidate window ever
being retried until another key arrived. This path is also present in tag
`v1.3.1`. Microsoft's [layout notification contract](https://learn.microsoft.com/en-us/windows/win32/api/msctf/nf-msctf-itfcontextownerservices-onlayoutchange)
requires hosts to notify when the layout becomes available.

The frontend now retains the candidates and requests an asynchronous read-only
layout refresh on that notification. Each candidate update invalidates older
requests; cancellation, focus loss, mode completion and deactivation discard
pending display state. This does not replay keys, query the language model,
or modify the document. A zero-width caret remains a valid anchor; invisible
text with an empty bounding rectangle keeps the window hidden.

`KeyKeyTsfOutputBehaviorTest` covers no-layout recovery without another key,
duplicate notifications, cancellation and stale callbacks, failed requests,
new candidate pages, another document, associated-phrase anchors, and invisible
text. These isolated COM tests are separate from actual Firefox acceptance.
The x64 and x86 MSVC/Ninja builds and all six selected CTest entries per
architecture passed (layout/output behavior, TSF interface, Bopomofo, both Esc
policies, and candidate key state machine). The Visual Studio x86 generator
encountered a sandbox FileTracker access error; the existing x86 Ninja build
provided the x86 verification. No installed input method was replaced.
On the reporting PC, repeat the first syllable in Firefox's address bar, a web
text field and Notepad, then test Esc and switching focus while candidates are
pending. Record the installed version and whether this happens only after
launch or on every new composition. `%TEMP%\KeyKeyTsf.log` now records
`Candidate layout deferred` with the HRESULT and the later refresh request when diagnostics are explicitly enabled,
which distinguishes a layout failure from slow engine input. Only the relevant
reproduction interval is needed; review the log before sharing it.

For comparison, a local isolated Traditional Mandarin engine run on the
unmodified branch measured 0.1–0.5 ms per key (including candidate lookup and
selection). Its first session creation took 244 ms, versus 24 ms in the next
fresh process with warm OS caches. This excludes TSF, Firefox, window painting
and the reporting PC. Startup still counts the full shared unigram/bigram
tables and initializes available modules; it remains a separate performance
lead, not the explanation for missing candidates after text is already visible.

The [Windows installation guide](../../../WINDOWS_INSTALL.md) uses clearly
labelled 1.3.0 reference captures; the 1.3.1 installer has no destination page.
After first installation, add KeyKey under Traditional Chinese (Taiwan), Hong
Kong or Macao in Windows Settings > Language options > Add a keyboard, then
select it using Win+Space. The shared entry selection is preserved; users of the
retired regional entries must add and select the shared entry.

In Notepad, Smart Mandarin composes Bopomofo and displays numbered Chinese
candidate choices. The underline on active composition text may look different
in other applications because the text host controls its rendering.
Esc closes an open candidate list or cancels an unfinished reading while keeping
the completed sentence. By default, Esc also keeps a completed sentence in
composition; the Phonetic settings tab offers an explicit option to clear it.

![Smart Mandarin composition and Chinese candidates in Notepad, Windows 1.3.0](IMAGES/v1.3.0-smart-mandarin-composition.png)

The taskbar menu directly selects Smart Mandarin (好打注音), Traditional
Mandarin (傳統注音), Cangjie (倉頡), or Simplex (簡易). Check marks show the selected input method and width mode;
the same menu switches Chinese/English and opens settings. After upgrading,
sign out and back in once so Explorer loads the new menu.

![Windows 1.3.0 taskbar menu with Smart and Traditional Mandarin](IMAGES/v1.3.0-taskbar-input-method-menu.png)

The General settings page controls which input methods appear in the taskbar
menu, candidate-window direction and size, and other keyboard options. At
least one input method must remain visible.

![Windows 1.3.0 General settings page](IMAGES/v1.3.0-settings-general.png)

The Associated Phrases page selects the public phrase collections to load;
changes take effect on the next input. The User Phrases page adds, edits,
deletes, imports, and exports personal phrases and learning data.

![Windows 1.3.0 Associated Phrases settings page](IMAGES/v1.3.0-settings-associated-phrases.png)

![Windows 1.3.0 User Phrases settings page](IMAGES/v1.3.0-settings-user-phrases.png)

These captures show the light appearance. The Fluent settings app follows
the Windows light/dark preference.

## Prerequisites

- Windows 10 or later on x64 or x86. Windows 10 has passed Windows host testing. [Verification record](../../../WINDOWS_INSTALL.md#圖片與適用範圍)
- .NET 10 SDK for building the self-contained settings and deployment apps (not needed on user PCs)
- Visual Studio 2026 with **Desktop development with C++** (a Visual Studio
  2022 compatibility preset is also included)
- CMake 3.25 or newer
- Python 3 to verify the pre-generated Smart Mandarin database
- NSIS 3.12 when building the Store EXE

Windows uses the operating system's `winsqlite3.dll` through the Windows SDK's
`winsqlite3.h` and `winsqlite3.lib`. The runtime SQLite version can vary with
Windows Update. No GNU Make, `awk`, `sed`, or standalone `sqlite3` program is
required. CMake verifies and packages the repository's pre-generated shared
`Source\Distributions\Takao\CookedDatabase\KeyKey.db`; Windows builds do not
recook the language model. This keeps Windows, macOS, iOS, Android, and Linux
on the exact same validated bytes.

To verify and deploy another pre-generated database, pass
`-DKEYKEY_DATABASE_PATH=C:\path\to\KeyKey.db` when configuring.
It must contain the 885,627-row Smart Mandarin bigram model and pass the
manifest, file hash, and SQLite integrity checks. CMake verifies it during the build.
If an existing CMake build directory cached the old default database path,
reconfigure with `cmake --fresh --preset windows-x64` (and likewise for x86)
to use the checked-in shared database.

## Build and register (x64 and x86)

Windows diagnostic logging defaults to **off**, including Release and Debug builds.
In Settings → 一般 → 問題診斷, enable the single **啟用診斷記錄** checkbox and
press 套用 to start a fixed three-day session. There is no duration selector.
Without an active session, TSF key/composition/popup file logs, `OutputDebugString`,
legacy module log output, and `Deployment.log` stay off, including GitHub Actions builds.
Installation status and failure codes remain visible.

The deadline is persisted in a separate `diagnostics.plist` in the user's KeyKey
profile and survives closing Settings, restarting hosts, and rebooting. Applying
unrelated settings does not renew it. Hosts refresh this preference at most once
per second and check expiration before each record; an expired session stays off
without needing the Settings app to run. Settings shows the checkbox off at expiry.
TSF logs retain one 10 MiB current file and one 10 MiB backup; rotation overwrites
the old backup. A busy cross-process log write may be skipped rather than block typing.
Deployment logs are limited to 1 MiB. No log is created or appended while disabled.
The earlier `candidate-fix-20261010` test EXE retains diagnostics; changing source
does not change that already-created installer. TSF logs can include key codes,
modifier state, and process/window identifiers; enable only for a local investigation.

MSVC/Ninja builds detect the compiler's localized `/showIncludes` prefix and
normalize it through `MsvcCompiler.py`, using the required Python interpreter.
This preserves header dependencies on Windows hosts whose console and compiler
output encodings differ. Existing Ninja build directories with missing header
dependencies need a clean rebuild after reconfiguration.

Open an **x64 Native Tools Command Prompt/PowerShell for Visual Studio**, then
run from this directory:

```powershell
cmake --preset windows-x64
cmake --build --preset windows-x64-release
cmake --preset windows-x86
cmake --build --preset windows-x86-release
powershell -NoProfile -ExecutionPolicy Bypass -File .\Register-Tip.ps1 `
  -DllPath .\out\build\x64-ninja\KeyKeyTsf.dll
powershell -NoProfile -ExecutionPolicy Bypass -File .\Register-Tip.ps1 `
  -DllPath .\out\build\x86\Release\KeyKeyTsf.dll
```

The build creates `KeyKeyTsf.dll`, `KeyKeySettings.exe`,
`KeyKeySettingsBackend.dll`, `KeyKeyDeployment.exe`, `KeyKeyRegistration.exe`,
and `out\build\x64-ninja\Databases\KeyKey.db`.
Keep the settings backend beside the executable;
Windows Keyboard options and the language-bar settings button both launch it.
The settings app has a 自訂詞 tab: enter a word and comma-separated Bopomofo
readings, one syllable per character, then add or update the row. Deletion and
editing use the stored SQLite `rowid`, so gaps from earlier deletions are safe.
The same tab can import a `SmartMandarinUserData.db` backup: user phrases are
merged by reading and text, while the imported candidate and contextual
learning replace the current learning tables. Export uses SQLite's online
backup API, so a database can be saved while the input method is active.
The settings window footer reads the product version from the CMake project,
which is also used for packaging.
Language-model source changes do not alter a platform build automatically.
Generate and validate a new canonical `KeyKey.db` first, then commit the file
and its manifest before rebuilding the package.

To verify the Bopomofo core independently of TSF, run:

```powershell
ctest --test-dir .\out\build\x64-ninja --output-on-failure
```

The smoke test sends the Standard-layout `1`, `u`, `3` sequence and fails if
the engine passes those keys through as ASCII instead of producing a Bopomofo
reading and candidates.

The TSF service marks active composition text with a solid underline display
attribute. Text hosts decide how to render that attribute, so the underline
may differ between apps. Switching to English mode or away from the TIP ends
the active composition while keeping its visible text in the document.

The development registration script makes **琦琦輸入法** available in Windows
Settings. Add it yourself under a Traditional Chinese language's keyboard
options before selecting it with `Win+Space`. Existing profile choices are
preserved. Registration needs elevation because COM is machine-wide.

To unregister:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Register-Tip.ps1 `
  -DllPath .\out\build\x64-ninja\KeyKeyTsf.dll -Unregister
powershell -NoProfile -ExecutionPolicy Bypass -File .\Register-Tip.ps1 `
  -DllPath .\out\build\x86\Release\KeyKeyTsf.dll -Unregister
```

The DLL and the hosting application must have matching architectures. In
particular, any 32-bit application cannot load the x64 TIP even on x64 Windows.
The x64 package therefore includes and registers both x64 and x86 DLLs.
The separate x86 ZIP serves 32-bit Windows and contains an x86 settings executable
and an x86 settings backend. The NSIS EXE is still x64-only.

## Package for another Windows PC

`Register-Tip.ps1` registers a DLL at its current location, so it is intended
for development. To create a self-contained home installation package after a
successful build and test, run:

```powershell
.\Package-Windows.ps1 -BuildDirectory .\out\build\x64-ninja `
  -X86BuildDirectory .\out\build\x86
.\Package-Windows.ps1 -BuildDirectory .\out\build\x64-ninja `
  -X86BuildDirectory .\out\build\x86 -Architecture x86
```

The results are x64 and x86 ZIPs. Use the package that matches the Windows OS
architecture. On the other PC, extract the entire ZIP and copy the folder to a local
`C:\` path such as `C:\KeyKeyInstaller`, and run `Install.cmd` there. Do not
install directly from a mapped network drive, NAS, or UNC path: it can become
inaccessible after UAC elevation and the installer window can close
immediately. Record any exit code. Only an active diagnostic session
writes `%ProgramFiles%\chichi77 KeyKey\Deployment.log`.
The elevated installer:

- copies the x64 and x86 DLLs, settings app, database, and notices to
  `C:\Program Files\chichi77 KeyKey\X.Y.Z-<fingerprint>`;
- registers the TSF from that permanent location; and
- adds **琦琦輸入法** to Windows Installed apps for uninstallation.

On first installation, add the keyboard in Windows Settings under Traditional
Chinese (Taiwan, Hong Kong or Macao). On upgrade, sign out and back in to load
the new DLLs; existing keyboard choices are kept. The ZIP is unsigned for trusted home
testing; Windows may warn after a download.

## Local signed Windows release

Windows Build and Unsigned Inputs calls Build-WindowsRelease.ps1 for PRs, master
pushes and manual checks. The same PowerShell runs build/test/unsigned packaging
commands locally. Official non-PR runs upload allowlisted
signing inputs, never public release assets; there is no WINDOWS_RELEASE_MODE.

From a clean checkout of a reviewed tag that has reached origin/master:

~~~powershell
.\Release-Windows.ps1 -RunId 123456789 -ReleaseTag vX.Y.Z
# After EXE and both ZIPs pass clean-VM acceptance:
.\Release-Windows.ps1 -Action Publish -RunId 123456789 -ReleaseTag vX.Y.Z
~~~

Build-WindowsRelease.ps1 runs the same full build/check matrix locally and in CI.
Release-Windows.ps1 verifies the successful CI run, artifact digest and input hashes,
signs all x64/x86 EXE/DLL copies without compiling or rerunning tests,
then creates a signed x64 NSIS EXE and x64/x86 installation ZIPs. Every executable
inside either ZIP is signed and timestamped. Manifests and checksums describe the
final signed bytes; actual ZIP contents, bitness, versions and signatures are
verified again before publication. The installed uninstaller is the signed deployment executable.

The output contains exactly seven public files: the EXE and checksum, two ZIPs
and their checksums, and chichi77-KeyKey-VERSION-windows-build-info.json.
The build-info records source/tag, CI artifact provenance, test/skip results and input/asset hashes.
Outputs stay under ignored update/out/local-release/RUN_ID-TAG/. Official releases require Authenticode;
the low-level UnsignedTest switch is restricted to packaging validation.

Publish displays all hashes and requires explicit approval of the build-info SHA-256,
which binds the EXE, both ZIPs and their checksums. It verifies the remote tag and local
source again, rejects different same-name bytes, uploads/readbacks all seven files,
then requests Mirror Signed Windows Release. The protected mirror rechecks signatures
on Windows before conditionally adding and reading back S3/CDN objects. No feeds change.

Windows Ed25519 preparation is also local, through Prepare-WindowsUpdate.ps1 and
the designated keykey-update-private.pem. The key is ignored by Git, must never
be tracked/staged or uploaded, and its contents and signer diagnostics are not displayed.
Only the local crypto tool reads it. This Windows change does not alter other platform release flows.
The separate metadata/feed outputs reach CDN only after the maintainer reviews and merges a feed PR.

Signed packages support same-version reinstall. Identical packages verify and maintain
the installation; changed payloads use a new fingerprinted directory while preserving
files still loaded by text hosts. Signature/hash verification, rollback and downgrade
prevention remain. Installation does not enable a keyboard or change a default.

For Partner Center EXE submission, use the immutable versioned HTTPS installer URL,
architecture x64 and the case-sensitive /S silent parameter after clean-VM validation.
Do not replace a submitted asset. The installer reports 0 on success, 3010 when a
restart is needed, 1602 on UAC cancellation, 1618 for concurrent deployment,
1633 for unsupported architecture and 1638 for downgrade/stale uninstall ownership.

See [Windows local Certum release](../../../docs/WINDOWS_CERTUM_RELEASE.md) for
prerequisites, commands, private-key protection, retry behavior and Ed25519/feed steps.

## Deployment layout

```text
KeyKeyTsf_x64.dll
KeyKeyTsf_x86.dll
KeyKeySettings.exe
KeyKeySettingsBackend.dll
KeyKeyDeployment.exe
KeyKeyRegistration_x86.exe
Databases/
  KeyKey.db
LICENSES/
```

ZIP and NSIS invoke the same deployment executable and use the same layout in
`C:\Program Files\chichi77 KeyKey\X.Y.Z-<fingerprint>`. Repair or reinstall before
a pending reboot uses a fresh `X.Y.Z-<instance-id>` path. New directory names do
not contain `test` or `repair`; old directories with those labels remain
recognizable for migration. The product root holds protected state, a durable
transaction journal while installing, diagnostics and compatibility uninstall
entrypoints. Neither installer overwrites an occupied version directory.

Upgrades snapshot the product's two COM views, TSF profiles/categories and ARP
values, register the new DLLs without `/u`, then commit. Failures restore the
previous registration; interrupted transactions recover on the next deployment.
The existing shared profile is preserved, including its user enable state.
After the main installation commits, TSF APIs unregister exactly the two obsolete
Hong Kong/Macao definitions in each registry view. No user-hive scan is needed.
Users who selected a retired entry must add/select the shared entry in Windows
Settings, including choosing it again as default if desired. Deployment does not
rewrite language lists or select a replacement for users; personal data is kept.
Cleanup failure is logged and retried on rerun; it does not undo a working install.
The native registration bridge reports the actual HRESULT and failure phase.
Category snapshots read the five exact machine definition keys: TSF enumeration
can cache an empty list across DLL reloads inside the installer STA apartment.
The regression test reproduces the old 0x1 vs. required 0x1f01 failure in separate
processes, then verifies install/remove/reinstall with the corrected snapshot.
The documented hidden flag was accepted but ignored by RegisterProfile on the
Windows build used for testing, so deployment does not depend on that flag.
Earlier payloads remain while installed for existing icon references.

Uninstall checks current ownership, uses the verified new TSF maintenance APIs
instead of executing old DLLs, and deletes only inventoried, unchanged files.
Occupied payloads and maintenance files (including the running uninstaller)
are queued together for removal at restart. Empty version subdirectories are
removed or queued after their children; the shared root is never queued.
After all removals/deletion requests succeed, the app list entry is removed.
Exit 3010 asks for a restart without a second uninstall. Failures retain a retry
entry. Extra/modified files, per-user data and root diagnostic/state records stay.
`RemovalQueued` records accepted deletion requests, not proof of reboot completion. Use the current Windows Installed apps entry or a new package's
`Uninstall.cmd`; saved historical uninstallers outside the managed directory
cannot be made safe by this code. Yahoo IMM/MSI is a separate product.

`KeyKeyDeployment.exe inspect` is read-only. For package maintenance use
`install --package <extracted-directory>`, `repair --package <directory>`,
`uninstall --package <directory>` (can prepare maintenance for a legacy TSF
installation without registering the new IME), or `cleanup`. Protected/custom
legacy path inconsistencies stop automatic migration for individual diagnosis.

Runtime preferences are stored under `%APPDATA%\chichi77 KeyKey`. General
frontend settings share the PlainVanilla loader plist, while Traditional
Mandarin and associated-phrase options use their module plists. Settings are
picked up on the next key or candidate-window update. `KeyKey.db` remains
external runtime data rather than being compiled into the TSF DLL.

Windows TSF defines `KEYKEY_WINDOWS_SHARED_DATA` only in its CMake core target.
The native loader/module plists and C# settings app share a per-file named mutex
and replace a flushed temporary file rather than exposing partial XML. Native
saves merge changed keys against the current file; a conflicting stale snapshot
preserves the newer disk value. Invalid existing files are preserved. Input hosts
wait at most 250 ms for this lock; a failed save retains its unsaved snapshot.
Readers allow delete sharing so an open reader does not prevent replacement.

Mutex names use the full path with DOS 8.3 aliases expanded before hashing, matching
.NET `Path.GetFullPath`. The native implementation expands the existing ancestor
when the file or its parent directories do not exist yet. This keeps the same
mutex before and after file creation and prevents native/managed concurrent
writers from taking different locks for the same settings file.

Learning saves write only the host's pending changes in one SQLite transaction,
with at most 200 entries per cache. Reset and import advance a database generation;
old pending caches cannot repopulate the reset/imported state. Busy transactions
retain pending changes for retry, with at most 200 distinct pending entries per
cache including deletion markers. Updating a pending key refreshes its recency;
overflow drops the oldest unsaved learning. Newly created user databases use UTF-8 to match
the model's attachment encoding. Existing files are not silently converted.
These protections require participating processes to run the new code; sign out
and back in after upgrading to retire hosts that still have an old DLL loaded.
The shared model and other frontend behavior remain unchanged.

`KeyKeySharedDataProtectionTest` uses isolated temporary profiles to test stale
settings snapshots, malformed files, atomic readers, concurrent parser threads,
learning deltas, transaction contention, reset/import, and cache bounds. Pass an
opposite-architecture test executable to exercise mixed x64/x86 processes. The
`--managed <dotnet> <SettingsModern.Tests.dll>` mode also checks that a native
writer obeys the mutex held by the C# settings implementation. The Windows
packaging workflow runs both architecture directions and both managed pairings.
The focused Windows Shared Data PR workflow builds only this native test target
for each architecture and runs the same pairings plus managed settings tests.
Child failures include their exit code and captured output in the CI log.
Path regression cases compare native and peer mutex names for long/short aliases,
missing files and parents, file creation, case, separators and paths beyond MAX_PATH.
These cases explicitly report a skip when the temp volume has no 8.3 aliases;
the focused CI sets `KEYKEY_TEST_REQUIRE_SHORT_PATHS=1` to require this coverage.

## Verification checklist

Test at least Notepad, Windows Terminal, Edge, Word, the lock/sign-in boundary,
and an elevated desktop application. Verify Bopomofo input, backspace, arrow
navigation, candidate paging/selection, commit with Enter/Space, focus changes,
and repeated enable/disable cycles. Also verify every Bopomofo layout, both
candidate-window orientations, all four colors, `Ctrl+\`, disabled error sound,
and the CNS11643 switch. Compare composition underlines in Notepad and another
text host, check that switching to English keeps the composed text, and verify
the taskbar mode menu and settings after signing out and back in. On upgrade,
check that Windows does not request a Simplified Chinese input dictionary.
Secure desktop and Microsoft Store app coverage should
be treated as release gates, not assumed from registration.

## License

Original Windows TSF frontend code in this directory is Copyright (c) 2026
Chui-Ping Cheng and distributed under the MIT License. OpenVanilla,
PlainVanilla, input-method modules, and the packaged database retain their
respective licenses. See `LICENSE.txt` in this directory and `LICENSING.md` at
the repository root for the complete scope map.
