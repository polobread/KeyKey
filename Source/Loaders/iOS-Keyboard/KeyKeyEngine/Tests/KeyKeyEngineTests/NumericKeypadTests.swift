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

    @Test func geometryIsIndependentAndPreservesSystemControlsPolicy() throws {
        for width in [320.0, 430, 844] { for height in [160.0, 330] { for computer in [false,true] { for globe in [false,true] {
            let keys = NumericKeypad.keys(width: width,height: height,spacing: 3,computer: computer,showGlobe: globe)
            #expect(keys.contains { $0.action == KeyboardLayout.inputModeSwitchKey } == globe)
            let digit = try #require(keys.first { $0.action == "1" })
            for key in keys.prefix(6) {
                #expect(abs(key.frame.width-digit.frame.width)<0.001)
                #expect(key.frame.height==digit.frame.height)
            }
            let zero = try #require(keys.first { $0.action=="0" })
            #expect(abs(zero.frame.width-digit.frame.width*2-3)<0.001)
            for (i,key) in keys.enumerated() {
                #expect(key.frame.minX>=0 && key.frame.minY>=0 && key.frame.maxX<=width+0.001 && key.frame.maxY<=height+0.001)
                for other in keys.dropFirst(i+1) { #expect(!key.frame.intersects(other.frame)) }
            }
        } } } }
    }

    @Test func numericPreferencesNeverChangeTraditionalLayoutChoices() throws {
        let name="NumericKeypadTests."+UUID().uuidString
        let local=try #require(UserDefaults(suiteName:name))
        let shared=try #require(UserDefaults(suiteName:name+".shared"))
        defer { local.removePersistentDomain(forName:name); shared.removePersistentDomain(forName:name+".shared") }
        let legacy=KeyboardLayoutProfileSettings(defaults:local,sharedDefaults:shared)
        legacy.setProfile(.aligned)
        legacy.setKeycapArea(.large)
        legacy.setFontSize(.extraLarge)
        let snapshot=(legacy.profile,legacy.keycapArea,legacy.fontSize,legacy.deleteShiftPosition)
        let keyboard=NumericKeypadSettings(defaults:local,sharedDefaults:shared)
        let app=NumericKeypadSettings(defaults:local,sharedDefaults:shared,writesShared:true)
        #expect(!keyboard.enabled && keyboard.computer)
        app.setEnabled(true); app.setComputer(false)
        #expect(keyboard.enabled && !keyboard.computer)
        app.setEnabled(false)
        #expect(!keyboard.enabled && !keyboard.computer)
        #expect(legacy.profile==snapshot.0 && legacy.keycapArea==snapshot.1 && legacy.fontSize==snapshot.2 && legacy.deleteShiftPosition==snapshot.3)
    }
}
