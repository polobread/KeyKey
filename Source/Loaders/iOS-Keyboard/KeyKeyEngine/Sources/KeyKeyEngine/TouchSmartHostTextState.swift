/// Tracks the editable tail after it has been inserted as ordinary host text.
/// Text evicted from the touch window remains in the document and is no longer
/// part of the range replaced by later candidate changes or Backspace.
public struct TouchSmartHostTextState {
    public struct Edit: Equatable {
        public let deleteCount: Int
        public let insertion: String
        /// Unchanged text after the replacement; keep it in the host.
        public let preservedSuffix: String
        public var preservedSuffixUTF16Count: Int { preservedSuffix.utf16.count }

        public init(deleteCount: Int, insertion: String, preservedSuffix: String = "") {
            self.deleteCount = deleteCount
            self.insertion = insertion
            self.preservedSuffix = preservedSuffix
        }

        public var isEmpty: Bool { deleteCount == 0 && insertion.isEmpty }
    }

    public struct Context: Equatable {
        public let before: String
        public let after: String
        public let selected: String

        public init?(before: String?, after: String?, selected: String?) {
            guard let before else { return nil }
            self.before = String(before.suffix(64))
            // UITextDocumentProxy can return nil for an empty suffix at EOF.
            self.after = String((after ?? "").prefix(64))
            self.selected = selected ?? ""
        }
    }

    /// Unknown host context cannot authorize replacing an already visible tail.
    public func hostChanged(from previous: Context?, to current: Context?) -> Bool {
        guard let current else { return !editableText.isEmpty }
        if editableText.isEmpty { return previous.map { $0 != current } ?? false }
        guard current.selected.isEmpty, current.before.count >= editableText.count else { return true }
        let currentTail = String(current.before.suffix(editableText.count))
        guard Self.sameHostCharacters(currentTail, editableText) else { return true }
        if let previous {
            guard previous.selected == current.selected, previous.after == current.after,
                  previous.before.count >= editableText.count else { return true }
            // Space equivalence applies only inside our already verified tail.
            // A change to the committed prefix is still an external edit.
            return previous.before.dropLast(editableText.count) != current.before.dropLast(editableText.count)
                || !Self.sameHostCharacters(String(previous.before.suffix(editableText.count)), currentTail)
        }
        return false
    }

    public private(set) var editableText = ""

    public init() {}

    public mutating func update(to newText: String, evictedPrefix: String = "") -> Edit {
        let oldText: String
        let desiredText: String
        if !evictedPrefix.isEmpty, editableText.hasPrefix(evictedPrefix) {
            oldText = String(editableText.dropFirst(evictedPrefix.count))
            desiredText = newText
        } else {
            oldText = editableText
            desiredText = evictedPrefix + newText
        }
        let edit = Self.difference(from: oldText, to: desiredText)
        editableText = newText
        return edit
    }

    public mutating func finish(with text: String) -> Edit {
        let edit = Self.difference(from: editableText, to: text)
        editableText = ""
        return edit
    }

    public mutating func cancel() -> Edit {
        finish(with: "")
    }

    public mutating func reset() {
        editableText = ""
    }

    private static func sameHostCharacters(_ first: String, _ second: String) -> Bool {
        first.replacingOccurrences(of: "\u{00A0}", with: " ")
            == second.replacingOccurrences(of: "\u{00A0}", with: " ")
    }

    private static func difference(from oldText: String, to newText: String) -> Edit {
        let shared = zip(oldText, newText).prefix { $0 == $1 }.count
        let oldRemainder = oldText.dropFirst(shared)
        let newRemainder = newText.dropFirst(shared)
        let suffixCount = zip(oldRemainder.reversed(), newRemainder.reversed()).prefix { $0 == $1 }.count
        return Edit(
            deleteCount: oldRemainder.count - suffixCount,
            insertion: String(newRemainder.dropLast(suffixCount)),
            preservedSuffix: String(oldRemainder.suffix(suffixCount))
        )
    }
}
