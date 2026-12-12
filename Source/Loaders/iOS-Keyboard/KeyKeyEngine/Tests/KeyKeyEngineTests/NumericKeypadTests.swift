import Foundation
import Testing
@testable import KeyKeyEngine

struct NumericKeypadTests {
    @Test func pagingUsesLegacyEngineShiftWithoutChangingItsRenderingState() {
        var state = NumericKeypadState()
        state.configure(enabled: true, computer: true)
        var shifted = true // Preserve the engine's existing state until opening traditional page one.
        #expect(state.showsKeypad(mode: .number))
        if state.cycle(shifted: shifted) { shifted.toggle() }
        #expect(!shifted && !state.showsKeypad(mode: .number))
        if state.cycle(shifted: shifted) { shifted.toggle() }
        #expect(shifted && !state.showsKeypad(mode: .number))
        if state.cycle(shifted: shifted) { shifted.toggle() }
        #expect(shifted && state.showsKeypad(mode: .number))
        state.synchronize(mode: .english)
        state.configure(enabled: false, computer: true)
        #expect(!state.showsKeypad(mode: .number))
    }

    @Test func fourInputRowsKeepDoubleWidthDigitsAndTheOriginalSystemKeyHole() throws {
        for width in [320.0, 430, 844] { for height in [160.0, 330] { for computer in [false,true] { for shifted in [false,true] {
            let systemLeft = width * 0.88
            let keys = NumericKeypad.keys(width: width, height: height, spacing: 3,
                computer: computer, shifted: shifted, systemKeyLeft: systemLeft)
            #expect(keys.count == 27)
            let narrow = keys[0].frame.width
            for key in keys where "0123456789/*-.=+".contains(key.action) {
                #expect(abs(key.frame.width - 2 * narrow - 3) < 0.001)
            }
            let bottom = computer ? ["0", ".", "="] : [".", "0", "="]
            #expect(Array(keys.suffix(6).dropFirst(2).prefix(3).map(\.action)) == bottom)
            let one = try #require(keys.first { $0.action == "1" })
            let seven = try #require(keys.first { $0.action == "7" })
            #expect(computer ? seven.frame.minY < one.frame.minY : one.frame.minY < seven.frame.minY)
            for (i,key) in keys.enumerated() {
                #expect(key.frame.minX>=0 && key.frame.minY>=0 && key.frame.maxX<=width+0.001 && key.frame.maxY<=height+0.001)
                #expect(!key.frame.intersects(CGRect(x: systemLeft, y: height * 0.8, width: width-systemLeft, height: height * 0.2)))
                for other in keys.dropFirst(i+1) { #expect(!key.frame.intersects(other.frame)) }
            }
            let expected = shifted ? ["&","|","{","}",";","^","\"","'","\\","@","_"]
                : ["(",")","<",">",":","?","~","!","$","#","%"]
            for action in expected { #expect(keys.contains { $0.action == action }) }
            #expect(!keys.contains { ["ENTER","SPACE","SHIFT","BACKSPACE","MODE","SYMBOL","SETTINGS"].contains($0.action) })
        } } } }
    }

    @Test func splitPageKeepsDigitsLeftAndFullWidthPunctuationInTheFirstRightColumn() throws {
        for width in [320.0, 430, 844] { for height in [160.0, 330] { for computer in [false,true] { for shifted in [false,true] {
            let keys = NumericKeypad.splitKeys(width: width, height: height, spacing: 3, computer: computer, shifted: shifted)
            #expect(keys.count == 31)
            let gap = min(80, width * 0.1)
            let leftEdge = (width - gap) / 2
            let rightEdge = (width + gap) / 2
            let narrow = try #require(keys.first { $0.action == "，" })
            for (r, action) in ["，", "。", "、", "？"].enumerated() {
                let key = try #require(keys.first { $0.action == action })
                #expect(abs(key.frame.minX - rightEdge) < 0.001)
                #expect(key.frame.minY == keys[r * 8].frame.minY)
            }
            for key in keys {
                #expect(key.frame.maxX <= leftEdge + 0.001 || key.frame.minX >= rightEdge - 0.001)
                #expect(key.frame.minX >= 0 && key.frame.maxX <= width + 0.001 && key.frame.minY >= 0 && key.frame.maxY <= height + 0.001)
                if "0123456789.=".contains(key.action) {
                    #expect(key.frame.maxX <= leftEdge + 0.001)
                    #expect(abs(key.frame.width - narrow.frame.width * 2 - 3) < 0.001)
                }
                if "/*-+".contains(key.action) {
                    #expect(key.frame.minX >= rightEdge)
                    #expect(abs(key.frame.width - narrow.frame.width * 2 - 3) < 0.001)
                }
            }
            for (index,key) in keys.enumerated() { for other in keys.dropFirst(index+1) {
                #expect(!key.frame.intersects(other.frame))
            } }
            let digits = computer ? ["7","8","9","4","5","6","1","2","3","0",".","="]
                : ["1","2","3","4","5","6","7","8","9",".","0","="]
            #expect(keys.filter { $0.frame.maxX <= leftEdge + 0.001 }.map(\.action) == digits)
            let symbols = shifted ? ["，","&","|","/","\\","。","{","}","*","@","、",";","^","-","_","？","\"","'","+"]
                : ["，","(",")","/","$","。","<",">","*","#","、",":","?","-","%","？","~","!","+"]
            #expect(keys.filter { $0.frame.minX >= rightEdge - 0.001 }.map(\.action) == symbols)
        } } } }
    }

    @Test func numericPreferencesNeverChangeTraditionalLayoutChoices() throws {
        let name="NumericKeypadTests."+UUID().uuidString
        let local=try #require(UserDefaults(suiteName:name))
        let shared=try #require(UserDefaults(suiteName:name+".shared"))
        defer { local.removePersistentDomain(forName:name); shared.removePersistentDomain(forName:name+".shared") }
        let legacy=KeyboardLayoutProfileSettings(defaults:local,sharedDefaults:shared)
        #expect(legacy.profile == .standard)
        legacy.setProfile(.aligned)
        legacy.setKeycapArea(.large)
        legacy.setFontSize(.extraLarge)
        let snapshot=(legacy.profile,legacy.keycapArea,legacy.fontSize,legacy.deleteShiftPosition)
        let keyboard=NumericKeypadSettings(defaults:local,sharedDefaults:shared)
        let app=NumericKeypadSettings(defaults:local,sharedDefaults:shared,writesShared:true)
        #expect(!keyboard.enabled && !keyboard.computer)
        app.setEnabled(true); app.setComputer(true)
        #expect(keyboard.enabled && keyboard.computer)
        app.setEnabled(false)
        #expect(!keyboard.enabled && keyboard.computer)
        app.setComputer(false)
        #expect(!keyboard.enabled && !keyboard.computer)
        #expect(legacy.profile==snapshot.0 && legacy.keycapArea==snapshot.1 && legacy.fontSize==snapshot.2 && legacy.deleteShiftPosition==snapshot.3)
    }
}
