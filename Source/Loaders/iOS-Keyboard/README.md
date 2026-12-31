# iOS 鍵盤

候選清單會在分頁前檢查系統與後備字型，隱藏確定無法顯示的字詞；觸控、數字選字、翻頁及浮動候選使用同一份結果。檢查依字素進行，保留系統可顯示的補充平面漢字、Emoji 與變體基字，不會把整個多字詞當成單一連字檢查。結果只快取在程序記憶體，不寫入偏好或詞庫；OS 升級／程序重啟會重新判斷，按「重設好打注音學習紀錄」也會清除。iOS App 的重設會在鍵盤下次開啟時套用。此功能只過濾候選，不修改模型、詞頻或使用者自訂詞。


一般使用者的 App Store 下載、啟用、試打與實體鍵盤操作，請先看[《iPhone、iPad 安裝與使用指南》](../../../IOS_INSTALL.md)。實際可下載版本以 App Store 頁面為準。一般使用者可直接從 App Store 下載。以下是開發與測試資訊。

琦琦輸入法的 iOS 版：一個 custom keyboard extension，加上帶安裝引導與實體鍵盤編輯器的
容器 App。兩個入口固定使用 **Guanyinma（Rust）單核心**，不再建置舊 Swift 引擎，
也不提供核心選擇或失敗回退。舊 Swift 資料不自動匯入、修改或刪除；App 設定與鍵盤自己的
偏好沿用既有 App Group revision 規則。架構、資料路徑與建置責任見
[Guanyinma iOS 接合](../../../docs/GUANYINMA_IOS_ADAPTER.md)。

目前來源版號為 1.5.7。Guanyinma（觀音嬤）為六平台共用核心。App／extension 的資料升級、archive、宿主及手機／平板版面驗收與送審條件見 [1.5.1 發布準備](../../../docs/CROSS_PLATFORM_V1_5_1_RELEASE.md)。Simulator 或核心測試通過不代表商店版已完成驗收。

App 與鍵盤 extension 的原始碼版本由 Xcode project 的
`MARKETING_VERSION` 統一設定，Simulator 封裝流程也從此讀取版號。
首頁會從 container app bundle 的 `CFBundleShortVersionString` 顯示目前版本，避免畫面
版號和 Xcode 的 `MARKETING_VERSION` 失同步。

為熟悉五排標準注音鍵位的使用者保留完整排列與固定 `1–9` 候選位置，讓輸入延續
肌肉記憶。觸控好打注音使用單排中文組字格，中文與省略聲調的中文預覽即時顯示於 App，
可點句中音節重新選字；未完成注音／拼音留在鍵盤，不寫入 App。虛擬 Enter 加寬並保留列尾位置。

鍵盤設定可選「好打注音」、「傳統注音」、「倉頡」或「簡易」，新安裝預設好打注音。好打注音以同一份
`KeyKey.db` Bigram 模型連續組句，輸入下一個音節前不必先選字；觸控鍵盤的 Enter／搜尋／
前往在有組字時只確認文字，組字區清空後再按才執行欄位動作。組字列中間的音節仍可選字。傳統注音維持原本
逐字選字與關聯詞流程。倉頡與簡易也共用這些候選、翻頁、關聯詞與送字流程；
點觸控鍵盤的「設」，或從容器 App 首頁直接開啟對應鍵盤設定，即可選擇四種輸入法。
中文在按 Enter 前已同步至 App；網站改字後，能辨識的宿主變動會停止舊組字的後續替換。
「選擇輸入法」後的「繁體中文轉簡體」預設關閉。開啟後，送出的中文字會轉成簡體，組字與候選維持繁體。
觸控鍵盤第二排末端的 `@` 鍵輸出半形。倉頡與簡易的 A–Z 顯示對應字根。

倉頡／簡易直接查詢同一份唯讀 `KeyKey.db` 的 `Generic-cj-cin`／
`Generic-simplex-cin` 表。倉頡最多五碼，支援 `?`／`*`；簡易最多兩碼、滿碼查詢。
預設依 macOS：倉頡錯碼清除及選字排序開啟、滿五碼查詢關閉；簡易保留錯碼、
固定候選順序。簡易即時候選預設關閉，啟用時與錯碼清除互斥。倉頡的虛擬主鍵標點使用半形，
實體鍵盤可選原始、半形或混合標點。選字排序保存在各輸入入口的私有 Guanyinma 資料庫，不修改內建字表。
倉頡虛擬鍵盤的「即時候選」與「未打完也能選字」新設定缺值時預設開啟，保留舊版已儲存的即時候選選擇。
一至四碼先列完整碼候選（原排序），後接前綴候選；前綴使用既有 1,500 字排名，未收錄字沿原字表順序，
過濾缺字與去重後最多 36 字，五碼僅列完整碼。只剩一字也不因預覽而自動送出。
即時候選與錯碼清除互斥，開啟其中一項會關閉另一項；空白單頁選首字、多頁翻頁，Enter／點選確認。
虛擬與實體的兩個候選開關分開保存；實體鍵盤缺值時兩項預設關閉，既有即時候選選擇保留。
App 首頁的「琦琦輸入法設定」區塊直接提供「虛擬鍵盤調整設定」與「實體鍵盤調整設定（App 編輯器）」兩個入口，沒有中間總覽頁；按「完成」回首頁。兩頁各自提供倉頡及簡易選項。實體編輯器的齒輪與輸入法選單調整實體組；extension「設」頁只調整虛擬組。
設定以同頁可收合群組整理，開啟時預設收合。App 的虛擬設定及鍵盤「設」提供「注音與選字」、
「倉頡與簡易」、「外觀與操作」；實體設定只提供前兩組。輸入法與繁簡維持在群組上方，
不需要展開就能切換。群組展開狀態不改變鍵盤高度或直橫式的保存值。
「倉頡與簡易」展開後直接顯示各選項開關，倉頡標點使用同列分段選項，不再開第二層選單。
即時候選與錯碼清除互斥；關閉即時候選時，「未打完也能選字」停用但保留原勾選。
每項說明由同列的 ⓘ 開啟，調整開關會原地更新相關選項，保留群組展開與捲動位置。App 同級選項使用一致字體與藍色資訊按鈕，鍵盤內配合原有配色。
繁簡開關與「字體大小」都有同列 ⓘ；標準字體大小保留英文鍵位提示，中、大與特大隱藏提示並放大主字。
實體組開啟「未打完也能選字」後，輸入竹大即可用畫面上的數字選「喬」，支援 Page Up／Page Down、退格重查與 Enter 確認。

「未打完也能選字」依賴即時候選；即時候選關閉時，此選項變灰且不生效，但保留原勾選。錯碼清除亦由虛擬／實體各自保存。

試打步驟與目前驗證範圍見[手機倉頡前綴試用](../../../docs/MOBILE_CANGJIE_PREFIX_TRIAL.md)。

四法演算法、排序、學習與組字邊界由 Guanyinma 共用無 UI 測試驗證；iOS 只補 FE 設定、
座標、一次性宿主效果及字型／儲存串接測試。

候選列與組字格的字體／清空渲染另用真實 UIKit Simulator 驗證，直接讀取目前產品的按鈕類別，
檢查四種字體、空白格與字體切換後的可見標籤及渲染像素。先啟動專用模擬器，再執行
`python3 Tests/run-strip-rendering-tests.py --device SIMULATOR_UDID --output /path/on/external-ssd`。
同一入口另以完整產品 `KeyboardView` 執行三版面、四字級、手機／平板／寬螢幕的直→橫→直尺寸轉換，
並在外層尺寸不變時調整底部留白，讓 UIKit 自行重新排版子列，核對最終鍵帽範圍與實際 UIFont。
這可捕捉子列尺寸已更新、共用字級仍停在前一版面的問題；測量時不額外觸發外層排版。
`--negative-control /path/to/previous/KeyboardView.swift` 可確認舊碼確實失敗。
若 Simulator 暫時無法使用，`--compile-only --output /path/on/external-ssd` 只產生編譯證據，不能算執行通過。
此測試不建立輸入 session，不能代替鍵盤 extension 的輸入、刪除與系統旋轉接合測試。

App 的虛擬與實體設定子頁分別保存輸入法、注音配置、繁簡、好打注音省略聲調、
空白鍵選字、上下文選字，以及倉頡／簡易的全部選項。升級時，各入口原本生效的設定
會一次保留到對應子頁；新增的實體省略聲調預設關閉，不會沿用舊觸控鍵盤的開啟狀態。

「好打注音使用空白鍵選字」預設關閉。虛擬與 App 內實體編輯器關閉空白選字時依末音節狀態處理空白鍵：
省略聲調的末音節尚未定調時，空白只指定末音節一聲，前面聲調條件保留；末音節已有聲調
或明確選字後，空白插入真正空格，仍可繼續組字及回頭選字。開啟後可用空白完成讀音、
開候選及翻頁。虛擬鍵盤「設」現在可即時改虛擬組；實體編輯器由齒輪改實體組。
選項右側的 ⓘ 說明用途。未完成組字時，輸入規則設定會等目前組字及待送文字完成後生效；
繁簡切換則立即影響接下來送出的文字，不會提早確定或改動已送文字。

「虛擬鍵盤調整設定」頂端保留「套用到鍵盤」，一次套用 App 內的虛擬鍵盤預設與關聯詞詞庫；
重新叫出鍵盤後讀取，不重套實體鍵盤編輯器的輸入設定或其當下詞庫選擇。虛擬與實體的套用修訂各自保存。
只在 App 更改其中一項，會覆蓋同組該項較早的私有選擇；按「套用到鍵盤」才會重套全部虛擬預設。
App 的實體設定會在返回或重新開啟編輯器時讀取。鍵盤「設」及編輯器內的調整仍保存在各自私有資料，
不用完整取用、不會反向改寫 App 預設，也不會把兩邊的詞庫學習資料複製合併。
虛擬鍵盤的上下緣高度依方向私有保存，請在鍵盤「設」預覽調整，不受 App 套用按鈕影響。
關聯詞詞庫、自訂詞管理及學習重設集中在首頁同一區塊，不在兩個設定子頁重複列出。
App 重設學習前會確認範圍：立即重設 App 內實體編輯器，鍵盤在下次開啟時重設，自訂詞保留。
鍵盤內的重設只影響該鍵盤，ⓘ 說明範圍並保留再次點擊確認；套用按鈕旁的 ⓘ 說明用途。

在 App 首頁點「關聯詞詞庫」可選個別詞庫，也可快速切換成全部啟用、僅小麥注音或
全部關閉。頁面顯示上次從 App 設定的選擇。若舊版曾在鍵盤「設」頁調整，該選擇會
保留到你在 App 的「關聯詞詞庫」重新選擇為止。點任一快速選擇即可重新套用。

容器 App 的「管理好打注音自訂詞」可新增、編輯、刪除詞句，也可匯入／匯出 macOS
`MJSR version 1.0.0` 檔案的自訂詞段落。輸入每字一組注音，例如 `ㄋㄧˇ ㄏㄠˇ`，
或用標準鍵位 `su3cl3`。自訂詞 publication 存在 App Group，鍵盤只讀取並同步到私人 Rust 詞庫；好打注音在明確
選字後學習候選與相鄰詞關係。因為維持 `RequestsOpenAccess = false`，鍵盤的學習資料
只存於鍵盤自己的沙箱，App 內實體鍵盤編輯器的學習資料也獨立儲存。鍵盤「設」頁可重設
鍵盤學習紀錄；重設不刪自訂詞。macOS 匯出檔內加密的學習資料區塊不會匯入行動版。

![iPhone 備忘錄中已輸入請假要去哪裡玩呢去海邊，鍵盤上方保留最近九個可修改的組字格](../../../docs/images/keykey-ios-v130-smart-typing.png)

實機輸入「請假要去哪裡玩呢去海邊」時，備忘錄欄位已有整句文字；最前面的詞組
「請假」已移出可修改範圍，後面的九個音節仍可點選候選。切換 App 或輸入法時，
已寫入欄位的中文字不會因組字列消失而遺失。

```
KeyKeyEngine/     Swift FE 介面、publication 與 Guanyinma C ABI adapter
ContainerApp/     容器 App（安裝引導、實體鍵盤編輯器）
Keyboard/         UIInputViewController extension
KeyKeyiOS.xcodeproj
```

## iPhone Duo

鍵盤依水平／垂直 size class 調整，regular-width iPhone 採用寬版內容上限；鍵盤與設定頁
分別遵守自己的安全區。尺寸、半折回呼的實測結果、診斷開關與驗證限制見
[iPhone Duo 適配與驗證](../../../docs/IOS_IPHONE_DUO_ADAPTATION.md)。

## 注音鍵盤配置

首頁的鍵盤設定入口、鍵盤「設」及 App 內實體鍵盤編輯器提供標準、許氏、漢語拼音、倚天及倚天 26 鍵，
預設標準，好打與傳統注音共用。許氏虛擬鍵盤使用英文 QWERTY 鍵帽，
例如 `nef` 輸入 `ㄋㄧˇ`，切回標準會恢復注音雙標籤。
倚天顯示注音鍵帽，例如 `ne3` 輸入 `ㄋㄧˇ`。倚天 26 鍵使用英文字母鍵帽，例如 `nej` 輸入 `ㄋㄧˇ`。
漢語拼音使用 QWERTY 鍵帽，每個音節以空白鍵完成一聲，或按 `2`、`3`、`4`、
`5` 完成二聲、三聲、四聲、輕聲。例如好打注音輸入 `ni3hao3` 可得到「你好」；
傳統注音輸入 `zhong` 再按空白鍵可選「中」。`ü` 可輸入 `v`，刪除鍵可修改未完成的拼音。
在鍵盤「設」或 App 首頁開啟對應鍵盤設定，即可調整「好打注音省略聲調」，預設關閉。
標準注音輸入 `ㄋㄧㄏㄠ`、許氏輸入 `nehw`、漢語拼音輸入 `nihao`、倚天與倚天 26 鍵輸入 `nehz`。鍵盤會自動切分音節，
把「你好」放進單排 11 格組字區，並即時同步中文至 App。點一格可單獨換字，繼續輸入時會從句尾接下去。
第 12 個音節完成時，最前面的完整詞段擠出並固定；後續改選及組字退格只修改剩餘尾段。原始讀音不寫入 App。
也能照常輸入聲調。五種鍵盤共用這個開關，切換鍵盤時會保留設定。

iOS 系統鍵盤 extension 仍只接收觸控；外接鍵盤使用 App 內實體鍵盤編輯器。

完整字體／外觀組合量測另有手動 `KeyKeyTypography` test plan，不加入預設功能測試。
明確指定實機或模擬器後，使用 `KEYKEY_TYPOGRAPHY_MEASUREMENT` 專用編譯旗標，
在真正鍵盤 extension 的宿主視窗內，透過原設定 delegate 回呼切換四種輸入法、三種版面、
三種鍵帽間隔、四級字體、兩種刪除鍵位置及直橫式，共 576 組；再加入英文及數字／符號共 288 組。
每組讓宿主完成排版後量測原生 UIView／UIFont，保存鍵區、視窗、底部位置、主字級、左右空白與模式標籤完整性。
另外透過實際設定 UI 切換並保留三種版面、四級字體的直橫式截圖。這是無組字時的外觀矩陣，
不代表 864 次完整宿主文字輸入交易，也不取代既有組字／候選冒煙測試。
iOS 沒有 Android 的「整合底部控制鍵」開關。測試會操作裝置及偏好；實機執行前先備份，結束後恢復。
一般 Debug／Release 建置不包含批次入口或診斷標籤。

```sh
xcodebuild test -project KeyKeyiOS.xcodeproj -scheme 'chichi77 KeyKey' \
  -testPlan KeyKeyTypography -destination 'platform=iOS,id=DEVICE_UDID' \
  'OTHER_SWIFT_FLAGS=$(inherited) -D KEYKEY_TYPOGRAPHY_MEASUREMENT' \
  -maximum-test-execution-time-allowance 1800 \
  -default-test-execution-time-allowance 1800 -resultBundlePath /tmp/KeyKeyTypography.xcresult
```

## 建置

```sh
python3 ../../Distributions/Takao/DatabaseCooker/verify-smart-mandarin-db.py \
  ../../Distributions/Takao/CookedDatabase/KeyKey.db
xcodebuild -project KeyKeyiOS.xcodeproj -scheme "chichi77 KeyKey" \
  -configuration Debug -destination 'platform=iOS Simulator,name=KeyKey iOS 26 iPhone 17 Pro' \
  CODE_SIGNING_ALLOWED=NO build
```

建置需要已安裝 `Source/Guanyinma/rust-toolchain.toml` 指定的 Rust toolchain、同版本 `rust-src` 與對應 iOS
target。Xcode 先建置共用 Rust 靜態庫再連結 App 與 extension；不執行完整核心測試。

`KeyKey.db` 是版控內的共用建置輸入。Xcode Cloud 會自動執行
`Source/ci_scripts/ci_post_clone.sh` 依 `CI_PRODUCT_PLATFORM=iOS` 轉交既有的
`ios-post-clone.sh` 驗證資料庫，並以 `CI_BUILD_NUMBER` 同步容器 App 與
Keyboard extension 的 build number；本機建置維持專案內的預設 build number。
Cloud post-clone hook 優先沿用既有 `rustup`；缺少時下載官方固定版本的 `rustup-init`，
通過版控內 SHA-256 校驗才執行，再準備鎖定 toolchain、`rust-src` 與 iOS targets。
不修改 shell 啟動檔；後續 Xcode 建置沿既有 Cargo 路徑尋找規則使用工具。完整前置要求見
[Guanyinma iOS 接合](../../../docs/GUANYINMA_IOS_ADAPTER.md)。

少量 Swift 串接／設定測試不需要模擬器；從本目錄以 host wrapper 準備 Rust 靜態庫：

```sh
bash ../../Guanyinma/tools/test-ios-swift-package.sh --filter KeyboardLayoutProfileTests
bash ../../Guanyinma/tools/test-ios-swift-package.sh --filter GuanyinmaIntegrationTests
```

完整 Rust／C ABI CI 驗證只在 `guanyinma-core.yml`；iOS workflow 直接編譯核心，保留少量
FE 串接冒煙。Mac 上的 Swift 測試不代表真正 keyboard extension 宿主已驗收。

容器 App 的購買流程測試也可在 Mac 執行；在本目錄執行：

```sh
KEYKEY_SWIFT_PACKAGE_PATH="$PWD" \
  bash ../../Guanyinma/tools/test-ios-swift-package.sh --scratch-path /tmp/keykey-supporter-flow-tests
```

測試直接編譯 `ContainerApp/SupporterStore.swift`，以替代的商店介面驗證商品載入失敗與
重試、購買／恢復／載入互斥、取消與錯誤後解除忙碌，以及授權快取更新。
這些測試只驗證購買流程的 FE 契約，不啟動 keyboard extension，也不取代核心測試；仍須另用
Sandbox Apple ID 驗證真實交易與 App Store Connect 商品設定。

### UI 測試分流

shared scheme 的預設計畫是 `KeyKeyFunctional`，明確列出一般 iPhone／iPad 的回歸案例，
不自動包含整個 UI test target。新增 UI 測試時也要選擇所屬計畫。

| 計畫 | 用途與前置條件 |
|---|---|
| `KeyKeySmoke` | 少量 App 啟動、設定與授權頁冒煙 |
| `KeyKeyFunctional` | 一般輸入、四組外觀設定、候選、九／十音節與直橫切換 |
| `KeyKeyDuo` | 明確選用的寬版分離案例；需要已展開的 Duo 內螢幕或足夠寬的 iPad |
| `KeyKeyDuoDiagnostics` | Device Hub 保留目前姿態的量測與原生鍵盤對照；使用 Debug Simulator，探針需要支援的系統版本 |
| `KeyKeyHeartSutra` | 獨立、手動選用的傳統注音長文與 CIN 順位檢查 |

模擬器執行 UI 測試時保留 App／extension 的 App Group entitlements；可使用 ad-hoc 簽章。
`CODE_SIGNING_ALLOWED=NO` 僅供編譯檢查，不能驗證共享設定或自訂詞 publication。

Duo 計畫包含加入琦琦鍵盤的共同前置。原生鍵盤對照另需先加入系統注音；
它驗證的是輸入測試頁面，並非 Safari。姿態診斷不替使用者開闔或旋轉 Device Hub。
一般旋轉回歸只使用支援的直／橫方向，依測試 App 本身旋轉前後的 frame 驗證，
不依賴 Debug 模擬器探針，也不把螢幕寬高比當成所有裝置的方向定義。
九／十音節及每頁九個有效候選是輸入契約；十一／十二格與六＋六是既有 profile 的專屬版型，
不作為所有後續 profile 的通用前提。

```sh
KEYKEY_IOS_TEST_DEVICE='YOUR_SIMULATOR_UDID' bash run-simulator-tests.sh --functional-host
KEYKEY_IOS_TEST_DEVICE='YOUR_SIMULATOR_UDID' bash run-simulator-tests.sh --functional
```

這兩個模式會為所選 Simulator 準備 `Tests/with-simulator-hid.py`。目前 iOS 26 的 XCTest
字串 Forward Delete／Return 不會送到 App 的非文字 responder；host helper 使用目前 Xcode 的
SimulatorKit 對精確 UUID 發送完整 HID Down／Up。helper 只在測試期間開啟 loopback 臨時埠，
不發 macOS 全域鍵盤事件，也不連入實機；原生工具與私有 API 皆不連入 App／extension。

直接使用 `xcodebuild` 時，需以相同 wrapper 包住命令，指定已開機的 Simulator：

```sh
python3 Tests/with-simulator-hid.py --device 'YOUR_SIMULATOR_UDID' --output /tmp/keykey-ios-hid -- \
  xcodebuild test -project KeyKeyiOS.xcodeproj -scheme 'chichi77 KeyKey' \
  -testPlan KeyKeyFunctional -configuration Debug \
  -destination 'platform=iOS Simulator,id=YOUR_SIMULATOR_UDID' \
  CODE_SIGNING_ALLOWED=YES CODE_SIGN_IDENTITY=-
```

未準備 bridge 時，三項需要 Delete／Return 的新編輯器案例會明確略過；執行腳本將任何略過視為失敗。
SimulatorKit 不相容時直接回報失敗，不以螢幕按鈕代替送鍵。此驗證仍不代表真正 USB／藍牙傳輸已通過。

地球鍵當機及系統生命週期交接仍依既有研究列為已知問題。明確按「▼」收鍵盤已採
只確認完成文字、取消未完成注音與未選字根的規則；這不代表其他系統交接已跨 App 驗收。

### USB 真機安裝

從儲存庫根目錄執行，使用已配對的 iPhone／iPad、Xcode 開發者帳號及可用的
開發簽章。`devicectl list devices` 顯示的真機 UDID 用於指定裝置：

```sh
xcrun devicectl list devices
keykey_device_id="YOUR_IPHONE_UDID"
xcodebuild -project Source/Loaders/iOS-Keyboard/KeyKeyiOS.xcodeproj \
  -scheme 'chichi77 KeyKey' -configuration Release \
  -destination "platform=iOS,id=$keykey_device_id" \
  -derivedDataPath Installer/local-builds/ios-device build
xcrun devicectl device install app --device "$keykey_device_id" \
  'Installer/local-builds/ios-device/Build/Products/Release-iphoneos/chichi77 KeyKey.app'
xcrun devicectl device info apps --device "$keykey_device_id" \
  --bundle-id io.github.polobread.inputmethod.chichi77.ios --include-default-apps
xcrun devicectl device process launch --device "$keykey_device_id" \
  io.github.polobread.inputmethod.chichi77.ios
```

安裝後核對裝置上的名稱與版號。App 和鍵盤 extension 皆為「琦琦輸入法」，版號須與所建置的來源一致；
本機 build number 使用專案預設值，Xcode Cloud 則使用 `CI_BUILD_NUMBER`。
USB 開發簽章安裝與 App Store／TestFlight 發行是不同流程。

首次在一台新機器上需要先取得模擬器 runtime：`xcodebuild -downloadPlatform iOS`。

### 本機 MacBook 心經長文測試

在開發機的 iOS 17 Simulator 執行 shared scheme `chichi77 KeyKey` 的
`KeyKeyHeartSutra.xctestplan`。測試會在乾淨 Simulator 透過「設定」加入並切換到
琦琦輸入法 keyboard extension，明確選擇滿版、標準／傳統注音並關閉全部關聯詞庫，逐字點完 268 個心經注音字與標點；
每字檢查提交後全文前綴和候選絕對順位，最後在 `.xcresult` 留下 `ios.txt` 與
`ios.positions.tsv` attachments。若鍵盤沒真正啟動會失敗，不能以 skip 當通過。

```sh
python3 ../../../tests/generate_ios_heart_sutra_fixture.py --check
xcodebuild test -project KeyKeyiOS.xcodeproj -scheme 'chichi77 KeyKey' \
  -testPlan KeyKeyHeartSutra -configuration Debug \
  -destination 'platform=iOS Simulator,name=KeyKey iOS 17 iPhone 12' \
  -resultBundlePath "/tmp/keykey-ios-heart-sutra-$(date +%Y%m%d-%H%M%S).xcresult" \
  CODE_SIGNING_ALLOWED=YES
```

測試資料由 `tests/generate_ios_heart_sutra_fixture.py` 從共用原稿及 CIN 產生並編入
UI test。若心經稿或字表變動，先在 repository 根目錄執行
`python3 tests/generate_ios_heart_sutra_fixture.py` 更新它。本機乾淨 iOS 17.0
Simulator 的自動加入及切換已有 2/2 測試通過；iOS 26.5 Simulator 雖能加入鍵盤，
但既有切換測試被系統略過。這個完整測試保留給開發機執行，不列入 Xcode Cloud。

送審用的 iPhone 16 Plus 實機錄影步驟見
[`IOS_APP_REVIEW_RECORDING_PLAN.md`](../../../docs/IOS_APP_REVIEW_RECORDING_PLAN.md)。

## 與其他平台的差異

- **調整鍵盤高度**位於鍵盤的「設」內，在「版面」前一項。拖曳上緣或下緣時，另一邊會保持原位。
  下緣貼齊底部安全區時可向上拉，向下則停在安全區。可直接試按鍵帽，按「完成」保存，
  「取消」回到原本的高度，「恢復預設」重設目前方向。直式與橫式分開保存於鍵盤內，
  不需開啟完整取用。
- **輸入演算法使用 Guanyinma Rust 單核心**，Swift 保留 iOS frontend 與 C ABI 接合。
- **資料層使用預先產生的共用 `KeyKey.db`**；建置只驗證並複製，不 cooker。
  keyboard extension 的記憶體限制與真實宿主驗證需獨立檢查，host 測試不能代替。
- 讀音與資料庫 query 編碼由 Guanyinma 共用 codec 處理；Swift 只正規化詞庫欄位輸入。
- **鍵盤外觀**：App 與鍵盤「設」面板都在「候選字底色」後提供四組獨立分段選項：
  版面「標準／對齊／對齊分離」、鍵帽間隔「小／中／大」、字體「標準／中／大／特大」、刪除鍵位置「右側／下方」。
  「設」只保留設定入口，不提供長按選版面的選單。沒有既有偏好時，iOS 預設為標準、小、標準、右側。
  「標準」（`standard`）沿用交叉排列；「對齊」（`aligned`）沿用原滿版及 Duo 寬螢幕滿版；
  「對齊分離」（`aligned-split`）在一般 iPhone、iPad 與 Duo 共用十二欄設計，保留中央空隙與左右空白鍵。
  每個版面都有直橫式及注音、倉頡、簡易、英文、數字符號五種擺法，Shift 是各擺法內的版本。
  方向取自目前視窗。調整版面、間隔、字體及刪除鍵位置時，維持目前方向所設定的鍵盤高度。
  小間隔使用各版面原有鍵帽，中、大間隔把可見鍵帽面積縮至 90%、80%，不改文字中心、字級或點擊範圍。
  中、大、特大保留同一按鈕與鍵序，只顯示主字；只有標準字體保留英數小字，其位置不受聲調大小影響。
  「符」「設」「空白」及標點等功能鍵在放大字體時，文字仍於原按鍵內置中。
  主字依目前「ㄖ」鍵的可用寬高與實際 UIFont 量測換算，手機、平板與直橫式均重新計算；特大使用完整鍵內空間，標準先保留英數小字所需空間，中、大在兩端間等比例放大。
  注音、倉頡／簡易字根、英文、數字與全形標點共用主字級，聲調保留既有相對比例；分離版面左右「空白」也使用相同字級，不各自撐滿。
  舊大字偏好會對應到特大；新的四級設定以獨立偏好保存，保留舊值不覆寫。
  候選字、組字列及未完成讀音也隨四級字體調整，文字會依原格框縮放，候選序號與格數不變。
  標準版面前三列偏移 0、1/3、2/3 欄；注音的ㄈ列從最左開始。
  倉頡／簡易的最下方字根列右移一個完整鍵寬，「重」位於原「難」的位置，並移除該列的「/」；
  右端刪除／Shift 與其餘列保持原位置，直橫式一致。末端功能鍵補齊剩餘寬度。
  刪除在右側表示 Enter 上方；刪除在下方表示 Enter 左側，與 Shift 互換，不改引擎按鍵語意。
  既有樣式會轉成對應組合；舊「滿版間隔」的 90%、85% 分別對應中間隔 90%、大間隔 80%。
  App Group 仍依每項設定的修訂規則同步；extension 的私有偏好不要求完整取用。
  設定變更保留組字與候選，標準及許氏維持原有鍵位。
  對齊分離的組字、候選及按鍵列一起保留中央空隙。所有寬度與直橫式的主按鍵都為左右各六格，含「，」「。」「、」「？」；
  組字區仍為十一格（左六、右五），最後位置提供「▼」收鍵盤，英文與傳統注音亦可使用。
  分離版面的隱藏候選列維持十二個控制項：上一頁、九個候選、下一頁與「×」，不增加引擎候選數。
  Duo 的 extension 尚無可用折疊回呼，因此不依折疊狀態自動更換版面。
- **收鍵盤**：明確按「▼」時確認已完成文字，取消未完成注音與未選字根；傳統注音有完整候選時確認目前反白字，倉頡／簡易的未選即時候選不自動確認。對齊分離維持上方收鍵盤按鈕，其他配置保留系統原有控制。
- **`RequestsOpenAccess = false`**：不連網，鍵盤可唯讀 App Group 的設定，
  鍵盤內修改的設定與學習資料則存在 extension 自己的沙箱。代價是
  iOS 把 `UIFeedbackGenerator` 綁在這個權限後面，因此沒有按鍵震動。
- **keyboard extension 沒有實體鍵盤支援與浮動候選窗**：extension 收不到硬體按鍵
  事件，也只能在自己的 input view 內繪製。容器 App 的「實體鍵盤編輯器」只能在琦琦
  App 前景接收 USB／藍牙鍵盤，不能讓琦琦在備忘錄、LINE 或 Safari 內接管實體鍵盤。
- **即時中文**：虛擬好打注音以單排組字格同步中文至 App，包含省略聲調的中文預覽；原始注音／拼音留在鍵盤。仍可改選或刪除尚在組字範圍內的尾段，擠出前段維持固定。切換鍵盤不依賴最後一刻補送整句；App 已有文字不因本地狀態清除而刪除。Safari 網站換字與 proxy 回呼的限制仍須獨立驗證。傳統注音仍使用 `UITextDocumentProxy.setMarkedText`。
- **欄位動作**：有組字時，Enter／搜尋／前往只確認文字，不同時送出欄位動作。組字區清空後再按，才執行搜尋、送出或換行。實作與驗證見[手機即時中文同步](../../../docs/MOBILE_LOCAL_SMART_COMPOSITION.md)。
- 會讀取 `textDocumentProxy.keyboardType` 的 11 種 UIKit 提示。`default`、URL 與
  `webSearch` 一開始就提供完整注音／英文／數字模式，URL 可直接輸入中文搜尋；ASCII、
  Email 與姓名電話鍵盤先用英文精簡模式，數字符號、數字、電話、小數與 ASCII 數字鍵盤
  先用數字精簡模式。不適用的鍵會淡化並停用，但 MODE 保持可按；第一次按 MODE 後即解除
  該輸入欄位的提示限制，切回完整三模式與全部功能，直到離開該欄位。
- 英文小寫按 Shift 後，字母改為大寫，末四個符號也依序由 `; , . /` 改為
  `: < > ?`。
- **密碼與電話欄位是 iOS 系統限制**：第三方鍵盤不會出現在 secure text field、
  `phonePad` 或 `namePhonePad`，系統會自動換回內建鍵盤。引擎仍保留這三種映射，方便
  測試與處理 host 實際提供相同 trait 的情況，但 extension 無法繞過系統封鎖；App 也能
  選擇全面禁止第三方鍵盤。
- 候選選取底色可在鍵盤的「設」中選擇紫、綠、黃、紅；預設為與 macOS 相同的紫色，
  黃底自動使用黑字，其餘使用白字。設定重開 extension 後仍會保留。
- 容器 App 提供產品 ID `chichi_supporter` 的非消耗型一次性支持。未購買不會鎖住任何
  輸入功能。首次使用滿 30 天且未付費時，好打注音虛擬鍵盤只在完全沒有組字、未完成
  讀音、候選或關聯詞時顯示提示。好打注音標準配置空組字時，以原組字列的兩格
  分別顯示「標準」「注音」，每格兩字；支持提示仍放在最後三格「歡迎」「付費」「支持」。
  其他注音配置沿用原顯示方式。購買或恢復購買成功後，容器 App 透過 App Group
  `group.io.github.polobread.inputmethod.chichi77.ios` 將授權快取給 extension，提示便會
  隱藏。實際售價由 App Store 依地區顯示，未付費時 App 提供「恢復購買」。
- App 的「支持開發」區塊未付費時放在標題與版本下方，付費後移到首頁最後面，
  按鈕顯示「謝謝支持」並隱藏「恢復購買」。區塊位置只依付費狀態調整，不套用 30 天條件。

## 實體鍵盤編輯器

容器 App 直接唯讀內嵌 `Keyboard.appex` 的同一份 `KeyKey.db`。首頁直接開啟
「實體鍵盤調整設定（App 編輯器）」的預設，以及首頁「關聯詞詞庫」的選擇，在下次開啟
編輯器時讀取。編輯器右上角齒輪開啟自己的實體設定頁；這裡的修改只影響編輯器，
不改虛擬鍵盤。實體設定頁不提供「套用到鍵盤」按鈕；返回或重新開啟編輯器後自動讀取，
不會切回虛擬鍵盤，有未完成組字時則等輸入規則可安全套用。首頁沒有套用按鈕；只有虛擬設定頁保留此入口。
實體設定提供好打注音省略聲調、空白選字、上下文選字、從游標前方開候選、選字及後續
輸入回句尾、Esc 清除全部、10～20 音節組字上限、中文模式忽略 Caps Lock 與 Shift
英文字母固定大寫。新增行為均沿用核心功能；省略聲調及 Caps Lock 選項預設關閉。
未完成的組字不因開啟設定頁而消失，新輸入規則等原組字與待送文字完成後才套用。
編輯中的文字留在 App 內，只有使用者主動按下複製或分享時才交給 iOS 系統功能。

- 首次使用滿 30 天且未付費時，好打注音在實體鍵盤連線狀態後方、同一列顯示
  「歡迎付費支持」；購買或恢復購買成功後隱藏。
- 上方以單列顯示左側輸入法與右側鍵盤配置。倉頡／簡易選用時，右側顯示固定的
  「倉頡字根」；注音可選標準、許氏、漢語拼音、倚天或倚天 26 鍵。倉頡只有一頁一般候選時，空白確定首選；
  多頁候選則空白翻頁。簡易滿兩碼開啟候選，`1–9` 或 Enter 選字。
- 候選固定直排 `1–9`，一般候選用 `1–9`，關聯詞用 `Shift+1–9`
  （`!@#$%^&*(`）。好打注音下可連續輸入下一個音節，數字列不會搶先選字；
  `↓`（或開啟「好打注音使用空白鍵選字」後的 `Space`）開啟游標右側字詞的候選，句尾則以最後一字為目標，之後才用 `1–9` 選字，候選開啟後可用 `Page Up`、
  `Page Down` 循環翻頁；開啟上述選項後 `Space` 也可翻頁。`Enter` 確定整句。組字預設保留十個音節（可在實體設定改為 10～20）；超過所選上限的音節完成時，
  會和 macOS 一樣把最前面的完整詞段送到編輯器文字區，例如一起擠出「請假」。
- 好打注音選字後游標停在所選詞後方，可接續插入文字；觸控鍵盤仍回到可編輯句尾。
- 實體 `Delete`（Forward Delete）刪除游標右側：有組字時由核心處理，沒有組字時刪除 App 已確認文字的一個完整字素，包含多碼位 Emoji。刪空最後一個組字不會連帶刪除後方已確認文字。候選開啟或有未完成讀音時，沿用核心既有規則，不跳過組字刪除 App 文字。
- 一般候選用 `↑`／`↓` 移動反白、`←`／`→` 翻頁；沒有組字與候選時，四方向鍵移動
  編輯器自己的可見插入游標。
- `Ctrl+Space` 切換ㄅ／英、`Shift+Space` 切換半／全形；`Ctrl+0`／`Ctrl+1` 開啟符號，
  `Ctrl+,`／`Ctrl+.` 輸入全形逗號／句號。
- `Ctrl+C`／`⌘C` 複製全文，`Ctrl+S`／`⌘S` 開啟分享面板，`Ctrl+K`／`⌘K` 開啟
  清除全文確認，並以 Enter 確認、Esc 取消。右上角資訊按鈕也列出完整快捷鍵。
- 右側提供詞庫、ㄅ／英、半／全、符號、`🙂`、Esc、Backspace、Enter、四方向與空白等
  觸控備援鍵。關聯候選顯示時，Enter 會先關閉推薦再換行，不會誤選反白詞尾。
- 虛擬鍵盤與 App 內實體鍵盤編輯器的 Backspace 按下時先刪一次；持續按住約
  450 毫秒後開始連續刪除，逐步加快但最多約每 70 毫秒一次。放開時立即停止，
  虛擬鍵盤的按鍵預覽也會收起。App 實體 Forward Delete 使用相同的連續刪除節奏；按鍵取消、失去焦點或 App 進入背景時也會停止。
- 橫式固定由左到右排列輸入、候選、按鍵、清除／複製／分享四欄；iPad 保留方向鍵與
  空白鍵，iPhone 高度不足時收起這組輔助鍵。4.7 吋 iPhone SE 直式會依可用高度縮短輸入區，
  優先保留完整候選、頁碼與操作鍵，文字區至少保留兩行。系統字級放大到無法同時容納時，
  可上下捲動操作區。候選內容不應改變區塊尺寸，旋轉回原方向後須恢復原本位置。

![iPhone 實體鍵盤編輯器中請假已成為黑字，後段仍以紫色底線組字](../../../docs/images/keykey-ios-v130-hardware-editor-boundary.png)

實機畫面中的「請假」已由長句輸入擠出；其後的組字可移動游標，並在候選列修正
「邊」等句中音節。使用者操作步驟見[安裝與使用指南](../../../IOS_INSTALL.md)。

正式簽署前，Apple Developer 帳號必須建立上述 App Group，並同時指派給容器 App
`io.github.polobread.inputmethod.chichi77.ios` 與 keyboard extension
`io.github.polobread.inputmethod.chichi77.ios.keyboard`。StoreKit 查詢、驗證與交易監聽只在
容器 App 執行；extension 只讀本機 entitlement cache，不會在輸入路徑連線。

`KeyKeyiOS.xcodeproj/xcshareddata/xcschemes` 內的 scheme 必須保留在版控中 ——
Swift Package 依賴只有透過 scheme 才會被建置，`-target` 不會。

## 授權

本目錄的原創 iOS frontend 程式碼以 MIT License 釋出，著作權為
Copyright (c) 2026 Chui-Ping Cheng。打包進 extension 的 `KeyKey.db` 維持其
輸入資料的原授權。完整範圍見本目錄的 `LICENSE.txt` 與 repository 根目錄的
`LICENSING.md`。
App 內的「授權與致謝」會顯示二進位散布所需的完整授權條款。

## 數字九宮格（1.5.6）

虛擬鍵盤「外觀與操作」新增「數字模式使用九宮格」（預設開啟，保留既有設定）與「使用電腦數字鍵盤」（預設關閉）。主開關關閉時保留電腦排列的選擇。啟用後切換至數字模式會進入新數字頁，只有數字模式內按「符」才依序切換原有數字符號一、二及新數字頁；原有兩頁的 Shift 切換保留。中文／英文模式的「符」維持原有全型符號候選內容與操作。

新頁僅替換上方四排輸入鍵，沿用原鍵帽樣式、字級及鍵帽設定。底部控制列與右側 Shift／刪除鍵保留原元件、位置、尺寸與設定；Android 地球／收鍵盤仍依原有整合底部控制鍵與系統控制區顯示。電腦排列為 789／456／123，電話排列為 123／456／789。數字與 /、*、-、.、=、+ 都是兩格寬、單排高；左右的其餘符號為單格，右側系統鍵保留原寬度。Shift 留在新頁切換指定符號，再按恢復；傳統兩頁的 Shift 操作不變。

範圍與回歸項目見[手機數字鍵盤](../../../docs/MOBILE_NUMERIC_KEYPAD.md)。
