import Testing

@testable import KeyKeyEngine

struct TouchSmartHostTextStateTests {
    @Test("an evicted phrase stays committed while the tail changes")
    func overflowAndBackspace() {
        var state = TouchSmartHostTextState()
        #expect(state.update(to: "請假要去哪裡玩呢去") == .init(
            deleteCount: 0, insertion: "請假要去哪裡玩呢去"
        ))
        #expect(state.update(to: "要去哪裡玩呢去海", evictedPrefix: "請假") == .init(
            deleteCount: 0, insertion: "海"
        ))
        #expect(state.editableText == "要去哪裡玩呢去海")
        #expect(state.update(to: "要去哪裡玩呢去") == .init(
            deleteCount: 1, insertion: ""
        ))
        #expect(state.update(to: "要去哪裡玩呢去海") == .init(
            deleteCount: 0, insertion: "海"
        ))
        #expect(state.finish(with: "要去哪裡玩呢去海").isEmpty)
        #expect(state.editableText.isEmpty)
    }

    @Test("a changed candidate replaces only the editable suffix")
    func candidateChange() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "要去哪裡完呢去海")
        #expect(state.update(to: "要去哪裡玩呢去海") == .init(
            deleteCount: 1, insertion: "玩", preservedSuffix: "呢去海"
        ))
    }

    @Test("changing a word keeps both spaces and the following word in the host")
    func candidateBeforeTwoSpaces() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "座  票價")
        #expect(state.update(to: "作  票價") == .init(
            deleteCount: 1, insertion: "作", preservedSuffix: "  票價"))
        #expect(state.update(to: "座  票價") == .init(
            deleteCount: 1, insertion: "座", preservedSuffix: "  票價"))
        #expect(state.finish(with: "座  票價").isEmpty)
    }

    @Test("space spelling changes are equivalent only within the owned suffix")
    func hostSpaceRepresentation() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "座  票價")
        let normal = TouchSmartHostTextState.Context(before: "高鐵南港 自由座  票價", after: "", selected: nil)
        let nbsp = TouchSmartHostTextState.Context(before: "高鐵南港 自由座 \u{00A0}票價", after: "", selected: nil)
        #expect(!state.hostChanged(from: normal, to: nbsp))
        #expect(state.hostChanged(from: normal, to: .init(before: "高鐵南港 自座  票價", after: "", selected: nil)))
        #expect(state.hostChanged(from: normal, to: .init(before: "高鐵南港 自由座 票價", after: "", selected: nil)))
        #expect(state.hostChanged(from: normal, to: .init(before: "高鐵南港\u{00A0}自由座  票價", after: "", selected: nil)))
    }

    @Test("unchanged Unicode suffix uses whole graphemes and UIKit offsets")
    func unicodeSuffix() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "座𠮷👩‍💻e\u{301}")
        let edit = state.update(to: "作𠮷👩‍💻e\u{301}")
        #expect(edit.deleteCount == 1 && edit.insertion == "作")
        #expect(edit.preservedSuffix == "𠮷👩‍💻e\u{301}")
        #expect(edit.preservedSuffixUTF16Count == 9)
    }

    @Test("the first insertion can bind a fresh verified context without an earlier empty snapshot")
    func firstVerifiedContext() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "高")
        #expect(!state.hostChanged(from: nil, to: .init(before: "前文高", after: "", selected: nil)))
        #expect(state.hostChanged(from: nil, to: nil))
        #expect(state.hostChanged(from: nil, to: .init(before: "前文別", after: "", selected: nil)))
    }

    @Test("prefix and suffix cannot overlap when a candidate changes length")
    func changingLength() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "座座")
        #expect(state.update(to: "座") == .init(deleteCount: 1, insertion: ""))
        state.reset()
        _ = state.update(to: "作 票價")
        #expect(state.update(to: "作品 票價") == .init(
            deleteCount: 0, insertion: "品", preservedSuffix: " 票價"))
    }

    @Test("a document switch forgets the replacement range, not its committed text")
    func reset() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "要去哪裡")
        state.reset()
        #expect(state.update(to: "海") == .init(deleteCount: 0, insertion: "海"))
    }
    @Test("same-value redraws retain ownership; replacement and unknown contexts release it")
    func hostOwnership() {
        var state = TouchSmartHostTextState()
        _ = state.update(to: "你好")
        let original = TouchSmartHostTextState.Context(before: "前文你好", after: "後文", selected: nil)
        #expect(!state.hostChanged(from: original, to: original))
        let eof = TouchSmartHostTextState.Context(before: "你好", after: nil, selected: nil)
        #expect(eof != nil)
        #expect(!state.hostChanged(from: eof, to: eof))
        let replacement = TouchSmartHostTextState.Context(before: "前文天氣", after: "後文", selected: nil)
        #expect(state.hostChanged(from: original, to: replacement))
        #expect(state.hostChanged(from: original, to: nil))
        let moved = TouchSmartHostTextState.Context(before: "前文你", after: "好後文", selected: nil)
        #expect(state.hostChanged(from: original, to: moved))
        state.reset()
        #expect(state.update(to: "你") == .init(deleteCount: 0, insertion: "你"))
    }

}
