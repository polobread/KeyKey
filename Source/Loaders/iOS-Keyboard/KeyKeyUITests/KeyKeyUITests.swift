import XCTest
import Darwin
import KeyKeyEngine

@MainActor
final class KeyKeyUITests: XCTestCase {
    private var app: XCUIApplication!

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    private func launchHostApp(geometryProbe: Bool = false) {
        app = XCUIApplication()
        app.launchArguments = ["-KeyKeyInputFieldTest"] + (geometryProbe ? ["-KeyKeyGeometryProbe"] : [])
        app.launch()
        XCTAssertTrue(app.navigationBars["輸入欄位測試"].waitForExistence(timeout: 8))
    }

    func testNativeGlyphSupportAndResetOnIOS() {
        let native = CandidateGlyphSupport()
        for text in ["你好", "妳", "𠮷", "e\u{301}", "✌️", "🇹🇼", "👩‍💻", "你\u{E0100}"] {
            XCTAssertTrue(native.canDisplay(text), text)
        }
        XCTAssertFalse(native.canDisplay("\u{10FFFF}"))
        XCTAssertFalse(native.canDisplay("你\u{10FFFF}"))
        var available = false
        let cached = CandidateGlyphSupport { _ in available }
        XCTAssertFalse(cached.canDisplay("字"))
        available = true
        XCTAssertFalse(cached.canDisplay("字"))
        cached.reset()
        XCTAssertTrue(cached.canDisplay("字"))
    }

    func testSmokeContainerAppLaunchesWithProductionControls() {
        app = XCUIApplication()
        app.launch()

        XCTAssertTrue(app.staticTexts["琦琦輸入法"].waitForExistence(timeout: 8))
        let version = app.staticTexts["app.version"]
        XCTAssertTrue(version.exists)
        XCTAssertTrue(version.label.hasPrefix("版本 "))
        XCTAssertNotEqual(version.label, "版本 —")
        for identifier in [
            "open-hardware-editor", "app-settings.open-virtual", "app-settings.open-physical", "open-phrase-collections",
            "open-user-phrases",
            "open-system-settings", "supporter.purchase",
            "supporter.restore", "open-acknowledgements"
        ] {
            XCTAssertTrue(app.buttons[identifier].exists, "首頁缺少控制項：\(identifier)")
        }

        #if DEBUG
        XCTAssertTrue(app.buttons["open-input-field-test"].exists)
        #else
        XCTAssertFalse(app.buttons["open-input-field-test"].exists)
        #endif
    }

    func testKeyboardProfilePagesAndEditorEntry() {
        app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["app-settings.title"].waitForExistence(timeout: 8))
        XCTAssertEqual(app.staticTexts["app-settings.title"].label, "琦琦輸入法設定")
        XCTAssertFalse(app.buttons["open-input-method-settings"].exists)
        XCTAssertFalse(app.buttons["app-settings.apply-to-keyboard"].exists)
        for identifier in ["app-settings.open-virtual", "app-settings.open-physical",
                           "open-user-phrases", "open-phrase-collections", "app-settings.reset-learning"] {
            XCTAssertEqual(app.buttons.matching(identifier: identifier).count, 1)
        }
        revealSetting(app.buttons["app-settings.open-virtual"], in: app.scrollViews.firstMatch)
        keepAppSettingsEvidence("home-direct-keyboard-settings")
        homeButton("app-settings.reset-learning").tap()
        let resetConfirmation = app.alerts["重設好打注音學習紀錄？"]
        XCTAssertTrue(resetConfirmation.waitForExistence(timeout: 3))
        for text in ["App", "編輯器", "鍵盤", "下次", "自訂詞"] {
            XCTAssertTrue(resetConfirmation.staticTexts.allElementsBoundByIndex.contains {
                $0.label.contains(text)
            }, "重設前須告知受影響的資料範圍：\(text)")
        }
        keepAppSettingsEvidence("app-reset-confirmation-scope")
        resetConfirmation.buttons["取消"].tap()

        openAppKeyboardSettings(.virtual, expandPhonetic: false)
        XCTAssertEqual(app.buttons.matching(identifier: "app-settings.apply-to-keyboard").count, 1)
        XCTAssertFalse(appKeyboardSettingsScroll.buttons["open-user-phrases"].exists)
        XCTAssertFalse(appKeyboardSettingsScroll.buttons["app-settings.reset-learning"].exists)
        assertSettingsGroupsCollapsed(prefix: "app-settings", appearance: true)
        XCTAssertFalse(app.buttons["app-settings.application.info"].exists)
        assertAppSettingsHelp("app-settings.simplified-chinese-output.info", title: "繁體中文轉簡體",
                              contains: ["送出", "候選", "繁體"], in: appKeyboardSettingsScroll)
        setSettingsGroup("appearance", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        let fontSize = app.segmentedControls["app-settings.key-font-size"]
        revealSetting(fontSize, in: appKeyboardSettingsScroll)
        XCTAssertEqual(fontSize.label, "字體大小")
        assertAppSettingsHelp("app-settings.key-font-size.info", title: "字體大小",
                              contains: ["標準", "提示"], in: appKeyboardSettingsScroll)
        keepAppSettingsEvidence("virtual-appearance-info")
        setSettingsGroup("appearance", prefix: "app-settings", expanded: false, in: appKeyboardSettingsScroll)
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        let space = app.switches["app-settings.space-selects-candidates"]
        revealSetting(space, in: appKeyboardSettingsScroll)
        if space.value as? String != "1" { space.tap() }
        XCTAssertEqual(space.value as? String, "1")
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: false, in: appKeyboardSettingsScroll)
        XCTAssertFalse(space.isHittable)
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        XCTAssertEqual(space.value as? String, "1")
        exerciseInlineTableOptions(prefix: "app-settings", punctuation: nil, in: appKeyboardSettingsScroll)
        keepAppSettingsEvidence("virtual-inline-table-settings")
        closeAppKeyboardSettings()
        XCTAssertFalse(app.buttons["app-settings.apply-to-keyboard"].exists)

        openAppKeyboardSettings(.physical, expandPhonetic: false)
        assertSettingsGroupsCollapsed(prefix: "app-settings", appearance: false)
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        XCTAssertFalse(app.buttons["app-settings.apply-to-keyboard"].exists)
        revealSetting(space, in: appKeyboardSettingsScroll)
        if space.value as? String != "0" { space.tap() }
        XCTAssertEqual(space.value as? String, "0")
        XCTAssertFalse(app.segmentedControls["app-settings.layout-profile"].exists)
        exerciseInlineTableOptions(prefix: "app-settings", punctuation: "中英混合", in: appKeyboardSettingsScroll)
        keepAppSettingsEvidence("physical-inline-table-settings")
        closeAppKeyboardSettings()

        openAppKeyboardSettings(.virtual, expandPhonetic: false)
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        revealSetting(space, in: appKeyboardSettingsScroll)
        XCTAssertEqual(space.value as? String, "1")
        setSettingsGroup("tables", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        XCTAssertTrue(app.staticTexts["app-settings.table.cangjie.touch-punctuation"].exists)
        closeAppKeyboardSettings()
        openAppKeyboardSettings(.physical, expandPhonetic: false)
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        revealSetting(space, in: appKeyboardSettingsScroll)
        XCTAssertEqual(space.value as? String, "0")
        setSettingsGroup("tables", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        XCTAssertTrue(app.segmentedControls["app-settings.table.cangjie.punctuation"].buttons["中英混合"].isSelected)
        closeAppKeyboardSettings()
        homeButton("open-hardware-editor").tap()
        let settings = app.buttons["hardware-editor.settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 5))
        settings.tap()
        XCTAssertTrue(app.navigationBars["實體鍵盤調整設定（App 編輯器）"].waitForExistence(timeout: 3))
        XCTAssertFalse(app.buttons["app-settings.apply-to-keyboard"].exists)
        XCTAssertFalse(appKeyboardSettingsScroll.buttons["app-settings.open-virtual"].exists)
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        revealSetting(space, in: appKeyboardSettingsScroll)
        if space.value as? String != "1" { space.tap() }
        app.navigationBars.buttons["完成"].tap()
        XCTAssertTrue(settings.waitForExistence(timeout: 3))

        // An editor-only choice must survive applying the App's virtual defaults.
        app.terminate()
        app.launch()
        openAppKeyboardSettings(.virtual, expandPhonetic: false)
        app.buttons["app-settings.apply-to-keyboard"].tap()
        XCTAssertTrue(app.staticTexts["已送出虛擬鍵盤設定。重新叫出鍵盤後生效。"].exists)
        closeAppKeyboardSettings()
        openAppKeyboardSettings(.physical)
        revealSetting(space, in: appKeyboardSettingsScroll)
        XCTAssertEqual(space.value as? String, "0", "虛擬套用不改寫 App 的實體預設")
        closeAppKeyboardSettings()
        homeButton("open-hardware-editor").tap()
        XCTAssertTrue(settings.waitForExistence(timeout: 5))
        settings.tap()
        setSettingsGroup("phonetic", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        revealSetting(space, in: appKeyboardSettingsScroll)
        XCTAssertEqual(space.value as? String, "1", "虛擬套用保留實體編輯器當下的選擇")
        keepAppSettingsEvidence("physical-choice-survives-virtual-apply")
        app.navigationBars.buttons["完成"].tap()
    }

    private func assertAppSettingsHelp(_ identifier: String, title: String, contains fragments: [String],
                                       in scroll: XCUIElement) {
        let info = app.buttons[identifier]
        revealSetting(info, in: scroll)
        info.tap()
        let alert = app.alerts[title]
        XCTAssertTrue(alert.waitForExistence(timeout: 3))
        for fragment in fragments {
            XCTAssertTrue(alert.staticTexts.allElementsBoundByIndex.contains { $0.label.contains(fragment) },
                          "說明應交代：\(fragment)")
        }
        alert.buttons["關閉"].tap()
    }

    private func assertKeyboardSettingsHelp(_ identifier: String, title: String, contains fragments: [String],
                                            in scroll: XCUIElement) {
        let info = app.buttons["keyboard-settings.help." + identifier]
        revealSetting(info, in: scroll)
        info.tap()
        let heading = app.staticTexts["keyboard-settings.help.title"]
        XCTAssertTrue(heading.waitForExistence(timeout: 3))
        XCTAssertEqual(heading.label, title)
        let message = app.staticTexts["keyboard-settings.help.message"].label
        for fragment in fragments { XCTAssertTrue(message.contains(fragment), "說明應交代：\(fragment)") }
        keepAppSettingsEvidence("keyboard-help-" + identifier)
        app.buttons["keyboard-settings.help.close"].tap()
    }

    private func homeButton(_ identifier: String) -> XCUIElement {
        let button = app.buttons[identifier]
        revealSetting(button, in: app.scrollViews.firstMatch)
        return button
    }

    private var appKeyboardSettingsScroll: XCUIElement {
        app.scrollViews.containing(.button, identifier: "app-settings.group.phonetic").firstMatch
    }

    private func openAppKeyboardSettings(_ profile: KeyboardSettingsProfile = .virtual,
                                         expandPhonetic: Bool = true) {
        homeButton("app-settings.open-" + profile.rawValue).tap()
        XCTAssertTrue(app.navigationBars[profile.title].waitForExistence(timeout: 3))
        if expandPhonetic {
            for name in ["phonetic", "tables"] + (profile == .virtual ? ["appearance"] : []) {
                setSettingsGroup(name, prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
            }
            revealSetting(app.segmentedControls["app-settings.composition-mode"], in: appKeyboardSettingsScroll)
        }
    }

    private func setSettingsGroup(_ name: String, prefix: String, expanded: Bool, in scroll: XCUIElement) {
        let header = app.buttons[prefix + ".group." + name]
        revealSetting(header, in: scroll)
        let value = expanded ? "expanded" : "collapsed"
        if header.value as? String != value { header.tap() }
        XCTAssertEqual(header.value as? String, value)
    }

    private func assertSettingsGroupsCollapsed(prefix: String, appearance: Bool) {
        for name in ["phonetic", "tables"] + (appearance ? ["appearance"] : []) {
            let header = app.buttons[prefix + ".group." + name]
            XCTAssertTrue(header.waitForExistence(timeout: 3))
            XCTAssertEqual(header.value as? String, "collapsed")
        }
        if !appearance { XCTAssertFalse(app.buttons[prefix + ".group.appearance"].exists) }
    }

    private func setInlineTableSwitch(_ method: String, _ name: String, prefix: String,
                                      enabled: Bool, in scroll: XCUIElement) {
        let control = app.switches[prefix + ".table." + method + "." + name]
        revealSetting(control, in: scroll)
        XCTAssertTrue(control.isEnabled)
        if control.value as? String != (enabled ? "1" : "0") { control.tap() }
        XCTAssertEqual(control.value as? String, enabled ? "1" : "0")
    }

    private func exerciseInlineTableOptions(prefix: String, punctuation: String?, in scroll: XCUIElement) {
        setSettingsGroup("tables", prefix: prefix, expanded: true, in: scroll)
        XCTAssertFalse(scroll.buttons["table-options.cangjie"].exists)
        XCTAssertFalse(scroll.buttons["table-options.cangjie.physical"].exists)
        XCTAssertFalse(scroll.buttons["table-options.simplex"].exists)
        setInlineTableSwitch("cangjie", "realtime", prefix: prefix, enabled: true, in: scroll)
        setInlineTableSwitch("cangjie", "prefix", prefix: prefix, enabled: true, in: scroll)
        setInlineTableSwitch("cangjie", "realtime", prefix: prefix, enabled: false, in: scroll)
        let retained = app.switches[prefix + ".table.cangjie.prefix"]
        XCTAssertFalse(retained.isEnabled)
        XCTAssertEqual(retained.value as? String, "1", "停用前綴候選時仍保存原選擇")
        setInlineTableSwitch("cangjie", "clear", prefix: prefix, enabled: true, in: scroll)
        XCTAssertEqual(app.switches[prefix + ".table.cangjie.realtime"].value as? String, "0")
        setInlineTableSwitch("cangjie", "realtime", prefix: prefix, enabled: true, in: scroll)
        XCTAssertEqual(app.switches[prefix + ".table.cangjie.clear"].value as? String, "0")
        XCTAssertTrue(retained.isEnabled)
        XCTAssertEqual(retained.value as? String, "1")
        for name in ["maximum", "learning"] {
            XCTAssertTrue(app.switches[prefix + ".table.cangjie." + name].exists)
        }
        let punctuationControl = app.segmentedControls[prefix + ".table.cangjie.punctuation"]
        if let punctuation {
            revealSetting(punctuationControl, in: scroll)
            punctuationControl.buttons[punctuation].tap()
            XCTAssertTrue(punctuationControl.buttons[punctuation].isSelected)
        } else {
            XCTAssertFalse(punctuationControl.exists)
            XCTAssertTrue(app.staticTexts[prefix + ".table.cangjie.touch-punctuation"].exists)
        }
        setInlineTableSwitch("simplex", "realtime", prefix: prefix, enabled: true, in: scroll)
        XCTAssertEqual(app.switches[prefix + ".table.simplex.clear"].value as? String, "0")
        setInlineTableSwitch("simplex", "clear", prefix: prefix, enabled: true, in: scroll)
        XCTAssertEqual(app.switches[prefix + ".table.simplex.realtime"].value as? String, "0")
    }

    private func closeAppKeyboardSettings() {
        let pageTitle = app.navigationBars.firstMatch.identifier
        app.navigationBars.buttons["完成"].tap()
        XCTAssertTrue(waitForLayout { !self.app.navigationBars[pageTitle].exists })
        XCTAssertTrue(app.staticTexts["app-settings.title"].waitForExistence(timeout: 3))
    }

    private func keepAppSettingsEvidence(_ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private func resetAppLearningFromHome(returnTo profile: KeyboardSettingsProfile? = nil,
                                          requireEditorReset: Bool = false) {
        if app.buttons["app-settings.group.phonetic"].exists { closeAppKeyboardSettings() }
        homeButton("app-settings.reset-learning").tap()
        let confirmation = app.alerts["重設好打注音學習紀錄？"]
        XCTAssertTrue(confirmation.waitForExistence(timeout: 3))
        confirmation.buttons["重設"].tap()
        let result = app.alerts["好打注音學習紀錄"]
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        if requireEditorReset {
            XCTAssertTrue(result.staticTexts.allElementsBoundByIndex.contains {
                $0.label.contains("App 內編輯器已重設")
            }, "The test requires an independently reset App learning store")
        }
        result.buttons["知道了"].tap()
        if let profile { openAppKeyboardSettings(profile) }
    }

    func testAppSettingsEntryOpensAndPersistsCompositionMode() {
        app = XCUIApplication()
        app.launch()

        openAppKeyboardSettings()
        XCTAssertTrue(app.navigationBars["虛擬鍵盤調整設定"].waitForExistence(timeout: 3))
        let apply = app.buttons["app-settings.apply-to-keyboard"]
        XCTAssertTrue(apply.isHittable)
        XCTAssertLessThan(apply.frame.maxY, app.segmentedControls["app-settings.composition-mode"].frame.minY)
        app.buttons["app-settings.apply-to-keyboard.info"].tap()
        let applyHelp = app.alerts["套用到鍵盤"]
        XCTAssertTrue(applyHelp.waitForExistence(timeout: 3))
        XCTAssertTrue(applyHelp.staticTexts.matching(NSPredicate(
            format: "label CONTAINS %@", "關聯詞詞庫"
        )).firstMatch.exists)
        applyHelp.buttons["關閉"].tap()
        apply.tap()
        XCTAssertTrue(app.staticTexts["已送出虛擬鍵盤設定。重新叫出鍵盤後生效。"].exists)
        XCTAssertTrue(app.segmentedControls["app-settings.candidate-color"].exists)
        XCTAssertTrue(app.switches["app-settings.input-clicks"].exists)
        let omission = app.switches["app-settings.omit-tones"]
        XCTAssertEqual(omission.label, "好打注音省略聲調")
        let space = app.switches["app-settings.space-selects-candidates"]
        XCTAssertEqual(space.label, "好打注音使用空白鍵選字")
        XCTAssertLessThan(omission.frame.midY, space.frame.midY)

        let spaceValue = space.value as? String
        app.buttons["app-settings.space-selects-candidates.info"].tap()
        let help = app.alerts["好打注音使用空白鍵選字"]
        XCTAssertTrue(help.waitForExistence(timeout: 3))
        XCTAssertTrue(help.staticTexts.matching(NSPredicate(
            format: "label CONTAINS %@", "空白鍵可完成讀音"
        )).firstMatch.exists)
        help.buttons["關閉"].tap()
        XCTAssertEqual(space.value as? String, spaceValue)

        let layout = app.segmentedControls["app-settings.keyboard-layout"]
        layout.buttons["標準"].tap()
        if omission.value as? String == "0" { omission.tap() }
        XCTAssertEqual(omission.value as? String, "1")
        layout.buttons["許氏鍵盤"].tap()
        XCTAssertTrue(omission.isEnabled)
        XCTAssertEqual(omission.value as? String, "1")
        for name in ["漢語拼音", "倚天", "倚天 26 鍵"] {
            layout.buttons[name].tap()
            XCTAssertTrue(omission.isEnabled)
            XCTAssertEqual(omission.value as? String, "1")
        }
        omission.tap()
        layout.buttons["標準"].tap()
        XCTAssertEqual(omission.value as? String, "0")
        XCTAssertFalse(app.switches["app-settings.collection.McBopomofo"].exists)
        XCTAssertFalse(appKeyboardSettingsScroll.buttons["app-settings.user-phrases"].exists)
        XCTAssertFalse(appKeyboardSettingsScroll.buttons["app-settings.reset-learning"].exists)

        let mode = app.segmentedControls["app-settings.composition-mode"]
        mode.buttons["傳統注音"].tap()
        app.navigationBars.buttons["完成"].tap()
        openAppKeyboardSettings()
        XCTAssertTrue(mode.buttons["傳統注音"].isSelected)
        mode.buttons["好打注音"].tap()
        app.navigationBars.buttons["完成"].tap()

        openAppPhraseCollections()
        XCTAssertTrue(app.cells["app-settings.phrases.McBopomofo"].exists)
        app.cells["app-settings.phrases.none"].tap()
        app.buttons["app-settings.phrases.done"].tap()
        openAppPhraseCollections()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(
            format: "label BEGINSWITH %@", "詞庫（已啟用 0／"
        )).firstMatch.waitForExistence(timeout: 3))
        app.cells["app-settings.phrases.base-only"].tap()
        app.buttons["app-settings.phrases.done"].tap()
    }

    func testNumericKeypadPagesAndEqualControlKeys() throws {
        test00KeyboardOptInIsConfigured()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings(expandPhonetic: false)
        let scroll = appKeyboardSettingsScroll
        setSettingsGroup("appearance", prefix: "app-settings", expanded: true, in: scroll)
        let enabled = app.switches["app-settings.numeric-keypad-enabled"]
        let computer = app.switches["app-settings.computer-numeric-keypad"]
        revealSetting(enabled, in: scroll)
        let savedEnabled = enabled.value as? String == "1"
        let savedComputer = computer.value as? String == "1"
        if !savedEnabled { enabled.tap() }
        if computer.value as? String != "1" { computer.tap() }
        enabled.tap()
        XCTAssertFalse(computer.isEnabled)
        XCTAssertEqual(computer.value as? String, "1")
        enabled.tap()
        XCTAssertTrue(computer.isEnabled)
        enabled.tap() // Disabled baseline for the unmodified traditional keyboard.
        revealSetting(app.buttons["app-settings.apply-to-keyboard"], in: scroll)
        app.buttons["app-settings.apply-to-keyboard"].tap()
        launchHostApp()
        XCTAssertTrue(revealField("message"))
        let output = field("message")
        output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectKeyboardPlane(.numberSymbols)
        let legacyKeys = ["1", "0", "!", "+", "MODE", "SPACE", "SETTINGS", "SYMBOL", "BACKSPACE", KeyboardLayout.inputModeSwitchKey, "HIDE_KEYBOARD"]
        let legacyFrames = Dictionary(uniqueKeysWithValues: legacyKeys.filter { app.buttons[$0].exists }.map { ($0, app.buttons[$0].frame) })
        let legacyLabels = Dictionary(uniqueKeysWithValues: legacyKeys.filter { app.buttons[$0].exists }.map { ($0, app.buttons[$0].label) })
        openKeyboardSettings(expandPhonetic: false)
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: true, in: app.scrollViews["keyboard-settings.scroll"])
        let numericSwitch = app.switches["keyboard.numeric-keypad-enabled"]
        revealSetting(numericSwitch, in: app.scrollViews["keyboard-settings.scroll"])
        numericSwitch.tap()
        closeKeyboardSettings()
        XCTAssertTrue(waitForLayout { self.app.buttons["1"].frame.width > self.app.buttons["("].frame.width * 1.8 })
        for key in ["MODE", "SPACE", "SETTINGS", "SYMBOL", "BACKSPACE", KeyboardLayout.inputModeSwitchKey] where legacyFrames[key] != nil {
            XCTAssertEqual(app.buttons[key].frame, legacyFrames[key], "Original control moved: \(key)")
        }
        let originalSystem = app.buttons["SHIFT"].frame
        for key in ["0", "1", "2", "3", "/", "*", "-", ".", "=", "+"] {
            XCTAssertEqual(app.buttons[key].frame.width, app.buttons["7"].frame.width, accuracy: 1)
        }
        XCTAssertLessThan(app.buttons["7"].frame.minY, app.buttons["1"].frame.minY)
        for key in ["1", "2", "3"] { app.buttons[key].tap() }
        XCTAssertTrue(waitForLayout { output.value as? String == "123" })
        app.buttons["BACKSPACE"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "12" })
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons[KeyboardLayout.returnToEnglish].waitForExistence(timeout: 3))
        for (key, frame) in legacyFrames {
            XCTAssertTrue(app.buttons[key].exists, "Symbol key disappeared: \(key)")
            XCTAssertEqual(app.buttons[key].frame, frame, "Symbol geometry changed: \(key)")
            XCTAssertEqual(app.buttons[key].label, legacyLabels[key], "Symbol caption changed: \(key)")
        }
        XCTAssertEqual(app.buttons["SHIFT"].frame, originalSystem)
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons["€"].waitForExistence(timeout: 3))
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(waitForLayout { self.app.buttons["1"].frame.width > self.app.buttons["("].frame.width * 1.8 })
        XCTAssertTrue(waitForLayout { output.value as? String == "12" })
        openKeyboardSettings(expandPhonetic: false)
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: true, in: app.scrollViews["keyboard-settings.scroll"])
        let arrangement = app.switches["keyboard.computer-numeric-keypad"]
        revealSetting(arrangement, in: app.scrollViews["keyboard-settings.scroll"])
        arrangement.tap()
        closeKeyboardSettings()
        XCTAssertTrue(app.buttons["("].waitForExistence(timeout: 3))
        XCTAssertLessThan(app.buttons["1"].frame.minY, app.buttons["7"].frame.minY)
        XCTAssertEqual(app.buttons["0"].frame.width, app.buttons["1"].frame.width, accuracy: 1)
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "numeric-keypad-phone"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        // Normal Chinese/English SYMBOL keeps the original full-width palette.
        func verifyOriginalSymbols() {
            let before = output.value as? String ?? ""
            app.buttons["SYMBOL"].tap()
            for (index, symbol) in KeyboardInput.symbols.prefix(9).enumerated() {
                XCTAssertTrue(app.buttons["第 \(index + 1) 個候選，\(symbol)"].waitForExistence(timeout: 3))
            }
            app.buttons["下一頁"].tap()
            let symbol = app.buttons["第 1 個候選，『"]
            XCTAssertTrue(symbol.waitForExistence(timeout: 3))
            symbol.tap()
            XCTAssertTrue(waitForLayout { output.value as? String == before + "『" })
        }
        // Standard Smart mode uses two original cells; English retains its status row.
        let status = app.staticTexts["keyboard.status"]
        app.buttons["MODE"].tap()
        XCTAssertTrue(waitForLayout { status.label.hasPrefix("英文") })
        app.buttons["MODE"].tap()
        let standardHint = app.descendants(matching: .any).matching(
            NSPredicate(format: "label == %@", "標準")).firstMatch
        let phoneticHint = app.descendants(matching: .any).matching(
            NSPredicate(format: "label == %@", "注音")).firstMatch
        XCTAssertTrue(standardHint.waitForExistence(timeout: 3))
        XCTAssertTrue(phoneticHint.waitForExistence(timeout: 3))
        XCTAssertLessThanOrEqual(standardHint.frame.maxX, phoneticHint.frame.minX + 1)
        XCTAssertLessThanOrEqual(standardHint.frame.maxY, app.buttons["q"].frame.minY)
        XCTAssertLessThanOrEqual(phoneticHint.frame.maxY, app.buttons["q"].frame.minY)
        let chineseStatusEvidence = XCTAttachment(screenshot: app.screenshot())
        chineseStatusEvidence.name = "chinese-status-above-keys"
        chineseStatusEvidence.lifetime = .keepAlways
        add(chineseStatusEvidence)
        verifyOriginalSymbols()
        XCTAssertTrue(standardHint.exists)
        XCTAssertTrue(phoneticHint.exists)

        openKeyboardSettings(expandPhonetic: false)
        let keyboardScroll = app.scrollViews["keyboard-settings.scroll"]
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: true, in: keyboardScroll)
        let layoutControl = app.segmentedControls["keyboard.layout-profile"]
        revealSetting(layoutControl, in: keyboardScroll)
        let savedLayout = try XCTUnwrap(KeyboardLayoutProfile.available.first {
            layoutControl.buttons[$0.displayName].isSelected
        })
        let deleteControl = app.segmentedControls["keyboard.delete-position"]
        revealSetting(deleteControl, in: keyboardScroll)
        let savedDeletePosition = try XCTUnwrap(KeyboardDeleteShiftPosition.allCases.first {
            deleteControl.buttons[$0.displayName].isSelected
        })
        selectAppearanceOptions(prefix: "keyboard.", scroll: keyboardScroll,
                                layout: .standard, deletePosition: .leftOfEnter)
        closeKeyboardSettings()

        app.buttons["MODE"].tap()
        XCTAssertTrue(waitForLayout { status.label.hasPrefix("英文") })
        let rightShift = app.buttons["SHIFT"]
        XCTAssertEqual(app.buttons.matching(identifier: "SHIFT").count, 1)
        XCTAssertTrue(app.buttons[KeyboardLayout.openNumberSymbols].isHittable)

        if status.label == "英文大寫" { rightShift.tap() }
        XCTAssertTrue(waitForLayout { status.label == "英文小寫" })
        XCTAssertLessThanOrEqual(status.frame.maxY, app.buttons["q"].frame.minY)
        verifyOriginalSymbols()
        XCTAssertEqual(status.label, "英文小寫")
        rightShift.tap()
        XCTAssertTrue(waitForLayout { status.label == "英文大寫" })
        XCTAssertLessThanOrEqual(status.frame.maxY, app.buttons["Q"].frame.minY)
        let statusEvidence = XCTAttachment(screenshot: app.screenshot())
        statusEvidence.name = "legacy-status-above-keys"
        statusEvidence.lifetime = .keepAlways
        add(statusEvidence)
        rightShift.tap()
        XCTAssertTrue(waitForLayout { status.label == "英文小寫" })
        XCTAssertTrue(app.buttons["q"].isHittable)
        selectLayoutOptions(layout: savedLayout, deletePosition: savedDeletePosition)

        app.terminate()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings(expandPhonetic: false)
        setSettingsGroup("appearance", prefix: "app-settings", expanded: true, in: appKeyboardSettingsScroll)
        revealSetting(enabled, in: appKeyboardSettingsScroll)
        if enabled.value as? String != "1" { enabled.tap() }
        if (computer.value as? String == "1") != savedComputer { computer.tap() }
        if !savedEnabled { enabled.tap() }
        revealSetting(app.buttons["app-settings.apply-to-keyboard"], in: appKeyboardSettingsScroll)
        app.buttons["app-settings.apply-to-keyboard"].tap()
    }

    func testStandardEnglishSymbolShortcut() throws {
        test00KeyboardOptInIsConfigured()
        launchHostApp()
        XCTAssertTrue(revealField("message"))
        let output = field("message")
        output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings(expandPhonetic: false)
        let scroll = app.scrollViews["keyboard-settings.scroll"]
        selectAppearanceOptions(prefix: "keyboard.", scroll: scroll,
                                layout: .standard, deletePosition: .leftOfEnter)
        let grid = app.switches["keyboard.numeric-keypad-enabled"]
        revealSetting(grid, in: scroll)
        if grid.value as? String != "1" { grid.tap() }
        closeKeyboardSettings()

        func capture(_ name: String) {
            let evidence = XCTAttachment(screenshot: app.screenshot())
            evidence.name = name
            evidence.lifetime = .keepAlways
            add(evidence)
        }

        let status = app.staticTexts["keyboard.status"]
        let mode = app.buttons["MODE"]
        let symbols = app.buttons[KeyboardLayout.openNumberSymbols]
        let returnKey = app.buttons[KeyboardLayout.returnToEnglish]
        let next = app.buttons["SHIFT"]
        func gridIsVisible() -> Bool {
            status.exists && status.label == "數字九宮格"
                && app.buttons["("].exists && app.buttons["1"].frame.width > app.buttons["("].frame.width * 1.8
        }

        try selectKeyboardPlane(.bopomofo)
        capture("mobile-chinese")
        mode.tap()
        XCTAssertTrue(waitForLayout { status.label == "英文小寫" })
        capture("mobile-english")
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(waitForLayout { status.label == "英文大寫" })
        let initialText = output.value as? String ?? ""

        symbols.tap()
        XCTAssertTrue(waitForLayout { gridIsVisible() })
        XCTAssertEqual(next.label, "下頁")
        capture("mobile-keypad")
        app.buttons["1"].tap()
        mode.tap()
        XCTAssertTrue(waitForLayout { status.label == "英文大寫" })

        symbols.press(forDuration: 0.8)
        XCTAssertTrue(waitForLayout { gridIsVisible() })
        next.tap()
        XCTAssertTrue(waitForLayout { status.label == "數字與符號（一）" && returnKey.isHittable })
        XCTAssertEqual(returnKey.label, "回到英文")
        XCTAssertFalse(app.buttons["..."].exists)
        XCTAssertEqual(next.label, "下頁")
        capture("mobile-symbols-1")
        app.buttons["~"].tap()
        next.tap()
        XCTAssertTrue(waitForLayout { status.label == "數字與符號（二）" })
        XCTAssertEqual(returnKey.label, "回到英文")
        XCTAssertTrue(app.buttons["★"].isHittable)
        XCTAssertTrue(app.buttons["▽"].isHittable)
        XCTAssertFalse(app.buttons["⇒"].exists)
        capture("mobile-symbols-2")
        app.buttons["▽"].tap()
        next.tap()
        XCTAssertTrue(waitForLayout { gridIsVisible() })
        next.tap()
        XCTAssertTrue(waitForLayout { returnKey.isHittable })
        returnKey.tap()
        XCTAssertTrue(waitForLayout { status.label == "英文大寫" })
        app.buttons["Z"].tap()
        XCTAssertTrue(waitForLayout {
            let value = output.value as? String ?? ""
            return value == initialText + "1~▽Z" || value == "1~▽Z"
        })

        openKeyboardSettings(expandPhonetic: false)
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: true, in: scroll)
        revealSetting(grid, in: scroll)
        grid.tap()
        closeKeyboardSettings()
        symbols.tap()
        XCTAssertTrue(waitForLayout { status.label == "數字與符號（一）" && returnKey.isHittable })
        next.tap()
        XCTAssertTrue(waitForLayout { status.label == "數字與符號（二）" })
        next.tap()
        XCTAssertTrue(waitForLayout { status.label == "數字與符號（一）" && returnKey.isHittable })
        mode.tap()
        XCTAssertTrue(waitForLayout { self.app.buttons["q"].exists && self.app.buttons["q"].label != "q" })

        // Open the form from the top so the decimal field is below the navigation bar.
        launchHostApp()
        XCTAssertTrue(revealField("decimal"))
        let decimal = field("decimal")
        tapInputField(decimal)
        let extensionDigit = app.buttons["1"].firstMatch
        let systemDigit = app.keys["1"].firstMatch
        XCTAssertTrue(waitForLayout { extensionDigit.isHittable || systemDigit.isHittable })
        if extensionDigit.isHittable { extensionDigit.tap() }
        else { systemDigit.tap() }
        XCTAssertTrue(waitForLayout { decimal.value as? String == "1" })
    }

    func testSplitNumericKeypadPreservesControlsAndFullWidthPunctuation() throws {
        test00KeyboardOptInIsConfigured()
        app = XCUIApplication(); app.launch()
        openAppKeyboardSettings(expandPhonetic: false)
        let scroll = appKeyboardSettingsScroll
        setSettingsGroup("appearance", prefix: "app-settings", expanded: true, in: scroll)
        let savedLayout = KeyboardLayoutProfile.available.first {
            app.segmentedControls["app-settings.layout-profile"].buttons[$0.displayName].isSelected
        } ?? .standard
        let enabled = app.switches["app-settings.numeric-keypad-enabled"]
        let computer = app.switches["app-settings.computer-numeric-keypad"]
        revealSetting(enabled, in: scroll)
        let savedEnabled = enabled.value as? String == "1"
        let savedComputer = computer.value as? String == "1"
        if !savedEnabled { enabled.tap() }
        if !savedComputer { computer.tap() }
        enabled.tap()
        selectAppearanceOptions(prefix: "app-settings.", scroll: scroll, layout: .alignedSplit)
        revealSetting(app.buttons["app-settings.apply-to-keyboard"], in: scroll)
        app.buttons["app-settings.apply-to-keyboard"].tap()
        launchHostApp()
        XCTAssertTrue(revealField("message"))
        let output = field("message"); output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectKeyboardPlane(.numberSymbols)
        let controls = ["MODE","SYMBOL","SETTINGS","SPACE","keyboard.space.right","BACKSPACE","SHIFT","ENTER"]
        let punctuationKeys = [",", ".", "､", "?"].enumerated().map { index, label in
            let button = app.buttons["keyboard.split.punctuation.\(index)"]
            XCTAssertTrue(button.exists)
            XCTAssertEqual(button.label, label)
            return button
        }
        let legacy = controls + ["1","0","!"] + punctuationKeys.map(\.identifier)
        let original = Dictionary(uniqueKeysWithValues: legacy.filter { app.buttons[$0].exists }.map { ($0,app.buttons[$0].frame) })
        app.buttons["SYMBOL"].tap()
        let atCandidate = app.buttons["第 3 個候選，@"]
        XCTAssertTrue(atCandidate.waitForExistence(timeout: 3))
        atCandidate.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "@" })
        app.buttons["BACKSPACE"].tap()
        openKeyboardSettings(expandPhonetic: false)
        let settingScroll = app.scrollViews["keyboard-settings.scroll"]
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: true, in: settingScroll)
        let grid = app.switches["keyboard.numeric-keypad-enabled"]
        revealSetting(grid,in:settingScroll); grid.tap(); closeKeyboardSettings()
        XCTAssertTrue(app.buttons["，"].waitForExistence(timeout:3))
        for control in controls where original[control] != nil {
            XCTAssertEqual(app.buttons[control].frame,original[control],"Original control moved: \(control)")
        }
        func verifyPunctuation() {
            let values=["，","。","、","？"]
            let rows=["7","4","1","0"]
            for (index,value) in values.enumerated() {
                let key=app.buttons[value]
                XCTAssertTrue(key.exists,value)
                XCTAssertEqual(key.frame.minX,app.buttons["，"].frame.minX,accuracy:1)
                if index>0 { XCTAssertGreaterThan(key.frame.minY,app.buttons[values[index-1]].frame.minY) }
                XCTAssertLessThan(app.buttons[rows[index]].frame.maxX,key.frame.minX)
            }
        }
        verifyPunctuation()
        XCTAssertLessThan(app.buttons["7"].frame.minY,app.buttons["1"].frame.minY)
        for value in ["，","。","、","？","7","8","9","0",".","="] { app.buttons[value].tap() }
        XCTAssertTrue(waitForLayout { output.value as? String == "，。、？7890.=" })
        func evidence(_ name:String) {
            let attachment=XCTAttachment(screenshot:app.screenshot())
            attachment.name=name;attachment.lifetime = .keepAlways;add(attachment)
        }
        evidence("split-numeric-computer-base")
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons[KeyboardLayout.returnToEnglish].waitForExistence(timeout:3))
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons["€"].waitForExistence(timeout:3))
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons["，"].waitForExistence(timeout:3))
        verifyPunctuation()
        openKeyboardSettings(expandPhonetic:false)
        setSettingsGroup("appearance",prefix:"keyboard-settings",expanded:true,in:settingScroll)
        let arrangement=app.switches["keyboard.computer-numeric-keypad"]
        revealSetting(arrangement,in:settingScroll);arrangement.tap();closeKeyboardSettings()
        XCTAssertTrue(app.buttons["("].waitForExistence(timeout:3))
        XCTAssertLessThan(app.buttons["1"].frame.minY,app.buttons["7"].frame.minY)
        let before=output.value as? String ?? ""
        for value in ["1","2","3"] { app.buttons[value].tap() }
        XCTAssertTrue(waitForLayout { output.value as? String == before+"123" })
        evidence("split-numeric-phone-base")
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons["!"].waitForExistence(timeout:3))
        for (key,frame) in original { XCTAssertEqual(app.buttons[key].frame,frame,"Legacy page changed: \(key)") }
        let beforeLegacyPunctuation = output.value as? String ?? ""
        for button in punctuationKeys { button.tap() }
        XCTAssertTrue(waitForLayout { output.value as? String == beforeLegacyPunctuation + ",.､?" })
        evidence("split-legacy-ascii-punctuation")
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons["€"].waitForExistence(timeout:3))
        app.buttons["SHIFT"].tap()
        XCTAssertTrue(app.buttons["，"].waitForExistence(timeout:3))
        app.terminate();app=XCUIApplication();app.launch()
        openAppKeyboardSettings(expandPhonetic:false)
        selectAppearanceOptions(prefix:"app-settings.",scroll:appKeyboardSettingsScroll,layout:savedLayout)
        revealSetting(enabled,in:appKeyboardSettingsScroll)
        if enabled.value as? String != "1" { enabled.tap() }
        if (computer.value as? String == "1") != savedComputer { computer.tap() }
        if !savedEnabled { enabled.tap() }
        revealSetting(app.buttons["app-settings.apply-to-keyboard"],in:appKeyboardSettingsScroll)
        app.buttons["app-settings.apply-to-keyboard"].tap()
    }

    func testTouchKeyboardUsesSharedSpaceSetting() {
        test00KeyboardOptInIsConfigured()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        app.segmentedControls["app-settings.composition-mode"].buttons["好打注音"].tap()
        app.segmentedControls["app-settings.keyboard-layout"].buttons["標準"].tap()
        let omission = app.switches["app-settings.omit-tones"]
        if omission.value as? String != "0" { omission.tap() }
        XCTAssertEqual(omission.value as? String, "0")
        let toggle = app.switches["app-settings.space-selects-candidates"]
        XCTAssertTrue(toggle.exists)
        if toggle.value as? String != "0" { toggle.tap() }
        XCTAssertEqual(toggle.value as? String, "0")
        resetAppLearningFromHome(returnTo: .virtual)
        app.buttons["app-settings.apply-to-keyboard"].tap()
        launchHostApp()
        XCTAssertTrue(revealField("message"))
        let output = field("message")
        output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        for key in "su3" { app.buttons[String(key)].tap() }
        app.buttons["SPACE"].tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你 " })
        app.buttons["BACKSPACE"].tap() // Remove the space, then correct the earlier character.
        app.buttons["keyboard.smart-cell.1"].tap()
        let alternate = app.buttons["第 2 個候選，妳"]
        XCTAssertTrue(alternate.waitForExistence(timeout: 3))
        alternate.tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "妳" })
        app.buttons["keyboard.smart-cell.1"].tap()
        let original = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "候選，你")).firstMatch
        XCTAssertTrue(original.waitForExistence(timeout: 3))
        original.tap() // Restore the learning preference before testing the enabled setting.
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你" })
        app.terminate()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        let enabled = app.switches["app-settings.space-selects-candidates"]
        if enabled.value as? String != "1" { enabled.tap() }
        XCTAssertEqual(enabled.value as? String, "1")
        app.buttons["app-settings.apply-to-keyboard"].tap()
        app.terminate()
        app.launch()
        openAppKeyboardSettings()
        XCTAssertEqual(app.switches["app-settings.space-selects-candidates"].value as? String, "1")
        launchHostApp()
        XCTAssertTrue(revealField("message"))
        let secondOutput = field("message")
        secondOutput.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        for key in "su3" { app.buttons[String(key)].tap() }
        app.buttons["SPACE"].tap()
        XCTAssertTrue(app.buttons["第 1 個候選，你"].waitForExistence(timeout: 3))
        XCTAssertEqual(visibleSmartOutput(secondOutput), "你")
        app.terminate()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        let restored = app.switches["app-settings.space-selects-candidates"]
        if restored.value as? String != "0" { restored.tap() }
        XCTAssertEqual(restored.value as? String, "0")
        app.buttons["app-settings.apply-to-keyboard"].tap()
    }

    func testSharedSpaceSelectionAndIndependentDownArrow() {
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        app.segmentedControls["app-settings.composition-mode"].buttons["好打注音"].tap()
        app.segmentedControls["app-settings.keyboard-layout"].buttons["標準"].tap()
        let toggle = app.switches["app-settings.space-selects-candidates"]
        XCTAssertTrue(toggle.exists)
        if toggle.value as? String != "0" { toggle.tap() }
        resetAppLearningFromHome(returnTo: .virtual)
        closeAppKeyboardSettings()
        openAppKeyboardSettings(.physical)
        if toggle.value as? String != "0" { toggle.tap() }
        app.navigationBars.buttons["完成"].tap()
        homeButton("open-hardware-editor").tap()
        let output = app.textViews["hardware-editor.output"]
        XCTAssertTrue(output.waitForExistence(timeout: 3))
        for key in "su3" { app.typeKey(String(key), modifierFlags: []) }
        app.buttons["hardware-editor.down"].tap()
        let firstCandidate = app.buttons["hardware-editor.candidate.1"]
        XCTAssertTrue(firstCandidate.label.contains("你"), firstCandidate.label)
        let firstPage = firstCandidate.label
        app.typeKey(" ", modifierFlags: [])
        XCTAssertNotEqual(firstCandidate.label, firstPage, "候選開啟後，空白仍負責翻頁")
        let secondPage = firstCandidate.label
        app.buttons["hardware-editor.backspace"].tap()
        XCTAssertEqual(firstCandidate.label, secondPage, "候選開啟時退格不能修改組字")
        app.buttons["hardware-editor.escape"].tap()
        XCTAssertFalse(firstCandidate.isEnabled)
        // With the list closed and Space selection disabled, Space inserts into
        // preedit. Removing it must reveal the original syllable to Down again.
        app.typeKey(" ", modifierFlags: [])
        XCTAssertEqual(output.value as? String, "")
        app.buttons["hardware-editor.backspace"].tap()
        app.buttons["hardware-editor.down"].tap()
        XCTAssertTrue(app.buttons["hardware-editor.candidate.1"].label.contains("你"))
        app.buttons["hardware-editor.candidate.1"].tap()
        app.buttons["hardware-editor.enter"].tap()
        XCTAssertEqual(output.value as? String, "你")
        app.navigationBars["實體鍵盤編輯器"].buttons.element(boundBy: 0).tap()
        openAppKeyboardSettings(.physical)
        toggle.tap()
        XCTAssertEqual(toggle.value as? String, "1")
        app.terminate()
        app.launch()
        openAppKeyboardSettings(.physical)
        XCTAssertEqual(toggle.value as? String, "1")
        app.navigationBars.buttons["完成"].tap()
        homeButton("open-hardware-editor").tap()
        for key in "su3" { app.typeKey(String(key), modifierFlags: []) }
        app.buttons["hardware-editor.space"].tap()
        XCTAssertTrue(app.buttons["hardware-editor.candidate.1"].label.contains("你"))
        XCTAssertEqual(output.value as? String, "") // Candidate selection retains uncommitted composition.
        app.buttons["hardware-editor.candidate.1"].tap()
        app.buttons["hardware-editor.enter"].tap()
        XCTAssertEqual(output.value as? String, "你")
        app.navigationBars["實體鍵盤編輯器"].buttons.element(boundBy: 0).tap()
        openAppKeyboardSettings(.physical)
        toggle.tap()
        XCTAssertEqual(toggle.value as? String, "0")
    }

    func testHsuLayoutSettingsPersistAndKeyboardKeepsEnglishKeycaps() {
        test00KeyboardOptInIsConfigured()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        let layout = app.segmentedControls["app-settings.keyboard-layout"]
        app.buttons["app-settings.keyboard-layout.info"].tap()
        let layoutHelp = app.alerts["注音鍵盤"]
        XCTAssertTrue(layoutHelp.waitForExistence(timeout: 3))
        XCTAssertTrue(layoutHelp.staticTexts.matching(NSPredicate(
            format: "label CONTAINS %@", "綠（lǜ）輸入 lv4"
        )).firstMatch.exists)
        layoutHelp.buttons["關閉"].tap()
        layout.buttons["許氏鍵盤"].tap()
        app.terminate()
        app.launch()
        openAppKeyboardSettings()
        XCTAssertTrue(layout.buttons["許氏鍵盤"].isSelected)

        launchHostApp()
        XCTAssertTrue(revealField("message"))
        field("message").tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings()
        let keyboardLayout = app.segmentedControls["bopomofo-keyboard-layout"]
        let layoutInfo = app.buttons["keyboard-settings.help.keyboard-layout"]
        revealSetting(layoutInfo, in: app.scrollViews["keyboard-settings.scroll"])
        layoutInfo.tap()
        let helpMessage = app.staticTexts["keyboard-settings.help.message"]
        XCTAssertTrue(helpMessage.waitForExistence(timeout: 3))
        XCTAssertTrue(helpMessage.label.contains("綠（lǜ）輸入 lv4"))
        app.buttons["keyboard-settings.help.close"].tap()
        // Extension preferences also work without Full Access to the App Group.
        keyboardLayout.buttons["許氏鍵盤"].tap()
        app.segmentedControls["bopomofo-composition-mode"].buttons["傳統注音"].tap()
        app.buttons["完成"].tap()
        XCTAssertEqual(app.buttons["j"].label, "j")
        for key in "nef" { app.buttons[String(key)].tap() }
        let candidate = app.buttons["第 1 個候選，你"]
        XCTAssertTrue(candidate.waitForExistence(timeout: 3))
        candidate.tap()
        XCTAssertTrue(waitForLayout { (self.field("message").value as? String) == "你" })

        openKeyboardSettings()
        keyboardLayout.buttons["標準"].tap()
        app.segmentedControls["bopomofo-composition-mode"].buttons["好打注音"].tap()
        app.buttons["完成"].tap()
        XCTAssertEqual(app.buttons["j"].label, "ㄨ")
        app.terminate()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        XCTAssertTrue(app.segmentedControls["app-settings.keyboard-layout"].buttons["許氏鍵盤"].isSelected)
        app.buttons["app-settings.apply-to-keyboard"].tap()

        launchHostApp()
        XCTAssertTrue(revealField("message"))
        field("message").tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings()
        XCTAssertTrue(keyboardLayout.buttons["許氏鍵盤"].isSelected)
        keyboardLayout.buttons["標準"].tap()
        app.buttons["完成"].tap()
        XCTAssertEqual(app.buttons["j"].label, "ㄨ")

        app.terminate()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        app.segmentedControls["app-settings.keyboard-layout"].buttons["標準"].tap()
    }

    func testSmartChineseAppearsImmediatelyWithoutRawPhonetics() throws {
        for omit in [false, true] {
            launchHostApp()
            XCTAssertTrue(revealField("default"))
            let output = field("default")
            tapInputField(output)
            XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
            openKeyboardSettings()
            app.segmentedControls["bopomofo-composition-mode"].buttons["好打注音"].tap()
            app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
            let omission = app.switches["keyboard-settings.omit-tones"]
            revealSetting(omission, in: app.scrollViews["keyboard-settings.scroll"])
            if (omission.value as? String == "1") != omit { omission.tap() }
            closeKeyboardSettings()
            for key in omit ? "sucl" : "su3cl3" { app.buttons[String(key)].tap() }
            XCTAssertEqual(app.buttons["keyboard.smart-cell.1"].label, "第 1 個組字，你")
            XCTAssertEqual(app.buttons["keyboard.smart-cell.2"].label, "第 2 個組字，好")
            XCTAssertEqual(output.value as? String, "你好")
            XCTAssertFalse(app.scrollViews["local-smart-readings"].exists)
            app.buttons["BACKSPACE"].tap()
            for key in omit ? "l" : "cl3" { app.buttons[String(key)].tap() }
            XCTAssertEqual(output.value as? String, "你好")
            let shot = XCTAttachment(screenshot: app.screenshot())
            shot.name = omit ? "local-smart-omit-preedit" : "local-smart-toned-preedit"
            shot.lifetime = .keepAlways; add(shot)
            app.buttons["ENTER"].tap()
            XCTAssertTrue(waitForLayout { output.value as? String == "你好" })
            XCTAssertTrue(app.buttons["SETTINGS"].isHittable, "Confirmation must not invoke the host Return")
            app.buttons["ENTER"].tap()
            XCTAssertTrue(waitForLayout { !self.app.buttons["SETTINGS"].exists })
            XCTAssertEqual(output.value as? String, "你好")
        }
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings()
        let omission = app.switches["keyboard-settings.omit-tones"]
        revealSetting(omission, in: app.scrollViews["keyboard-settings.scroll"])
        if omission.value as? String != "0" { omission.tap() }
        closeKeyboardSettings()
    }

    /// Optional browser plan: start tests/mobile-smart-browser/serve.py and open
    /// http://127.0.0.1:8877/?client=ios&live=1 in this isolated Simulator before running.
    func testSafariLocalSmartPreeditAndTwoStepSearch() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-composition-mode"].buttons["好打注音"].tap()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        let omission = app.switches["keyboard-settings.omit-tones"]
        revealSetting(omission, in: app.scrollViews["keyboard-settings.scroll"])
        if omission.value as? String != "1" { omission.tap() }
        closeKeyboardSettings()
        app = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        app.activate()
        let input = app.webViews.textFields["Local input"]
        XCTAssertTrue(input.waitForExistence(timeout: 10), "Open the loopback fixture in Safari first")
        input.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        for key in "sucl" { app.buttons[String(key)].tap() }
        XCTAssertEqual(input.value as? String, "你好")
        XCTAssertEqual(app.buttons["keyboard.smart-cell.2"].label, "第 2 個組字，好")
        app.buttons["BACKSPACE"].tap()
        app.buttons["l"].tap()
        XCTAssertEqual(input.value as? String, "你好")
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "safari-local-preedit"; screenshot.lifetime = .keepAlways; add(screenshot)
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { input.value as? String == "你好" })
        let report = app.webViews.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "\"submits\": 0")).firstMatch
        XCTAssertTrue(report.waitForExistence(timeout: 5), "First Enter must only confirm the local sentence")
        // A confirmed prefix starts asynchronous suggestions. The next twelve
        // omitted syllables must keep their editable tail while one is evicted.
        for _ in 0..<12 { for key in "su" { app.buttons[String(key)].tap() } }
        XCTAssertTrue(waitForLayout { input.value as? String == "你好" + String(repeating: "你", count: 12) })
        XCTAssertEqual(app.buttons["keyboard.smart-cell.11"].label, "第 11 個組字，你")
        app.buttons["BACKSPACE"].tap()
        app.buttons["u"].tap()
        XCTAssertEqual(input.value as? String, "你好" + String(repeating: "你", count: 12))
        app.buttons["keyboard.smart-cell.1"].tap()
        let original = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "候選，你")).firstMatch
        XCTAssertTrue(original.waitForExistence(timeout: 3)); original.tap()
        app.buttons["ENTER"].tap()
        let expected = "你好" + String(repeating: "你", count: 12)
        XCTAssertTrue(waitForLayout { input.value as? String == expected })
        XCTAssertTrue(report.exists, "Prefix and sentence commits must not search")
        app.buttons["ENTER"].tap()
        XCTAssertTrue(app.webViews.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "\"submits\": 1")).firstMatch.waitForExistence(timeout: 10))
        XCTAssertEqual(input.value as? String, expected)
        // Chinese appears before confirmation; only explicit empty Enter searches.
        for key in "cl" { app.buttons[String(key)].tap() }
        XCTAssertEqual(input.value as? String, expected + "好")
        app.buttons["ENTER"].tap()
        let confirmedQuery = expected + "好"
        XCTAssertTrue(waitForLayout { input.value as? String == confirmedQuery })
        XCTAssertTrue(app.webViews.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "\"submits\": 1")).firstMatch.exists)
        let replacement = confirmedQuery + "天氣"
        let suggestion = app.webViews.buttons[replacement]
        XCTAssertTrue(suggestion.waitForExistence(timeout: 5))
        XCTAssertTrue(suggestion.isHittable, "Suggestion must be visible above the keyboard")
        suggestion.tap()
        XCTAssertTrue(waitForLayout { input.value as? String == replacement })
        for key in "su" { app.buttons[String(key)].tap() }
        XCTAssertEqual(input.value as? String, replacement + "你")
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { input.value as? String == replacement + "你" })
    }

    /// Open a fresh loopback fixture before running this manual browser case.
    func testSafariInlineReplacementDoesNotReuseOldTail() throws {
        app = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        app.activate()
        let input = app.webViews.textFields["Local input"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        configureWebSmartKeyboard(omitsTones: true)
        let value = try XCTUnwrap(input.value as? String)
        let base = value == input.placeholderValue || value == "Local input" ? "" : value
        for key in "sucl" { app.buttons[String(key)].tap() }
        let query = base + "你好"
        XCTAssertTrue(waitForLayout { input.value as? String == query })
        let replacement = query + "天氣"
        let suggestion = app.webViews.buttons[replacement]
        XCTAssertTrue(suggestion.waitForExistence(timeout: 5))
        XCTAssertTrue(suggestion.isHittable)
        suggestion.tap()
        XCTAssertTrue(waitForLayout { input.value as? String == replacement })
        for key in "su" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { input.value as? String == replacement + "你" })
        XCTAssertEqual(app.buttons["keyboard.smart-cell.1"].label, "第 1 個組字，你")
        XCTAssertTrue(waitForLayout {
            let second = self.app.buttons["keyboard.smart-cell.2"]
            return !second.exists || !second.isEnabled
        }, "The previous website query must not remain editable in the keyboard")
        app.buttons["ENTER"].tap()
        XCTAssertEqual(input.value as? String, replacement + "你")
        keepKeyboardEvidence("safari-inline-website-replacement", output: input)
    }

    func testOmissionSpaceAndCompactReadingSeparators() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        configureWebSmartKeyboard(omitsTones: true)
        for ch in "ejo2u/u.cp2jia8" { app.buttons[String(ch)].tap() }
        XCTAssertTrue(app.buttons["SPACE"].label.contains("一聲"))
        app.buttons["SPACE"].tap()
        XCTAssertFalse(app.buttons["SPACE"].label.contains("一聲"))
        app.buttons["keyboard.smart-cell.6"].tap()
        let mother = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "個候選，媽")).firstMatch
        XCTAssertTrue(mother.waitForExistence(timeout: 3)); mother.tap()
        app.buttons["SPACE"].tap()
        XCTAssertEqual(app.buttons["keyboard.smart-cell.7"].label, "第 7 個組字， ")
        app.buttons["BACKSPACE"].tap()
        XCTAssertEqual(app.buttons["keyboard.smart-cell.6"].label, "第 6 個組字，媽")
        app.buttons["SPACE"].tap()
        keepKeyboardEvidence("space-c-compact-readings-and-retained-choice", output: output)
        app.buttons["ENTER"].tap()
        let first = "規定有很多媽 "
        XCTAssertTrue(waitForLayout { output.value as? String == first })
        // A whole pending phrase ending in an explicit tone needs one Space.
        for ch in "ejo2u/u.cp2jia83" { app.buttons[String(ch)].tap() }
        XCTAssertFalse(app.buttons["SPACE"].label.contains("一聲"))
        app.buttons["SPACE"].tap()
        XCTAssertEqual(output.value as? String, first + "規定有很多馬 ")
        XCTAssertEqual(app.buttons["keyboard.smart-cell.7"].label, "第 7 個組字， ")
        keepKeyboardEvidence("space-c-explicit-tone-gets-real-space-once", output: output)
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == first + "規定有很多馬 " })
        configureWebSmartKeyboard(omitsTones: false)
    }

    /// Manual search plan: open https://www.google.com/?hl=zh-TW in Safari first.
    func testSafariGoogleKeepsTypingAfterFirstConfirmation() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-composition-mode"].buttons["好打注音"].tap()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        let omission = app.switches["keyboard-settings.omit-tones"]
        revealSetting(omission, in: app.scrollViews["keyboard-settings.scroll"])
        if omission.value as? String != "1" { omission.tap() }
        closeKeyboardSettings()
        app = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        app.activate()
        let web = app.webViews.firstMatch
        XCTAssertTrue(web.waitForExistence(timeout: 15))
        let inputs = [web.searchFields.firstMatch, web.textFields.firstMatch, web.textViews.firstMatch]
        let input = try XCTUnwrap(inputs.first { $0.exists && $0.isHittable }, "Open the Google homepage in Safari first")
        input.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        for key in "sucl" {
            app.buttons[String(key)].tap()
        }
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { input.value as? String == "你好" })
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
        let tree = XCTAttachment(string: app.debugDescription)
        tree.name = "safari-google-first-confirm-accessibility"; tree.lifetime = .keepAlways; add(tree)
        XCTAssertTrue(web.descendants(matching: .any).matching(NSPredicate(
            format: "label CONTAINS %@ AND label != %@", "你好", "你好"
        )).firstMatch.waitForExistence(timeout: 10), "The real search page must display suggestions for this scenario")
        let firstShot = XCTAttachment(screenshot: app.screenshot())
        firstShot.name = "safari-google-first-confirm-with-suggestions"
        firstShot.lifetime = .keepAlways; add(firstShot)

        // Keep this exact field focused while suggestions for the confirmed
        // prefix remain visible. Local edits must not rewrite that prefix.
        for key in "sucl" {
            app.buttons[String(key)].tap()
        }
        app.buttons["BACKSPACE"].tap(); app.buttons["l"].tap()
        XCTAssertEqual(input.value as? String, "你好你好")
        let cell = app.buttons["keyboard.smart-cell.1"]
        cell.tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個候選，")).firstMatch.waitForExistence(timeout: 3))
        cell.tap() // Closing candidates keeps the draft and the app prefix.
        XCTAssertEqual(input.value as? String, "你好你好")
        for index in 0..<10 {
            for key in "su" { app.buttons[String(key)].tap() }
            XCTAssertEqual(visibleSmartOutput(input)?.count, 5 + index)
        }
        let shifted = try XCTUnwrap(input.value as? String)
        XCTAssertTrue(shifted.hasPrefix("你好")); XCTAssertGreaterThan(shifted.count, 2)
        app.buttons["BACKSPACE"].tap(); app.buttons["u"].tap()
        XCTAssertEqual(input.value as? String, shifted)
        let expected = try XCTUnwrap(visibleSmartOutput(input))
        XCTAssertEqual(expected.count, 14)
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { input.value as? String == expected })
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
        for key in "a8" { app.buttons[String(key)].tap() }
        app.buttons["BACKSPACE"].tap(); app.buttons["8"].tap()
        let third = try XCTUnwrap(visibleSmartOutput(input))
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { input.value as? String == third })
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
        let finalShot = XCTAttachment(screenshot: app.screenshot())
        finalShot.name = "safari-google-continued-after-confirmation"
        finalShot.lifetime = .keepAlways; add(finalShot)
        configureWebSmartKeyboard(omitsTones: false)
    }

    /// Manual simulator reproduction. Open a fresh Google homepage before each case.
    func testSafariGoogleCandidateChangeWithOneSpace() throws {
        try reproduceSafariGoogleCandidateChange(spaceCount: 1)
    }

    func testSafariGoogleCandidateChangeWithTwoSpaces() throws {
        try reproduceSafariGoogleCandidateChange(spaceCount: 2)
    }

    private func reproduceSafariGoogleCandidateChange(spaceCount: Int) throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        configureWebSmartKeyboard(omitsTones: true)
        app = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        app.activate()
        let web = app.webViews.firstMatch
        XCTAssertTrue(web.waitForExistence(timeout: 15))
        func visibleInput() -> XCUIElement? {
            (web.searchFields.allElementsBoundByIndex + web.textFields.allElementsBoundByIndex
                + web.textViews.allElementsBoundByIndex).first { $0.exists && $0.isHittable }
        }
        func record(_ phase: String, _ input: XCUIElement) -> String {
            let value = input.value as? String ?? ""
            let cells = (1...11).compactMap { index -> String? in
                let cell = app.buttons["keyboard.smart-cell.\(index)"]
                return cell.exists ? cell.label : nil
            }
            let state: [String: Any] = ["phase": phase, "spaceCount": spaceCount,
                "value": value, "scalars": value.unicodeScalars.map { String(format: "U+%04X", $0.value) },
                "cells": cells, "systemVersion": UIDevice.current.systemVersion]
            let data = try! JSONSerialization.data(withJSONObject: state, options: [.sortedKeys])
            let text = String(decoding: data, as: UTF8.self)
            print("SAFARI_SPACE_EVIDENCE \(text)")
            let attachment = XCTAttachment(string: text)
            attachment.name = "safari-\(spaceCount)-spaces-\(phase)-text"
            attachment.lifetime = .keepAlways; add(attachment)
            keepKeyboardEvidence("safari-\(spaceCount)-spaces-\(phase)", output: input)
            let tree = XCTAttachment(string: app.debugDescription)
            tree.name = "safari-\(spaceCount)-spaces-\(phase)-hierarchy"
            tree.lifetime = .keepAlways; add(tree)
            return value
        }
        func typeKeys(_ keys: String) { for key in keys { app.buttons[String(key)].tap() } }
        func choose(_ text: String, cell: Int) {
            let target = app.buttons["keyboard.smart-cell.\(cell)"]
            XCTAssertTrue(target.exists && target.isEnabled, "Missing editable cell \(cell)")
            target.tap()
            for _ in 0..<12 {
                let candidate = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "候選，" + text)).firstMatch
                if candidate.waitForExistence(timeout: 0.5) { candidate.tap(); return }
                let next = app.buttons["下一頁"]
                if !next.exists || !next.isEnabled { break }
                next.tap()
            }
            XCTFail("Candidate \(text) is unavailable")
        }
        let input = try XCTUnwrap(visibleInput(), "Open a fresh Google homepage in Safari first")
        input.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        // Keep tone omission enabled; explicit tones only make the setup phrase deterministic.
        typeKeys("elwu,3s06e;3")
        app.buttons["SPACE"].tap()
        typeKeys("y4u.6")
        let prefix = "高鐵南港 自由"
        XCTAssertEqual(record("before-search", input), prefix)
        XCTAssertEqual(app.buttons["keyboard.smart-cell.1"].label, "第 1 個組字，高")
        XCTAssertEqual(app.buttons["keyboard.smart-cell.7"].label, "第 7 個組字，由")
        app.buttons["ENTER"].tap() // Confirm the composition.
        XCTAssertEqual(input.value as? String, prefix)
        app.buttons["ENTER"].tap() // Submit the actual Google search.
        XCTAssertTrue(web.links.matching(NSPredicate(format: "label CONTAINS %@", "高鐵")).firstMatch.waitForExistence(timeout: 20),
                      "Google search results must load before appending")
        if visibleInput() == nil {
            let search = web.buttons.matching(NSPredicate(format: "label CONTAINS %@", prefix)).firstMatch
            XCTAssertTrue(search.waitForExistence(timeout: 5)); search.tap()
        }
        let resultInput = try XCTUnwrap(visibleInput(), "Google results must expose the query field")
        resultInput.coordinate(withNormalizedOffset: CGVector(dx: 0.8, dy: 0.5)).tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        XCTAssertEqual(record("after-search", resultInput), prefix)
        typeKeys("yji")
        choose("座", cell: 1)
        for _ in 0..<spaceCount { app.buttons["SPACE"].tap() }
        typeKeys("qul4ru84")
        let spaces = String(repeating: " ", count: spaceCount)
        // Google exposes a consecutive space as NBSP in Safari. Keep the raw
        // scalar evidence, but compare the visible two-space query for data loss.
        func visibleSpaces(_ value: String) -> String {
            value.replacingOccurrences(of: "\u{00A0}", with: " ")
        }
        let original = record("appended", resultInput)
        XCTAssertEqual(visibleSpaces(original), prefix + "座" + spaces + "票價")
        choose("作", cell: 1)
        let changed = record("changed-to-zuo", resultInput)
        choose("座", cell: 1)
        let restored = record("changed-back-to-seat", resultInput)
        XCTAssertEqual(visibleSpaces(changed), prefix + "作" + spaces + "票價", "Candidate change must preserve the submitted prefix and spaces")
        XCTAssertEqual(visibleSpaces(restored), prefix + "座" + spaces + "票價", "Changing back must preserve the submitted prefix and spaces")
        for round in 2...3 {
            choose("作", cell: 1)
            XCTAssertEqual(visibleSpaces(record("round-\(round)-zuo", resultInput)), prefix + "作" + spaces + "票價")
            choose("座", cell: 1)
            XCTAssertEqual(visibleSpaces(record("round-\(round)-seat", resultInput)), prefix + "座" + spaces + "票價")
        }
        // A subsequent syllable must still append at the end, not at the replaced word.
        typeKeys("su")
        XCTAssertEqual(visibleSpaces(record("continued-at-end", resultInput)), prefix + "座" + spaces + "票價你")
        app.buttons["BACKSPACE"].tap(); app.buttons["BACKSPACE"].tap()
        let expected = prefix + "座" + spaces + "票價"
        XCTAssertEqual(visibleSpaces(resultInput.value as? String ?? ""), expected)
        app.buttons["ENTER"].tap()
        XCTAssertEqual(visibleSpaces(record("confirmed", resultInput)), expected)
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable, "Confirmation must not submit the search")
        app.buttons["ENTER"].tap()
        let title = web.otherElements.matching(NSPredicate(format: "label CONTAINS %@ AND label CONTAINS %@",
            prefix + "座", "Google 搜尋")).firstMatch
        XCTAssertTrue(title.waitForExistence(timeout: 20), "The second Enter must search for the full edited query")
        let submittedInput = try XCTUnwrap(visibleInput(), "Search results must retain the submitted query")
        let submitted = record("searched-again", submittedInput)
        // Google may normalize whitespace after submission; the complete words must survive.
        XCTAssertEqual(visibleSpaces(submitted).split(whereSeparator: \.isWhitespace).joined(separator: " "),
            expected.split(whereSeparator: \.isWhitespace).joined(separator: " "))
    }

    /// Manual webpage plan: open the loopback fixture before running.
    func test01SafariRequestsDesktopWebsite() throws {
        app = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        app.activate()
        let previousMenu = app.buttons["PageMenuCloseButton"]
        if previousMenu.exists && previousMenu.isHittable { previousMenu.tap() }
        let tree = XCTAttachment(string: app.debugDescription)
        tree.name = "safari-desktop-page-menu-before"; tree.lifetime = .keepAlways; add(tree)
        let menu = app.buttons.matching(NSPredicate(format:
            "label IN %@ OR identifier CONTAINS[c] %@",
            ["Page Menu", "Page Settings", "頁面選單", "頁面設定"], "PageFormat")).firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 5)); menu.tap()
        let desktop = app.descendants(matching: .any).matching(NSPredicate(format: "label IN %@",
            ["Request Desktop Website", "要求電腦版網站", "要求桌面版網站", "切換為電腦版網站"])).firstMatch
        let mobile = app.descendants(matching: .any).matching(NSPredicate(format: "label IN %@",
            ["Request Mobile Website", "要求行動版網站", "要求手機版網站", "切換為行動版網站", "切換為手機版網站"])).firstMatch
        if !desktop.exists && !mobile.exists {
            let more = app.buttons.matching(NSPredicate(format: "label IN %@", ["More", "更多"])).firstMatch
            XCTAssertTrue(more.waitForExistence(timeout: 3)); more.tap()
        }
        let opened = XCTAttachment(string: app.debugDescription)
        opened.name = "safari-desktop-page-menu-opened"; opened.lifetime = .keepAlways; add(opened)
        if mobile.exists {
            let close = app.buttons["PageMenuCloseButton"]
            XCTAssertTrue(close.waitForExistence(timeout: 3)); close.tap()
        } else {
            XCTAssertTrue(desktop.waitForExistence(timeout: 5)); desktop.tap()
            XCTAssertTrue(app.webViews.firstMatch.waitForExistence(timeout: 10))
        }
    }

    func testSafariWebPageContinuesAfterFirstConfirmation() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default")); tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        app = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        app.activate()
        let web = app.webViews.firstMatch
        XCTAssertTrue(web.waitForExistence(timeout: 10))
        let area = web.textViews["Local input"]
        let input = area.exists ? area : web.textFields["Local input"]
        XCTAssertTrue(input.waitForExistence(timeout: 5)); input.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        let multiline = area.exists
        for (modeIndex, omit) in [false, true].enumerated() {
            configureWebSmartKeyboard(omitsTones: omit)
            let raw = try XCTUnwrap(input.value as? String)
            let base = raw == input.placeholderValue || raw == "Local input" ? "" : raw
            for key in omit ? "sucl" : "su3cl3" {
                app.buttons[String(key)].tap()
            }
            app.buttons["ENTER"].tap()
            let first = base + "你好"
            XCTAssertTrue(waitForLayout { input.value as? String == first })
            XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
            for index in 0..<12 {
                for key in omit ? "su" : "su3" { app.buttons[String(key)].tap() }
                XCTAssertEqual((input.value as? String)?.count, first.count + index + 1)
                XCTAssertEqual(visibleSmartOutput(input)?.count, first.count + index + 1)
                if index == 3 {
                    let cell = app.buttons["keyboard.smart-cell.1"]
                    cell.tap()
                    XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個候選，")).firstMatch.waitForExistence(timeout: 3))
                    cell.tap()
                    XCTAssertEqual((input.value as? String)?.count, first.count + index + 1)
                }
            }
            let shifted = try XCTUnwrap(input.value as? String)
            XCTAssertTrue(shifted.hasPrefix(first)); XCTAssertGreaterThan(shifted.count, first.count)
            app.buttons["BACKSPACE"].tap()
            for key in omit ? "u" : "su3" { app.buttons[String(key)].tap() }
            XCTAssertEqual(input.value as? String, shifted)
            let expected = try XCTUnwrap(visibleSmartOutput(input))
            XCTAssertEqual(expected.count, first.count + 12)
            app.buttons["ENTER"].tap()
            XCTAssertTrue(waitForLayout { input.value as? String == expected })
            for key in omit ? "cl" : "cl3" { app.buttons[String(key)].tap() }
            XCTAssertEqual(input.value as? String, expected + "好")
            app.buttons["BACKSPACE"].tap()
            for key in omit ? "l" : "cl3" { app.buttons[String(key)].tap() }
            let more = try XCTUnwrap(visibleSmartOutput(input))
            app.buttons["ENTER"].tap()
            XCTAssertTrue(waitForLayout { input.value as? String == more })
            XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
            let shot = XCTAttachment(screenshot: app.screenshot())
            shot.name = "safari-page-continued-\(multiline ? "textarea" : "input")-\(omit ? "omit" : "toned")"
            shot.lifetime = .keepAlways; add(shot)
            app.buttons["ENTER"].tap()
            if multiline {
                XCTAssertTrue(waitForLayout { input.value as? String == more + "\n" })
            } else {
                XCTAssertTrue(web.staticTexts.matching(NSPredicate(format: "label CONTAINS %@",
                    "\"submits\": \(modeIndex + 1)")).firstMatch.waitForExistence(timeout: 10))
                XCTAssertEqual(input.value as? String, more)
            }
        }
        configureWebSmartKeyboard(omitsTones: false)
    }

    private func configureWebSmartKeyboard(omitsTones: Bool) {
        openKeyboardSettings(expandPhonetic: false)
        let scroll = app.scrollViews["keyboard-settings.scroll"]
        setSettingsGroup("phonetic", prefix: "keyboard-settings", expanded: true, in: scroll)
        let method = app.segmentedControls["bopomofo-composition-mode"]
        revealSetting(method, in: scroll); method.buttons["好打注音"].tap()
        let layout = app.segmentedControls["bopomofo-keyboard-layout"]
        revealSetting(layout, in: scroll); layout.buttons["標準"].tap()
        let omission = app.switches["keyboard-settings.omit-tones"]
        revealSetting(omission, in: scroll)
        if (omission.value as? String == "1") != omitsTones { omission.tap() }
        closeKeyboardSettings()
    }

    func testToneOmissionUsesAnEditableGridInAllThreeLayouts() throws {
        XCUIDevice.shared.orientation = .portrait
        defer { XCUIDevice.shared.orientation = .portrait }
        launchHostApp()
        let portraitFrame = app.frame
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)

        let settings = app.buttons["SETTINGS"]
        let scroll = app.scrollViews["keyboard-settings.scroll"]
        let layout = app.segmentedControls["bopomofo-keyboard-layout"]
        let method = app.segmentedControls["bopomofo-composition-mode"]
        let omission = app.switches["keyboard-settings.omit-tones"]
        let close = app.windows.containing(.scrollView, identifier: "keyboard-settings.scroll")
            .firstMatch.buttons["完成"]
        let first = app.buttons["keyboard.smart-cell.1"]
        let second = app.buttons["keyboard.smart-cell.2"]
        let eleventh = app.buttons["keyboard.smart-cell.11"]
        let candidates = app.buttons.matching(NSPredicate(format: "label MATCHES %@", "^第 [1-9] 個候選，.+$"))
        let alternate = candidates.matching(NSPredicate(format: "label MATCHES %@", "^第 [1-9] 個候選，[^你]$"))
            .firstMatch

        addTeardownBlock { [weak self] in
            guard let self else { return }
            XCUIDevice.shared.orientation = .portrait
            if !settings.isHittable { self.tapInputField(output) }
            guard settings.waitForExistence(timeout: 2), settings.isHittable else { return }
            openKeyboardSettings()
            if layout.buttons["標準"].isHittable { layout.buttons["標準"].tap() }
            if method.buttons["好打注音"].isHittable { method.buttons["好打注音"].tap() }
            self.revealSetting(omission, in: scroll)
            if omission.value as? String == "1" { omission.tap() }
            if close.isHittable { close.tap() }
        }

        openKeyboardSettings()
        XCTAssertTrue(layout.buttons["標準"].waitForExistence(timeout: 3))
        method.buttons["好打注音"].tap()
        layout.buttons["標準"].tap()
        revealSetting(omission, in: scroll)
        XCTAssertEqual(omission.label, "好打注音省略聲調")
        let omissionInfo = app.buttons["keyboard-settings.help.omit-tones"]
        XCTAssertTrue(omissionInfo.isHittable)
        let omissionValue = omission.value as? String
        omissionInfo.tap()
        let helpTitle = app.staticTexts["keyboard-settings.help.title"]
        let helpMessage = app.staticTexts["keyboard-settings.help.message"]
        let closeHelp = app.buttons["keyboard-settings.help.close"]
        XCTAssertTrue(helpTitle.waitForExistence(timeout: 3))
        XCTAssertEqual(helpTitle.label, "好打注音省略聲調")
        XCTAssertTrue(helpMessage.label.contains("漢語拼音"))
        closeHelp.tap()
        XCTAssertEqual(omission.value as? String, omissionValue)
        if omission.value as? String == "0" { omission.tap() }
        close.tap()

        for key in "sucl" { app.buttons[String(key)].tap() }
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        XCTAssertEqual(first.label, "第 1 個組字，你")
        XCTAssertEqual(second.label, "第 2 個組字，好")
        XCTAssertTrue(waitForLayout { output.value as? String == "你好" })
        XCTAssertFalse(candidates.firstMatch.exists)
        XCTAssertTrue(app.buttons["3"].isHittable)

        openKeyboardSettings()
        XCTAssertTrue(layout.buttons["許氏鍵盤"].waitForExistence(timeout: 3))
        layout.buttons["許氏鍵盤"].tap()
        revealSetting(omission, in: scroll)
        XCTAssertTrue(omission.isEnabled)
        XCTAssertEqual(omission.value as? String, "1")
        close.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "你好" })
        for key in "nehw" { app.buttons[String(key)].tap() }
        XCTAssertEqual(first.label, "第 1 個組字，你")
        XCTAssertEqual(second.label, "第 2 個組字，好")
        XCTAssertTrue(waitForLayout { output.value as? String == "你好你好" })
        XCTAssertFalse(candidates.firstMatch.exists)
        XCTAssertTrue(app.buttons["f"].isHittable)
        first.tap()
        XCTAssertTrue(alternate.waitForExistence(timeout: 3))
        let hsuReplacement = String(alternate.label.suffix(1))
        alternate.tap()
        XCTAssertTrue(waitForLayout { first.label == "第 1 個組字，" + hsuReplacement })
        XCTAssertEqual(second.label, "第 2 個組字，好")
        XCTAssertEqual(output.value as? String, "你好" + hsuReplacement + "好")

        let pinyinHostPrefix = "你好" + hsuReplacement + "好"
        openKeyboardSettings()
        XCTAssertTrue(layout.buttons["漢語拼音"].waitForExistence(timeout: 3))
        layout.buttons["漢語拼音"].tap()
        revealSetting(omission, in: scroll)
        XCTAssertTrue(omission.isEnabled)
        XCTAssertEqual(omission.value as? String, "1")
        close.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == pinyinHostPrefix })
        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        XCTAssertTrue(waitForLayout { self.app.buttons["n"].isHittable })
        openKeyboardSettings()
        let spaceInfo = app.buttons["keyboard-settings.help.space-selects-candidates"]
        revealSetting(spaceInfo, in: scroll)
        let spaceInfoFrame = spaceInfo.frame
        spaceInfo.tap()
        XCTAssertTrue(helpTitle.waitForExistence(timeout: 3))
        XCTAssertEqual(helpTitle.label, "好打注音使用空白鍵選字")
        XCTAssertTrue(helpMessage.label.contains("空白鍵可完成讀音"))
        XCTAssertTrue(closeHelp.isHittable)
        closeHelp.tap()
        XCTAssertTrue(spaceInfo.isHittable)
        XCTAssertEqual(spaceInfo.frame.midY, spaceInfoFrame.midY, accuracy: 2)
        close.tap()

        for key in "nihao" { app.buttons[String(key)].tap() }
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        XCTAssertEqual(first.label, "第 1 個組字，你")
        XCTAssertEqual(second.label, "第 2 個組字，好")
        XCTAssertTrue(waitForLayout { output.value as? String == pinyinHostPrefix + "你好" })
        XCTAssertFalse(candidates.firstMatch.exists)
        XCTAssertTrue(app.buttons["3"].isHittable)

        first.tap()
        XCTAssertTrue(alternate.waitForExistence(timeout: 3))
        let replacement = String(alternate.label.suffix(1))
        alternate.tap()
        XCTAssertTrue(waitForLayout { first.label == "第 1 個組字，" + replacement })
        XCTAssertEqual(second.label, "第 2 個組字，好")
        XCTAssertFalse(candidates.firstMatch.exists)
        XCTAssertEqual(output.value as? String, pinyinHostPrefix + replacement + "好")

        let trailingReadings = String(repeating: "ma", count: 10)
        for key in trailingReadings { app.buttons[String(key)].tap() }
        XCTAssertTrue(eleventh.waitForExistence(timeout: 3))
        let prefix = pinyinHostPrefix + replacement
        let tail = (1...11).map { index in
            let label = app.buttons["keyboard.smart-cell.\(index)"].label
            return String(label.split(separator: "，", maxSplits: 1).last ?? "")
        }.joined()
        XCTAssertEqual(tail.count, 11)
        let expected = prefix + tail
        XCTAssertEqual(output.value as? String, expected)
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == expected },
                      "Expected \(expected), got \(String(reflecting: output.value))")
    }

    func testHanyuPinyinTouchKeyboardUsesExistingComposition() throws {
        XCUIDevice.shared.orientation = .portrait
        defer { XCUIDevice.shared.orientation = .portrait }
        launchHostApp()
        let portraitFrame = app.frame
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)

        let settings = app.buttons["SETTINGS"]
        let layout = app.segmentedControls["bopomofo-keyboard-layout"]
        let method = app.segmentedControls["bopomofo-composition-mode"]
        let closeSettings = app.windows.containing(.scrollView, identifier: "keyboard-settings.scroll")
            .firstMatch.buttons["完成"]
        addTeardownBlock { [weak self] in
            guard let self else { return }
            if !settings.isHittable { self.tapInputField(output) }
            guard settings.waitForExistence(timeout: 2) else { return }
            openKeyboardSettings()
            if layout.buttons["標準"].isHittable { layout.buttons["標準"].tap() }
            if method.buttons["好打注音"].isHittable { method.buttons["好打注音"].tap() }
            if closeSettings.isHittable { closeSettings.tap() }
        }

        openKeyboardSettings()
        XCTAssertTrue(layout.buttons["漢語拼音"].waitForExistence(timeout: 3))
        layout.buttons["漢語拼音"].tap()
        method.buttons["傳統注音"].tap()
        closeSettings.tap()
        XCTAssertEqual(app.buttons["z"].label, "z")
        for key in "zhong" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { output.value as? String == "zhong" })
        app.buttons["BACKSPACE"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "zhon" })
        app.buttons["g"].tap()
        app.buttons["SPACE"].tap()
        let middle = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "候選，中")).firstMatch
        XCTAssertTrue(middle.waitForExistence(timeout: 3))
        middle.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "中" })

        try selectCompositionMode("好打注音")
        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        XCTAssertTrue(waitForLayout { self.app.buttons["n"].isHittable })
        XCTAssertEqual(app.buttons["n"].label, "n")
        for key in "ni3hao3" { app.buttons[String(key)].tap() }
        XCTAssertEqual(output.value as? String, "中你好")
        XCTAssertEqual(app.buttons["keyboard.smart-cell.2"].label, "第 2 個組字，好")
        app.buttons["ENTER"].tap()
        XCTAssertEqual(output.value as? String, "中你好")
    }

    func testEtenLayoutsUseNativeKeysAndOmittedToneComposition() {
        XCUIDevice.shared.orientation = .portrait
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)

        let settings = app.buttons["SETTINGS"]
        let scroll = app.scrollViews["keyboard-settings.scroll"]
        let layout = app.segmentedControls["bopomofo-keyboard-layout"]
        let method = app.segmentedControls["bopomofo-composition-mode"]
        let omission = app.switches["keyboard-settings.omit-tones"]
        let done = app.windows.containing(.scrollView, identifier: "keyboard-settings.scroll")
            .firstMatch.buttons["完成"]

        openKeyboardSettings()
        method.buttons["傳統注音"].tap()
        revealSetting(layout, in: scroll)
        layout.buttons["倚天"].tap()
        done.tap()
        XCTAssertEqual(app.buttons["n"].label, "ㄋ")
        XCTAssertEqual(app.buttons["="].label, "ㄦ")
        XCTAssertEqual(app.buttons["'"].label, "ㄘ")
        XCTAssertTrue(app.buttons["EMOJI"].isHittable)
        for key in "ne3" { app.buttons[String(key)].tap() }
        let candidate = app.buttons["第 1 個候選，你"]
        XCTAssertTrue(candidate.waitForExistence(timeout: 3))
        let etenScreenshot = XCTAttachment(screenshot: app.screenshot())
        etenScreenshot.name = "ios-eten-candidates"
        etenScreenshot.lifetime = .keepAlways
        add(etenScreenshot)
        candidate.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "你" })

        openKeyboardSettings()
        method.buttons["好打注音"].tap()
        revealSetting(omission, in: scroll)
        if omission.value as? String == "0" { omission.tap() }
        revealSetting(layout, in: scroll)
        layout.buttons["倚天 26 鍵"].tap()
        XCTAssertTrue(omission.isEnabled)
        XCTAssertEqual(omission.value as? String, "1")
        done.tap()
        XCTAssertEqual(app.buttons["n"].label, "n")
        for key in "nehz" { app.buttons[String(key)].tap() }
        XCTAssertEqual(app.buttons["keyboard.smart-cell.1"].label, "第 1 個組字，你")
        XCTAssertEqual(app.buttons["keyboard.smart-cell.2"].label, "第 2 個組字，好")
        let eten26Screenshot = XCTAttachment(screenshot: app.screenshot())
        eten26Screenshot.name = "ios-eten26-tone-omission"
        eten26Screenshot.lifetime = .keepAlways
        add(eten26Screenshot)
        app.buttons["ENTER"].tap()
        XCTAssertTrue(waitForLayout { (output.value as? String)?.hasPrefix("你你好") == true })

        openKeyboardSettings()
        revealSetting(omission, in: scroll)
        omission.tap()
        revealSetting(layout, in: scroll)
        layout.buttons["標準"].tap()
        done.tap()
    }

    func testUserPhraseManagerOpensAndCreatesPhrase() {
        app = XCUIApplication()
        app.launch()

        let manager = app.buttons["open-user-phrases"]
        XCTAssertTrue(manager.waitForExistence(timeout: 8))
        manager.tap()
        XCTAssertTrue(app.navigationBars["好打注音自訂詞"].waitForExistence(timeout: 3))
        let list = app.tables["user-phrases.list"]
        XCTAssertTrue(list.exists)
        let phrase = list.cells.containing(.staticText, identifier: "琦琦").firstMatch
        if phrase.exists {
            phrase.swipeLeft()
            app.buttons["刪除"].tap()
        }

        let add = app.buttons["user-phrases.add"]
        XCTAssertTrue(add.isEnabled,
            "自訂詞無法新增；請檢查測試包的 App Group 簽章。\(app.alerts.debugDescription)")
        add.tap()
        let text = app.textFields["user-phrases.text"]
        let reading = app.textFields["user-phrases.reading"]
        XCTAssertTrue(text.waitForExistence(timeout: 3))
        text.tap()
        text.typeText("琦琦")
        reading.tap()
        reading.typeText("su3cl3")
        app.alerts["新增自訂詞"].buttons["儲存"].tap()
        XCTAssertTrue(phrase.waitForExistence(timeout: 3))
        phrase.swipeLeft()
        app.buttons["刪除"].tap()
        XCTAssertFalse(phrase.exists)
    }

    func testSmokeHardwareKeyboardEditorOpens() {
        app = XCUIApplication()
        app.launch()

        let openEditor = app.buttons["open-hardware-editor"]
        XCTAssertTrue(openEditor.waitForExistence(timeout: 8))
        openEditor.tap()

        XCTAssertTrue(app.navigationBars["實體鍵盤編輯器"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.textViews["hardware-editor.output"].exists)
        XCTAssertTrue(app.buttons["hardware-editor.candidate.1"].exists)
        for identifier in [
            "hardware-editor.clear", "hardware-editor.copy", "hardware-editor.share"
        ] {
            XCTAssertTrue(app.buttons[identifier].exists, "編輯器缺少控制項：\(identifier)")
        }
    }

    func testSmokeContainerAppSurvivesRotationAndRelaunch() {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }

        app = XCUIApplication()
        app.launch()
        let openEditor = app.buttons["open-hardware-editor"]
        XCTAssertTrue(openEditor.waitForExistence(timeout: 8))

        XCUIDevice.shared.orientation = .landscapeLeft
        XCTAssertTrue(openEditor.waitForExistence(timeout: 3))
        XCTAssertTrue(revealControl(openEditor), "旋轉或重開後找不到可操作的編輯器入口")
        XCTAssertTrue(openEditor.isHittable)

        app.terminate()
        app.launch()
        XCTAssertTrue(app.staticTexts["琦琦輸入法"].waitForExistence(timeout: 8))
        XCTAssertTrue(revealControl(openEditor), "旋轉或重開後找不到可操作的編輯器入口")
        XCTAssertTrue(openEditor.isHittable)
    }

    func testSmokeSettingsEntryOpensSystemSettings() {
        app = XCUIApplication()
        app.launch()

        let openSettings = app.buttons["open-system-settings"]
        XCTAssertTrue(openSettings.waitForExistence(timeout: 8))
        openSettings.tap()

        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        XCTAssertTrue(settings.wait(for: .runningForeground, timeout: 5))
    }

    func testAcknowledgementsAreBundledAndReachable() {
        app = XCUIApplication()
        app.launch()

        let button = app.buttons["open-acknowledgements"]
        XCTAssertTrue(button.waitForExistence(timeout: 8))
        button.tap()

        XCTAssertTrue(app.navigationBars["授權與致謝"].waitForExistence(timeout: 3))
        let directory = app.tables["acknowledgements.components"]
        XCTAssertTrue(directory.waitForExistence(timeout: 3))
        let yahoo = directory.cells["acknowledgements.component.yahoo"]
        XCTAssertTrue(yahoo.exists)
        yahoo.tap()
        let notices = app.textViews["acknowledgements-text"]
        XCTAssertTrue(notices.waitForExistence(timeout: 3))
        XCTAssertTrue((notices.value as? String)?.contains("Yahoo! Inc.") == true)
        XCTAssertTrue((notices.value as? String)?.contains("Redistribution and use") == true)
        app.navigationBars.buttons.element(boundBy: 0).tap()

        let rust = directory.cells["acknowledgements.component.rust"]
        XCTAssertTrue(revealControl(rust))
        rust.tap()
        XCTAssertTrue(notices.waitForExistence(timeout: 3))
        let rustText = notices.value as? String ?? ""
        XCTAssertTrue(rustText.contains("The Rust Project Developers"))
        XCTAssertTrue(rustText.contains("The Crossbeam Project Developers"))
        XCTAssertTrue(rustText.contains("Unicode"))
        XCTAssertTrue(rustText.contains("Permission is hereby granted"))
        let detail = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        detail.name = "iOS Rust component acknowledgements"
        detail.lifetime = .keepAlways
        add(detail)
        app.navigationBars.buttons.element(boundBy: 0).tap()
        let keykey = directory.cells["acknowledgements.component.keykey"]
        XCTAssertTrue(revealControl(keykey))
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "iOS acknowledgements component directory"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        keykey.tap()
        XCTAssertTrue((notices.value as? String)?.contains("Chui-Ping Cheng") == true)

    }

    func testSupporterPurchaseControlsAreReachable() {
        app = XCUIApplication()
        app.launchArguments = ["-KeyKeySupporterReview"]
        app.launch()

        let purchase = app.buttons["supporter.purchase"]
        let restore = app.buttons["supporter.restore"]
        for _ in 0..<6 where !purchase.isHittable {
            app.swipeUp()
        }
        XCTAssertTrue(purchase.exists)
        XCTAssertTrue(purchase.isHittable)
        XCTAssertTrue(restore.exists)
        XCTAssertTrue(restore.isHittable)
    }

    func testSupporterSectionOrderFollowsEntitlement() {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }
        for status in ["trial", "expired", "paid"] {
            app = XCUIApplication()
            app.launchArguments = ["-KeyKeySupporterFixture", status]
            app.launch()
            let title = app.staticTexts["supporter.title"]
            let purchase = app.buttons["supporter.purchase"]
            let restore = app.buttons["supporter.restore"]
            XCTAssertTrue(title.waitForExistence(timeout: 8))
            if status == "paid" {
                for _ in 0..<8 where !purchase.isHittable { app.swipeUp() }
                XCTAssertTrue(purchase.isHittable)
                XCTAssertEqual(purchase.label, "謝謝支持")
                XCTAssertFalse(purchase.isEnabled)
                XCTAssertFalse(restore.exists)
                XCTAssertLessThan(app.buttons["open-acknowledgements"].frame.maxY,
                                  title.frame.minY)
                XCTAssertLessThan(app.buttons["open-input-field-test"].frame.maxY,
                                  title.frame.minY)
            } else {
                XCTAssertLessThan(app.staticTexts["app.version"].frame.maxY, title.frame.minY)
                XCTAssertLessThan(restore.frame.maxY, app.staticTexts["app.subtitle"].frame.minY)
                XCTAssertTrue(restore.exists)
                XCTAssertTrue(waitForLayout { purchase.label == "付費支持" && purchase.isEnabled })
            }
            XCTAssertTrue(app.staticTexts["supporter.price"].exists)
            let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            screenshot.name = "Supporter section order: \(status)"
            screenshot.lifetime = .keepAlways
            add(screenshot)
            app.terminate()
        }
    }

    func testHardwareEditorSupportPromptGatingAndLongConnection() {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }
        let keyboardName = "Magic Keyboard Bluetooth USB Keyboard with a very long device name"
        for status in ["expired", "trial", "paid"] {
            app = XCUIApplication()
            app.launchArguments = ["-KeyKeySupporterFixture", status,
                                   "-KeyKeyHardwareKeyboardName", keyboardName]
            app.launch()
            let editor = app.buttons["open-hardware-editor"]
            XCTAssertTrue(editor.waitForExistence(timeout: 8))
            for _ in 0..<8 where !editor.isHittable { app.swipeUp() }
            editor.tap()
            let method = app.buttons["hardware-editor.composition-mode"]
            XCTAssertTrue(method.waitForExistence(timeout: 3))
            method.tap(); app.buttons["好打注音"].tap()
            let prompt = app.staticTexts["hardware-editor.supporter-prompt"]
            let connection = app.staticTexts["hardware-editor.connection"]
            XCTAssertEqual(connection.label, "已連線：\(keyboardName)・可以直接輸入")
            if status == "expired" {
                XCTAssertTrue(prompt.waitForExistence(timeout: 3))
                XCTAssertEqual(prompt.label, "歡迎付費支持")
                XCTAssertFalse(app.buttons["hardware-editor.supporter-prompt"].exists)
                XCTAssertEqual(connection.frame.midY, prompt.frame.midY, accuracy: 1)
                XCTAssertLessThan(connection.frame.maxX, prompt.frame.minX)
                XCTAssertGreaterThan(connection.frame.width, 0)
                XCTAssertLessThanOrEqual(prompt.frame.maxX, app.frame.maxX)
                let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
                screenshot.name = "Hardware editor long connection and support prompt"
                screenshot.lifetime = .keepAlways
                add(screenshot)
                for name in ["傳統注音", "倉頡", "簡易"] {
                    method.tap(); app.buttons[name].tap()
                    XCTAssertFalse(prompt.exists, "提示應只出現在好打注音")
                }
                method.tap(); app.buttons["好打注音"].tap()
                XCTAssertTrue(prompt.exists)
                app.buttons["hardware-editor.mode"].tap()
                XCTAssertFalse(prompt.exists)
                app.buttons["hardware-editor.mode"].tap()
                XCTAssertTrue(prompt.exists)
                app.navigationBars["實體鍵盤編輯器"].buttons.element(boundBy: 0).tap()
                let purchase = app.buttons["supporter.purchase"]
                for _ in 0..<8 where !purchase.isHittable { app.swipeDown() }
                XCTAssertTrue(waitForLayout { purchase.label == "付費支持" && purchase.isEnabled })
                purchase.tap()
                XCTAssertTrue(waitForLayout { purchase.label == "謝謝支持" })
                for _ in 0..<8 where !editor.isHittable { app.swipeDown() }
                editor.tap()
                XCTAssertTrue(method.waitForExistence(timeout: 3))
                XCTAssertFalse(prompt.exists, "購買完成後重進編輯器應刷新授權")
            } else {
                XCTAssertFalse(prompt.exists)
            }
            app.terminate()
        }
    }

    func testSupporterRestoreReordersSectionAndHidesPrompt() {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }
        app = XCUIApplication()
        app.launchArguments = ["-KeyKeySupporterFixture", "expired"]
        app.launch()
        let restore = app.buttons["supporter.restore"]
        let purchase = app.buttons["supporter.purchase"]
        XCTAssertTrue(restore.waitForExistence(timeout: 8))
        XCTAssertTrue(waitForLayout { restore.isEnabled })
        for _ in 0..<8 where !restore.isHittable { app.swipeUp() }
        restore.tap()
        XCTAssertTrue(waitForLayout { purchase.label == "謝謝支持" })
        XCTAssertFalse(purchase.isEnabled)
        XCTAssertFalse(restore.exists)
        for _ in 0..<8 where !purchase.isHittable { app.swipeUp() }
        XCTAssertTrue(purchase.isHittable)
        XCTAssertLessThan(app.buttons["open-acknowledgements"].frame.maxY,
                          app.staticTexts["supporter.title"].frame.minY)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Restored supporter section at the bottom"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let editor = app.buttons["open-hardware-editor"]
        for _ in 0..<8 where !editor.isHittable { app.swipeDown() }
        XCTAssertTrue(editor.isHittable)
        editor.tap()
        let method = app.buttons["hardware-editor.composition-mode"]
        XCTAssertTrue(method.waitForExistence(timeout: 3))
        method.tap(); app.buttons["好打注音"].tap()
        XCTAssertFalse(app.staticTexts["hardware-editor.supporter-prompt"].exists,
                       "恢復購買後重進編輯器應隱藏提示")
    }

    func testHardwareKeyboardEditorHasCopyAndShareActions() {
        app = XCUIApplication()
        app.launch()

        let openEditor = app.buttons["open-hardware-editor"]
        XCTAssertTrue(openEditor.waitForExistence(timeout: 8))
        openEditor.tap()

        XCTAssertTrue(app.navigationBars["實體鍵盤編輯器"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.textViews["hardware-editor.output"].exists)
        for action in ["hardware-editor.clear", "hardware-editor.copy", "hardware-editor.share"] {
            XCTAssertTrue(app.buttons[action].exists)
            XCTAssertTrue(app.buttons[action].isHittable)
        }
        XCTAssertTrue(app.buttons["hardware-editor.mode"].exists)
        XCTAssertTrue(app.buttons["hardware-editor.composition-mode"].exists)
        XCTAssertTrue(app.buttons["hardware-editor.width"].exists)
        XCTAssertTrue(app.buttons["hardware-editor.symbols"].exists)
        XCTAssertTrue(app.buttons["hardware-editor.emoji"].exists)
        XCTAssertEqual(app.buttons["hardware-editor.emoji"].label, "表情符號")
        let editorOutput = app.textViews["hardware-editor.output"]
        let clearAction = app.buttons["hardware-editor.clear"]
        for control in [
            "escape", "backspace", "enter", "left", "up", "down", "right", "space"
        ] {
            let button = app.buttons["hardware-editor.\(control)"]
            XCTAssertTrue(button.exists)
            XCTAssertTrue(
                button.isHittable,
                "\(control) should be visible and hittable; frame=\(button.frame); "
                    + "output=\(editorOutput.frame); clear=\(clearAction.frame)"
            )
        }
        let help = app.buttons["hardware-editor.help"]
        XCTAssertTrue(help.exists)
        XCTAssertTrue(help.isHittable)
        let phrasePicker = app.buttons["hardware-editor.phrases"]
        XCTAssertTrue(phrasePicker.exists)
        XCTAssertTrue(app.staticTexts["hardware-editor.cursor-position"].exists)
        XCTAssertFalse(app.staticTexts["準備輸入"].exists)
        for number in 1...9 {
            XCTAssertTrue(app.buttons["hardware-editor.candidate.\(number)"].exists)
        }

        // Verify the physical-keyboard path before any touch control can take
        // first-responder focus away from the capture view.
        app.typeKey("q", modifierFlags: [])
        app.typeKey("k", modifierFlags: .control)
        let cancelClear = app.buttons["hardware-editor.clear-cancel"]
        let confirmClear = app.buttons["hardware-editor.clear-confirm"]
        XCTAssertTrue(cancelClear.waitForExistence(timeout: 2))
        XCTAssertTrue(confirmClear.exists)
        // iOS 26 Simulator consumes XCUIKeyboardKeyEscape before UIKit's app
        // responder chain. The app still handles both UIKeyCommand Escape and
        // raw HID Escape; use the visible cancel action for UI automation.
        cancelClear.tap()
        XCTAssertFalse(confirmClear.exists)
        app.typeKey("k", modifierFlags: .command)
        XCTAssertTrue(confirmClear.waitForExistence(timeout: 2))
        confirmClear.tap()
        XCTAssertFalse(confirmClear.exists)

        let layoutScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        layoutScreenshot.name = "Hardware keyboard editor layout"
        layoutScreenshot.lifetime = .keepAlways
        add(layoutScreenshot)

        help.tap()
        XCTAssertTrue(app.alerts["實體鍵盤操作"].waitForExistence(timeout: 2))
        app.alerts["實體鍵盤操作"].buttons["知道了"].tap()

        let firstCandidate = app.buttons["hardware-editor.candidate.1"]
        let stableOutputFrame = app.textViews["hardware-editor.output"].frame
        let stableFirstCandidateFrame = firstCandidate.frame
        let stableLastCandidateFrame = app.buttons["hardware-editor.candidate.9"].frame
        XCTAssertFalse(firstCandidate.isEnabled)
        app.buttons["hardware-editor.symbols"].tap()
        XCTAssertTrue(firstCandidate.isEnabled)
        XCTAssertEqual(
            app.textViews["hardware-editor.output"].frame.minY,
            stableOutputFrame.minY,
            accuracy: 0.5
        )
        XCTAssertEqual(firstCandidate.frame.minY, stableFirstCandidateFrame.minY, accuracy: 0.5)
        XCTAssertEqual(
            app.buttons["hardware-editor.candidate.9"].frame.maxY,
            stableLastCandidateFrame.maxY,
            accuracy: 0.5
        )
        let page = app.staticTexts["hardware-editor.page"]
        XCTAssertTrue(page.waitForExistence(timeout: 1))
        XCTAssertEqual(page.label, "1/10")
        XCTAssertGreaterThanOrEqual(
            page.frame.minY,
            app.buttons["hardware-editor.candidate.9"].frame.maxY - 1
        )
        let pagingScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        pagingScreenshot.name = "Hardware keyboard editor paging layout"
        pagingScreenshot.lifetime = .keepAlways
        add(pagingScreenshot)
        let firstSymbol = firstCandidate.label
        app.buttons["hardware-editor.emoji"].tap()
        XCTAssertTrue(firstCandidate.isEnabled)
        XCTAssertNotEqual(firstCandidate.label, firstSymbol)

        phrasePicker.tap()
        XCTAssertTrue(app.navigationBars["關聯詞詞庫"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.cells["hardware-editor.phrases.base-only"].exists)
        XCTAssertTrue(app.cells["hardware-editor.phrases.none"].exists)
        app.buttons["hardware-editor.phrases.done"].tap()
        XCTAssertTrue(app.navigationBars["實體鍵盤編輯器"].waitForExistence(timeout: 3))

        let output = app.textViews["hardware-editor.output"]
        let clear = app.buttons["hardware-editor.clear"]
        let copy = app.buttons["hardware-editor.copy"]
        let share = app.buttons["hardware-editor.share"]
        let portraitOutputFrame = output.frame
        let portraitCandidateFrame = firstCandidate.frame
        let portraitClearFrame = clear.frame
        let portraitCopyFrame = copy.frame
        let portraitShareFrame = share.frame

        XCUIDevice.shared.orientation = .landscapeLeft
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }
        let landscapeCandidate = app.buttons["hardware-editor.candidate.1"]
        XCTAssertTrue(output.waitForExistence(timeout: 2))
        XCTAssertTrue(landscapeCandidate.waitForExistence(timeout: 2))
        XCTAssertTrue(waitForLayout {
            output.frame.maxX <= landscapeCandidate.frame.minX + 1
                && phrasePicker.frame.maxX <= clear.frame.minX + 1
        })
        XCTAssertLessThanOrEqual(output.frame.maxX, landscapeCandidate.frame.minX + 1)
        XCTAssertLessThanOrEqual(landscapeCandidate.frame.maxX, phrasePicker.frame.minX + 1)
        XCTAssertLessThanOrEqual(phrasePicker.frame.maxX, clear.frame.minX + 1)
        XCTAssertLessThan(clear.frame.minY, copy.frame.minY)
        XCTAssertLessThan(copy.frame.minY, share.frame.minY)

        let landscapeScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        landscapeScreenshot.name = "Hardware keyboard editor landscape columns"
        landscapeScreenshot.lifetime = .keepAlways
        add(landscapeScreenshot)

        XCUIDevice.shared.orientation = .portrait
        let restoredPortraitLayout = waitForLayout {
            abs(output.frame.width - portraitOutputFrame.width) <= 1
                && abs(clear.frame.minY - portraitClearFrame.minY) <= 1
        }
        XCTAssertTrue(
            restoredPortraitLayout,
            "旋轉前 output=\(portraitOutputFrame), clear=\(portraitClearFrame)；"
                + "旋轉後 output=\(output.frame), clear=\(clear.frame)"
        )
        assertFrame(output.frame, equals: portraitOutputFrame, message: "橫式轉回直式的輸入區")
        assertFrame(
            firstCandidate.frame,
            equals: portraitCandidateFrame,
            message: "橫式轉回直式的候選區"
        )
        assertFrame(clear.frame, equals: portraitClearFrame, message: "橫式轉回直式的清除按鈕")
        assertFrame(copy.frame, equals: portraitCopyFrame, message: "橫式轉回直式的複製按鈕")
        assertFrame(share.frame, equals: portraitShareFrame, message: "橫式轉回直式的分享按鈕")
    }

    func testTableMethodsInHardwareEditorAndSingleRowControls() {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }
        app = XCUIApplication()
        app.launch()
        homeButton("open-hardware-editor").tap()
        let method = app.buttons["hardware-editor.composition-mode"]
        let layout = app.buttons["hardware-editor.keyboard-layout"]
        XCTAssertTrue(method.waitForExistence(timeout: 3))
        XCTAssertEqual(method.frame.midY, layout.frame.midY, accuracy: 1)
        XCTAssertLessThan(method.frame.maxX, layout.frame.minX)
        method.tap(); app.buttons["倉頡"].tap()
        XCTAssertTrue(method.label.contains("倉頡"))
        let output = app.textViews["hardware-editor.output"]
        app.typeKey("m", modifierFlags: [])
        app.buttons["hardware-editor.space"].tap()
        XCTAssertEqual(output.value as? String, "一")
        app.typeKey("a", modifierFlags: [])
        app.buttons["hardware-editor.mode"].tap()
        XCTAssertEqual(output.value as? String, "一日")
        app.buttons["hardware-editor.mode"].tap()
        method.tap(); app.buttons["簡易"].tap()
        app.typeKey("a", modifierFlags: [])
        app.typeKey("b", modifierFlags: [])
        XCTAssertTrue(app.buttons["hardware-editor.candidate.1"].label.contains("明"))
        app.buttons["hardware-editor.candidate.1"].tap()
        XCTAssertEqual(output.value as? String, "一日明")
        XCUIDevice.shared.orientation = .landscapeLeft
        XCTAssertTrue(waitForLayout { abs(method.frame.midY - layout.frame.midY) < 1 })
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Table methods and single-row landscape controls"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        method.tap(); app.buttons["好打注音"].tap()
    }

    func testPhysicalCangjiePrefixSettingAndNumberSelection() throws {
        app = XCUIApplication()
        app.launch()
        homeButton("open-hardware-editor").tap()
        let method = app.buttons["hardware-editor.composition-mode"]
        XCTAssertTrue(method.waitForExistence(timeout: 3))
        method.tap(); app.buttons["倉頡"].tap()
        app.typeKey("h", modifierFlags: [])
        app.typeKey("k", modifierFlags: [])
        let qiao = app.buttons.matching(NSPredicate(
            format: "identifier BEGINSWITH %@ AND label CONTAINS %@",
            "hardware-editor.candidate.", "喬")).firstMatch
        XCTAssertFalse(qiao.exists, "Physical prefix must default off")
        app.buttons["hardware-editor.escape"].tap()
        method.tap(); app.buttons["倉頡設定（實體鍵盤）"].tap()
        XCTAssertFalse(app.buttons["未打完也能選字"].isEnabled)
        app.buttons["即時候選"].tap()
        method.tap(); app.buttons["倉頡設定（實體鍵盤）"].tap()
        XCTAssertTrue(app.buttons["未打完也能選字"].isEnabled)
        app.buttons["未打完也能選字"].tap()
        app.typeKey("h", modifierFlags: [])
        app.typeKey("k", modifierFlags: [])
        XCTAssertTrue(qiao.waitForExistence(timeout: 3))
        let preview = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        preview.name = "Physical Cangjie HK prefix candidates"
        preview.lifetime = .keepAlways
        add(preview)
        let number = try XCTUnwrap(qiao.identifier.split(separator: ".").last)
        app.typeKey(String(number), modifierFlags: [])
        let output = app.textViews["hardware-editor.output"]
        XCTAssertEqual(output.value as? String, "喬")
        // Disabling the physical preview restores the original wait-for-Space flow.
        method.tap(); app.buttons["倉頡設定（實體鍵盤）"].tap()
        app.buttons["錯碼清除"].tap()
        method.tap(); app.buttons["倉頡設定（實體鍵盤）"].tap()
        XCTAssertFalse(app.buttons["未打完也能選字"].isEnabled)
        app.buttons["即時候選"].tap()
        method.tap(); app.buttons["倉頡設定（實體鍵盤）"].tap()
        app.buttons["未打完也能選字"].tap()
        method.tap(); app.buttons["倉頡設定（實體鍵盤）"].tap()
        app.buttons["即時候選"].tap()
        app.typeKey("h", modifierFlags: [])
        app.typeKey("k", modifierFlags: [])
        XCTAssertFalse(qiao.exists)
        app.buttons["hardware-editor.escape"].tap()
        method.tap(); app.buttons["好打注音"].tap()
    }

    func testTouchCangjiePrefixesKeepQiaoSelectable() throws {
        test00KeyboardOptInIsConfigured()
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("倉頡")
        let qiao = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "候選，喬")).firstMatch
        app.buttons["h"].tap()
        XCTAssertFalse(qiao.exists)
        app.buttons["k"].tap()
        XCTAssertTrue(qiao.waitForExistence(timeout: 3))
        XCTAssertTrue(qiao.isHittable)
        let preview = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        preview.name = "Cangjie HK prefix candidates"
        preview.lifetime = .keepAlways
        add(preview)
        app.buttons["r"].tap()
        XCTAssertTrue(qiao.waitForExistence(timeout: 3))
        app.buttons["b"].tap()
        XCTAssertTrue(app.buttons["第 1 個候選，喬"].waitForExistence(timeout: 3))
        app.buttons["r"].tap()
        XCTAssertTrue(app.buttons["第 1 個候選，喬"].waitForExistence(timeout: 3))
        XCTAssertTrue(waitForLayout { output.value as? String == "竹大口月口" })
        app.buttons["BACKSPACE"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "竹大口月" })
        app.buttons["第 1 個候選，喬"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "喬" })
        try selectCompositionMode("好打注音")
    }

    func testTouchCangjieAndSimplexUseExistingCandidateFlow() throws {
        test00KeyboardOptInIsConfigured()
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("倉頡")
        XCTAssertEqual(app.buttons["a"].label, "日")
        for key in ["0", "-", "@"] { XCTAssertTrue(app.buttons[key].exists) }
        app.buttons["m"].tap()
        let exact = app.buttons["第 1 個候選，一"]
        XCTAssertTrue(exact.waitForExistence(timeout: 3))
        exact.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "一" })
        try selectCompositionMode("簡易")
        app.buttons["a"].tap(); app.buttons["b"].tap()
        let first = app.buttons["第 1 個候選，明"]
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        first.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "一明" })
        try selectCompositionMode("好打注音")
        app.buttons["@"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "一明@" })
        let evidence = XCTAttachment(screenshot: app.screenshot())
        evidence.name = "chinese-keyboard-ascii-at-sign"
        evidence.lifetime = .keepAlways
        add(evidence)
        app.buttons["MODE"].tap()
        app.buttons["@"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "一明@@" })
        app.buttons["MODE"].tap() // Return to Chinese for the next field/session.
        XCTAssertEqual(output.value as? String, "一明@@")
    }

    func testHardwareEditorModeWidthAndFunctionButtonsKeepSmartText() {
        app = XCUIApplication()
        app.launch()
        let openEditor = app.buttons["open-hardware-editor"]
        XCTAssertTrue(openEditor.waitForExistence(timeout: 8))
        openEditor.tap()

        let compositionMode = app.buttons["hardware-editor.composition-mode"]
        XCTAssertTrue(compositionMode.waitForExistence(timeout: 3))
        if !compositionMode.label.contains("好打注音") {
            compositionMode.tap()
            let smart = app.buttons["好打注音"]
            XCTAssertTrue(smart.waitForExistence(timeout: 3))
            smart.tap()
        }

        let output = app.textViews["hardware-editor.output"]
        let mode = app.buttons["hardware-editor.mode"]
        let width = app.buttons["hardware-editor.width"]
        func typeReading(_ keys: String) {
            for key in keys { app.typeKey(String(key), modifierFlags: []) }
        }

        typeReading("su3cl3")
        mode.tap()
        XCTAssertEqual(output.value as? String, "你好")

        mode.tap()
        typeReading("su3")
        width.tap()
        XCTAssertEqual(output.value as? String, "你好")
        mode.tap()
        XCTAssertEqual(output.value as? String, "你好你")

        mode.tap()
        typeReading("cl3")
        app.buttons["hardware-editor.symbols"].tap()
        XCTAssertEqual(output.value as? String, "你好你好")

        typeReading("su3")
        app.buttons["hardware-editor.emoji"].tap()
        XCTAssertEqual(output.value as? String, "你好你好你")
    }

    func testHardwareEditorSwitchesOutputScriptWithoutCommittingComposition() throws {
        app = XCUIApplication()
        app.launch()
        let openEditor = app.buttons["open-hardware-editor"]
        XCTAssertTrue(openEditor.waitForExistence(timeout: 8))
        openEditor.tap()

        let output = app.textViews["hardware-editor.output"]
        let script = app.buttons["hardware-editor.output-script"]
        let language = app.buttons["hardware-editor.mode"]
        let enter = app.buttons["hardware-editor.enter"]
        XCTAssertTrue(script.waitForExistence(timeout: 3))
        XCTAssertTrue(language.exists)
        XCTAssertEqual(script.frame.midY, language.frame.midY, accuracy: 1)
        XCTAssertLessThan(script.frame.maxX, language.frame.minX)

        let traditionalLabel = "目前繁體，切換簡體"
        let simplifiedLabel = "目前簡體，切換繁體"
        let originalScriptLabel = script.label
        XCTAssertTrue([traditionalLabel, simplifiedLabel].contains(originalScriptLabel))
        addTeardownBlock {
            if script.isHittable, script.label != originalScriptLabel { script.tap() }
        }
        if script.label == simplifiedLabel { script.tap() }
        XCTAssertEqual(script.label, traditionalLabel)

        let method = app.buttons["hardware-editor.composition-mode"]
        let originalMethod = try XCTUnwrap(ChineseInputMethod.allCases.first {
            method.label == "輸入法：\($0.displayName)"
        })
        if originalMethod != .smart {
            addTeardownBlock { [weak self] in
                guard let self, method.isHittable else { return }
                method.tap()
                self.app.buttons[originalMethod.displayName].tap()
            }
            method.tap()
            app.buttons[ChineseInputMethod.smart.displayName].tap()
        }

        let layout = app.buttons["hardware-editor.keyboard-layout"]
        let originalLayout = try XCTUnwrap(BopomofoKeyboardLayout.allCases.first {
            layout.label == "鍵盤：\($0.displayName)"
        })
        if originalLayout != .standard {
            addTeardownBlock { [weak self] in
                guard let self, layout.isHittable else { return }
                layout.tap()
                self.app.buttons[originalLayout.displayName].tap()
            }
            layout.tap()
            app.buttons[BopomofoKeyboardLayout.standard.displayName].tap()
        }

        typeHardwareEditorASCII("94")
        enter.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "愛" })

        typeHardwareEditorASCII("94")
        script.tap()
        XCTAssertEqual(script.label, simplifiedLabel)
        XCTAssertEqual(output.value as? String, "愛",
                       "Changing the output script must preserve committed text and leave preedit uncommitted")
        enter.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "愛爱" })

        script.tap()
        XCTAssertEqual(script.label, traditionalLabel)
        XCTAssertEqual(output.value as? String, "愛爱")
        typeHardwareEditorASCII("94")
        enter.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "愛爱愛" })
    }

    func testHardwareEditorRightHandSelectionSurvivesRotationAndRefocus() throws {
        try requireSimulatorHIDBridge()
        let output = launchHardwareEditorWithFreshSmartLearning()
        typeHardwareEditorASCII("su3cl3")
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.downArrow)
        // Longer phrases covering the target may precede its single character.
        // Select the actual core position, without changing or assuming its order.
        let target = app.buttons.matching(NSPredicate(
            format: "identifier BEGINSWITH %@ AND label ENDSWITH %@",
            "hardware-editor.candidate.", "候選，郝"
        )).firstMatch
        XCTAssertTrue(target.waitForExistence(timeout: 3))
        guard let suffix = target.identifier.split(separator: ".").last,
              let number = Int(suffix), (1...9).contains(number) else {
            XCTFail("The target candidate must expose a visible number: \(target.debugDescription)")
            return
        }
        typeHardwareEditorKey(.forwardDelete)
        XCTAssertTrue(target.label.hasSuffix("候選，郝"), "An open candidate list must keep its target")
        app.typeKey(String(number), modifierFlags: [])
        XCTAssertEqual(output.value as? String, "")

        let portrait = app.frame
        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portrait)
        XCUIDevice.shared.orientation = .portrait
        assertAppRotation(.portrait, relativeToPortrait: portrait)
        XCTAssertEqual(output.value as? String, "", "Rotation must not commit the composition")

        app.buttons["hardware-editor.help"].tap()
        let help = app.alerts["實體鍵盤操作"]
        XCTAssertTrue(help.waitForExistence(timeout: 3))
        help.buttons["知道了"].tap()
        XCTAssertTrue(waitForLayout { !help.exists })
        // The production modal-dismissal focus restoration waits 0.4 seconds.
        Thread.sleep(forTimeInterval: 0.5)
        typeHardwareEditorASCII("a8 ")
        // XCTest's Return does not reach this iOS Simulator's raw responder.
        // The host bridge emits a complete Return HID press/release pair.
        typeHardwareEditorKey(.return)
        XCTAssertTrue(waitForLayout { output.value as? String == "你郝嗎" })
        typeHardwareEditorKey(.return)
        XCTAssertEqual(output.value as? String, "你郝嗎\n", "A plain Enter inserts one newline")
        keepKeyboardEvidence("Hardware editor right-hand selection, rotation and refocus", output: output)
    }

    func testHardwareEditorForwardDeleteKeepsCompositionAndRemovesLastReading() throws {
        try requireSimulatorHIDBridge()
        let output = launchHardwareEditorWithFreshSmartLearning()
        typeHardwareEditorASCII("su3cl3")
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.forwardDelete)
        typeHardwareEditorASCII("a8 ")
        typeHardwareEditorKey(.return)
        XCTAssertTrue(waitForLayout { output.value as? String == "你媽" },
                      "Deleting 好 must also remove its reading before further input")

        clearHardwareEditor()
        typeHardwareEditorASCII("su3")
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.forwardDelete)
        typeHardwareEditorASCII("cl3")
        typeHardwareEditorKey(.return)
        XCTAssertTrue(waitForLayout { output.value as? String == "好" },
                      "Deleting the last reading must not restore 你 on the next input")

        clearHardwareEditor()
        app.buttons["hardware-editor.mode"].tap()
        typeHardwareEditorASCII("z")
        typeHardwareEditorKey(.leftArrow)
        app.buttons["hardware-editor.mode"].tap()
        typeHardwareEditorASCII("su3")
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.forwardDelete)
        XCTAssertEqual(output.value as? String, "z",
                       "Deleting the final reading must not also delete the committed suffix")
        typeHardwareEditorASCII("cl3")
        typeHardwareEditorKey(.return)
        XCTAssertTrue(waitForLayout { output.value as? String == "好z" })

        clearHardwareEditor()
        typeHardwareEditorASCII("su3c")
        typeHardwareEditorKey(.forwardDelete)
        typeHardwareEditorASCII("l3")
        typeHardwareEditorKey(.return)
        XCTAssertTrue(waitForLayout { output.value as? String == "你好" },
                      "Delete preserves an unfinished reading, as required by the core")
        keepKeyboardEvidence("Hardware editor forward Delete in composition", output: output)
    }

    func testHardwareEditorForwardDeleteRemovesCommittedGraphemes() throws {
        try requireSimulatorHIDBridge()
        let output = launchHardwareEditorWithFreshSmartLearning()
        // Set up the English plane through the existing control; this test
        // isolates Forward Delete from system-reserved language shortcuts.
        app.buttons["hardware-editor.mode"].tap()
        typeHardwareEditorASCII("ab")
        XCTAssertEqual(output.value as? String, "ab")
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.forwardDelete)
        XCTAssertTrue(waitForLayout { output.value as? String == "a" },
                      "The paired Forward Delete HID event must reach the editor's right-delete path")
        typeHardwareEditorKey(.forwardDelete)
        XCTAssertEqual(output.value as? String, "a", "Delete at the end leaves committed text intact")

        clearHardwareEditor()
        typeHardwareEditorASCII("a")
        selectHardwareEditorEmoji("✌️")
        typeHardwareEditorASCII("b")
        XCTAssertEqual(output.value as? String, "a✌️b")
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.leftArrow)
        typeHardwareEditorKey(.forwardDelete)
        XCTAssertTrue(waitForLayout { output.value as? String == "ab" },
                      "Delete removes the whole variation-selector grapheme")
        typeHardwareEditorASCII("x")
        XCTAssertEqual(output.value as? String, "axb", "Forward Delete keeps the insertion cursor")
        keepKeyboardEvidence("Hardware editor forward Delete of committed Unicode", output: output)
    }

    private func launchHardwareEditorWithFreshSmartLearning() -> XCUIElement {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        let scroll = app.scrollViews.firstMatch
        let mode = app.segmentedControls["app-settings.composition-mode"]
        revealSetting(mode, in: scroll)
        mode.buttons["好打注音"].tap()
        let layout = app.segmentedControls["app-settings.keyboard-layout"]
        revealSetting(layout, in: scroll)
        layout.buttons["標準"].tap()
        let space = app.switches["app-settings.space-selects-candidates"]
        revealSetting(space, in: scroll)
        if space.value as? String != "0" { space.tap() }
        resetAppLearningFromHome(requireEditorReset: true)
        openAppKeyboardSettings(.physical)
        revealSetting(mode, in: app.scrollViews.firstMatch)
        mode.buttons["好打注音"].tap()
        revealSetting(layout, in: app.scrollViews.firstMatch)
        layout.buttons["標準"].tap()
        revealSetting(space, in: app.scrollViews.firstMatch)
        if space.value as? String != "0" { space.tap() }
        let omitted = app.switches["app-settings.omit-tones"]
        if omitted.value as? String != "0" { omitted.tap() }
        app.navigationBars.buttons["完成"].tap()
        homeButton("open-hardware-editor").tap()
        let output = app.textViews["hardware-editor.output"]
        XCTAssertTrue(output.waitForExistence(timeout: 3))
        XCTAssertEqual(output.value as? String, "")
        return output
    }

    private func typeHardwareEditorASCII(_ text: String) {
        for character in text { app.typeKey(String(character), modifierFlags: []) }
    }

    private func typeHardwareEditorKey(_ key: XCUIKeyboardKey) {
        if key == .forwardDelete || key == .return {
            sendSimulatorKey(key == .forwardDelete ? "delete" : "return")
        } else {
            app.typeKey(key.rawValue, modifierFlags: [])
        }
    }

    private func requireSimulatorHIDBridge() throws {
        guard let value = ProcessInfo.processInfo.environment["KEYKEY_SIMULATOR_HID_PORT"],
              UInt16(value) != nil else {
            throw XCTSkip("Use run-simulator-tests.sh --functional-host, which prepares the isolated Simulator HID bridge")
        }
    }

    // XCTest's string ForwardDelete/Return events do not reach this non-text
    // responder on iOS 26. The host bridge sends paired HID messages to this
    // one selected Simulator, without posting keys to the macOS desktop.
    private func sendSimulatorKey(_ command: String) {
        guard let value = ProcessInfo.processInfo.environment["KEYKEY_SIMULATOR_HID_PORT"],
              let port = UInt16(value) else {
            XCTFail("The isolated Simulator HID bridge is required for Forward Delete")
            return
        }
        let descriptor = socket(AF_INET, SOCK_STREAM, 0)
        guard descriptor >= 0 else { XCTFail("Cannot create the Simulator HID socket"); return }
        defer { Darwin.close(descriptor) }
        var timeout = timeval(tv_sec: 15, tv_usec: 0)
        withUnsafePointer(to: &timeout) {
            _ = setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO, $0, socklen_t(MemoryLayout<timeval>.size))
        }
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = port.bigEndian
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.connect(descriptor, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard connected == 0 else { XCTFail("Cannot connect to the Simulator HID bridge"); return }
        let request = command + "\n"
        let sent = request.withCString { Darwin.send(descriptor, $0, request.utf8.count, 0) }
        XCTAssertEqual(sent, request.utf8.count)
        var bytes = [UInt8](repeating: 0, count: 128)
        let count = bytes.withUnsafeMutableBytes { Darwin.recv(descriptor, $0.baseAddress, $0.count, 0) }
        XCTAssertGreaterThan(count, 0)
        if count > 0 {
            XCTAssertEqual(String(decoding: bytes.prefix(count), as: UTF8.self), "OK\n")
        }
    }

    private func clearHardwareEditor() {
        app.buttons["hardware-editor.clear"].tap()
        let confirm = app.buttons["hardware-editor.clear-confirm"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 3))
        confirm.tap()
        XCTAssertTrue(waitForLayout {
            self.app.textViews["hardware-editor.output"].value as? String == ""
        })
    }

    private func selectHardwareEditorEmoji(_ emoji: String) {
        app.buttons["hardware-editor.emoji"].tap()
        let predicate = NSPredicate(
            format: "identifier BEGINSWITH %@ AND label ENDSWITH %@",
            "hardware-editor.candidate.", "候選，\(emoji)"
        )
        for _ in 0..<((KeyboardInput.emojis.count + 8) / 9) {
            let candidate = app.buttons.matching(predicate).firstMatch
            if candidate.exists, candidate.isEnabled {
                candidate.tap()
                return
            }
            typeHardwareEditorKey(.rightArrow)
        }
        XCTFail("The production Emoji palette must contain \(emoji)")
    }

    func testHardwareKeyboardEditorLandscapeColumns() {
        XCUIDevice.shared.orientation = .portrait
        addTeardownBlock { XCUIDevice.shared.orientation = .portrait }

        app = XCUIApplication()
        app.launch()
        let openEditor = app.buttons["open-hardware-editor"]
        XCTAssertTrue(openEditor.waitForExistence(timeout: 8))
        openEditor.tap()
        XCTAssertTrue(app.navigationBars["實體鍵盤編輯器"].waitForExistence(timeout: 3))

        let firstCandidate = app.buttons["hardware-editor.candidate.1"]
        let isPad = UIDevice.current.userInterfaceIdiom == .pad
        XCTAssertTrue(waitForLayout { abs(firstCandidate.frame.height - (isPad ? 38 : 32)) <= 0.5 })

        let output = app.textViews["hardware-editor.output"]
        func assertPortraitWorkspaceVisible(_ phase: String) {
            let viewport = app.scrollViews.firstMatch.frame
            let footerTop = app.buttons["hardware-editor.clear"].frame.minY
            for number in 1...9 {
                let candidate = app.buttons["hardware-editor.candidate.\(number)"]
                XCTAssertTrue(candidate.exists)
                XCTAssertGreaterThanOrEqual(candidate.frame.minY, viewport.minY - 0.5)
                XCTAssertLessThanOrEqual(candidate.frame.maxY, min(viewport.maxY, footerTop) + 0.5)
            }
            let page = app.staticTexts["hardware-editor.page"]
            XCTAssertTrue(page.exists)
            XCTAssertLessThanOrEqual(page.frame.maxY, min(viewport.maxY, footerTop) + 0.5)
            for control in ["escape", "backspace", "enter", "left", "up", "down", "right", "space"] {
                let button = app.buttons["hardware-editor.\(control)"]
                XCTAssertTrue(button.exists)
                XCTAssertTrue(button.isHittable)
                XCTAssertLessThanOrEqual(button.frame.maxY, min(viewport.maxY, footerTop) + 0.5)
            }
            XCTAssertGreaterThan(output.frame.height, UIFont.preferredFont(forTextStyle: .body).lineHeight)
            let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            screenshot.name = "Hardware keyboard editor portrait \(phase)"
            screenshot.lifetime = .keepAlways
            add(screenshot)
            print("PORTRAIT_WORKSPACE \(phase) output=\(output.frame) viewport=\(viewport) "
                + "candidate9=\(app.buttons["hardware-editor.candidate.9"].frame) "
                + "page=\(page.frame) space=\(app.buttons["hardware-editor.space"].frame) footerTop=\(footerTop)")
        }
        assertPortraitWorkspaceVisible("before rotation")
        let originalPortraitOutputFrame = output.frame
        let originalPortraitCandidateFrame = firstCandidate.frame
        let originalPortraitSpaceFrame = app.buttons["hardware-editor.space"].frame

        XCUIDevice.shared.orientation = .landscapeLeft
        XCTAssertTrue(waitForLayout { abs(firstCandidate.frame.height - (isPad ? 38 : 24)) <= 0.5 })
        let phrasePicker = app.buttons["hardware-editor.phrases"]
        let clear = app.buttons["hardware-editor.clear"]
        let copy = app.buttons["hardware-editor.copy"]
        let share = app.buttons["hardware-editor.share"]
        XCTAssertTrue(output.waitForExistence(timeout: 3))
        XCTAssertTrue(firstCandidate.waitForExistence(timeout: 3))
        XCTAssertTrue(phrasePicker.waitForExistence(timeout: 3))
        XCTAssertTrue(clear.waitForExistence(timeout: 3))
        XCTAssertLessThanOrEqual(output.frame.maxX, firstCandidate.frame.minX + 1)
        XCTAssertLessThanOrEqual(firstCandidate.frame.maxX, phrasePicker.frame.minX + 1)
        XCTAssertLessThanOrEqual(phrasePicker.frame.maxX, clear.frame.minX + 1)
        XCTAssertLessThan(clear.frame.minY, copy.frame.minY)
        XCTAssertLessThan(copy.frame.minY, share.frame.minY)

        for control in ["escape", "backspace", "enter"] {
            let button = app.buttons["hardware-editor.\(control)"]
            XCTAssertTrue(button.exists)
            XCTAssertTrue(button.isHittable)
        }
        // The App deliberately hides optional navigation in a short phone
        // landscape. This editor contract is separate from touch layout profiles.
        let shortPhone = UIDevice.current.userInterfaceIdiom == .phone && app.frame.height < 500
        for control in ["left", "up", "down", "right", "space"] {
            let button = app.buttons["hardware-editor.\(control)"]
            if shortPhone {
                XCTAssertFalse(button.exists, "短橫式不應擠入選用方向控制")
            } else {
                XCTAssertTrue(button.exists)
                XCTAssertTrue(button.isHittable)
            }
        }

        let stableOutputFrame = output.frame
        let stableCandidateFrame = firstCandidate.frame
        let stableLastCandidateFrame = app.buttons["hardware-editor.candidate.9"].frame
        let stablePhraseFrame = phrasePicker.frame
        app.buttons["hardware-editor.symbols"].tap()
        XCTAssertTrue(firstCandidate.isEnabled)
        XCTAssertTrue(app.staticTexts["hardware-editor.page"].exists)
        XCTAssertEqual(output.frame.minX, stableOutputFrame.minX, accuracy: 0.5)
        XCTAssertEqual(output.frame.width, stableOutputFrame.width, accuracy: 0.5)
        XCTAssertEqual(firstCandidate.frame.minX, stableCandidateFrame.minX, accuracy: 0.5)
        XCTAssertEqual(firstCandidate.frame.width, stableCandidateFrame.width, accuracy: 0.5)
        XCTAssertEqual(
            app.buttons["hardware-editor.candidate.9"].frame.maxY,
            stableLastCandidateFrame.maxY,
            accuracy: 0.5
        )
        XCTAssertEqual(phrasePicker.frame.minX, stablePhraseFrame.minX, accuracy: 0.5)
        XCTAssertEqual(phrasePicker.frame.width, stablePhraseFrame.width, accuracy: 0.5)

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Hardware keyboard editor landscape columns"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        XCUIDevice.shared.orientation = .portrait
        for control in ["left", "up", "down", "right", "space"] {
            XCTAssertTrue(app.buttons["hardware-editor.\(control)"].waitForExistence(timeout: 3))
            XCTAssertTrue(app.buttons["hardware-editor.\(control)"].isHittable)
        }
        assertPortraitWorkspaceVisible("after rotation")
        for (actual, original) in [
            (output.frame, originalPortraitOutputFrame),
            (firstCandidate.frame, originalPortraitCandidateFrame),
            (app.buttons["hardware-editor.space"].frame, originalPortraitSpaceFrame)
        ] {
            XCTAssertEqual(actual.minX, original.minX, accuracy: 0.5)
            XCTAssertEqual(actual.minY, original.minY, accuracy: 0.5)
            XCTAssertEqual(actual.width, original.width, accuracy: 0.5)
            XCTAssertEqual(actual.height, original.height, accuracy: 0.5)
        }
    }

    func testInputFieldMatrixIsReachable() {
        launchHostApp()
        let identifiers = [
            "default", "email", "url", "phone", "integer", "decimal", "date-time",
            "password", "name", "address", "search", "message", "ascii", "ascii-number"
        ]

        for identifier in identifiers {
            XCTAssertTrue(revealField(identifier), "找不到欄位：\(identifier)")
        }
    }

    func test00KeyboardOptInIsConfigured() {
        // Launch once so the extension is installed and registered before Settings
        // enumerates third-party keyboards, especially on the iOS 17 runtime.
        launchHostApp()
        app.terminate()
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        settings.launch()

        XCTAssertTrue(openKeyboardList(in: settings), "無法在此 iOS 版本導覽到系統鍵盤清單")
        if settingRow(named: ["琦琦輸入法"], in: settings).exists { return }

        XCTAssertTrue(tapSettingRow(
            named: [
                "新增鍵盤", "新增鍵盤…", "新增鍵盤⋯", "新增鍵盤...",
                "加入新的鍵盤…", "加入新的鍵盤⋯", "加入新的鍵盤...",
                "Add New Keyboard", "Add New Keyboard…", "Add New Keyboard..."
            ],
            in: settings
        ), "鍵盤清單中找不到「加入新的鍵盤」")
        XCTAssertTrue(tapSettingRow(named: ["琦琦輸入法"], in: settings), "第三方鍵盤清單中找不到琦琦輸入法")
    }

    /// Run locally on the development Mac's iOS 17 Simulator. It drives the
    /// actual keyboard extension, not the container app's editor or engine API.
    /// The embedded fixture is generated from the shared annotated Heart Sutra.
    func testHeartSutraKeyboardExtension() throws {
        XCTAssertEqual(HeartSutraFixture.entries.count, 268)

        // Third-party keyboards require user opt-in. Settings UI is the only
        // supported path, so do it in this test rather than relying on order.
        selectOnlyAppPhraseCollection(nil)
        addTeardownBlock { [weak self] in
            self?.selectOnlyAppPhraseCollection("McBopomofo")
        }
        app.terminate()
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        settings.launch()
        XCTAssertTrue(openKeyboardList(in: settings), "無法開啟系統鍵盤清單")
        if !settingRow(named: ["琦琦輸入法"], in: settings).exists {
            XCTAssertTrue(tapSettingRow(
                named: ["新增鍵盤", "新增鍵盤…", "新增鍵盤⋯", "新增鍵盤...",
                        "加入新的鍵盤…", "加入新的鍵盤⋯", "加入新的鍵盤...",
                        "Add New Keyboard", "Add New Keyboard…", "Add New Keyboard..."],
                in: settings
            ), "找不到加入鍵盤的設定")
            XCTAssertTrue(tapSettingRow(named: ["琦琦輸入法"], in: settings), "無法加入琦琦輸入法")
        }

        launchHostApp()
        XCTAssertTrue(revealField("message"))
        let output = field("message")
        output.tap()
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("傳統注音")
        selectLayoutProfile(.aligned)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        XCTAssertFalse(app.buttons["全部關閉"].exists)
        app.buttons["完成"].tap()
        XCTAssertTrue(app.buttons["SETTINGS"].waitForExistence(timeout: 3))

        var expected = ""
        var observed: [String] = []
        defer {
            let textCapture = XCTAttachment(string: visibleSmartOutput(output) ?? "")
            textCapture.name = "ios.txt"
            textCapture.lifetime = .keepAlways
            add(textCapture)
            let rankCapture = XCTAttachment(string: observed.joined(separator: "\n") + "\n")
            rankCapture.name = "ios.positions.tsv"
            rankCapture.lifetime = .keepAlways
            add(rankCapture)
        }

        for (index, entry) in HeartSutraFixture.entries.enumerated() {
            for key in entry.keys {
                let button = app.buttons[String(key)]
                XCTAssertTrue(button.exists, "第 \(index + 1) 字找不到注音鍵 \(key)")
                button.tap()
            }
            if !entry.reading.contains(where: { "ˊˇˋ˙".contains($0) }) {
                app.buttons["SPACE"].tap()
            }

            let nextExpected = expected + entry.target
            // The button's accessibility label exposes its displayed slot.
            // Checking that exact slot after paging proves the target occupies
            // the shared CIN's absolute rank without an expensive nine-cell
            // accessibility snapshot on every one of the 268 syllables.
            let page = (entry.expectedRank - 1) / 9
            let slot = (entry.expectedRank - 1) % 9 + 1
            let candidate = app.buttons["第 \(slot) 個候選，\(entry.target)"]
            // Complete each reading and explicitly choose its target before
            // typing the next character. Visible marked text is not a commit.
            for _ in 0..<page {
                let nextPage = app.buttons["下一頁"]
                XCTAssertTrue(nextPage.waitForExistence(timeout: 3))
                XCTAssertTrue(nextPage.isEnabled, "第 \(index + 1) 字無法翻到基準順位")
                nextPage.tap()
            }
            if candidate.waitForExistence(timeout: 3) {
                candidate.tap()
            } else {
                // A unique reading may commit immediately without a choice.
                XCTAssertEqual(entry.expectedRank, 1,
                               "第 \(index + 1) 字 \(entry.reading) → \(entry.target) 候選順位不同")
                let remainingCandidates = app.buttons.matching(NSPredicate(
                    format: "label MATCHES %@", "第 [0-9]+ 個候選，.*"
                ))
                XCTAssertEqual(remainingCandidates.count, 0,
                               "第 \(index + 1) 字仍有候選，不能把顯示文字當成已選字")
                XCTAssertEqual(visibleSmartOutput(output), nextExpected,
                               "第 \(index + 1) 字沒有候選也沒有提交")
            }
            let prefixMatches = waitForLayout(timeout: 3) {
                (visibleSmartOutput(output)) == nextExpected
            }
            let actualPrefix = visibleSmartOutput(output) ?? "<nil>"
            if !prefixMatches {
                // XCTest's stop-on-failure can bypass Swift defer. Save the
                // evidence before asserting without changing the expected text.
                let detail = "index=\(index + 1)\nreading=\(entry.reading)\nrank=\(entry.expectedRank)\nexpected=\(nextExpected)\nactual=\(actualPrefix)\n"
                let failureText = XCTAttachment(string: detail)
                failureText.name = "ios-failure-prefix.txt"
                failureText.lifetime = .keepAlways
                add(failureText)
                let failureHierarchy = XCTAttachment(string: app.debugDescription)
                failureHierarchy.name = "ios-failure-hierarchy.txt"
                failureHierarchy.lifetime = .keepAlways
                add(failureHierarchy)
                let failureScreen = XCTAttachment(screenshot: app.screenshot())
                failureScreen.name = "ios-failure-screen"
                failureScreen.lifetime = .keepAlways
                add(failureScreen)
            }
            XCTAssertTrue(prefixMatches,
                "第 \(index + 1) 字提交後全文前綴不符；預期：\(nextExpected)，實際：\(actualPrefix)")
            observed.append("\(index + 1)\t\(entry.reading)\t\(entry.target)\t\(entry.expectedRank)")
            expected = nextExpected

            for mark in entry.punctuation {
                switch mark {
                case "，", "。":
                    app.buttons[String(mark)].tap()
                case "、", "；":
                    app.buttons["SYMBOL"].tap()
                    let slot = mark == "、" ? 3 : 7
                    let symbol = app.buttons["第 \(slot) 個候選，\(mark)"]
                    XCTAssertTrue(symbol.waitForExistence(timeout: 3))
                    symbol.tap()
                default:
                    XCTFail("心經含未定義的標點：\(mark)")
                }
                expected.append(mark)
                XCTAssertTrue(waitForLayout(timeout: 3) {
                    (visibleSmartOutput(output)) == expected
                }, "第 \(index + 1) 字後的標點 \(mark) 不符")
            }
        }
        XCTAssertEqual(observed.count, 268)
        XCTAssertEqual(expected, HeartSutraFixture.expectedText)
        XCTAssertEqual(visibleSmartOutput(output), HeartSutraFixture.expectedText)
    }

    func testKeyboardHeightDragKeepsTheOtherEdgeAndSavesByOrientation() throws {
        XCUIDevice.shared.orientation = .portrait
        defer { XCUIDevice.shared.orientation = .portrait }
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        let portraitFrame = app.frame

        let upper = app.descendants(matching: .any)["keyboard-height.top"]
        let lower = app.descendants(matching: .any)["keyboard-height.bottom"]
        let reset = app.buttons["keyboard-height.reset"]
        let done = app.buttons["keyboard-height.done"]
        let cancel = app.buttons["keyboard-height.cancel"]
        func openHeightEditor() {
            XCTAssertTrue(waitForStableKeyboardFrames(identifiers: ["SETTINGS", "ENTER"]))
            openKeyboardSettings()
            let entry = app.buttons["keyboard-settings.keyboard-height"]
            let scroll = app.scrollViews["keyboard-settings.scroll"]
            revealSetting(entry, in: scroll)
            XCTAssertEqual(entry.label, "調整鍵盤高度")
            entry.tap()
            XCTAssertTrue(waitForLayout { upper.isHittable && lower.isHittable })
        }
        func drag(_ handle: XCUIElement, by offset: CGFloat) {
            let frame = handle.frame
            let appFrame = app.frame
            let origin = app.coordinate(withNormalizedOffset: .zero)
            // The keyboard's accessibility frame moves during the gesture.
            let start = origin.withOffset(CGVector(dx: frame.midX - appFrame.minX,
                dy: frame.midY - appFrame.minY))
            start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 0, dy: offset)),
                withVelocity: .slow, thenHoldForDuration: 0.15)
            XCTAssertTrue(waitForLayout { app.buttons["ENTER"].isHittable })
        }

        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        openHeightEditor()
        let landscapeHeight = try XCTUnwrap(upper.value as? String)
        let landscapeGap = try XCTUnwrap(lower.value as? String)
        cancel.tap()

        XCUIDevice.shared.orientation = .portrait
        assertAppRotation(.portrait, relativeToPortrait: portraitFrame)
        openHeightEditor()
        reset.tap()
        XCTAssertTrue(waitForLayout { upper.value as? String == "100%" && lower.value as? String == "貼齊" })
        let flushTop = upper.frame.midY
        let flushBottom = lower.frame.midY

        drag(lower, by: 14)
        XCTAssertEqual(lower.value as? String, "貼齊")
        XCTAssertEqual(lower.frame.midY, flushBottom, accuracy: 2)

        drag(upper, by: -6)
        XCTAssertTrue(waitForLayout { abs(upper.frame.midY - (flushTop - 6)) <= 2 })
        XCTAssertEqual(lower.frame.midY, flushBottom, accuracy: 2)
        let shortDragTop = upper.frame.midY

        drag(upper, by: -36)
        let movedByFullDistance = waitForLayout { abs(upper.frame.midY - (shortDragTop - 36)) <= 3 }
        XCTAssertTrue(movedByFullDistance,
            "Requested 36 points, moved \(shortDragTop - upper.frame.midY), height \(upper.value ?? "nil")")
        XCTAssertEqual(lower.frame.midY, flushBottom, accuracy: 2)
        let raisedTop = upper.frame.midY

        drag(lower, by: -28)
        XCTAssertTrue(waitForLayout { lower.frame.midY < flushBottom - 8 })
        XCTAssertEqual(upper.frame.midY, raisedTop, accuracy: 2)
        let portraitHeight = try XCTUnwrap(upper.value as? String)
        let portraitGap = try XCTUnwrap(lower.value as? String)
        XCTAssertNotEqual(portraitGap, "貼齊")
        done.tap()

        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        openHeightEditor()
        XCTAssertEqual(upper.value as? String, landscapeHeight)
        XCTAssertEqual(lower.value as? String, landscapeGap)
        reset.tap()
        XCTAssertTrue(waitForLayout { upper.value as? String == "100%" && lower.value as? String == "貼齊" })
        let landscapeTop = upper.frame.midY
        let landscapeBottom = lower.frame.midY
        drag(lower, by: -12)
        XCTAssertTrue(waitForLayout { lower.frame.midY < landscapeBottom - 5 })
        XCTAssertEqual(upper.frame.midY, landscapeTop, accuracy: 2)
        let savedLandscapeHeight = try XCTUnwrap(upper.value as? String)
        let savedLandscapeGap = try XCTUnwrap(lower.value as? String)
        XCTAssertNotEqual(savedLandscapeGap, "貼齊")
        done.tap()

        XCUIDevice.shared.orientation = .portrait
        assertAppRotation(.portrait, relativeToPortrait: portraitFrame)
        openHeightEditor()
        XCTAssertEqual(upper.value as? String, portraitHeight)
        XCTAssertEqual(lower.value as? String, portraitGap)
        reset.tap()
        done.tap()

        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        openHeightEditor()
        XCTAssertEqual(upper.value as? String, savedLandscapeHeight)
        XCTAssertEqual(lower.value as? String, savedLandscapeGap)
        reset.tap()
        done.tap()
    }

    func testKeyboardExtensionModesAndComposition() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        field("default").tap()

        guard selectKeyKeyKeyboard() else {
            XCTFail(keyboardActivationFailureMessage)
            return
        }
        try selectCompositionMode("好打注音")
        // Smart mode deliberately hides its empty candidate/status strip.
        // Check the accessible key plane instead of requiring a hidden label.
        XCTAssertEqual(app.buttons["s"].label, "ㄋ")
        let mode = app.buttons["MODE"]
        XCTAssertTrue(mode.exists)
        mode.tap()
        XCTAssertEqual(app.buttons["s"].label, "s")
        mode.tap()
        XCTAssertTrue(app.buttons["!"].exists)
        mode.tap()
        XCTAssertEqual(app.buttons["s"].label, "ㄋ")

        let stableModeFrame = mode.frame
        app.buttons["ㄋ"].tap()
        app.buttons["ㄧ"].tap()
        app.buttons["ˇ"].tap()
        XCTAssertEqual(app.buttons["keyboard.smart-cell.1"].label, "第 1 個組字，你")
        app.buttons["ㄏ"].tap()
        app.buttons["ㄠ"].tap()
        app.buttons["ˇ"].tap()
        XCTAssertEqual(app.buttons["keyboard.smart-cell.2"].label, "第 2 個組字，好")
        XCTAssertEqual(mode.frame.minX, stableModeFrame.minX, accuracy: 1)
        XCTAssertEqual(mode.frame.minY, stableModeFrame.minY, accuracy: 1)
        XCTAssertEqual(mode.frame.width, stableModeFrame.width, accuracy: 1)
        XCTAssertEqual(mode.frame.height, stableModeFrame.height, accuracy: 1)
        keepKeyboardEvidence("Extension composing 你好", output: field("default"))
        app.buttons["ENTER"].tap()
        XCTAssertEqual(field("default").value as? String, "你好")
        keepKeyboardEvidence("Extension committed 你好", output: field("default"))
    }

    func testTouchSmartHandoffCommitsTextWhenChangingKeyboard() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        output.tap()
        guard selectKeyKeyKeyboard() else {
            XCTFail(keyboardActivationFailureMessage)
            return
        }
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        let omission = app.switches["keyboard-settings.omit-tones"]
        if omission.value as? String != "0" { omission.tap() }
        XCTAssertEqual(omission.value as? String, "0")
        closeKeyboardSettings()
        XCTAssertEqual(app.buttons.matching(identifier: "s").firstMatch.label, "ㄋ")

        let syllables = ["fu/3", "ru84", "ul4", "fm4", "s83",
                         "xu3", "j06", "sk7", "fm4", "c93"]
        for (index, syllable) in syllables.enumerated() {
            for key in syllable {
                let button = app.buttons.matching(identifier: String(key)).firstMatch
                XCTAssertTrue(button.exists, "找不到注音鍵 \(key)")
                button.tap()
            }
            if index == 6 {
                // This checks host handoff, not the model's 完／玩 ranking.
                // Select the intended word through the real candidate UI.
                app.buttons["keyboard.smart-cell.7"].tap()
                let playing = app.buttons.matching(NSPredicate(
                    format: "label ENDSWITH %@", "候選，玩"
                )).firstMatch
                XCTAssertTrue(playing.waitForExistence(timeout: 3))
                playing.tap()
            }
        }
        XCTAssertTrue(waitForLayout {
            (output.value as? String) == "請假要去哪裡玩呢去海"
        }, "實際宿主文字：\(output.value as? String ?? "<nil>")")
        XCTAssertTrue(app.buttons["keyboard.smart-cell.1"].exists)

        app.buttons["BACKSPACE"].tap()
        XCTAssertTrue(waitForLayout {
            (output.value as? String) == "請假要去哪裡玩呢去"
        })
        for key in "c93" { app.buttons.matching(identifier: String(key)).firstMatch.tap() }
        XCTAssertTrue(waitForLayout {
            (output.value as? String) == "請假要去哪裡玩呢去海"
        })

        // Match the restored 1.5.2 flow: Chinese is already in the host.
        // Switch with the real system globe, without an extra Enter.
        XCTAssertTrue(waitForLayout { output.value as? String == "請假要去哪裡玩呢去海" })
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
        let nextKeyboard = try XCTUnwrap(nextKeyboardButton())
        nextKeyboard.tap()
        XCTAssertTrue(waitForLayout(timeout: 5) { !self.app.buttons["SETTINGS"].exists })
        XCTAssertTrue(waitForLayout(timeout: 5) {
            (output.value as? String) == "請假要去哪裡玩呢去海"
        })
        keepKeyboardEvidence("Extension handoff preserved 請假要去哪裡玩呢去海", output: output)
    }

    func testMultiCharacterAssociationsDoNotResizeKeyboard() throws {
        selectOnlyAppPhraseCollection("anime")
        addTeardownBlock { [weak self] in
            self?.selectOnlyAppPhraseCollection("McBopomofo")
        }
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        field("default").tap()
        guard selectKeyKeyKeyboard() else {
            XCTFail(keyboardActivationFailureMessage)
            return
        }

        try selectCompositionMode("傳統注音")
        addTeardownBlock { [weak self] in
            try? self?.selectCompositionMode("好打注音")
        }

        let mode = app.buttons["MODE"]
        let initialFrame = mode.frame
        app.buttons["ㄋ"].tap()
        app.buttons["ㄧ"].tap()
        app.buttons["ˇ"].tap()
        let primary = app.buttons["第 1 個候選，你"]
        XCTAssertTrue(primary.waitForExistence(timeout: 3))
        primary.tap()

        let associated = app.buttons["第 1 個候選，的名字"]
        XCTAssertTrue(associated.waitForExistence(timeout: 3))
        Thread.sleep(forTimeInterval: 0.4)
        assertFrame(mode.frame, equals: initialFrame, message: "顯示多字關聯候選時")
        associated.tap()
        XCTAssertEqual(field("default").value as? String, "你的名字")
        assertFrame(mode.frame, equals: initialFrame, message: "選完關聯候選後")
    }

    func testEnterDismissesAssociatedPhrasesBeforeSendingReturn() throws {
        launchHostApp()
        XCTAssertTrue(revealField("message"))
        field("message").tap()
        guard selectKeyKeyKeyboard() else {
            XCTFail(keyboardActivationFailureMessage)
            return
        }

        try selectCompositionMode("傳統注音")
        addTeardownBlock { [weak self] in
            try? self?.selectCompositionMode("好打注音")
        }

        app.buttons["ㄋ"].tap()
        app.buttons["ㄧ"].tap()
        app.buttons["ˇ"].tap()
        let primary = app.buttons["第 1 個候選，你"]
        XCTAssertTrue(primary.waitForExistence(timeout: 3))
        primary.tap()

        let associated = app.buttons["第 1 個候選，們"]
        XCTAssertTrue(associated.waitForExistence(timeout: 3))
        app.buttons["ENTER"].tap()

        XCTAssertFalse(associated.waitForExistence(timeout: 1))
        XCTAssertEqual(field("message").value as? String, "你\n")
    }

    /// Run at each pose using Device Hub; failure to activate the extension is
    /// a failure, never a skipped geometry/composition check.
    func testFullProfileLayoutAtCurrentPose() throws {
        app = XCUIApplication()
        app.launchArguments = ["-KeyKeyInputFieldTest", "-KeyKeyGeometryProbe"]
        app.launch()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        app.buttons["完成"].tap()
        selectLayoutProfile(.aligned)
        let orientation = try currentPoseOrientation()
        assertProfileKeysReachable(.aligned, orientation: orientation)
        let modeFrame = app.buttons["MODE"].frame
        let rightEdge = app.buttons["ENTER"].frame.maxX
        let keyArea = app.buttons["1"].frame.union(app.buttons["-"].frame)
        XCTAssertLessThanOrEqual(rightEdge - modeFrame.minX, KeyboardLayoutProfile.aligned.wideMetrics.maximumContentWidth + 1)
        for identifier in ["1", "-", "q", "@", "a", "SHIFT", "MODE", "SPACE", "BACKSPACE", "ENTER"] {
            let key = app.buttons[identifier]
            XCTAssertTrue(key.isHittable, identifier)
            XCTAssertGreaterThan(key.frame.width, 15, identifier)
            XCTAssertGreaterThanOrEqual(key.frame.minX, 0, identifier)
            XCTAssertGreaterThanOrEqual(key.frame.minX, keyArea.minX - 1, identifier)
            XCTAssertLessThanOrEqual(key.frame.maxX, keyArea.maxX + 1, identifier)
        }
        for key in "su3cl3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { self.visibleSmartOutput(self.field("default")) == "你好" })
        XCTAssertTrue(waitForLayout { abs(self.app.buttons["MODE"].frame.minY - modeFrame.minY) < 1 })
        for scope in ["app", "extension"] {
            let probe = app.staticTexts["\(scope).geometry"]
            if probe.exists, let value = probe.value as? String {
                let attachment = XCTAttachment(string: value)
                attachment.name = "\(scope)-geometry.json"
                attachment.lifetime = .keepAlways
                add(attachment)
            }
        }
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "keyboard-current-pose"
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }

    func testManualSplitKeyboardPreservesCompositionAndPersists() throws {
        XCUIDevice.shared.orientation = .portrait
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        let activated = selectKeyKeyKeyboard()
        if !activated {
            let evidence = XCTAttachment(screenshot: app.screenshot())
            evidence.name = "manual-keyboard-activation-failure"
            evidence.lifetime = .keepAlways
            add(evidence)
        }
        XCTAssertTrue(activated, keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        app.buttons["完成"].tap()
        selectLayoutProfile(.aligned)
        let split = try XCTUnwrap(KeyboardLayoutProfile.alignedSplit.splitGeometry)
        let portraitFrame = app.frame
        let fullHeight = app.buttons["ENTER"].frame.maxY - app.buttons["1"].frame.minY
        XCTAssertFalse(app.buttons["keyboard.space.right"].exists)

        // An unfinished reading must still accept the remaining keys after switching.
        app.buttons["s"].tap()
        selectLayoutProfile(.alignedSplit)
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
        assertSplitKeyboardGeometry()
        for key in "u3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { self.visibleSmartOutput(self.field("default")) == "你" })
        XCTAssertEqual(app.buttons["ENTER"].frame.maxY - app.buttons["1"].frame.minY,
                       fullHeight, accuracy: 1)

        // Opening settings and changing appearance must retain the current candidate target.
        app.buttons["keyboard.smart-cell.1"].tap()
        let candidate = app.buttons["第 1 個候選，你"]
        XCTAssertTrue(candidate.waitForExistence(timeout: 3))
        let lastLeftNumber = split.candidateSplit - 1
        let lastLeft = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "第 \(lastLeftNumber) 個候選，")).firstMatch
        let firstRight = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "第 \(lastLeftNumber + 1) 個候選，")).firstMatch
        XCTAssertTrue(lastLeft.exists)
        XCTAssertTrue(firstRight.exists)
        let leftEdgeKey = "keyboard.split.punctuation.0"
        XCTAssertEqual(lastLeft.frame.maxX, app.buttons[leftEdgeKey].frame.maxX, accuracy: 1)
        XCTAssertEqual(firstRight.frame.minX, app.buttons["6"].frame.minX, accuracy: 1)
        selectLayoutProfile(.aligned)
        XCTAssertTrue(candidate.waitForExistence(timeout: 3))
        candidate.tap()
        XCTAssertEqual(visibleSmartOutput(field("default")), "你")
        selectLayoutProfile(.alignedSplit)
        app.buttons["keyboard.space.right"].tap()
        XCTAssertTrue(waitForLayout { self.visibleSmartOutput(self.field("default")) == "你 " })
        app.buttons["BACKSPACE"].tap()
        XCTAssertTrue(waitForLayout { self.visibleSmartOutput(self.field("default")) == "你" })
        app.buttons["SPACE"].tap()
        XCTAssertTrue(waitForLayout { self.visibleSmartOutput(self.field("default")) == "你 " })

        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "manual-split-keyboard"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        app.buttons["MODE"].tap()
        app.buttons["a"].tap()
        app.buttons["b"].tap()
        app.buttons[KeyboardLayout.openNumberSymbols].tap()
        app.buttons["1"].tap()
        XCTAssertTrue(waitForLayout { self.visibleSmartOutput(self.field("default")) == "你 ab1" })
        app.buttons["MODE"].tap()
        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        XCTAssertTrue(app.buttons["keyboard.space.right"].waitForExistence(timeout: 3))
        assertSplitKeyboardGeometry(orientation: .landscape)
        for (index, screen) in XCUIScreen.screens.enumerated() {
            let evidence = XCTAttachment(screenshot: screen.screenshot())
            evidence.name = "split-landscape-twelve-columns-screen-\(index)"
            evidence.lifetime = .keepAlways
            add(evidence)
        }
        XCUIDevice.shared.orientation = .portrait
        assertAppRotation(.portrait, relativeToPortrait: portraitFrame)
        assertSplitKeyboardGeometry()
        XCTAssertEqual(visibleSmartOutput(field("default")), "你 ab1")

        // Another host session reads the saved extension preference.
        app.terminate()
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        assertSplitKeyboardGeometry()
        openKeyboardSettings()
        XCTAssertTrue(app.segmentedControls["keyboard.layout-profile"].buttons[KeyboardLayoutProfile.alignedSplit.displayName].isSelected)
        app.buttons["完成"].tap()
        selectLayoutProfile(.aligned)
        XCTAssertFalse(app.buttons["keyboard.space.right"].exists)
    }

    func testSmartCandidateCancellationReturnsEditingToTailAtCurrentPose() throws {
        // The current pose stays unchanged: this is candidate-cursor handoff,
        // not a rotation or layout matrix.
        launchHostApp(geometryProbe: true)
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode(ChineseInputMethod.smart.displayName)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"]
            .buttons[BopomofoKeyboardLayout.standard.displayName].tap()
        closeKeyboardSettings()
        selectLayoutOptions(layout: .alignedSplit, spacing: .small, fontSize: .normal,
                            deletePosition: .aboveEnter)
        let emptyValue = try XCTUnwrap(visibleSmartOutput(output))
        let firstCell = app.buttons["keyboard.smart-cell.1"]
        let editableCells = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個組字，"))
        let candidates = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個候選，"))
        let backspace = app.buttons["BACKSPACE"]
        attachSimulatorGeometry(name: "candidate-cancel-current-pose-before")

        func typeReading(_ keys: String) {
            for key in keys { app.buttons[String(key)].tap() }
        }
        func openFirstCellCandidates() {
            XCTAssertTrue(firstCell.waitForExistence(timeout: 3))
            firstCell.tap()
            XCTAssertTrue(candidates.firstMatch.waitForExistence(timeout: 3))
        }
        func assertClosed(with text: String) {
            XCTAssertTrue(waitForLayout {
                visibleSmartOutput(output) == text && candidates.count == 0
            }, "取消候選不得選字、送字或清除原組字")
        }

        typeReading("su3")
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你" })
        openFirstCellCandidates()
        firstCell.tap() // Cancel by tapping the same composition cell; do not select a candidate.
        assertClosed(with: "你")
        backspace.tap()
        XCTAssertTrue(waitForLayout {
            visibleSmartOutput(output) == emptyValue && editableCells.count == 0 && candidates.count == 0
        }, "同格取消候選後，立即刪除必須刪掉末音節，不能停在候選目標前")
        attachStripClearingQA(font: .normal, stage: "candidate-toggle-backspace-cleared")

        typeReading("g4su3")
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是你" })
        openFirstCellCandidates() // The target is the first syllable, not the sentence tail.
        firstCell.tap()
        assertClosed(with: "是你")
        typeReading("cl3")
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是你好" },
                      "取消句中候選後，下一音節必須接在句尾")
        backspace.tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是你" })
        attachStripClearingQA(font: .normal, stage: "candidate-toggle-tail-editing")

        openFirstCellCandidates()
        let close = app.buttons["keyboard.candidates.close"]
        XCTAssertTrue(close.waitForExistence(timeout: 3), "對齊分離的候選列必須提供關閉鍵")
        XCTAssertTrue(close.isHittable)
        close.tap()
        assertClosed(with: "是你")
        backspace.tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是" },
                      "取消候選後的刪除應修改句尾，不可刪錯句中目標或完全無效")
        let coverage = XCTAttachment(string:
            "Covered same-cell cancellation and the explicit candidate-close button.")
        coverage.name = "candidate-cancellation-paths-current-pose"
        coverage.lifetime = .keepAlways
        add(coverage)
        backspace.tap()
        XCTAssertTrue(waitForLayout {
            visibleSmartOutput(output) == emptyValue && editableCells.count == 0 && candidates.count == 0
        })
        attachStripClearingQA(font: .normal, stage: "candidate-cancellation-final-cleared")
        attachSimulatorGeometry(name: "candidate-cancel-current-pose-after")
        selectLayoutProfile(.aligned)
    }

    /// Device Hub controls the pose; this test never changes its orientation.
    func testSplitSmartPagingAtCurrentPoseKeepsUnfinishedReading() throws {
        try checkSplitSmartPagingKeepsUnfinishedReading(rotating: false)
    }

    func testSplitSmartPagingRotationKeepsUnfinishedReading() throws {
        try checkSplitSmartPagingKeepsUnfinishedReading(rotating: true)
    }

    private func checkSplitSmartPagingKeepsUnfinishedReading(rotating: Bool) throws {
        if rotating { XCUIDevice.shared.orientation = .portrait }
        launchHostApp(geometryProbe: !rotating)
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        app.buttons["完成"].tap()
        selectLayoutProfile(.alignedSplit)
        let profile = KeyboardLayoutProfile.alignedSplit
        let split = try XCTUnwrap(profile.splitGeometry)
        for key in "g4" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是" })
        let target = app.buttons["keyboard.smart-cell.1"]
        target.tap()
        let first = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "第 1 個候選，")).firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        let firstPage = first.label
        XCTAssertTrue(app.buttons["下一頁"].isEnabled)
        app.buttons["下一頁"].tap()
        XCTAssertNotEqual(first.label, firstPage)
        let secondPage = first.label

        let portraitFrame = app.frame
        let directions: [UIDeviceOrientation] = [.landscapeLeft, .portrait, .landscapeRight, .portrait]
        for index in 0..<(rotating ? directions.count : 1) {
            if rotating {
                XCUIDevice.shared.orientation = directions[index]
                assertAppRotation(directions[index], relativeToPortrait: portraitFrame)
            } else {
                attachSimulatorGeometry(name: "candidate-second-page-current-pose")
            }
            XCTAssertTrue(first.waitForExistence(timeout: 3))
            XCTAssertEqual(first.label, secondPage, "旋轉應保留候選頁與目標")
            XCTAssertEqual(visibleSmartOutput(output), "是")
            XCTAssertTrue(app.buttons["keyboard.space.right"].isHittable)
            let close = app.buttons["keyboard.candidates.close"]
            XCTAssertTrue(close.isHittable)
            let controls = [app.buttons["上一頁"]] + (1...KeyboardInput.candidatesPerPage).map { index in
                self.app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "第 \(index) 個候選，")).firstMatch
            } + [app.buttons["下一頁"], close]
            let splitIndex = split.candidateSplit
            let orientation: KeyboardLayoutProfile.Orientation = rotating
                ? (directions[index].isLandscape ? .landscape : .portrait) : try currentPoseOrientation()
            let rowKeys = profile.rows(orientation: orientation, plane: .bopomofo, shifted: false)[1]
            let leftWidth = app.buttons[rowKeys[0]].frame.width
            let rightStart = app.buttons[rowKeys[split.keySplit - 1]]
            XCTAssertEqual(leftWidth, rightStart.frame.width, accuracy: 1)
            let rowY = controls[0].frame.minY
            for control in controls {
                XCTAssertTrue(control.exists)
                XCTAssertEqual(control.frame.width, leftWidth, accuracy: 1)
                XCTAssertEqual(control.frame.minY, rowY, accuracy: 1)
            }
            XCTAssertEqual(controls[splitIndex - 1].frame.maxX,
                           app.buttons["keyboard.split.punctuation.1"].frame.maxX, accuracy: 1)
            XCTAssertEqual(controls[splitIndex].frame.minX, rightStart.frame.minX, accuracy: 1)
            XCTAssertTrue(app.buttons["BACKSPACE"].isHittable)
            XCTAssertTrue(app.buttons["ENTER"].isHittable)
        }
        app.buttons["上一頁"].tap()
        XCTAssertEqual(first.label, firstPage)
        app.buttons["下一頁"].tap()
        let enter = app.buttons["ENTER"].frame
        let close = app.buttons["keyboard.candidates.close"]
        if close.isHittable { close.tap() } else { target.tap() }
        XCTAssertTrue(app.buttons["1"].isHittable)
        assertFrame(app.buttons["ENTER"].frame, equals: enter, message: "翻頁後關閉候選")
        XCTAssertEqual(visibleSmartOutput(output), "是")
        // Pending phonetics cannot open a candidate list in the single core.
        // Exercise their preservation separately after the page/target checks.
        for key in "su" { app.buttons[String(key)].tap() }
        target.tap()
        XCTAssertFalse(first.exists, "未完成注音時不應另開候選")
        XCTAssertEqual(visibleSmartOutput(output), "是")
        selectLayoutProfile(.aligned)
        selectLayoutProfile(.alignedSplit)
        if rotating {
            for direction in directions {
                XCUIDevice.shared.orientation = direction
                assertAppRotation(direction, relativeToPortrait: portraitFrame)
                XCTAssertEqual(visibleSmartOutput(output), "是")
            }
        }
        app.buttons["3"].tap() // Completes the pending reading preserved above.
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是你" })
        for key in "cl3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是你好" }, "候選目標不能改變句尾輸入位置")
        app.buttons["BACKSPACE"].tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "是你" })
        target.tap()
        XCTAssertEqual(first.label, firstPage, "重開候選應回到第一頁")
        if close.isHittable { close.tap() } else { target.tap() }
        selectLayoutProfile(.aligned)
    }

    func testSplitSmartNineTenSyllableBoundaryAtCurrentPose() throws {
        try checkSplitSmartNineTenSyllableBoundary(rotating: false)
    }

    func testSplitSmartNineTenSyllableBoundaryAndDeletion() throws {
        try checkSplitSmartNineTenSyllableBoundary(rotating: true)
    }

    private func checkSplitSmartNineTenSyllableBoundary(rotating: Bool) throws {
        if rotating { XCUIDevice.shared.orientation = .portrait }
        launchHostApp(geometryProbe: !rotating)
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        let omission = app.switches["keyboard-settings.omit-tones"]
        revealSetting(omission, in: app.scrollViews["keyboard-settings.scroll"])
        if omission.value as? String != "0" { omission.tap() }
        closeKeyboardSettings()
        selectLayoutProfile(.alignedSplit)
        let initialOrientation: KeyboardLayoutProfile.Orientation = rotating ? .portrait : try currentPoseOrientation()
        for _ in 0..<9 { for key in "su3" { app.buttons[String(key)].tap() } }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == String(repeating: "你", count: 9) })
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個組字，")).count, 9)
        XCTAssertEqual(app.buttons["keyboard.smart-cell.9"].label, "第 9 個組字，你")
        app.buttons["s"].tap()
        // Switch both appearance and orientation while the tenth reading is unfinished.
        selectLayoutProfile(.aligned)
        selectLayoutProfile(.alignedSplit)
        let portraitFrame = app.frame
        let directions: [UIDeviceOrientation] = [.landscapeLeft, .portrait, .landscapeRight, .portrait]
        for index in 0..<(rotating ? directions.count : 1) {
            if rotating {
                XCUIDevice.shared.orientation = directions[index]
                assertAppRotation(directions[index], relativeToPortrait: portraitFrame)
            } else {
                attachSimulatorGeometry(name: "ninth-syllable-unfinished-current-pose")
            }
            let orientation: KeyboardLayoutProfile.Orientation = rotating
                ? (directions[index].isLandscape ? .landscape : .portrait) : initialOrientation
            assertSplitKeyboardGeometry(orientation: orientation)
            XCTAssertEqual(visibleSmartOutput(output), String(repeating: "你", count: 9))
        }
        for key in "u3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == String(repeating: "你", count: 10) })
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個組字，")).count, 9)
        XCTAssertEqual(app.buttons["keyboard.smart-cell.9"].label, "第 9 個組字，你")
        app.buttons["keyboard.smart-cell.1"].tap()
        let original = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "候選，你")).firstMatch
        XCTAssertTrue(original.waitForExistence(timeout: 3))
        original.tap()
        XCTAssertEqual(visibleSmartOutput(output), String(repeating: "你", count: 10))
        // Only the nine still-editable syllables are removed. The first character
        // already evicted to the host stays in the document.
        for count in stride(from: 9, through: 1, by: -1) {
            app.buttons["BACKSPACE"].tap()
            XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == String(repeating: "你", count: count) })
        }
        if rotating { XCUIDevice.shared.orientation = .portrait }
        assertSplitKeyboardGeometry()
        for key in "cl3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你好" })
        selectLayoutProfile(.aligned)
        app.buttons["ENTER"].tap()
        XCTAssertEqual(visibleSmartOutput(output), "你好")
    }

    func testWideSplitPunctuationCompositionCellsAndDismissal() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        app.buttons["完成"].tap()
        selectLayoutProfile(.alignedSplit)
        let profile = KeyboardLayoutProfile.alignedSplit
        let split = try XCTUnwrap(profile.splitGeometry)
        XCTAssertTrue(app.buttons["keyboard.split.punctuation.0"].waitForExistence(timeout: 3),
                      "對齊分離必須提供每側六格及標點欄")
        assertSplitKeyboardGeometry()
        for index in split.punctuation.indices {
            let punctuation = app.buttons["keyboard.split.punctuation.\(index)"]
            XCTAssertTrue(punctuation.isHittable)
            XCTAssertEqual(punctuation.label, split.punctuation[index])
            punctuation.tap()
        }
        let prefix = split.punctuation.joined()
        XCTAssertEqual(visibleSmartOutput(output), prefix)
        let visibleReadingCount = split.compositionSplit + 1
        for _ in 0..<visibleReadingCount { for key in "su3" { app.buttons[String(key)].tap() } }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == prefix + String(repeating: "你", count: visibleReadingCount) })
        let sixth = app.buttons["keyboard.smart-cell.\(split.compositionSplit)"]
        let seventh = app.buttons["keyboard.smart-cell.\(split.compositionSplit + 1)"]
        XCTAssertTrue(sixth.isHittable)
        XCTAssertTrue(seventh.isHittable)
        XCTAssertEqual(sixth.frame.maxX, app.buttons["keyboard.split.punctuation.0"].frame.maxX, accuracy: 1)
        XCTAssertEqual(seventh.frame.minX, app.buttons["6"].frame.minX, accuracy: 1)
        XCTAssertFalse(app.buttons["keyboard.smart-cell.\(profile.compositionCellCount + 1)"].exists)
        let hide = app.buttons["keyboard.dismiss"]
        XCTAssertEqual(hide.frame.width, app.buttons["1"].frame.width, accuracy: 1)
        var expected = prefix + String(repeating: "你", count: visibleReadingCount)
        hide.tap()
        XCTAssertTrue(waitForLayout { !self.app.buttons["SETTINGS"].exists })
        XCTAssertEqual(visibleSmartOutput(output), expected)
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        XCTAssertEqual(visibleSmartOutput(output), expected)
        // Verify a new reading does not replay the composition committed on hide.
        for key in "cl3" { app.buttons[String(key)].tap() }
        expected += "好"
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == expected })
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "wide-six-column-split-keyboard"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        app.buttons["MODE"].tap() // The hide control also remains reachable in English.
        XCTAssertTrue(waitForLayout { hide.isHittable }, hide.debugDescription)
        hide.tap()
        XCTAssertTrue(waitForLayout { !self.app.buttons["SETTINGS"].exists })
        XCTAssertEqual(visibleSmartOutput(output), expected)
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("傳統注音")
        // The extension may be re-created after dismissal and start in Chinese.
        for _ in 0..<3 {
            if app.buttons["ㄋ"].exists { break }
            app.buttons["MODE"].tap()
        }
        XCTAssertTrue(app.buttons["ㄋ"].exists)
        for key in "su3" { app.buttons[String(key)].tap() }
        let completed = app.buttons["第 1 個候選，你"]
        XCTAssertTrue(completed.waitForExistence(timeout: 3))
        completed.tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == expected + "你" })
        XCTAssertTrue(hide.isHittable)
        hide.tap()
        XCTAssertTrue(waitForLayout { !self.app.buttons["SETTINGS"].exists })
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == expected + "你" },
                      "收鍵盤後應保留已確認文字，實際為 \(output.value ?? "nil")")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        for key in "cl3" { app.buttons[String(key)].tap() }
        let nextCandidate = app.buttons["第 1 個候選，好"]
        XCTAssertTrue(nextCandidate.waitForExistence(timeout: 3))
        nextCandidate.tap()
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == expected + "你好" })
        try selectCompositionMode("好打注音")
        selectLayoutProfile(.aligned)
    }

    func testWideSplitSmartCandidateRowHasTwelveControls() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        app.buttons["完成"].tap()
        selectLayoutProfile(.alignedSplit)
        let split = try XCTUnwrap(KeyboardLayoutProfile.alignedSplit.splitGeometry)
        XCTAssertTrue(app.buttons["keyboard.split.punctuation.0"].waitForExistence(timeout: 3),
                      "對齊分離必須提供每側六格及標點欄")
        let numberLeft = app.buttons["1"].frame
        let numberRight = app.buttons["-"].frame
        let leftBoundary = app.buttons["keyboard.split.punctuation.0"].frame.maxX
        let rightBoundary = app.buttons["6"].frame.minX
        let enter = app.buttons["ENTER"].frame
        let close = app.buttons["keyboard.candidates.close"]
        XCTAssertFalse(close.isHittable)
        for key in "su3cl3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你好" })
        app.buttons["keyboard.smart-cell.1"].tap()
        let first = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "第 1 個候選，")).firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        XCTAssertTrue(["第 1 個候選，你", "第 1 個候選，你好"].contains(first.label),
                      "首候選可為「你」或「你好」，實際為 \(first.label)")
        let candidates = (1...KeyboardInput.candidatesPerPage).map { index in
            self.app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "第 \(index) 個候選，")).firstMatch
        }
        let controls = [app.buttons["上一頁"]] + candidates + [app.buttons["下一頁"], close]
        XCTAssertEqual(controls.count, KeyboardInput.candidatesPerPage + 3)
        for control in controls {
            XCTAssertTrue(control.exists)
            XCTAssertEqual(control.frame.width, controls[0].frame.width, accuracy: 1)
            XCTAssertEqual(control.frame.minY, controls[0].frame.minY, accuracy: 1)
        }
        XCTAssertTrue(close.isHittable)
        XCTAssertEqual(controls[0].frame.minX, numberLeft.minX, accuracy: 1)
        XCTAssertEqual(controls[split.candidateSplit - 1].frame.maxX, leftBoundary, accuracy: 1)
        XCTAssertEqual(controls[split.candidateSplit].frame.minX, rightBoundary, accuracy: 1)
        XCTAssertEqual(close.frame.maxX, numberRight.maxX, accuracy: 1)
        assertFrame(app.buttons["ENTER"].frame, equals: enter, message: "顯示十二格候選列")
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "wide-twelve-slot-smart-candidates"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        close.tap()
        XCTAssertTrue(waitForLayout { !close.isHittable && self.app.buttons["1"].isHittable })
        XCTAssertEqual(visibleSmartOutput(output), "你好")
        assertFrame(app.buttons["ENTER"].frame, equals: enter, message: "關閉候選恢復數字列")
        for key in "su3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你好你" })
        app.buttons["keyboard.smart-cell.1"].tap()
        XCTAssertTrue(close.isHittable)
        let candidateBeforeProfileSwitch = first.label
        selectLayoutProfile(.aligned)
        XCTAssertFalse(close.isHittable)
        XCTAssertTrue(first.isHittable)
        XCTAssertEqual(first.label, candidateBeforeProfileSwitch)
        selectLayoutProfile(.alignedSplit)
        XCTAssertTrue(close.isHittable)
        XCTAssertEqual(first.label, candidateBeforeProfileSwitch)
        close.tap()
        XCTAssertEqual(visibleSmartOutput(output), "你好你")
        selectLayoutProfile(.aligned)
    }

    /// A control experiment for native UIKit input-mode crashes. The Debug
    /// host rejects the keyboard extension point, including our own keyboard.
    func testNativeKeyboardSwitchAtCurrentPoseWithoutExtension() {
        app = XCUIApplication()
        app.launchArguments = ["-KeyKeyInputFieldTest", "-KeyKeyGeometryProbe",
                               "-KeyKeyNativeKeyboardOnly", "-KeyKeyFocusDefaultField"]
        app.launch()
        XCTAssertTrue(app.staticTexts["test-host.native-keyboard-only"].waitForExistence(timeout: 8),
                      "原生對照必須確認宿主已停用第三方鍵盤")
        let output = field("default")
        XCTAssertTrue(output.exists)
        tapInputField(output)
        attachSimulatorGeometry(name: "native-only-before-switch")
        XCTAssertFalse(app.buttons["SETTINGS"].exists)
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5),
                      "未顯示系統鍵盤，不能判定原生切換成功或失敗")
        guard let globe = nextKeyboardButton() else {
            XCTFail("原生鍵盤缺少可操作的地球鍵")
            return
        }
        globe.tap()
        dismissSystemKeyboardTip()
        guard let pickerGlobe = nextKeyboardButton() else {
            XCTFail("關閉首次使用提示後應仍可開啟鍵盤清單")
            return
        }
        pickerGlobe.press(forDuration: 1)
        let zhuyin = app.cells.matching(NSPredicate(format: "label CONTAINS '注音'")).firstMatch
        XCTAssertTrue(zhuyin.waitForExistence(timeout: 3), "必須在清單選到系統注音，不能只顯示教學提示")
        zhuyin.tap()
        XCTAssertEqual(app.state, .runningForeground, "系統鍵盤切換不應讓宿主當機")
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(app.keys["ㄅ"].waitForExistence(timeout: 3), "應已切到系統注音鍵盤")
        XCTAssertFalse(app.buttons["SETTINGS"].exists)
        attachSimulatorGeometry(name: "native-only-after-switch")
        for (index, screen) in XCUIScreen.screens.enumerated() {
            let attachment = XCTAttachment(screenshot: screen.screenshot())
            attachment.name = "native-only-screen-\(index)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
    }

    func testWideSplitInputModeSwitchControls() throws {
        try checkWideSplitInputModeSwitch(checkPicker: true, typeComposition: true)
    }

    func testWideSplitInputModeSingleTapWithComposition() throws {
        try checkWideSplitInputModeSwitch(checkPicker: false, typeComposition: true)
    }

    func testWideSplitInputModeSingleTapFromEmptyField() throws {
        try checkWideSplitInputModeSwitch(checkPicker: false, typeComposition: false)
    }

    private func checkWideSplitInputModeSwitch(checkPicker: Bool, typeComposition: Bool) throws {
        launchHostApp(geometryProbe: true)
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode("好打注音")
        selectLayoutProfile(.alignedSplit)
        XCTAssertTrue(app.buttons["keyboard.split.punctuation.0"].waitForExistence(timeout: 3),
                      "對齊分離必須提供每側六格及標點欄")
        if typeComposition {
            for key in "su3cl3" { app.buttons[String(key)].tap() }
        }
        let expected = typeComposition ? "你好" : ""
        let emptyPlaceholder = "一般文字／換行"
        XCTAssertTrue(waitForLayout {
            let text = output.value as? String ?? ""
            return typeComposition ? text == expected : (text.isEmpty || text == emptyPlaceholder)
        })
        XCTAssertTrue(app.buttons[KeyboardLayout.inputModeSwitchKey].isHittable,
                      "Duo 的地球鍵必須能使用，即使 iOS 27.1 錯誤回報 false")
        if checkPicker {
            app.buttons[KeyboardLayout.inputModeSwitchKey].press(forDuration: 1)
            XCTAssertTrue(app.cells.matching(NSPredicate(format: "label CONTAINS 'Keyboard Settings' OR label CONTAINS '鍵盤設定'")).firstMatch.waitForExistence(timeout: 3))
            // The containing sheet can have its own PopoverDismissRegion.
            tapInputField(output)
            XCTAssertTrue(waitForLayout {
                !self.app.cells.matching(NSPredicate(format: "label CONTAINS 'Keyboard Settings' OR label CONTAINS '鍵盤設定'")).firstMatch.exists
            }, "必須先確認系統鍵盤清單已關閉")
            XCTAssertTrue(app.buttons["keyboard.dismiss"].isHittable)
        }
        app.buttons[KeyboardLayout.inputModeSwitchKey].tap()
        XCTAssertTrue(waitForLayout { !self.app.buttons["SETTINGS"].exists })
        XCTAssertEqual(app.state, .runningForeground, "切換輸入法不應讓宿主 App 當機")
        if typeComposition { XCTAssertEqual(output.value as? String, expected) }
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        if typeComposition { XCTAssertEqual(output.value as? String, expected) }
        XCTAssertEqual(app.state, .runningForeground, "切回輸入法後宿主應維持前景")
        selectLayoutProfile(.aligned)
    }

    private func selectLayoutProfile(_ profile: KeyboardLayoutProfile) {
        selectLayoutOptions(layout: profile)
    }

    private func assertSplitKeyboardGeometry(orientation: KeyboardLayoutProfile.Orientation = .portrait) {
        let profile = KeyboardLayoutProfile.alignedSplit
        let geometry = profile.splitGeometry!
        assertProfileKeysReachable(profile, orientation: orientation)
        let keys = profile.rows(orientation: orientation, plane: .bopomofo, shifted: false)[0]
        let left = app.buttons["keyboard.split.punctuation.0"].frame
        let right = app.buttons[keys[geometry.keySplit - 1]].frame
        XCTAssertGreaterThan(right.minX, left.maxX, "分離樣式必須保留中央空隙")
        let lastLeft = app.buttons["SPACE"]
        let firstRight = app.buttons["keyboard.space.right"]
        XCTAssertTrue(firstRight.isHittable)
        XCTAssertTrue(app.buttons["keyboard.dismiss"].isHittable)
        XCTAssertEqual(app.buttons[keys[0]].frame.width, right.width, accuracy: 1)
        let mode = app.buttons["MODE"].frame
        XCTAssertEqual(app.buttons["SYMBOL"].frame.width / mode.width,
            profile.functionWeight(for: "SYMBOL") / profile.functionWeight(for: "MODE"), accuracy: 0.03)
        XCTAssertEqual(lastLeft.frame.width / mode.width,
            profile.functionWeight(for: "SPACE") / profile.functionWeight(for: "MODE"), accuracy: 0.03)
        XCTAssertEqual(lastLeft.frame.maxX, left.maxX, accuracy: 1)
        XCTAssertEqual(firstRight.frame.minX, right.minX, accuracy: 1)
        let punctuation = geometry.punctuation.indices.map { "keyboard.split.punctuation.\($0)" }
        let identifiers = Set(profile.rows(orientation: orientation, plane: .bopomofo, shifted: false).flatMap { $0 }
            + profile.functionKeys + punctuation)
        for identifier in identifiers.sorted() {
            let key = app.buttons[identifier]
            XCTAssertTrue(key.isHittable, identifier)
            XCTAssertTrue(key.frame.maxX <= left.maxX + 1 || key.frame.minX >= right.minX - 1,
                          "按鍵跨越中央空隙：\(identifier)")
        }
    }

    func testFullProfilePortraitAndLandscapeKeepDeclaredKeysReachable() throws {
        XCUIDevice.shared.orientation = .portrait
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        field("default").tap()
        guard selectKeyKeyKeyboard() else {
            XCTFail(keyboardActivationFailureMessage)
            return
        }

        try selectCompositionMode("好打注音")
        selectLayoutProfile(.aligned)
        let portraitFrame = app.frame
        assertProfileKeysReachable(.aligned)
        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portraitFrame)
        assertProfileKeysReachable(.aligned, orientation: .landscape)
        XCUIDevice.shared.orientation = .portrait
        assertAppRotation(.portrait, relativeToPortrait: portraitFrame)
        assertProfileKeysReachable(.aligned)
    }

    func testLayoutOptionsKeepReadingAndCandidates() throws {
        XCUIDevice.shared.orientation = .portrait
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode(ChineseInputMethod.smart.displayName)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        closeKeyboardSettings()
        selectLayoutOptions(layout: .standard, spacing: .small, fontSize: .normal,
                            deletePosition: .aboveEnter)

        let emptyValue = visibleSmartOutput(output)
        let initialHeight = profileKeyBounds(.standard, orientation: .portrait, plane: .bopomofo).height
        app.buttons["s"].tap()
        selectLayoutOptions(layout: .alignedSplit, spacing: .large, fontSize: .medium,
                            deletePosition: .leftOfEnter)
        assertProfileKeysReachable(.alignedSplit)
        XCTAssertEqual(profileKeyBounds(.alignedSplit, orientation: .portrait, plane: .bopomofo).height,
                       initialHeight, accuracy: 1)
        XCTAssertEqual(visibleSmartOutput(output), emptyValue,
                       "變更版面、間隔、字體與刪除位置不可把未完成注音送進輸入框")
        selectLayoutOptions(fontSize: .extraLarge)
        XCTAssertEqual(profileKeyBounds(.alignedSplit, orientation: .portrait, plane: .bopomofo).height,
                       initialHeight, accuracy: 1)
        XCTAssertEqual(visibleSmartOutput(output), emptyValue,
                       "改為特大字體不可確認或取消未完成注音")
        for key in "u3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你" },
                      "變更外觀後，未完成音節仍應接得上")

        app.buttons["keyboard.smart-cell.1"].tap()
        let first = app.buttons.matching(NSPredicate(
            format: "label BEGINSWITH %@", "第 1 個候選，"
        )).firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        let candidateLabel = first.label
        selectLayoutOptions(layout: .aligned, spacing: .medium,
                            deletePosition: .aboveEnter)
        let candidateBounds = profileKeyBounds(.aligned, orientation: .portrait, plane: .bopomofo)
        for font in KeyboardKeyFontSize.allCases {
            selectLayoutOptions(fontSize: font)
            XCTAssertTrue(first.waitForExistence(timeout: 3))
            XCTAssertEqual(first.label, candidateLabel, "字體不可改變候選目標：\(font.displayName)")
            XCTAssertEqual(visibleSmartOutput(output), "你", "字體切換不可額外送字：\(font.displayName)")
            let bounds = profileKeyBounds(.aligned, orientation: .portrait, plane: .bopomofo)
            XCTAssertEqual(bounds.minY, candidateBounds.minY, accuracy: 1, font.displayName)
            XCTAssertEqual(bounds.height, candidateBounds.height, accuracy: 1, font.displayName)
            // Visual QA evidence only: no golden image or duplicate text-fitting algorithm.
            let screenshot = XCTAttachment(screenshot: app.screenshot())
            screenshot.name = "candidate-and-composition-font-\(font.rawValue)"
            screenshot.lifetime = .keepAlways
            add(screenshot)
        }
        first.tap()
        XCTAssertEqual(visibleSmartOutput(output), "你")
        selectLayoutOptions(layout: .standard, spacing: .small, fontSize: .normal,
                            deletePosition: .aboveEnter)
    }

    func testFourFontLevelsClearCompositionAndCandidatesAtCurrentPose() throws {
        // Run again after an external pose change. This intentionally does not
        // claim preservation of a composition across rotation in the same session.
        launchHostApp(geometryProbe: true)
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode(ChineseInputMethod.smart.displayName)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"]
            .buttons[BopomofoKeyboardLayout.standard.displayName].tap()
        closeKeyboardSettings()
        let profile = KeyboardLayoutProfile.aligned
        selectLayoutOptions(layout: profile, spacing: .small, fontSize: .normal,
                            deletePosition: .aboveEnter)
        let orientation = try currentPoseOrientation()
        let emptyValue = visibleSmartOutput(output)
        let composition = app.buttons["keyboard.smart-cell.1"]
        let editableCells = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "個組字，"))
        let candidatePrefix = "第 1 個候選，"
        let first = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", candidatePrefix)).firstMatch
        attachSimulatorGeometry(name: "strip-clearing-current-pose-before")

        for font in KeyboardKeyFontSize.allCases {
            selectLayoutOptions(fontSize: font)
            assertProfileKeysReachable(profile, orientation: orientation)
            for key in "su3" { app.buttons[String(key)].tap() }
            XCTAssertTrue(composition.waitForExistence(timeout: 3))
            let completed = visibleSmartOutput(output)
            XCTAssertNotEqual(completed, emptyValue, "必須先有完成組字，才能驗證刪除")
            composition.tap()
            XCTAssertTrue(first.waitForExistence(timeout: 3))
            let candidateLabel = first.label
            attachStripClearingQA(font: font, stage: "candidates-visible")

            let close = app.buttons["keyboard.candidates.close"]
            if close.isHittable { close.tap() } else { composition.tap() }
            XCTAssertTrue(waitForLayout { !first.exists })
            XCTAssertEqual(visibleSmartOutput(output), completed, "關閉候選不可確認或清空組字")
            composition.tap()
            XCTAssertTrue(first.waitForExistence(timeout: 3))
            XCTAssertEqual(first.label, candidateLabel, "重開候選不可改變目標或排序")
            let selectedText = String(candidateLabel.dropFirst(candidatePrefix.count))
            XCTAssertFalse(selectedText.isEmpty)
            first.tap()
            XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == selectedText },
                          "選字須使用實際候選內容，不固定第一候選的文字")
            XCTAssertTrue(waitForLayout { !first.exists })
            let editableCount = editableCells.count
            XCTAssertGreaterThan(editableCount, 0)
            for _ in 0..<editableCount { app.buttons["BACKSPACE"].tap() }
            XCTAssertTrue(waitForLayout {
                visibleSmartOutput(output) == emptyValue && editableCells.count == 0 && !first.exists
            }, "刪除完成組字後，輸入框、可編輯組字與候選皆須清空")
            attachStripClearingQA(font: font, stage: "completed-cleared")

            app.buttons["s"].tap()
            XCTAssertEqual(visibleSmartOutput(output), emptyValue, "未完成注音不可直接送進輸入框")
            attachStripClearingQA(font: font, stage: "pending-reading")
            app.buttons["BACKSPACE"].tap()
            XCTAssertTrue(waitForLayout {
                visibleSmartOutput(output) == emptyValue && editableCells.count == 0 && !first.exists
            }, "刪除未完成注音後，不可留下可提交內容")
            attachStripClearingQA(font: font, stage: "pending-cleared")
            app.buttons["SPACE"].tap()
            XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == " " }, "無組字時空白鍵應直接送空白，不能仍處理殘留讀音")
            app.buttons["BACKSPACE"].tap()
            XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == emptyValue })
        }
        selectLayoutOptions(fontSize: .normal)
        attachSimulatorGeometry(name: "strip-clearing-current-pose-after")
    }

    private func attachStripClearingQA(font: KeyboardKeyFontSize, stage: String) {
        // AX emptiness verifies the input contract, not stale native UILabel
        // pixels. The native UIKit renderer regression owns that visual gate.
        // Preserve every display for manual QA; a black capture is not visual proof.
        for (index, screen) in XCUIScreen.screens.enumerated() {
            let attachment = XCTAttachment(screenshot: screen.screenshot())
            attachment.name = "strip-clearing-\(font.rawValue)-\(stage)-screen-\(index)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
    }

    // Explicit manual device matrix; excluded from the default functional plan.
    func testTypographyMatrixPortrait() throws {
        try measureTypographyMatrix(direction: .portrait, orientation: .portrait)
    }

    func testTypographyMatrixLandscape() throws {
        try measureTypographyMatrix(direction: .landscapeLeft, orientation: .landscape)
    }

    private func measureTypographyMatrix(direction: UIDeviceOrientation,
                                         orientation: KeyboardLayoutProfile.Orientation) throws {
        XCUIDevice.shared.orientation = .portrait
        app = XCUIApplication()
        let request = UUID().uuidString + ":\(orientation)"
        app.launchArguments = ["-KeyKeyInputFieldTest", "-KeyKeyTypographyMeasurement", request]
        app.launch()
        XCTAssertTrue(app.navigationBars["輸入欄位測試"].waitForExistence(timeout: 8))
        let portraitFrame = app.frame
        XCUIDevice.shared.orientation = direction
        assertAppRotation(direction, relativeToPortrait: portraitFrame)
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        let measurement = app.staticTexts["keyboard.typography-measurement"]
        XCTAssertTrue(measurement.waitForExistence(timeout: 8),
            "此手動矩陣須以 -D KEYKEY_TYPOGRAPHY_MEASUREMENT 建置 App 與 extension")
        XCTAssertTrue(waitForLayout(timeout: 180) {
            (measurement.value as? String)?.hasPrefix("{") == true
        })
        let json = try XCTUnwrap(measurement.value as? String)
        let data = Data(json.utf8)
        let report = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        let attachment = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
        attachment.name = "typography-matrix-\(orientation)-432-cases"
        attachment.lifetime = .keepAlways
        add(attachment)
        XCTAssertEqual(report["request"] as? String, request)
        XCTAssertEqual(report["caseCount"] as? Int, 432)
        XCTAssertEqual(report["failures"] as? [String], [])
        print("TYPOGRAPHY_MATRIX_COMPLETED \(orientation) \(report["caseCount"] ?? 0) cases")
        try selectKeyboardPlane(.bopomofo)
        captureTypographyLevels(orientation: orientation)
        XCUIDevice.shared.orientation = .portrait
    }

    func testTypographyLandscapeScreenCaptures() throws {
        XCUIDevice.shared.orientation = .portrait
        launchHostApp()
        let portrait = app.frame
        XCUIDevice.shared.orientation = .landscapeLeft
        assertAppRotation(.landscapeLeft, relativeToPortrait: portrait)
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectKeyboardPlane(.bopomofo)
        captureTypographyLevels(orientation: .landscape)
        XCUIDevice.shared.orientation = .portrait
    }

    private func captureTypographyLevels(orientation: KeyboardLayoutProfile.Orientation) {
        for profile in KeyboardLayoutProfile.available {
            for font in KeyboardKeyFontSize.allCases {
                selectLayoutOptions(layout: font == .normal ? profile : nil,
                    spacing: font == .normal ? .small : nil, fontSize: font,
                    deletePosition: font == .normal ? .aboveEnter : nil)
                // App.screenshot can apply the landscape transform twice on a
                // physical iPhone. Preserve the screen's native capture instead.
                let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
                screenshot.name = "typography-\(orientation)-\(profile.id)-\(font.rawValue)"
                screenshot.lifetime = .keepAlways
                add(screenshot)
            }
        }
    }

    func testRepresentativeLayoutOptionsKeepKeysReachableWhenRotating() throws {
        XCUIDevice.shared.orientation = .portrait
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode(ChineseInputMethod.smart.displayName)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        closeKeyboardSettings()
        let originalValue = output.value as? String
        let portraitFrame = app.frame
        // FE smoke samples cover both axes and all five planes. The engine unit
        // suite owns the complete independent-options geometry matrix.
        let samples: [(KeyboardLayoutProfile, UIDeviceOrientation,
                       KeyboardLayoutProfile.Orientation, KeyboardLayoutProfile.Plane,
                       KeyboardKeycapArea, KeyboardKeyFontSize, KeyboardDeleteShiftPosition)] = [
            (.standard, .portrait, .portrait, .cangjie, .small, .medium, .aboveEnter),
            (.aligned, .portrait, .portrait, .bopomofo, .medium, .normal, .leftOfEnter),
            (.alignedSplit, .portrait, .portrait, .english, .large, .large, .aboveEnter),
            (.standard, .landscapeLeft, .landscape, .simplex, .large, .extraLarge, .leftOfEnter),
            (.aligned, .landscapeLeft, .landscape, .numberSymbols, .small, .medium, .aboveEnter),
            (.aligned, .landscapeLeft, .landscape, .bopomofo, .medium, .medium, .leftOfEnter)
        ]
        var baselines: [(KeyboardLayoutProfile.Orientation, CGRect)] = []
        for (layout, direction, orientation, plane, spacing, font, delete) in samples {
            XCUIDevice.shared.orientation = direction
            assertAppRotation(direction, relativeToPortrait: portraitFrame)
            try selectKeyboardPlane(plane)
            selectLayoutOptions(layout: layout, spacing: spacing, fontSize: font,
                                deletePosition: delete)
            assertProfileKeysReachable(layout, orientation: orientation, plane: plane)
            if orientation == .landscape && plane == .bopomofo {
                let screenshot = XCTAttachment(screenshot: app.screenshot())
                screenshot.name = "compact-bopomofo-font-\(font.rawValue)"
                screenshot.lifetime = .keepAlways
                add(screenshot)
            }
            if layout == .standard && (plane == .cangjie || plane == .simplex) {
                let heavy = app.buttons["z"]
                let secondColumn = app.buttons["2"]
                XCTAssertEqual(heavy.label, "重")
                XCTAssertEqual(heavy.frame.minX, secondColumn.frame.minX, accuracy: 1,
                               "倉頡與簡易標準版面的重須位於原難的欄位")
                XCTAssertEqual(heavy.frame.width, secondColumn.frame.width, accuracy: 1)
                XCTAssertFalse(app.buttons["/"].exists, "僅此版面的字根底列移除斜線鍵")
            }
            let bounds = profileKeyBounds(layout, orientation: orientation, plane: plane)
            if let baseline = baselines.first(where: { $0.0 == orientation })?.1 {
                XCTAssertEqual(bounds.minY, baseline.minY, accuracy: 1, layout.displayName)
                XCTAssertEqual(bounds.height, baseline.height, accuracy: 1, layout.displayName)
            } else {
                baselines.append((orientation, bounds))
            }
            XCTAssertEqual(output.value as? String, originalValue,
                           "切換方向、擺法或外觀選項不能自行送字")
        }
        XCUIDevice.shared.orientation = .portrait
        assertAppRotation(.portrait, relativeToPortrait: portraitFrame)
        try selectKeyboardPlane(.bopomofo)
        selectLayoutOptions(layout: .standard, spacing: .small, fontSize: .normal,
                            deletePosition: .aboveEnter)
    }

    func testLayoutOptionsFollowCandidateColorAndPersistIndependently() throws {
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        let appScroll = appKeyboardSettingsScroll
        assertLayoutOptionsFollowCandidateColor(prefix: "app-settings.",
            color: app.segmentedControls["app-settings.candidate-color"], scroll: appScroll)
        assertFontSizeChoices(prefix: "app-settings.", scroll: appScroll)
        selectAppearanceOptions(prefix: "app-settings.", scroll: appScroll,
                                layout: .aligned, spacing: .large, fontSize: .normal,
                                deletePosition: .leftOfEnter)
        for font in KeyboardKeyFontSize.allCases {
            selectAppearanceOptions(prefix: "app-settings.", scroll: appScroll, fontSize: font)
            assertAppearanceOptions(prefix: "app-settings.", layout: .aligned,
                                    spacing: .large, fontSize: font, deletePosition: .leftOfEnter)
        }
        selectAppearanceOptions(prefix: "app-settings.", scroll: appScroll, fontSize: .extraLarge)
        // Selecting a different layout must not replace the other three preferences.
        for layout in KeyboardLayoutProfile.available {
            selectAppearanceOptions(prefix: "app-settings.", scroll: appScroll, layout: layout)
            assertAppearanceOptions(prefix: "app-settings.", layout: layout,
                                    spacing: .large, fontSize: .extraLarge, deletePosition: .leftOfEnter)
        }
        selectAppearanceOptions(prefix: "app-settings.", scroll: appScroll, layout: .standard)

        app.terminate()
        app.launch()
        openAppKeyboardSettings()
        assertAppearanceOptions(prefix: "app-settings.", layout: .standard,
                                spacing: .large, fontSize: .extraLarge, deletePosition: .leftOfEnter)

        // Verify the App's publication reaches the extension, and that both
        // settings entrances put the same four independent controls in order.
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        openKeyboardSettings()
        let keyboardScroll = app.scrollViews["keyboard-settings.scroll"]
        assertLayoutOptionsFollowCandidateColor(prefix: "keyboard.",
            color: app.segmentedControls["candidate-color"], scroll: keyboardScroll)
        assertFontSizeChoices(prefix: "keyboard.", scroll: keyboardScroll)
        assertAppearanceOptions(prefix: "keyboard.", layout: .standard,
                                spacing: .large, fontSize: .extraLarge, deletePosition: .leftOfEnter)
        selectAppearanceOptions(prefix: "keyboard.", scroll: keyboardScroll, spacing: .medium)
        assertAppearanceOptions(prefix: "keyboard.", layout: .standard,
                                spacing: .medium, fontSize: .extraLarge, deletePosition: .leftOfEnter)
        selectAppearanceOptions(prefix: "keyboard.", scroll: keyboardScroll, fontSize: .medium)
        assertAppearanceOptions(prefix: "keyboard.", layout: .standard,
                                spacing: .medium, fontSize: .medium, deletePosition: .leftOfEnter)
        selectAppearanceOptions(prefix: "keyboard.", scroll: keyboardScroll, layout: .alignedSplit)
        assertAppearanceOptions(prefix: "keyboard.", layout: .alignedSplit,
                                spacing: .medium, fontSize: .medium, deletePosition: .leftOfEnter)
        for placement in KeyboardDeleteShiftPosition.allCases {
            selectAppearanceOptions(prefix: "keyboard.", scroll: keyboardScroll, deletePosition: placement)
            closeKeyboardSettings()
            let delete = app.buttons["BACKSPACE"].frame
            let enter = app.buttons["ENTER"].frame
            if placement == .aboveEnter {
                XCTAssertLessThanOrEqual(delete.maxY, enter.minY + 1)
            } else {
                XCTAssertEqual(delete.midY, enter.midY, accuracy: 1)
                XCTAssertLessThanOrEqual(delete.maxX, enter.minX + 1)
            }
            openKeyboardSettings()
        }
        selectAppearanceOptions(prefix: "keyboard.", scroll: keyboardScroll,
                                layout: .standard, spacing: .small, fontSize: .normal,
                                deletePosition: .aboveEnter)
        closeKeyboardSettings()

        // Restore the App's own publication as well as the extension's private values.
        app.terminate()
        app = XCUIApplication()
        app.launch()
        openAppKeyboardSettings()
        let restoreScroll = appKeyboardSettingsScroll
        selectAppearanceOptions(prefix: "app-settings.", scroll: restoreScroll,
                                layout: .standard, spacing: .small, fontSize: .normal,
                                deletePosition: .aboveEnter)
    }

    func testWideSplitDismissAndReopenWithoutReplayingReading() throws {
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        let output = field("default")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        try selectCompositionMode(ChineseInputMethod.smart.displayName)
        openKeyboardSettings()
        app.segmentedControls["bopomofo-keyboard-layout"].buttons["標準"].tap()
        closeKeyboardSettings()
        selectLayoutOptions(layout: .alignedSplit, spacing: .small, fontSize: .normal,
                            deletePosition: .aboveEnter)
        XCTAssertTrue(app.buttons["keyboard.split.punctuation.0"].waitForExistence(timeout: 3),
                      "對齊分離必須提供每側六格及標點欄")
        func assertTopDismiss() {
            let hide = app.buttons["keyboard.dismiss"]
            XCTAssertTrue(hide.waitForExistence(timeout: 3))
            XCTAssertTrue(hide.isHittable)
            XCTAssertTrue(hide.isEnabled)
            XCTAssertLessThanOrEqual(hide.frame.maxY, app.buttons["q"].frame.minY + 1)
        }
        assertTopDismiss()
        for key in "su3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你" })
        app.buttons["c"].tap() // Keep an unfinished ㄏ after the completed character.
        app.buttons["keyboard.dismiss"].tap()
        XCTAssertTrue(waitForLayout(timeout: 5) { !self.app.buttons["SETTINGS"].exists })
        XCTAssertEqual(visibleSmartOutput(output), "你", "收鍵盤只確認完成文字，未完成注音須取消")
        tapInputField(output)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        assertTopDismiss()
        XCTAssertEqual(visibleSmartOutput(output), "你")
        for key in "cl3" { app.buttons[String(key)].tap() }
        XCTAssertTrue(waitForLayout { visibleSmartOutput(output) == "你好" },
                      "重新開啟不可重播已確認文字或先前未完成注音")
        // The existing top control also remains available in restricted fields.
        XCTAssertTrue(revealField("email"))
        let email = field("email")
        tapInputField(email)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        XCTAssertTrue(waitForStableKeyboardFrames(identifiers: ["keyboard.dismiss", "ENTER"]))
        assertTopDismiss()
        app.buttons["keyboard.dismiss"].tap()
        XCTAssertTrue(waitForLayout(timeout: 5) { !self.app.buttons["SETTINGS"].exists })
        tapInputField(email)
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        assertTopDismiss()
        selectLayoutOptions(layout: .standard)
        XCTAssertFalse(app.buttons["keyboard.dismiss"].exists)
    }

    func testSettingsLongPressDoesNotOpenLayoutMenu() throws {
        test00KeyboardOptInIsConfigured()
        launchHostApp()
        XCTAssertTrue(revealField("default"))
        tapInputField(field("default"))
        XCTAssertTrue(selectKeyKeyKeyboard(), keyboardActivationFailureMessage)
        app.buttons["SETTINGS"].press(forDuration: 1)
        for layout in KeyboardLayoutProfile.available {
            let menu = app.collectionViews.containing(.button, identifier: layout.displayName).firstMatch
            XCTAssertFalse(menu.waitForExistence(timeout: 1), "長按設不可開啟版面選單")
        }
        // A normal button release may open Settings; this remains an allowed action.
        if app.scrollViews["keyboard-settings.scroll"].exists { closeKeyboardSettings() }
        XCTAssertTrue(app.buttons["SETTINGS"].isHittable)
        XCTAssertEqual(app.state, .runningForeground)
        openKeyboardSettings(expandPhonetic: false)
        assertSettingsGroupsCollapsed(prefix: "keyboard-settings", appearance: true)
        let scroll = app.scrollViews["keyboard-settings.scroll"]
        assertKeyboardSettingsHelp("simplified-chinese-output", title: "繁體中文轉簡體",
                                   contains: ["虛擬鍵盤調整設定", "套用到鍵盤"], in: scroll)
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: true, in: scroll)
        let fontSize = app.segmentedControls["keyboard.key-font-size"]
        revealSetting(fontSize, in: scroll)
        XCTAssertEqual(fontSize.label, "字體大小")
        assertKeyboardSettingsHelp("key-font-size", title: "字體大小", contains: ["標準", "提示"], in: scroll)
        setSettingsGroup("appearance", prefix: "keyboard-settings", expanded: false, in: scroll)
        setSettingsGroup("phonetic", prefix: "keyboard-settings", expanded: true, in: scroll)
        assertKeyboardSettingsHelp("reset-learning", title: "重設好打注音學習紀錄",
                                   contains: ["此鍵盤", "自訂詞"], in: scroll)
        setSettingsGroup("phonetic", prefix: "keyboard-settings", expanded: false, in: scroll)
        exerciseInlineTableOptions(prefix: "keyboard-settings", punctuation: nil, in: scroll)
        setSettingsGroup("tables", prefix: "keyboard-settings", expanded: false, in: scroll)
        setSettingsGroup("tables", prefix: "keyboard-settings", expanded: true, in: scroll)
        XCTAssertTrue(app.staticTexts["keyboard-settings.table.cangjie.touch-punctuation"].exists)
        let prefix = app.switches["keyboard-settings.table.cangjie.prefix"]
        XCTAssertEqual(prefix.value as? String, "1")
        keepAppSettingsEvidence("extension-inline-table-settings")
        let method = app.segmentedControls["bopomofo-composition-mode"]
        revealSetting(method, in: scroll)
        method.buttons["倉頡"].tap()
        closeKeyboardSettings()
        let output = field("default")
        app.buttons["m"].tap()
        let first = app.buttons["第 1 個候選，一"]
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        first.tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "一" })
        openKeyboardSettings(expandPhonetic: false)
        setSettingsGroup("tables", prefix: "keyboard-settings", expanded: true, in: scroll)
        setInlineTableSwitch("cangjie", "clear", prefix: "keyboard-settings", enabled: true, in: scroll)
        XCTAssertFalse(prefix.isEnabled)
        XCTAssertEqual(prefix.value as? String, "1")
        closeKeyboardSettings()
        app.buttons["m"].tap()
        XCTAssertFalse(first.exists, "關閉即時候選後，delegate須恢復等空白查詢的模式")
        app.buttons["SPACE"].tap()
        XCTAssertTrue(waitForLayout { output.value as? String == "一一" })
        keepKeyboardEvidence("extension-inline-options-use-existing-delegate", output: output)
        openKeyboardSettings(expandPhonetic: false)
        setSettingsGroup("tables", prefix: "keyboard-settings", expanded: true, in: scroll)
        setInlineTableSwitch("cangjie", "realtime", prefix: "keyboard-settings", enabled: true, in: scroll)
        revealSetting(method, in: scroll)
        method.buttons["好打注音"].tap()
        closeKeyboardSettings()
    }

    private func assertLayoutOptionsFollowCandidateColor(prefix: String, color: XCUIElement,
                                                         scroll: XCUIElement) {
        setSettingsGroup("appearance", prefix: prefix == "keyboard." ? "keyboard-settings" : "app-settings", expanded: true, in: scroll)
        revealSetting(color, in: scroll)
        // Segmented controls are stable AX elements; do not enumerate transient
        // scroll indicators or compare the clipped frames of offscreen rows.
        let identifiers = scroll.descendants(matching: .segmentedControl)
            .allElementsBoundByIndex.map(\.identifier)
        let expected = [color.identifier] + [
            "layout-profile", "keycap-area", "key-font-size", "delete-position"
        ].map { prefix + $0 }
        guard let colorIndex = identifiers.firstIndex(of: color.identifier) else {
            XCTFail("設定頁找不到候選字底色")
            return
        }
        XCTAssertEqual(Array(identifiers.dropFirst(colorIndex).prefix(expected.count)), expected,
                       "四個獨立外觀設定須緊接候選字底色，且順序一致")
    }

    private func assertFontSizeChoices(prefix: String, scroll: XCUIElement) {
        setSettingsGroup("appearance", prefix: prefix == "keyboard." ? "keyboard-settings" : "app-settings", expanded: true, in: scroll)
        let control = app.segmentedControls[prefix + "key-font-size"]
        revealSetting(control, in: scroll)
        XCTAssertEqual(control.buttons.count, KeyboardKeyFontSize.allCases.count)
        for font in KeyboardKeyFontSize.allCases {
            XCTAssertTrue(control.buttons[font.displayName].exists, "找不到字體選項：\(font.displayName)")
        }
    }

    private func selectAppearanceOptions(prefix: String, scroll: XCUIElement,
                                         layout: KeyboardLayoutProfile? = nil,
                                         spacing: KeyboardKeycapArea? = nil,
                                         fontSize: KeyboardKeyFontSize? = nil,
                                         deletePosition: KeyboardDeleteShiftPosition? = nil) {
        setSettingsGroup("appearance", prefix: prefix == "keyboard." ? "keyboard-settings" : "app-settings", expanded: true, in: scroll)
        let selections: [(String, String?)] = [
            ("layout-profile", layout?.displayName),
            ("keycap-area", spacing?.displayName),
            ("key-font-size", fontSize?.displayName),
            ("delete-position", deletePosition?.displayName)
        ]
        for (name, title) in selections {
            guard let title else { continue }
            let control = app.segmentedControls[prefix + name]
            revealSetting(control, in: scroll)
            let option = control.buttons[title]
            XCTAssertTrue(option.exists, "找不到外觀選項：\(title)")
            if !option.isSelected { option.tap() }
            XCTAssertTrue(option.isSelected, title)
        }
    }

    private func assertAppearanceOptions(prefix: String, layout: KeyboardLayoutProfile,
                                         spacing: KeyboardKeycapArea, fontSize: KeyboardKeyFontSize,
                                         deletePosition: KeyboardDeleteShiftPosition) {
        let expected = [
            ("layout-profile", layout.displayName),
            ("keycap-area", spacing.displayName),
            ("key-font-size", fontSize.displayName),
            ("delete-position", deletePosition.displayName)
        ]
        for (name, title) in expected {
            XCTAssertTrue(app.segmentedControls[prefix + name].buttons[title].isSelected,
                          "外觀選項未獨立保留：\(name)=\(title)")
        }
    }

    private func selectLayoutOptions(layout: KeyboardLayoutProfile? = nil,
                                      spacing: KeyboardKeycapArea? = nil,
                                      fontSize: KeyboardKeyFontSize? = nil,
                                      deletePosition: KeyboardDeleteShiftPosition? = nil) {
        openKeyboardSettings()
        selectAppearanceOptions(prefix: "keyboard.", scroll: app.scrollViews["keyboard-settings.scroll"],
                                layout: layout, spacing: spacing, fontSize: fontSize,
                                deletePosition: deletePosition)
        closeKeyboardSettings()
    }

    private func openKeyboardSettings(expandPhonetic: Bool = true) {
        app.buttons["SETTINGS"].tap()
        let scroll = app.scrollViews["keyboard-settings.scroll"]
        XCTAssertTrue(scroll.waitForExistence(timeout: 3))
        if expandPhonetic {
            for name in ["phonetic", "tables", "appearance"] {
                setSettingsGroup(name, prefix: "keyboard-settings", expanded: true, in: scroll)
            }
            revealSetting(app.segmentedControls["bopomofo-composition-mode"], in: scroll)
        }
    }

    private func closeKeyboardSettings() {
        let close = app.windows.containing(.scrollView, identifier: "keyboard-settings.scroll")
            .firstMatch.buttons["完成"]
        XCTAssertTrue(close.waitForExistence(timeout: 3))
        close.tap()
        XCTAssertTrue(app.buttons["SETTINGS"].waitForExistence(timeout: 3))
    }

    private func selectKeyboardPlane(_ plane: KeyboardLayoutProfile.Plane) throws {
        if plane == .numberSymbols {
            try selectKeyboardPlane(.english)
            app.buttons[KeyboardLayout.openNumberSymbols].tap()
            XCTAssertTrue(waitForLayout { self.app.buttons["1"].exists && self.app.buttons["+"].exists })
            return
        }
        let mode: KeyboardInput.InputMode
        switch plane {
        case .bopomofo:
            try selectCompositionMode(ChineseInputMethod.smart.displayName)
            mode = .bopomofo
        case .cangjie:
            try selectCompositionMode(ChineseInputMethod.cangjie.displayName)
            mode = .bopomofo
        case .simplex:
            try selectCompositionMode(ChineseInputMethod.simplex.displayName)
            mode = .bopomofo
        case .english: mode = .english
        case .numberSymbols: mode = .number
        }
        for _ in 0...KeyboardInput.InputMode.allCases.count {
            let q = app.buttons["q"]
            let matches: Bool
            switch mode {
            case .bopomofo: matches = q.exists && q.label != "q"
            case .english: matches = q.exists && q.label.lowercased() == "q"
            case .number: matches = app.buttons["!"].exists && app.buttons["+"].exists
            }
            if matches { return }
            app.buttons["MODE"].tap()
        }
        XCTFail("無法切換到擺法：\(plane)")
    }

    private func profileKeyBounds(_ profile: KeyboardLayoutProfile,
                                  orientation: KeyboardLayoutProfile.Orientation,
                                  plane: KeyboardLayoutProfile.Plane) -> CGRect {
        let representatives = profile.rows(orientation: orientation, plane: plane, shifted: false)
            .compactMap(\.first)
        return Set(representatives + ["MODE", "SPACE", "BACKSPACE", "ENTER"])
            .reduce(CGRect.null) { $0.union(app.buttons[$1].frame) }
    }

    private func revealSetting(_ element: XCUIElement, in scroll: XCUIElement) {
        XCTAssertTrue(element.waitForExistence(timeout: 3), element.debugDescription)
        XCTAssertTrue(scroll.exists)
        for _ in 0..<20 {
            if element.isHittable { return }
            let velocity = XCUIGestureVelocity(rawValue: 100)
            if element.frame.midY < scroll.frame.midY {
                scroll.swipeDown(velocity: velocity)
            } else {
                scroll.swipeUp(velocity: velocity)
            }
        }
        XCTAssertTrue(element.isHittable, element.debugDescription)
    }

    private func keepKeyboardEvidence(_ name: String, output: XCUIElement) {
        let text = XCTAttachment(string: output.value as? String ?? "")
        text.name = name
        text.lifetime = .keepAlways
        add(text)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = name
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }

    private func assertProfileKeysReachable(_ profile: KeyboardLayoutProfile,
                                            orientation: KeyboardLayoutProfile.Orientation = .portrait,
                                            plane: KeyboardLayoutProfile.Plane = .bopomofo) {
        let rows = profile.rows(orientation: orientation, plane: plane, shifted: false)
        let firstRow = rows.first ?? []
        let anchors = [firstRow.first, firstRow.last].compactMap { $0 } + ["ENTER"]
        let framesStable = waitForStableKeyboardFrames(identifiers: anchors)
        if !framesStable {
            var evidence = ["app.frame=\(app.frame)"]
            for identifier in Set(anchors).sorted() {
                let key = app.buttons[identifier]
                let exists = key.exists
                let frame = exists ? String(describing: key.frame) : "unavailable"
                evidence.append("\(identifier): exists=\(exists), frame=\(frame)")
            }
            for identifier in ["app.geometry", "extension.geometry"] {
                let probe = app.staticTexts[identifier]
                if probe.exists {
                    evidence.append("\(identifier)=\(probe.value ?? "nil")")
                }
            }
            let attachment = XCTAttachment(string: evidence.joined(separator: "\n"))
            attachment.name = "Keyboard geometry did not stabilize - \(profile.id)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        XCTAssertTrue(framesStable,
                      "鍵盤按鍵幾何尚未穩定：\(profile.displayName)")
        let representatives = rows.compactMap { $0.first }
        // These four actions are input affordances, not a fixed visual grid.
        for identifier in Set(representatives + ["MODE", "SPACE", "BACKSPACE", "ENTER"]).sorted() {
            XCTAssertTrue(app.buttons[identifier].exists, "方向切換後找不到按鍵：\(identifier)")
            XCTAssertTrue(app.buttons[identifier].isHittable, "方向切換後按鍵不可點：\(identifier)")
        }
    }

    private func waitForStableKeyboardFrames(identifiers: [String]) -> Bool {
        var previousFrames: [CGRect]?
        return waitForLayout(timeout: 5) {
            let appFrame = self.app.frame
            var frames = [appFrame]
            // Across windows/displays, App AX and keyboard frames may use different
            // coordinate spaces, so the App frame cannot establish containment.
            for identifier in Set(identifiers).sorted() {
                let key = self.app.buttons[identifier]
                guard key.exists else {
                    previousFrames = nil
                    return false
                }
                let frame = key.frame
                guard [frame.minX, frame.minY, frame.width, frame.height].allSatisfy(\.isFinite),
                      !frame.isEmpty else {
                    previousFrames = nil
                    return false
                }
                frames.append(frame)
            }
            // The App can finish rotating before the keyboard's AX coordinates do.
            // Require two valid, stable snapshots before hit testing.
            let stable = previousFrames.map { previous in
                zip(previous, frames).allSatisfy { old, new in
                    abs(old.minX - new.minX) <= 1 && abs(old.minY - new.minY) <= 1
                        && abs(old.width - new.width) <= 1 && abs(old.height - new.height) <= 1
                }
            } ?? false
            previousFrames = frames
            return stable
        }
    }

    private func openAppPhraseCollections() {
        homeButton("open-phrase-collections").tap()
        XCTAssertTrue(app.navigationBars["關聯詞詞庫"].waitForExistence(timeout: 3))
    }

    private func selectOnlyAppPhraseCollection(_ identifier: String?) {
        app = XCUIApplication()
        app.launch()
        openAppPhraseCollections()

        let table = app.tables.firstMatch
        let disableAll = table.cells["app-settings.phrases.none"]
        XCTAssertTrue(disableAll.waitForExistence(timeout: 3))
        disableAll.tap()
        if let identifier {
            let collection = table.cells["app-settings.phrases." + identifier]
            for _ in 0..<12 {
                if collection.isHittable { break }
                table.swipeUp(velocity: .slow)
            }
            XCTAssertTrue(collection.isHittable, "關聯詞庫不可操作：\(identifier)")
            collection.tap()
        }
        app.buttons["app-settings.phrases.done"].tap()
    }

    private func selectCompositionMode(_ label: String) throws {
        openKeyboardSettings()
        let control = app.segmentedControls["bopomofo-composition-mode"]
        XCTAssertTrue(control.waitForExistence(timeout: 2), "找不到注音模式設定")
        let option = control.buttons[label]
        XCTAssertTrue(option.exists, "找不到注音模式：\(label)")
        if option.value as? String != "1" { option.tap() }
        app.windows.containing(.scrollView, identifier: "keyboard-settings.scroll")
            .firstMatch.buttons["完成"].tap()
        XCTAssertTrue(app.buttons["SETTINGS"].waitForExistence(timeout: 2))
    }

    private func assertAppRotation(_ orientation: UIDeviceOrientation, relativeToPortrait portrait: CGRect) {
        // The full-screen test App must actually adopt the requested axis. Compare
        // to its own portrait frame; do not assume every display is taller than wide.
        let expected = orientation.isLandscape
            ? CGSize(width: portrait.height, height: portrait.width) : portrait.size
        XCTAssertTrue(waitForLayout(timeout: 5) {
            let frame = self.app.frame
            return abs(frame.width - expected.width) <= 1 && abs(frame.height - expected.height) <= 1
        }, "輸入測試頁面未完成方向切換：\(app.frame)，預期 \(expected)")
    }

    private func currentPoseOrientation() throws -> KeyboardLayoutProfile.Orientation {
        let probe = app.staticTexts["app.geometry"]
        var result: KeyboardLayoutProfile.Orientation?
        XCTAssertTrue(waitForLayout(timeout: 5) {
            guard probe.exists, let value = probe.value as? String,
                  let data = value.data(using: .utf8),
                  let snapshot = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let raw = snapshot["interfaceOrientation"] as? Int,
                  let orientation = UIInterfaceOrientation(rawValue: raw), orientation != .unknown
            else { return false }
            result = orientation.isLandscape ? .landscape : .portrait
            return true
        }, "目前姿態診斷需要 Debug Simulator 的有效 app.geometry 探針")
        return try XCTUnwrap(result)
    }

    private func attachSimulatorGeometry(name: String) {
        for scope in ["app", "extension"] {
            let diagnostic = app.staticTexts["\(scope).geometry"]
            if diagnostic.exists, let value = diagnostic.value as? String {
                let evidence = XCTAttachment(string: value)
                evidence.name = "\(scope)-\(name).json"
                evidence.lifetime = .keepAlways
                add(evidence)
            }
        }
    }

    private func assertFrame(_ frame: CGRect, equals expected: CGRect, message: String) {
        XCTAssertEqual(frame.minX, expected.minX, accuracy: 1, message)
        XCTAssertEqual(frame.minY, expected.minY, accuracy: 1, message)
        XCTAssertEqual(frame.width, expected.width, accuracy: 1, message)
        XCTAssertEqual(frame.height, expected.height, accuracy: 1, message)
    }

    private func waitForLayout(
        timeout: TimeInterval = 3, condition: () -> Bool
    ) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if condition() { return true }
            Thread.sleep(forTimeInterval: 0.05)
        }
        return condition()
    }

    private func tapInputField(_ input: XCUIElement) {
        // A centered sheet puts the text field's midpoint on Duo's reserved
        // fold. Its right quarter remains in the active display region.
        input.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.5)).tap()
        // Older Simulator hosts can focus an empty field before showing its
        // keyboard. Re-tap only that empty field; preserve existing text/caret.
        let value = input.value as? String ?? ""
        let empty = value.isEmpty || input.placeholderValue.map { value == $0 } == true
        if empty && !waitForLayout(timeout: 2, condition: {
            let status = app.buttons["SETTINGS"]
            let keyboard = app.keyboards.firstMatch
            return (status.exists && status.frame.intersects(app.frame))
                || (keyboard.exists && keyboard.frame.intersects(app.frame))
        }), input.exists, input.isHittable {
            input.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.5)).tap()
        }
    }

    /// Chinese is already mirrored to the real host; do not add the keyboard tail twice.
    private func visibleSmartOutput(_ output: XCUIElement) -> String? {
        guard let value = output.value as? String else { return nil }
        return value == output.placeholderValue ? "" : value
    }

    private func field(_ identifier: String) -> XCUIElement {
        app.descendants(matching: .any)["field.\(identifier)"]
    }

    private var keyboardActivationFailureMessage: String {
        "找不到琦琦鍵盤。請先在此 Simulator 的「設定 → 一般 → 鍵盤 → 鍵盤 → 加入新的鍵盤」加入琦琦輸入法；自動測試不得把鍵盤項目標成 skip。"
    }

    /// Switches among keyboards already enabled for this Simulator. iOS intentionally
    /// does not expose a supported API for silently granting a third-party keyboard,
    /// so the one-time Settings opt-in remains an explicit test precondition.
    private func selectKeyKeyKeyboard() -> Bool {
        // Smart mode hides the empty candidate/status row. The settings key
        // identifies the extension in either composition mode and layout.
        let status = app.buttons["SETTINGS"]
        if status.exists { return true }
        // XCTest can leave iPad's hardware-keyboard assistant visible while the
        // software keyboard is collapsed. Use its normal Show Keyboard action;
        // this neither grants a keyboard nor changes Simulator preferences.
        if !app.keyboards.firstMatch.exists {
            let assistant = app.otherElements["SystemInputAssistantView"]
            let keyboard = assistant.buttons.matching(NSPredicate(
                format: "label == '鍵盤' OR label == 'Keyboard'"
            )).firstMatch
            if assistant.exists && keyboard.exists && keyboard.isHittable {
                keyboard.tap()
                let show = app.buttons.matching(NSPredicate(
                    format: "label == '顯示鍵盤' OR label == 'Show Keyboard'"
                )).firstMatch
                if show.waitForExistence(timeout: 3) && show.isHittable { show.tap() }
            }
        }
        dismissSystemKeyboardTip()
        if status.waitForExistence(timeout: 8) { return true }

        if let globe = nextKeyboardButton(), globe.identifier != KeyboardLayout.inputModeSwitchKey {
            let nextName = globe.value as? String ?? ""
            if nextName.contains("琦琦輸入法") || nextName.localizedCaseInsensitiveContains("KeyKey") {
                // Native keyboards can name the next input method without exposing a picker.
                if status.exists { return true }
                globe.tap()
                dismissSystemKeyboardTip()
                if status.waitForExistence(timeout: 5) { return true }
            } else {
                globe.press(forDuration: 1)
                let predicate = NSPredicate(
                    format: "label BEGINSWITH '琦琦輸入法' OR label CONTAINS 'KeyKey'"
                )
                let matches = app.descendants(matching: .any).matching(predicate)
                let row = matches.allElementsBoundByIndex.last {
                    $0.isHittable && !$0.frame.isEmpty
                }
                if let row {
                    // Filter out the covered setup screen's same-name title, then
                    // tap the actual system menu row. Tapping the application to
                    // dismiss this menu can activate its Keyboard Settings item.
                    row.tap()
                    dismissSystemKeyboardTip()
                    if status.waitForExistence(timeout: 5) { return true }
                } else {
                    let menu = XCTAttachment(string: app.debugDescription)
                    menu.name = "Keyboard menu has no hittable KeyKey row"
                    menu.lifetime = .keepAlways
                    add(menu)
                    app.tap()
                }
            }
        }
        let capture = XCTAttachment(string: app.debugDescription)
        capture.name = "Keyboard activation failure hierarchy"
        capture.lifetime = .keepAlways
        add(capture)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Keyboard activation failure"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        return false
    }

    private func dismissSystemKeyboardTip() {
        // iOS can present its first-use keyboard-switching tutorial after
        // cycling keyboards. It covers the globe until Continue is tapped.
        for title in ["Continue", "繼續"] {
            let button = app.buttons[title]
            if button.exists && button.isHittable { button.tap() }
        }
    }

    private func nextKeyboardButton() -> XCUIElement? {
        let knownLabels = [
            "Next keyboard", "下一個鍵盤", "切換鍵盤", "地球鍵"
        ]
        for label in knownLabels {
            let button = app.buttons[label]
            if button.exists && button.isHittable { return button }
        }

        let matchingButton = app.buttons.matching(NSPredicate(
            format: "label CONTAINS[c] 'keyboard' OR label CONTAINS '鍵盤' OR label CONTAINS '地球'"
        )).firstMatch
        return matchingButton.exists && matchingButton.isHittable ? matchingButton : nil
    }

    private func openKeyboardList(in settings: XCUIApplication) -> Bool {
        // Settings remembers its last page. Walk back until General is visible,
        // while retaining iPad's persistent sidebar behavior.
        for _ in 0..<8 {
            if settingRow(named: ["一般", "General"], in: settings).exists { break }
            let back = settings.navigationBars.buttons.element(boundBy: 0)
            guard back.exists && back.isHittable else { break }
            back.tap()
        }

        guard tapSettingRow(named: ["一般", "General"], in: settings) else { return false }
        let keyboardSetting = settings.staticTexts.matching(identifier: "Keyboard").firstMatch
        if keyboardSetting.waitForExistence(timeout: 2), keyboardSetting.frame.width > 0 {
            keyboardSetting.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        } else if !tapSettingRow(named: ["鍵盤", "Keyboard"], in: settings) {
            return false
        }
        let keyboards = settings.cells["KEYBOARDS"]
        if keyboards.waitForExistence(timeout: 3) {
            keyboards.tap()
            return true
        }
        return tapSettingRow(named: ["鍵盤", "Keyboards"], in: settings)
    }

    @discardableResult
    private func tapSettingRow(named names: [String], in settings: XCUIApplication) -> Bool {
        for _ in 0..<12 {
            let row = settingRow(named: names, in: settings)
            if row.exists && row.isHittable {
                row.tap()
                return true
            }
            // A root-app swipe starts in the fold region on a half-open
            // Duo. Scroll the relevant Settings pane instead.
            let scrolls = settings.scrollViews.allElementsBoundByIndex
                + settings.tables.allElementsBoundByIndex
                + settings.collectionViews.allElementsBoundByIndex
            let visible = scrolls.filter {
                $0.isHittable && $0.frame.width > 100 && $0.frame.height > 100
            }
            let sidebar = names.contains("一般") || names.contains("General")
            let pane = sidebar
                ? visible.min { $0.frame.midX < $1.frame.midX }
                : visible.max { $0.frame.midX < $1.frame.midX }
            let scrollTarget = pane ?? settings
            if row.exists && row.frame.minY < 180 {
                scrollTarget.swipeDown()
            } else {
                scrollTarget.swipeUp()
            }
        }
        return false
    }

    private func settingRow(named names: [String], in settings: XCUIApplication) -> XCUIElement {
        let predicate = NSCompoundPredicate(orPredicateWithSubpredicates: names.map {
            NSPredicate(format: "label == %@ OR label BEGINSWITH %@", $0, "\($0),")
        })
        let exactCell = settings.cells.matching(predicate).firstMatch
        if exactCell.exists { return exactCell }

        for name in names {
            let text = settings.staticTexts.matching(identifier: name).firstMatch
            if text.exists { return text }
        }
        return exactCell
    }

    private func revealControl(_ element: XCUIElement) -> Bool {
        let scroll = app.tables["acknowledgements.components"].exists
            ? app.tables["acknowledgements.components"] : app.scrollViews.firstMatch
        guard scroll.exists else { return element.isHittable }
        for _ in 0..<20 {
            if element.isHittable { return true }
            let above = element.frame.midY < scroll.frame.midY
            let from = scroll.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: above ? 0.4 : 0.6))
            let to = scroll.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: above ? 0.6 : 0.4))
            from.press(forDuration: 0.05, thenDragTo: to)
        }
        return element.isHittable
    }

    @discardableResult
    private func revealField(_ identifier: String) -> Bool {
        let element = field(identifier)
        for _ in 0..<10 {
            if element.exists && element.isHittable { return true }
            app.swipeUp()
        }
        return element.exists
    }
}
