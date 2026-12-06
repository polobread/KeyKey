import Foundation
import Testing
@testable import KeyKeyEngine

struct NumericKeypadTests {
    @Test func optionalPagePreservesTraditionalPagesAndResetsOnModeChanges() {
        var state = NumericKeypadState()
        let handled1 = state.handle("SYMBOL", mode: .number)
        #expect(!handled1)
        state.configure(enabled: true, computer: false)
        #expect(state.showsKeypad(mode: .number))
        for page in [1, 2, 0] {
            let handled2 = state.handle("SYMBOL", mode: .number)
        #expect(handled2)
            #expect(state.page == page)
        }
        let handled3 = state.handle("SYMBOL", mode: .number)
        #expect(handled3)
        let handled4 = state.handle("SHIFT", mode: .number)
        #expect(handled4)
        #expect(state.page == 2)
        let handled5 = state.handle("SHIFT", mode: .number)
        #expect(handled5)
        #expect(state.page == 1)
        let handled6 = state.handle("1", mode: .number)
        #expect(!handled6)
        let handled7 = state.handle("SYMBOL", mode: .bopomofo)
        #expect(!handled7)
        state.synchronize(mode: .english)
        #expect(state.page == 0)
        state.configure(enabled: false, computer: true)
        #expect(!state.showsKeypad(mode: .number))
    }

    @Test func approvedGeometryHasEqualControlsWideZeroAndNoOverlappingKeys() throws {
        for width in [320.0, 430, 844] { for height in [160.0, 330] { for computer in [false, true] {
            let gap = 3.0
            let keys = NumericKeypad.keys(width: width, height: height, spacing: gap, computer: computer)
            let digit = try #require(keys.first { $0.action == "1" })
            for key in keys.prefix(6) {
                #expect(abs(key.frame.width - digit.frame.width) < 0.001)
                #expect(key.frame.height == digit.frame.height)
            }
            let zero = try #require(keys.first { $0.action == "0" })
            #expect(abs(zero.frame.width - (digit.frame.width * 2 + gap)) < 0.001)
            for action in ["+", "ENTER"] {
                let key = try #require(keys.first { $0.action == action })
                #expect(abs(key.frame.height - (digit.frame.height * 2 + gap)) < 0.001)
            }
            let first = try #require(keys.first { $0.action == (computer ? "7" : "1") })
            #expect(first.frame.minY == 0)
            let left = keys.prefix(6).map(\.frame.maxX).max()!
            let operators = keys.dropFirst(9).first!
            #expect(abs(operators.frame.minX - left - digit.frame.width / 2) < 0.001)
            for (index, key) in keys.enumerated() {
                #expect(key.frame.minX >= 0 && key.frame.minY >= 0)
                #expect(key.frame.maxX <= width + 0.001 && key.frame.maxY <= height + 0.001)
                for other in keys.dropFirst(index + 1) { #expect(!key.frame.intersects(other.frame)) }
            }
        } } }
    }

    @Test func settingsKeepAppAndKeyboardChoicesAndRetainInactiveArrangement() throws {
        let name = "NumericKeypadTests." + UUID().uuidString
        let local = try #require(UserDefaults(suiteName: name))
        let shared = try #require(UserDefaults(suiteName: name + ".shared"))
        defer { local.removePersistentDomain(forName: name); shared.removePersistentDomain(forName: name + ".shared") }
        let keyboard = KeyboardLayoutProfileSettings(defaults: local, sharedDefaults: shared)
        let app = KeyboardLayoutProfileSettings(defaults: local, sharedDefaults: shared, writesShared: true)
        #expect(!keyboard.numericKeypadEnabled && keyboard.computerNumericKeypad)
        keyboard.setComputerNumericKeypad(true)
        keyboard.setNumericKeypadEnabled(true)
        keyboard.setNumericKeypadEnabled(false)
        #expect(keyboard.computerNumericKeypad)
        app.setNumericKeypadEnabled(true)
        #expect(keyboard.numericKeypadEnabled)
    }
}
