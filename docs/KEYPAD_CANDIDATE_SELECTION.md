# 數字鍵盤選字

桌面版在「一般」新增「使用數字鍵盤進行選字」，預設關閉。Android 實體鍵盤在「外觀與操作」的「顯示數字與符號鍵」後提供同名開關。iOS App 實體鍵盤編輯器在「外觀與操作」提供同名開關；系統鍵盤 extension 不接收外接鍵盤事件。

手機實體鍵盤在「注音與選字」的上下文選字選項後新增「選字按鍵設定」，可選 `12345678`、`asdfghjk`、`asdfzxcv`，預設為 `12345678`。這個選單控制好打注音候選按鍵與提示，與虛擬鍵盤設定分開保存，包含 Android 一般、浮動窗及雙排選字。組字或宿主效果尚未完成時，按鍵設定沿用既有安全邊界延後套用。

## 按鍵規則

1. 必須開啟數字鍵盤選字，且目前是傳統注音、倉頡、簡易，或選字按鍵恰為 `12345678` 的好打注音。
2. Windows、Android、Linux／FreeBSD 可取得 Num Lock 狀態，只有開啟時才啟用。macOS、iOS 沒有可用的開關狀態，因此不加此限制。
3. 候選清單開啟時，右側數字鍵盤 1–8 選擇目前頁面的位置；傳統注音、倉頡、簡易有第九個候選時也接受 9。0、運算鍵與超出候選範圍的鍵沿用原行為。
4. 關閉開關、Num Lock 關閉、好打注音使用字母按鍵、其他輸入法或沒有候選時，沿用原行為。主鍵盤數字列不受這個開關影響。修飾鍵快捷鍵及手機關聯詞的 Shift+數字行為也維持原樣。

Linux／FreeBSD 的既有好打注音預設按鍵為 `123456789`，這次不變更既有偏好；要使用此開關，須將選字按鍵設為 `12345678`。

## 接合與驗證

此功能只修改 frontend 設定、事件映射及候選提示；選字經原有候選操作送入 Guanyinma，共用核心、模型與版號不變。

- Android：`HardwareShortcutTest` 驗證 Num Lock、實際 keypad 來源、方法與按鍵設定；`GuanyinmaIntegrationTest` 驗證三組按鍵的一般／雙排接合。以 Gradle 的 `testDebugUnitTest lintDebug assembleDebug` 驗證。
- iOS：`HardwareKeyboardKeyTests`、`KeyboardProfileSettingsTests` 與 `GuanyinmaIntegrationTests` 驗證 HID 來源、設定隔離及三組原生候選按鍵；另編譯 App 與 extension。
- macOS：`GuanyinmaMacPackageTests` 驗證共用選字條件，編譯 IMK；隔離的 `run-general-preferences-window-tests.py` 驗證三種語系的一般設定版面，不操作已安裝 IMK。
- Windows：`KeyKeyFrontendPreferences` 驗證新設定，`KeyKeySharedInputMethodProcesses` 驗證新版設定快照與舊快照相容；`KeyKeyEngineKeypadSelection` 驗證四種輸入法與 Num Lock 組合；`KeyKeyEngineNumpad` 保留原數字鍵盤行為回歸。
- Linux／FreeBSD：`fcitx5_guanyinma_tests.cpp` 驗證實際 Fcitx 選字與 Num Lock 組合、字母按鍵排除及分組設定保存。

本機沒有可用的 Windows、Linux 或 FreeBSD 原生執行環境；這些平台的編譯與原生測試仍須由對應 runner 執行，不能以 macOS 的共用政策測試代替。手機目前驗證為無 UI 引擎與編譯，尚未安裝此次修改到實機。
