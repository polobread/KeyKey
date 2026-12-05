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
            deleteCount: 4, insertion: "玩呢去海"
        ))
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
