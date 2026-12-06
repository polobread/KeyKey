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
    public mutating func handle(_ key: String, mode: KeyboardInput.InputMode) -> Bool {
        guard enabled, mode == .number, key == "SYMBOL" || key == "SHIFT" else { return false }
        page = key == "SYMBOL" ? (page + 1) % 3 : (page == 1 ? 2 : 1)
        return true
    }
}

/// Four equal rows; the left controls and digits share one cell size.
public enum NumericKeypad {
    public struct Key: Equatable {
        public let action: String
        public let frame: CGRect
    }
    public static func keys(width: Double, height: Double, spacing: Double,
                            computer: Bool) -> [Key] {
        guard width > spacing * 5, height > spacing * 3 else { return [] }
        let cell = (width - spacing * 5) / 7.5
        let row = (height - spacing * 3) / 4
        let pitch = cell + spacing
        let right = cell * 2.5 + spacing
        var result: [Key] = []
        func add(_ action: String, x: Double, y: Double, columns: Double = 1, rows: Double = 1) {
            result.append(Key(action: action, frame: CGRect(x: x, y: y,
                width: cell * columns + spacing * (columns - 1),
                height: row * rows + spacing * (rows - 1))))
        }
        for (r, actions) in [["BACKSPACE", "*"], ["SPACE", "#"], ["SYMBOL", "SETTINGS"]].enumerated() {
            for (c, action) in actions.enumerated() { add(action, x: Double(c) * pitch, y: Double(r) * (row + spacing)) }
        }
        let small = (2 * cell - spacing) / 3
        for (c, action) in [KeyboardLayout.inputModeSwitchKey, "MODE", "HIDE_KEYBOARD"].enumerated() {
            result.append(Key(action: action, frame: CGRect(x: Double(c) * (small + spacing),
                y: 3 * (row + spacing), width: small, height: row)))
        }
        for (r, action) in ["=", "/", "*", "-"].enumerated() {
            add(action, x: right, y: Double(r) * (row + spacing))
        }
        let digits = computer ? [["7", "8", "9"], ["4", "5", "6"], ["1", "2", "3"]]
            : [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"]]
        for (r, actions) in digits.enumerated() {
            for (c, action) in actions.enumerated() {
                add(action, x: right + Double(c + 1) * pitch, y: Double(r) * (row + spacing))
            }
        }
        add("0", x: right + pitch, y: 3 * (row + spacing), columns: 2)
        add(".", x: right + pitch * 3, y: 3 * (row + spacing))
        add("+", x: right + pitch * 4, y: 0, rows: 2)
        add("ENTER", x: right + pitch * 4, y: 2 * (row + spacing), rows: 2)
        return result
    }
}
