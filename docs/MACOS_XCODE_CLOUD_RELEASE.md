# macOS Xcode Cloud 建置與發布

macOS core、原生前端測試、App Archive、Developer ID 簽章、PKG、公證與 Gatekeeper 驗證由 Xcode Cloud 執行。GitHub Actions 使用 Ubuntu 啟動 Cloud、接收成品及發布 GitHub Release／CDN，之後準備更新公告 PR。Windows 的完整核心測試與 96% 涵蓋率門檻保留。

目前原始碼已接上此流程。首次 Cloud 實跑、憑證設定、最終 PKG 與安裝驗收仍須分別完成；本機測試不能代替這些證據。原 `Package macOS` workflow 保留為手動補救來源，仍維持停用。

## 流程與人工核准

1. 維護者 review／merge 工作分支，從已合併提交建立正式 `vX.Y.Z` 或 `vX.Y.Z-betaN` tag，再手動 Publish GitHub Release。沿用原發布版號與 tag 規則，不移動舊 tag。
2. `Start macOS Cloud` 使用受審閱的 master 工具核對 Release、tag 和已合併來源，透過 App Store Connect API 啟動 `KeyKey macOS Release` 的同一 tag。API 找不到 tag 時停止，可稍後手動重試。已經有正式 macOS 資產的 Release 不重新建置。
3. Cloud 執行原生 system SQLite 的 Rust／C ABI smoke、IMK、符號、輸入模式、候選、設定、更新工具與安裝器既有測試。測試失敗停止 Archive。完整 Windows 核心測試不搬到 Cloud。
4. 成功的 Archive 透過現有 `Installer/build.sh` 完成 Developer ID Application／Installer 簽章、公證、staple，以及實際 App／PKG 的身分、版本、架構、公鑰、詞庫與 Gatekeeper 驗證。只有 Apple `Accepted` 才繼續。
5. Cloud 以既有 Ed25519 更新金鑰簽出原生驗證證明及 Cloud 建置紀錄。七個固定成員的交接 ZIP 存入私有 S3，再呼叫 `Publish macOS Cloud`。該 token 僅需要本儲存庫 Actions write，不給 Cloud GitHub Release 寫入權。
6. Ubuntu 使用原 `release` 環境與 GitHub OIDC，下載固定 Cloud build 的物件。驗證證明、包與 SHA-256 後，再向 Apple 查核 Cloud build 為 COMPLETE／SUCCEEDED、非 PR，且 workflow、product、來源 commit 完全相符。才上傳相同 Release，並同步既有 CDN。
7. stable 發布成功後，`Prepare macOS Stable Update` 在 Ubuntu 驗證已發布原包、官方發布 run、Cloud 來源與原生證明，再使用原更新金鑰產生公告 PR。維護者親自 review／merge 後才同步 feed。beta 不自動推 stable 公告；原 `MACOS_UPDATE_METADATA_ENABLED` 開啟時，Ubuntu 沿用原生 attestation 產生 beta 候選供 review，不自動推進 feed。

`release` 環境目前的保護是 `master` 分支／`v*` tag 限制，未設定 Required reviewers。本流程保留「維護者手動 Publish Release」與「親自 review／merge feed PR」兩個人工接點；`environment: release` 本身不代表新增一次人工批准。若日後要加 Required reviewers，須另行明確設定。

## Xcode Cloud 設定

儲存庫只有 `Source/ci_scripts` 一個 Cloud 腳本目錄。共同 `ci_post_clone.sh` 與 `ci_post_xcodebuild.sh` 使用 Apple 提供的 `CI_PRODUCT_PLATFORM` 分流；iOS 交給 `ios-post-clone.sh`，保留原 Rust／DB 準備、build number 同步及 `Default`／master／Archive 的核心 smoke 條件，iOS post-xcodebuild 保持無額外動作。macOS 交給 `macos-post-clone.sh` 與 `macos-post-xcodebuild.sh`，不依賴另一個 `ci_scripts` 目錄。

以 `Source/Takao.xcodeproj`、共用的 `KeyKey macOS CI` scheme 建立兩條獨立 workflow，皆使用原生 Apple Silicon macOS Archive，不配置 TestFlight／App Store 上傳 post-action；正式外部發布由 Ubuntu 接手：

| Workflow | 用途及來源 | 可用憑證 |
| --- | --- | --- |
| `KeyKey macOS Build & Package` | 工作分支／PR／master 的測試與未簽 PKG 試跑 | 不提供正式簽章、更新、AWS user 或 GitHub 發布憑證；需要下載試跑包時才設定單次短效 S3 PUT URL |
| `KeyKey macOS Release` | 已 review／merge 的版本 tag；開啟相符的 manual tag start condition，讓 GitHub API 以 tag 啟動 | 下列正式 Cloud Secrets |

測試 workflow 可選配 Secret `KEYKEY_MACOS_UPLOAD_URL`：為該次試跑及完整來源 SHA 建立獨立物件的短效 S3 PUT URL，用於下載未簽 PKG，沒有正式桶或 GitHub 發布權限。未設定時略過上傳；URL 過期、格式不符或上傳失敗只記錄提示，不推翻已通過的測試與製包結果。正式 `KeyKey macOS Release` 仍要求私有交接上傳成功，失敗不得通知發布。

正式 workflow 不開放 PR、任意工作分支或排程來源。限制 workflow 編輯權限，憑證只配置在正式 workflow。腳本中的 tag 檢查是額外驗證，不能代替 Cloud workflow 的來源與權限限制。master／PR 測試條件涵蓋 `Source/Guanyinma`、macOS frontend、Xcode project、`Source/ci_scripts`、Installer、更新工具與正式 DB 等原有 macOS 建置輸入。

共用環境變數：

- `CARGO_HOME`：Cloud 的持續工具安裝位置，標準 runner 為 `/Users/local/.cargo`。
- `XCODE_XCCONFIG_FILE`：checkout 內 `Source/ci_scripts/macos-archive.xcconfig` 的絕對路徑；標準路徑為 `/Volumes/workspace/repository/Source/ci_scripts/macos-archive.xcconfig`。
- `KEYKEY_MACOS_AWS_REGION`：`ap-east-2`。
- `KEYKEY_MACOS_UPLOAD_BUCKET`：Terraform 的 `macos_cloud_artifacts_bucket_name` 輸出。

正式 Cloud workflow 的 Secrets：

| Secret | 用途 |
| --- | --- |
| `APPLE_DEVELOPER_ID_P12`、`APPLE_DEVELOPER_ID_P12_PASSWORD` | 原 Developer ID Application／Installer 身分；只匯入當次暫存 keychain |
| `APPLE_ID`、`APPLE_TEAM_ID`、`APPLE_APP_SPECIFIC_PASSWORD` | 沿用原 notarytool 公證設定 |
| `UPDATE_ED25519_PRIVATE_KEY_PEM` | 沿用正式更新金鑰，簽出原生驗證證明與建置紀錄，不更換產品公鑰 |
| `KEYKEY_MACOS_AWS_ACCESS_KEY_ID`、`KEYKEY_MACOS_AWS_SECRET_ACCESS_KEY` | 專用 `keykey-macos-cloud-upload` 身分，只准寫入私有暫存桶的 `macos/*`，沒有讀取、刪除或 CDN 權限 |
| `KEYKEY_MACOS_GITHUB_ACTIONS_TOKEN` | 限定 polobread/KeyKey、Actions write，用於啟動 Ubuntu 接收工作 |

Cloud 自動簽章身分無法直接取代 `codesign`／`productbuild` 所需的 Developer ID 私鑰，因此沿用原可匯出的 P12。[Apple DTS 說明](https://developer.apple.com/forums/thread/799215)

Apple 指出自訂腳本產生的檔案不會自動包含在 Cloud 可下載 artifacts；本流程在同一次 post-xcodebuild 中製包、驗證和上傳，沒有依賴不同 hook 之間的自訂暫存檔。測試執行結果保留於 Cloud 日誌，Ubuntu 依 Apple API 的整個 workflow 成功結果判斷。[Apple 自訂腳本](https://developer.apple.com/documentation/xcode/writing-custom-build-scripts)

## GitHub 與 AWS 設定

GitHub repository Variables 和 `release` 環境各配置：

- `KEYKEY_MACOS_RELEASE_WORKFLOW_ID`：正式 Cloud workflow UUID。
- `KEYKEY_MACOS_CLOUD_PRODUCT_ID`：macOS Cloud product UUID。

GitHub repository Secrets 和 `release` 環境各配置 `APP_STORE_CONNECT_KEY_ID`、`APP_STORE_CONNECT_ISSUER_ID`、`APP_STORE_CONNECT_PRIVATE_KEY`。repository 層供只執行 master 工具的 Start workflow 使用；release 層供接收及公告工作核對 Cloud 成功紀錄。使用具有所需 Cloud build 讀取／啟動權限的團隊 API key。

`release` 環境另配置 `KEYKEY_MACOS_UPLOAD_BUCKET`，其餘 AWS mirror Variables 與 `UPDATE_ED25519_PRIVATE_KEY_PEM` 沿用現有設定。保留既有 master／tag 分支限制。

`terraform/infra` 沿用既有 state／部署 role，加入私有暫存桶、Cloud PutObject-only user，以及原 GitHub release role 的暫存讀取權。先審閱完整 Terraform plan，再由維護者授權從 master apply。存取金鑰由維護者另外建立／輪替並配置至 Cloud，不放入 Terraform state、repository 或建置產物。

暫存物件使用 `macos/<完整來源 SHA>/<Cloud build UUID>/keykey-macos-cloud-artifacts.zip`；條件式新增，避免覆寫同一建置。桶阻擋公開存取、SSE-S3 加密、七天後刪除。公證失敗時只保存私有診斷，不通知發布。正式 Release／CDN 成品不受暫存到期影響。

## 重試與回復

- Cloud build 失敗：先查看 Cloud 日誌及該 build 私有的 `notarization-failure.zip`。失敗 build 不發布；修正來源需沿既有新 tag／版本政策。
- Cloud 成功但 GitHub 通知失敗：在暫存到期前手動執行 `Publish macOS Cloud`，填同一 tag、來源 SHA 與 Cloud build UUID。必須沿用同一份包。
- Ubuntu 發布或 CDN 同步失敗：重跑同一份交接；同名安裝包只接受相同 digest，不覆寫不同 bytes。build-info 可在驗證同一份 Cloud 報告後更新發布 run 紀錄。
- stable 公告失敗：手動執行 `Prepare macOS Stable Update`，沿用 Release 上的原包與證明，不重建安裝包。舊版沒有 Cloud 證明的資產仍須在 macOS 本機使用既有工具做原生驗證及公告。
- Cloud 遷移回復：暫停新的 Start／Publish Cloud workflow，必要時由維護者重新啟用原 `Package macOS` 手動入口；現有 GitHub Release、CDN bytes、正式 DB 及已安裝使用者資料保持原樣。

## 驗證

本機先跑既有測試、Cloud 交接與發布失敗路徑測試、shellcheck、actionlint、Terraform schema／format，以及隔離的 macOS Archive／未簽 PKG。先在隔離環境驗證共同 hook 的平台分流、iOS 原有準備與 smoke 條件，以及一般測試上傳的缺少／失敗／成功路徑；部署後再核對 macOS 與既有 iOS Default 都從共同入口執行正確的 helper。之後必須另外完成正式 Cloud workflow，保存來源 SHA、build UUID、測試、公證 ID、最終 PKG SHA-256、原生驗證與發布結果。

本次封裝入口變更的最終安裝驗收依 AGENTS：可恢復 VM 的全新安裝、既有正式 1.3.7 的手動升級，以及輸入法內下載／驗章／管理員授權／安裝三條路徑。含未提交修正的本機包不能當成正式來源已驗收。
