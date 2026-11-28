# 好打注音：跨平台空白行為 C 與手機原始讀音分組

## 範圍

使用者已明確選擇 C 並授權修改共用核心。適用 Windows／macOS／Linux／FreeBSD 桌面好打注音、Android 一般實體單排／浮動窗、iOS App 實體編輯器，以及既有 iOS／Android 虛擬鍵盤與 Android 實體雙排。沿用「好打注音使用空白鍵選字」關閉的輸入路徑；明確開啟空白選字時仍依該選項處理。其他輸入法維持原行為。Android 雙排保留已完成的 C 與鍵盤內組字流程，本次不改其模式。

## 操作規則

- 末音節未指定聲調、也未由使用者選字確認時，第一次空白只指定末音節為第一聲，不插入真正空格。前面的省略聲調原樣保留，不接受整串預測讀音或替前面補聲調。
- 末音節已指定第一聲、二聲、三聲、四聲或輕聲，或已由使用者明確選字後，空白插入一個真正空格。之後每按一次增加一格。
- 尚未形成完整末音節時，空白不猜補讀音、不把前段提前送出；保留原始讀音，等待繼續輸入或退格。
- 虛擬鍵盤的空白鍵依目前狀態顯示「一聲」或「空白」。虛擬與 Android 雙排的中文字及真正空格均留在鍵盤內；確認或擠出才送進 App。一般實體鍵盤仍使用各平台既有宿主組字流程，不因此改為虛擬鍵盤內組字。
- 「ㄇㄚ＋空白」指定的是第一聲候選範圍，實際字形沿用模型；同一字可能有多個讀音，不能只靠顯示「嗎／媽」判斷聲調。

## 原始讀音與顯示

核心在組字轉換中保留原始 key slice 及其原有聲調條件，並在 session JSON 增加相容的 `local_readings` 欄位。順序依已完成組字、暫存音節及未完成尾段排列；literal 空格以空字串占位。音節起訖沿用核心既有切分，frontend 不另寫解析器。

iOS／Android 讀音列採緊密音節分組，在每個組字項目的交界下方以小型向上實心 ▲ 取代垂直線及左右大間距；空白格也保留同樣分隔，包含連續空白及尾端空白。保留橫向捲動、四級字體，以及 iOS 實色背景、對比與停用系統邊緣效果的修正。刪字與擠出時直接依同一份快照更新讀音與文字。

## 刪除空格與明確選字

使用者另授權修正：選定「媽」後插入空格，再刪除空格，原先會重算為同為一聲的「嗎」。刪除 literal 空格時，walker 在重建上下文節點後恢復刪除範圍外的明確選字。Backspace／Delete 與 touch／desktop 均測試；一般中文字刪除仍沿用原有重算契約。

本次不修改 DB、詞頻、Bigram、候選排序、學習策略、產品版號或九／十、十一／十二音節邊界。

## 驗證入口與界線

- `Source/Guanyinma/tests/touch_space.rs`：使用者原句、末音節一聲、四種明確聲調、五配置、未完成尾段、空格退格、跨聲調選前字、擠出及兩側明確選字保留。
- `Source/Guanyinma/tests/desktop_phonetics.rs`：桌面 C、五種配置的明確聲調、原句只指定末音節一聲，以及前字仍可跨聲調選字。倚天 26 鍵 `nejhzj` 的末鍵同時可能代表第三聲或聲母，按空白須依完整預覽已辨識的聲調插入真正空格，不能重新解讀為尾端「ㄖ」。
- 核心完整 Rust／真 C consumer 與原生 macOS／system SQLite 行涵蓋率，依 `Source/Guanyinma/README.md` 的既有入口執行。
- Swift `GuanyinmaIntegrationTests` 與 Android 真 JNI `GuanyinmaIntegrationTest`：核心資料接合、未確認零宿主字串、C／刪空格與兩階段 Enter；Android 含虛擬與實體雙排；另含 Android 一般實體及 iOS App 實體編輯器的五配置 C 接合。macOS package 測試使用隔離原生 adapter，未操作已安裝 IMK。
- iOS `testOmissionSpaceCAndCompactReadingSeparators`：真正 extension／UIKit 宿主操作原句，確認鍵帽、小 ▲、空格不提早寫入 App、刪空格保留「媽」與兩階段 Enter。
- Android Chrome 的電腦版 HTML 欄位：C 的兩次空白與明確三聲後一次空白、確認首段後持續組字，以及 650 毫秒的延遲建議與同值回寫。DOM 值與 input 事件另存證據；Android UIAutomator 未提供 IME 視窗時以實際截圖核對讀音顯示。

模擬器、實機安裝、真正手機操作及發布驗收是不同證據層級。日誌、截圖、xcresult、覆蓋率報告與安裝雜湊保存在 `Installer/local-builds/`，不提交。
