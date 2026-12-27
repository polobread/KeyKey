import Foundation

/// Presentation state only: paging never submits text or changes the input engine.
public struct NumericKeypadState: Equatable {
    public private(set) var enabled = false
    public private(set) var computer = true
    public private(set) var page = 0
    public init() {}
    public mutating func configure(enabled: Bool, computer: Bool) {
        if self.enabled != enabled || self.computer != computer { page = 0 }
        self.enabled = enabled
        self.computer = computer
    }
    public mutating func synchronize(mode: KeyboardInput.InputMode) {
        if mode != .number { page = 0 }
    }
    public func showsKeypad(mode: KeyboardInput.InputMode) -> Bool {
        enabled && mode == .number && page == 0
    }
    public mutating func startEnglishPages() {
        page = enabled ? 0 : 1
    }

    public mutating func advanceEnglishPages(shifted: Bool) -> Bool {
        if enabled && page == 0 { page = 1 }
        else if !shifted { page = 2 }
        else { page = enabled ? 0 : 1 }
        return shifted != (page == 2)
    }

    /// Returns whether the engine must toggle its existing symbol-page Shift.
    public mutating func cycle(shifted: Bool) -> Bool {
        if page == 0 { page = 1; return shifted }
        if !shifted { page = 2; return true }
        page = 0
        return false
    }
}

/// The new page owns only the four input rows. The existing right system key
/// and bottom function row remain owned by the traditional keyboard.
public enum NumericKeypad {
    public struct Key: Equatable {
        public let action: String
        public let frame: CGRect
    }
    public static func keys(width: Double, height: Double, spacing: Double,
                            computer: Bool, shifted: Bool = false,
                            systemKeyLeft: Double? = nil) -> [Key] {
        let trailing = systemKeyLeft ?? 10 * (width + spacing) / 11
        let cell = (trailing - spacing * 10) / 10
        let row = (height - spacing * 3) / 4
        guard cell > 0, row > 0, trailing < width else { return [] }
        let digits = computer ? [["7", "8", "9"], ["4", "5", "6"], ["1", "2", "3"]]
            : [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"]]
        let left = shifted ? [["&", "|"], ["{", "}"], [";", "^"], ["\"", "'"]]
            : [["(", ")"], ["<", ">"], [":", "?"], ["~", "!"]]
        let right = shifted ? ["\\", "@", "_"] : ["$", "#", "%"]
        var result: [Key] = []
        for r in 0..<4 {
            let actions = left[r] + (r < 3 ? digits[r] : (computer ? ["0", ".", "="] : [".", "0", "="]))
                + [["/", "*", "-", "+"][r]] + (r < 3 ? [right[r]] : [])
            for (c, action) in actions.enumerated() {
                let column = c < 2 ? Double(c) : Double(2 + (c - 2) * 2)
                let columns = (2...5).contains(c) ? 2.0 : 1.0
                let x = column * (cell + spacing)
                let keyWidth = c == 6 ? width - trailing : cell * columns + spacing * (columns - 1)
                result.append(Key(action: action, frame: CGRect(x: x, y: Double(r) * (row + spacing),
                    width: keyWidth, height: row)))
            }
        }
        return result
    }
    /// Six original columns per half; merged pairs form the wide numeric keys.
    public static func splitKeys(width: Double, height: Double, spacing: Double,
                                 computer: Bool, shifted: Bool = false) -> [Key] {
        let slots = KeyboardRowGeometry.frames(width: width, height: height,
            weights: Array(repeating: 1, count: 12), splitIndex: 6, spacing: spacing)
        let row = (height - spacing * 3) / 4
        guard slots.count == 12, row > 0 else { return [] }
        let digits = computer ? [["7", "8", "9"], ["4", "5", "6"], ["1", "2", "3"]]
            : [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"]]
        let symbols = shifted ? [["&", "|"], ["{", "}"], [";", "^"], ["\"", "'"]]
            : [["(", ")"], ["<", ">"], [":", "?"], ["~", "!"]]
        let edge = shifted ? ["\\", "@", "_"] : ["$", "#", "%"]
        let columns = [0, 2, 4, 6, 7, 8, 9, 11]
        var result: [Key] = []
        for r in 0..<4 {
            let actions = (r < 3 ? digits[r] : (computer ? ["0", ".", "="] : [".", "0", "="]))
                + [["，", "。", "、", "？"][r]] + symbols[r]
                + [["/", "*", "-", "+"][r]] + (r < 3 ? [edge[r]] : [])
            for (index, action) in actions.enumerated() {
                let column = columns[index]
                let span = index < 3 || index == 6 ? 2 : 1
                result.append(Key(action: action, frame: CGRect(x: slots[column].minX,
                    y: Double(r) * (row + spacing),
                    width: slots[column + span - 1].maxX - slots[column].minX, height: row)))
            }
        }
        return result
    }

}
