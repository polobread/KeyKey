# Windows ARM64 TSF 建置與驗收

Windows ARM64 使用獨立安裝 EXE 與 ZIP；既有 Windows x64 安裝 EXE／ZIP、x86 ZIP 的預設入口保留。產品版號仍取自 TSF `CMakeLists.txt`，不因新增架構另設版號。ARM64 原生執行、安裝及文字宿主驗收完成前，不將交叉編譯或 CI 接線視為正式支援或已發布。

## 執行與資料

| Windows 上的宿主 | ARM64 套件中的執行路徑 |
|---|---|
| ARM64 | `KeyKeyTsf_arm64x.dll` → `KeyKeyTsf_arm64.dll`／ARM64 Rust |
| x64／ARM64EC | 同一 ARM64X 入口 → `KeyKeyTsf_x64.dll`／x64 Rust，以 x64 模擬執行 |
| x86 | 32 位元 COM 註冊 → `KeyKeyTsf_x86.dll`／x86 Rust，以 x86 模擬執行 |

Settings、settings backend、Deployment、WinSparkle 使用 ARM64 版本；x86 registration bridge 只負責原有 32 位元 TSF 接合。四法、設定預設、輸入行為、模型及使用者資料格式維持既有契約。原生 DLL 都使用同一鎖定 Rust 工具鏈、Cargo.lock、bundled SQLite 及靜態 CRT。

ARM64 與 x64 共用 64 位元 COM registry，因此不能分別把同一 CLSID 指向不同實作。採用 Microsoft 的 [ARM64X pure forwarder](https://learn.microsoft.com/en-us/windows/arm/arm64x-build)。`KeyKeyRegisterTsfStateForArm64` 明確接收並驗證同目錄的 ARM64X 路徑；不能直接轉送原有註冊函式而把實作 DLL 寫入 COM。圖示仍使用含資源的實作 DLL。

ARM64 package manifest 的架構為 `arm64`，逐檔記錄 ARM64X、三種 TSF、原生工具與 DB 的雜湊。既有 x64／x86 的 manifest schema、安裝狀態與註冊路徑保留。維護及解除安裝使用已安裝的原生 Deployment；沿用既有 ownership、受保護路徑、檔案鎖定、中斷恢復及 registry snapshot 回復，不需要原下載檔。

## 建置入口

需要 VS 18 C++ 的 ARM64、ARM64EC 及 x64／x86 工具與 Windows SDK；CMake 須支援 `Visual Studio 18 2026` generator。Rust 版本取自 `Source/Guanyinma/rust-toolchain.toml`，targets 為 `aarch64-pc-windows-msvc`、`x86_64-pc-windows-msvc`、`i686-pc-windows-msvc`。設定程式使用 .NET 10；封裝沿用 NSIS 3.12。

只交叉編譯時，可使用 `windows-arm64`／`windows-arm64-release` CMake presets。必須另在原生 Windows ARM64 執行測試，不能將產生 ARM64 PE 視為 runtime 通過。

在具備依賴的 Windows 11 ARM64 環境，由儲存庫根目錄執行獨立入口：

```powershell
.\Source\Loaders\Windows-TSF\Build-WindowsArm64Release.ps1 `
  -OutputDirectory .\Source\Loaders\Windows-TSF\out\arm64-checks
```

輸出目錄必須全新。此入口從同一 checkout 建置 ARM64 產品與包內所需的 x64／x86 相容 TSF，只執行必要 FE 接合及封裝檢查；不重跑完整核心矩陣。先核對現有工具鏈與所選 target，不自行升級來源依賴或重建模型。

本機 x64 交叉建置後，可直接檢查已發布的 ARM64 設定程式、Deployment、WinSparkle 與 settings backend，不載入 ARM64 程式碼：

```powershell
pwsh -NoProfile -File Source/Loaders/Windows-TSF/Packaging/Test-Arm64ComponentArtifacts.ps1 `
  -BuildDirectory Source/Loaders/Windows-TSF/out/build/arm64-vs2026 `
  -OutputDirectory Source/Loaders/Windows-TSF/out/arm64-component-checks
```

需 PowerShell 7.2+、Python 3.11+、已準備的固定 WinSparkle SDK cache，以及 MSVC `dumpbin`。`BuildDirectory` 可指向 CMake build 或其 `Release` 目錄；工具優先取目前 PATH，其次取該 build 的 `CMAKE_LINKER` 同目錄，不綁定 VS／SDK 安裝版本。可明確傳入 `-Python`、`-DumpbinPath`、`-SdkArchive`；`-UpdateConfig` 預設沿用 `KEYKEY_UPDATE_CONFIG` 或儲存庫設定。輸出目錄須全新。

正式入口由 `arm64_component_artifacts.py` 讀取單檔 EXE，檢查 runtime RID、self-contained 設定、ARM64／portable IL 與固定 SDK 雜湊，擷取實際內嵌的兩個產品 assembly；PowerShell 再核對版號、WPF／設定／模型資源及 P/Invoke 匯出契約。報告與擷取檔留在輸出目錄，不提交。若另以 `dotnet build --artifacts-path` 交叉建置四個 managed 測試程式，可傳 `-TestArtifactsDirectory` 核對其 ARM64 apphost／deps；這些結構檢查不代表原生執行。

驗證器的無執行 fixture 回歸入口：

```powershell
python -m unittest discover -s Source/Loaders/Windows-TSF/Packaging -p test_arm64_component_artifacts.py -v
```

## CI 與發布

- `package-windows.yml`、`Build-WindowsRelease.ps1` 保留既有 x64／x86 預設流程。
- `package-windows-arm64.yml` 在 `windows-11-arm` 執行 ARM64 專用建置與驗證，保存獨立證據及待簽 artifact。必要案例缺漏、失敗或跳過均不得產生可接受的 ARM64 待簽輸入。
- `guanyinma-core.yml` 的 Windows ARM64 row 負責原生 Rust unit／integration 與真實 C consumer；架構分開 target、report 與 artifact，涵蓋率仍沿用 macOS 的參考量測。
- runner 的檔案系統須先檢查。要求 8.3 短檔名的隔離測試使用支援該功能的 NTFS temp，不因 ReFS 移除原有測試要求。
- ARM64 入口在本次呼叫內停用共用 C# 編譯與持續存活的 MSBuild 節點／server，避免 analyzer 影子複本占用測試 TEMP；完成或失敗均恢復原環境，不關閉其他工作的 build server。TEMP 清理失敗仍使流程失敗，且清理成功後才建立待簽輸入；原檢查已失敗時保留第一個錯誤並另報清理錯誤。
- `arm64-managed-artifacts` 是 ARM64 待簽驗證的必要檢查；缺漏或失敗不能接受。workflow 另保存非載入式元件驗證報告；x64／x86 desktop profile 的必要檢查集合不變。

ARM64 待簽 artifact 使用 `keykey-windows-arm64-unsigned-RUN-ATTEMPT`；profile 為 `arm64`、receipt schema 為 4，與原 desktop profile／schema 3 分離。只接受官方非 PR、來源已進入 reviewed master、與 tag 相同的成功 Actions run。兩者不互相補足缺漏產物，也不互相覆寫 build-info。

本機簽章沿用同一入口，明確指定 ARM64：

```powershell
.\Source\Loaders\Windows-TSF\Release-Windows.ps1 `
  -Profile arm64 -RunId RUN_ID -ReleaseTag vX.Y.Z
```

此命令需要維護者的 Certum／SimplySign 操作。先驗證 CI 來源，對副本簽署全部 PE，再產生 manifest／ZIP、重包並簽外層 NSIS。簽章後不重新編譯。輸出為 ARM64 EXE、ZIP、各自 SHA-256 與 `windows-arm64-build-info.json`；發布仍須另行授權與原生 VM 驗收。細節沿用 [本機發布流程](WINDOWS_CERTUM_RELEASE.md) 及 [簽章政策](../CODE_SIGNING_POLICY.md)。

## 更新來源

ARM64 使用自己的 `windows-arm64.xml` stable／beta feed。`update/config.json` 的 ARM64 URL 在正式發布前保持空白，空 feed 沒有 enclosure；不因新增來源檔啟用網路更新。x64／x86 URL、每週排程、手動確認下載、beta 預設關閉及重新安裝流程保留。

原生驗收與發布完成後，透過 `Prepare-WindowsUpdate.ps1` 準備單一 `windows-arm64` target 的已簽 installer，最低系統版本須至少為 Windows 11（`10.0.22000`）。沿用本機 Ed25519、內容位址副本、feed PR review／merge 及 CDN 同步。既有依賴 macOS／x64 的歷史 beta staging 工具不作 ARM64 發布入口。

## 驗收界線

正式採用至少要記錄來源 commit、工具鏈、產物及 DB SHA-256，並完成：

1. ARM64 原生核心／真實 C consumer；FE、WPF P/Invoke、原生 WinSparkle 與隔離資料共用。
2. 同一 ARM64X 入口的 ARM64、x64 runtime，實際載入模組、exports、COM 建立／釋放及回復；缺檔、錯架構、壞 forward target 明確失敗。
3. 可恢復 Windows 11 ARM64 環境的全新安裝、升級、修復、註冊失敗／中斷回復、鎖檔清除及移除重裝，保留個人資料。
4. ARM64、x64／ARM64EC、x86 真正文字宿主的四法、候選、選字、提交與 App 切換；好打固定句第 10、11、19 音節及全文無漏字或重複。
5. ARM64 feed／同版本重新安裝架構，及已簽更新包實際下載、驗章、UAC、安裝流程。

既有 x64 版在 ARM 機器上的非正式安裝先調查實際來源、state 與 registry，不承諾自動遷移。回復使用部署交易的原狀態與 VM 快照，不新增繞過降版限制的入口。未完成的原生 runner、文字宿主、VM、簽章及發布須分開列出，不能由 x64 測試或交叉編譯推定。
