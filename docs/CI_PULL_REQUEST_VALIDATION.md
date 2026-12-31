# PR 建置與發布驗證

PR 依實際建置輸入與工具依賴觸發。Linux CI、Windows Build and Unsigned Inputs、Rebuild KeyKey database 及 Android Play Release 沿用既有入口。共用核心、平台接合、正式包、發布後公告與 CDN 部署分開驗證。此文件描述接線，不能代替特定 commit 的 Actions 結果。

## 目前入口

目前 workflow 的分工如下。macOS Symbols、Windows Shared Data、Windows Signing Tools 及 Package Android 的必要驗證已收進下列既有入口。

| Workflow | 驗證與共用方式 | 正式作業 |
| --- | --- | --- |
| Guanyinma Core | Windows x64 一次執行完整 Rust／C ABI 並執行 96% 行涵蓋率檢查。PR 的 macOS smoke 合併到 Package macOS；master／手動核心驗證保留單一 macOS job。其他目標沿用原生 smoke。 | 不發布產品 |
| Linux CI | 24.04 staged smoke 共用 full job 的 build／stage；完整 24.04 與 22.04 各一個 runner | 原套件發布與鏡像入口 |
| Package macOS | 同一個 macOS job 執行 system SQLite Rust／C ABI smoke、符號、Shift／設定、Rust 接合、原生更新工具及 App／PKG 建置驗證 | 維護者手動 Publish Release 後，同一個 job 接續 Developer ID 簽章、公證、原生驗證證明與發布；使用既有 release 環境 |
| Windows Build and Unsigned Inputs | 共用 x64／x86 產物；保留嚴格短路徑、native／managed 配對、更新組態、PowerShell 5／7 與未簽封裝驗證 | 保留待本機簽章的來源與產物證明 |
| Android Play Release | PR／手動 verify：一次準備，同 job 產生 Debug APK 與 unsigned Release AAB；兩個 lint，選定 Debug JNI tests 一次，兩包分別驗 DB／授權／雜湊 | 預設手動 publish 保留 google-play-release environment、簽署及 Play internal 上傳 |
| Package iOS Simulator | GitHub 上已手動停用 | Xcode Cloud 的 Default 在 master 封存前執行 iOS 核心 smoke |
| Desktop Release Tools | 一個 Ubuntu runner 執行 actionlint、Python 發布工具／metadata 測試及已提交 feed 檢查；原生組態由 Mac／Windows 入口驗證 | 不發布 |
| Prepare macOS Stable Update | Ubuntu 24.04 核對 macOS 已簽署原生驗證證明；Apple 工具留在發布 job | 正式發布成功後核對原包與成功來源、簽候選、保留不可變副本並開公告 PR |
| Prepare Linux Stable Update | Python 工具測試由共用工具入口執行 | 核對原發布與套件，開 Linux／FreeBSD 公告 PR |
| Mirror Signed Windows Release | Python／PowerShell 工具測試集中於共用工具與 Windows 入口 | 原 Windows verify → 同 run artifact → 受保護的 CDN mirror |
| Sync Update Feeds to CDN | 保留 feed 資產檢查與按 beta metadata 變更啟動的 Windows 原生驗證 | reviewed master 的公告同步及明確手動 beta 資產保存 |
| Terraform Release Mirror | Terraform／自身 workflow 變更時 fmt、無 backend 的 init、validate | master 上手動 plan／apply |
| Rebuild KeyKey database | 來源工具、已提交模型、manifest 與共用 DB 接線驗證；使用鎖定 Guanyinma Rust typing-cost | 合併後可信來源重建、固定 131 篇／30 動作門檻，再開產物或拒用報告 PR |

### 共用核心測試為何集中在 Windows x64

2026 年 12 月 29 至 30 日查看六輪 [Guanyinma Core 的 PR 執行](https://github.com/polobread/KeyKey/actions/workflows/guanyinma-core.yml)，`windows-2025` 原生 x64 六次都約 2 秒取得 runner。同期 macOS 核心有五次、iOS 核心有六次未取得 runner。Windows x64 也會實測產品使用的 bundled SQLite、MSVC DLL 連結與 Unicode 路徑。完整共用行為與覆蓋率共用一次帶 instrumentation 的執行，避免每個 OS 重複跑相同案例。

Windows ARM64 保留原生 MSVC、模型別名及 SQLite 寫入失敗回復。macOS 核心測試涵蓋候選排序和專屬評分診斷，Linux／FreeBSD 各自以原生 system SQLite 驗證模型與檔案別名，Android 在真 emulator 驗證 bundled SQLite、觸控組字與 SELinux 的檔案別名限制作法，iOS 在 Simulator 驗證 SDK SQLite、C ABI 與觸控組字。每個 smoke 目標都記錄實際執行的 Rust 案例和 C ABI 檢查數。

iOS 核心 smoke 由 Xcode Cloud 的既有 `Default` 在合併到 `master` 後、封存前執行，測試通過才封存。PR 有需要時先在本機 iOS Simulator 執行相同測試。合併 PR #179 的提交 `0d2bc0a` 觸發建置 177，在 iOS 27.3 Simulator 使用系統 SQLite，通過 3 項 Rust 測試和 63 項 C ABI 檢查，並完成封存。GitHub 的 iOS 核心矩陣項目在這次驗證後移除。原生編譯、Simulator 和實機驗收各自記錄。[Xcode Cloud 建置 177 日誌](https://appstoreconnect.apple.com/teams/a2a81d44-eaae-4db3-b250-90bce1419e49/xcode-cloud/products/57067264-5AFA-4C43-B630-63B97F3C6B67/builds/42316f05-6a11-4582-a7fc-87b49fce262d/action/fbbe61d8-4952-4a8b-a92d-24c37d05198b/logs)

PR 的 macOS system SQLite、Rust 與 C ABI smoke 合併到 `Package macOS`，與前端、打包使用同一台 `macos-26` runner。`Guanyinma Core` 的 macOS job 僅在 master push 或手動核心驗證執行，PR 會略過，不重複配置 runner。核心 workflow 自身變更也會觸發 Package macOS，維持 PR 覆蓋；其他平台矩陣保留原參數。

`Package macOS` 的 `build` 與 `publish` 是互斥入口，共用同一組 steps：PR／一般測試使用唯讀 `build`；人工 Publish Release 或帶發布 tag 的手動封裝使用受 `release` 環境保護的 `publish`。一次 run 僅執行其中一個 job，正式發布會在同一 runner 依序完成核心／前端測試、建置、簽章、公證、原生驗證證明及上傳，不再把 App 上下載到第二台 runner。若環境設有核准規則，整個發布 job 開始前須先通過。PR 驗證與日後正式發布是不同次 run，各需一次 runner。

iOS 維持 Xcode Cloud 的既有 `Default`，其 hook 與封存流程保留。

## 觸發與驗證範圍

| 變更 | 必要流程 |
| --- | --- |
| 報告／manifest 更新，實際 KeyKey.db 沒變 | DB、manifest、來源與接線一致性驗證 |
| 正式 KeyKey.db bytes 或共用核心實碼 | Windows x64 完整核心與 96% 涵蓋率、各目標原生 smoke、受影響平台接合／封裝及 DB 工具驗證 |
| 一般平台前端 | 該平台入口 |
| iOS ci_post_clone.sh（文件不單獨觸發） | 本機 iOS Simulator 驗證；合併後由 Xcode Cloud Default 跑核心 smoke 和封存 |
| 共用 Emoji 來源 | 真正讀取該來源的平台：iOS KeyboardInput.swift 影響 iOS／macOS／Windows；SymbolEmojiSupplement.json 影響兩個桌面前端 |
| 發布、更新、簽章工具 | 共用 Python／語法檢查，以及相關原生平台的組態驗證 |
| Feed 內容 | feed／公開資產驗證；必要時 Windows 原生驗章 |
| Terraform | 基礎設施驗證 |

核心與平台入口排除無執行影響的 Markdown；DB 流程仍驗證作為建模／驗收輸入的文章，不能用全域 Markdown 排除規則略過它們。Git attributes 等全域建置輸入另依路徑規則處理。

Linux 的 staged smoke 在既有 24.04 full build／stage 完成後、任何 system install 前執行並獨立保存證據。source archive、system install、ASan／UBSan、套件升級／重裝、GTK3／GTK4／Qt6 與 22.04 最低 API 檢查均保留。合併 runner 不代表 staged 與 installed 測試可以互相代替。

合併的測試保留原參數與環境；一套失敗後其他獨立套件仍收集結果，失敗不轉成成功。Windows 強制 `KEYKEY_TEST_REQUIRE_SHORT_PATHS=1`，保留兩種 PowerShell 與 beta Settings 組態；原生／模擬器、ABI、SQLite provider 與封裝 variant 的產物不可混用。

```mermaid
flowchart TB
    PR[PR 變更] --> PATHS[依建置輸入與工具依賴觸發]
    PATHS -->|核心／正式 DB| CORE[Guanyinma Core 共 5 個 PR jobs]
    PATHS -->|Linux| LINUX[Linux CI：24.04 共用 build／stage；22.04 獨立驗證]
    PATHS -->|macOS| MAC[Package macOS：核心＋原生測試＋未簽打包，一個 job]
    PATHS -->|Windows／Emoji| WIN[Windows Build and Unsigned Inputs]
    PATHS -->|Android| ANDROID[Android Play Release：Debug APK＋unsigned AAB]
    PATHS -->|詞庫／報告| DB[Rebuild KeyKey database：validate]
    PATHS -->|工具／workflow| TOOLS[Desktop Release Tools]
    PATHS -->|公告| FEEDS[Sync Update Feeds：validate]
    PATHS -->|Terraform| TF[Terraform：validate]
```

此處的路徑篩選是各入口本身的事件規則，不另啟動總控 runner。以核心變更且影響全部平台估算，五個核心 jobs、兩個 Linux jobs、macOS／Windows／Android 各一個 job，以及 DB 一個 job，共 11 個需排 GitHub runner 的 jobs。實際以觸發檔案與執行結果為準，略過的工作與 reusable 呼叫本身不計入。

## 手動入口

原本的預設操作與 release_tag 使用方式保留。選定測試用途時可從既有入口執行：

- Package macOS：`checks=package` 執行建置與封裝，`checks=tests` 執行前端與原生工具驗證。測試用途不填 `release_tag`；正式發布沿用已 review／merge 的來源與人工 Publish Release 流程。
- Windows Build and Unsigned Inputs：`checks=package` 為原預設完整驗證與未簽封裝；`shared-data`、`signing`、`updater` 保留原獨立驗證用途。
- Android Play Release：手動預設 `operation=publish` 仍使用發布金鑰與 Play internal；`operation=verify` 只產生 APK／unsigned AAB，與 PR 驗證相同。
- Linux CI、資料庫重建及其餘正式發布／補救入口沿既有流程。

## 發布與信任邊界

PR 維持唯讀，不使用發布環境或其 secrets。macOS 建置與簽章共用同一 job 的工作目錄；其他既有同 run artifact handoff 保留。workflow 檔名、來源 commit、簽章與防過期部署檢查仍是發布契約。正式簽章、商店上傳、Terraform 操作、公告 PR 與 CDN 部署仍各自依既有事件、分支及 environment 條件執行。

```mermaid
flowchart TB
    RELEASE[維護者手動發布 GitHub Release] --> MAC[Package macOS：release 環境單一 job，測試→建置→簽章／公證→發布]
    RELEASE --> LINUX[Linux CI：完整驗證 → publish]
    MAC --> PM[Prepare macOS Stable Update：Ubuntu 驗證簽署證明並準備公告]
    LINUX --> PL[Prepare Linux Stable Update]
    PM --> PR[公告 PR]
    PL --> PR
    PR --> HUMAN[維護者 review／merge]
    HUMAN --> CDN[Sync Update Feeds：驗證後同步 CDN]
    WIN[Windows 未簽輸入] --> SIGN[本機簽章與人工發布]
    SIGN --> MIRROR[Mirror Signed Windows Release：verify → artifact → mirror]
    PLAY[手動 Android Play Release：operation=publish] --> GOOGLE[簽署 AAB → Play internal]
    SOURCE[詞庫來源 PR 合併] --> DB[可信 master 重建與 131 篇回歸]
    DB --> DBPR[產物／拒用報告 PR]
    DBPR --> HUMANDB[維護者 review／merge]
    XC[合併 master 觸發 Xcode Cloud Default] --> IOSCORE[iOS Simulator Rust／C ABI smoke]
    IOSCORE --> ARCHIVE[iOS device Archive／簽署]
    MANUAL[手動基礎設施操作] --> TF[Terraform plan／apply]
```

平台編譯、核心 runtime、Simulator／實機 UI 與安裝驗收是不同證據層級。合併工作不改變各平台原本的驗收要求。

macOS 原生驗證證明沿用 `update/metadata.py` 的 Ed25519 attestation：綁定完整原包雜湊、大小、版本、tag、source commit、最低系統版本與公告內容，公開證明及 detached signature 隨 Release 保存。Ubuntu 重新核對原 Release digest／checksum／build-info、官方成功 run 和已合併來源，再驗證證明；缺少、遭修改或對應不同原包時停止。舊 Release 沒有證明時須先在 macOS 本機驗證原包並補上證明，不能略過 Apple 驗證。公告仍透過 PR，由維護者 review／merge 後才同步 CDN。
