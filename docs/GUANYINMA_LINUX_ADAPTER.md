# Guanyinma Linux／FreeBSD Fcitx 5 接合

好打注音關閉空白選字時，桌面的[空白鍵規則](SMART_MANDARIN_SPACE_BEHAVIOR.md)為：未定調的末音節先指定一聲，已有聲調或明確選字後插入真正空格；前面的聲調條件保留。開啟空白選字時沿用候選操作。

Linux／FreeBSD 共用的 Fcitx 5 frontend 現在只使用 **Guanyinma（Rust）**。原 Legacy C++ 組句、排序、可寫學習實作及核心切換已移除；原有輸入法識別字、產品版號與正式共用模型維持不變。C++ 僅保留 Fcitx、原生字型、關聯詞、繁簡輸出及必要資料轉換接合。

## 建置

```sh
cd Source/Loaders/Linux-IME
# Bash：準備 rust-toolchain.toml 鎖定的工具鏈與 Cargo.lock 來源
source ci/prepare-guanyinma.sh
cmake --preset linux-release
cmake --build --preset linux-release
ctest --preset linux-release
```

必要依賴為 C++17、CMake、Python 3、鎖定 Rustup 工具鏈、系統 SQLite、json-c、PangoFT2／Fontconfig；Fcitx addon 另需 Fcitx 5 Core 與 libcanberra。圖形工具使用 Python GI／GTK 3。`engine-only` 是無 Fcitx／無視窗的同一 Rust adapter 測試，仍需要 Rust、JSON 和字型依賴。

`CARGO` 可指定已準備工具鏈的 Cargo；`-DKEYKEY_GUANYINMA_OFFLINE=ON` 使用已快取或 vendored 的鎖定來源。建置入口不提供核心選擇參數。來源包預設帶 checksummed Cargo vendor，工具鏈本身須另行準備。建置只驗證、複製正式模型，不自行 cooker，也不重跑完整核心矩陣。

FreeBSD 沿用 `/usr/local` prefix 與系統 SQLite、pkg-config、PangoFT2；ports 配方需同步 Rust／Cargo 來源、相依、notices 與 plist。本次沒有 FreeBSD 原生 runner，不能把 Ubuntu 的編譯或 X11 結果當作 FreeBSD 驗收。

## 偏好設定

設定參考 macOS／Windows 的共通輸入行為。Fcitx 原生設定頁最上方保留關於與檢查更新，其後依「一般、注音、倉頡、簡易、自訂詞、詞庫」分組；組內對應選項也參照 Windows 順序。顯示分組與排序不改變既有 INI 儲存路徑或偏好值；候選字窗的字型、縮放與色彩仍由 Fcitx UI／GNOME panel 管理。

輸入設定維持 Fcitx 原本的捲動長頁。「關於」與「檢查更新」另共用一個 GTK 視窗，各自使用一個頁籤；從任一入口開啟會選取同一視窗的對應頁。此資訊視窗不需讀取 Fcitx 設定結構。更新通知選項立即儲存，單純開啟頁籤不會檢查網路。

| 類別 | 可設定項目 |
|---|---|
| 一般 | 啟動中／英文、中文忽略 Caps Lock、Shift 字母大小寫、數字鍵盤直接送字、候選字窗方向、中英切換快捷鍵、單按 Shift 開關與時間、錯誤音效、繁簡輸出 |
| 注音 | 布局／好打或傳統模式、Big5-HKSCS 字集、傳統選字鍵；好打的空白開候選、游標前／後選字、選字鍵、10～20 音節組字長度、Esc 清句、選字後回句尾、Shift 字母強制大寫、Bigram 與學習選項 |
| 倉頡 | 滿碼處理、動態詞頻、即時候選、前綴候選、錯碼清除、標點樣式，以及選字鍵、最大字碼長度、空白首選／單頁送出、通配符等進階選項 |
| 簡易 | 即時候選、錯碼清除，以及滿碼處理、動態詞頻、標點樣式、選字鍵、最大字碼長度、空白首選／單頁送出、通配符等進階選項 |
| 自訂詞 | 使用自訂詞庫開關；圖形新增／修改／刪除、模型讀音建議、學習重設、完整 Guanyinma JSON 匯入／備份 |
| 詞庫 | `[AssociatedPhrases]` 分組中，小麥與 33 組分類詞庫的個別 Boolean 開關 |

好打保留 Linux 既有九個數字選字鍵為初始值，也可選桌面八鍵組合；設定、核心分頁、Fcitx 鍵標使用同一組鍵。組字長度預設十個完成音節，第十一個擠出完整詞；長度可改為 10～20。中英、全半形與快捷鍵的物理事件辨識仍由 frontend 處理。

Linux 與 FreeBSD 的 Fcitx「一般」設定可選單按 Shift 的最長按住時間，提供 0.3 秒（預設）、0.5 秒、1 秒、5 秒和不限。關閉單按 Shift 時保留所選時間。搭配其他按鍵會取消單按手勢。

「中文模式忽略 Caps Lock」與「Shift 輸出英文時依 Caps Lock 燈號切換大小寫」預設關閉。兩項都開啟時，四種中文輸入法按 Shift 加英文字母，燈亮送大寫，燈滅送小寫。只按字母仍可組字，英文模式的大小寫由宿主處理。關掉主開關會保留第二項的設定值。

`InputCore` 不再是可選設定；舊設定檔保存的 `Legacy`／`Guanyinma` 不會選回已移除的引擎。關聯詞設定只使用現行分組，不讀取或同步舊逗號格式。設定變更在組字、候選及當次宿主效果完成後才建立新 session，不為了套用偏好而丟棄或重播組字。

## 狀態、送字與字型

每個 Fcitx context 保存自己的 Rust session、模式與候選世代。舊候選回呼帶 context 生命週期與世代檢查，不會選到新頁面的同一 index。Unicode scalar 游標轉成 Fcitx UTF-8 byte cursor；組字點字依快照的文字／讀音跨度定位。

一次 operation 的 commit／delete／return／discard 效果只交給原 Fcitx context 一次，重畫 snapshot 不重送。Fcitx API 沒有應用接受回傳；宿主已自行提交 preedit 時只清理 session，失敗時不讓舊文字在下一宿主重現。Rust 初始化失敗明確顯示原因，不回退另一套演算法。

候選可顯示性由原生 PangoFT2／Fontconfig callback 在核心排序、分頁、前綴與 Smart graph 前過濾，注音可再限制 Big5-HKSCS；不在畫面顯示後刪候選。字型政策固定於 session，改設定時在安全邊界重建。Rust 產生的 commit 已完成全半形；FE 原生關聯詞／符號及最終繁簡輸出各轉一次。Password／Sensitive 欄位不提供關聯詞。

## 使用者資料與工具

Rust 私有資料庫固定為 `$XDG_DATA_HOME/chichi77-keykey/guanyinma-user.db`；未設定 XDG 時位於 `~/.local/share`。可用 `CHICHI77_KEYKEY_GUANYINMA_USER_DB` 覆寫。正式模型 `smart-mandarin.db` 維持唯讀。不再讀寫或匯入舊 Linux C++ 的 `smart-mandarin-user.db`；既有舊檔不自動刪除。

```sh
keykey-user-phrases
keykey-smart-phrases list
keykey-smart-phrases list --json
keykey-smart-phrases readings 琦琦
keykey-smart-phrases add 琦琦星 'ㄑㄧˊ ㄑㄧˊ ㄒㄧㄥ'
keykey-smart-phrases reset-learning
keykey-smart-phrases export backup.json
keykey-smart-phrases import backup.json
```

CLI 直接操作 Guanyinma，不提供核心選擇參數或舊 Linux C++ 資料相容命令。完整 JSON 備份保留自訂詞、Smart 與字表學習，排除 generation／revision；匯入先驗證整份再原子套用。匯出以私有暫存檔原子替換，不允許覆蓋模型、使用者 DB／sidecar 或別名。舊 Linux C++ 資料格式不在此工具的支援範圍；其他平台的匯入契約不受此 Linux 前端決定影響。

CLI 與詞庫工具的 `phrase_reading.cpp` 只負責 JSON／C ABI 接合，讀音編解碼共用 `guanyinma_reading_codec`。編碼接受六種 ASCII 空白分隔、拒絕重複類別並要求實際注音；解碼要求 canonical qstring、拒絕奇數長度，沿用略去前置空音節與保留中間／尾端空音節的行為。格式錯誤回傳空結果，由既有工具拒絕無效操作。

## 聚焦驗證

```sh
ctest --test-dir out/build/release -R 'guanyinma|reading_codec|fcitx5|user_phrases' --output-on-failure
# 隔離 D-Bus／Xvfb、GTK3／GTK4／Qt6；不修改個人設定或 /usr
bash ci/run-guanyinma-smoke.sh BUILD_DIR STAGE_DIR
```

Linux 測試聚焦正式 C ABI、設定映射、動態選字鍵與分頁、字型、生命週期／效果、CLI 與圖形詞庫工具。完整 Rust／C consumer／跨平台核心矩陣由 `guanyinma-core.yml` 負責；不把遷移 functional baseline 加入日常 CTest 或 CI gate。

原生設定保存案例在 managed Xvfb 與既有 session 預設使用 AT-SPI，依控制項名稱、角色與狀態操作真正設定視窗，再按 OK 保存，核對重啟後設定及輸入。預設流程沿用正常顯示器尺寸與縮放，不固定點擊座標或擴大畫布。`KEYKEY_E2E_CONFIG_UI_DRIVER=x11` 僅保留既有私有顯示器診斷入口；非 managed session 禁止使用固定座標流程。

X11 E2E 的完整輸入偏好固定於 `Source/Loaders/Linux-IME/tests/fixtures/fcitx5-e2e-baseline.json`，不依賴省略欄位後的產品預設值。基準含一般 8 項、注音 14 項（含好打進階設定）、倉頡 12 項、簡易 12 項、自訂詞 1 項及關聯詞庫 30 項，共 77 項；新增輸入偏好時須一併審查 fixture。傳統注音、標準鍵盤、直排、9 個選字鍵、10 音節、好打空白開候選開啟、Shift 強制大寫關閉、繁轉簡關閉及全部關聯詞庫關閉，是既有測試的明確基準，並非產品預設值規格。其他模式、鍵盤、橫排、字集、繁簡與關聯詞等情境由案例明確覆寫。倉頡設定工具及原生設定 UI 案例也各自宣告預期差異，不以實際讀回值反過來建立預期。

執行器在初次載入、重載、D-Bus 保存、設定 UI 保存、重啟及輸入序列前，透過 Fcitx `GetConfig` 讀回全部設定；不同、缺少或出現尚未審查的新欄位都立即停止。`config-baseline.json` 及 `config-checks/*.json` 保留每次的預期、實際值、基準差異、設定雜湊與檢查階段；此檢查使用 Python 3 的 PyGObject／Gio（Debian／Ubuntu 為 `python3-gi`）。全半形與當下中英文狀態屬於 context 執行狀態，由全新宿主與案例按鍵控制，不能由持久化設定讀回代替驗證。managed 測試使用隔離資料目錄，基準案例送鍵前清除好打學習；指定使用者 DB fixture 與既有桌面測試不清除資料。

`keykey_linux_reading_codec` 是無 DB、無 UI 的薄接合測試，隨既有 CMake／CTest 執行；不重跑完整核心矩陣。相同案例已在 macOS host 分別連結原 C++ 實作及 Rust C ABI 比較通過，僅代表 host 上的 wrapper 行為，Linux／FreeBSD 原生執行仍須各自驗證。

原始碼、無視窗測試、staged addon、套件安裝、X11、GNOME Wayland／XWayland 與 FreeBSD 原生驗證各自記錄。任一層通過不能取代其餘層的宿主證據；正式發布與支援狀態仍以安裝指南與 Release 為準。
