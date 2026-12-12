import Foundation

/// Numeric-page preferences are independent of all traditional layout options.
public final class NumericKeypadSettings {
    private let store: KeyboardPreferenceStore
    public init(defaults: UserDefaults = .standard, sharedDefaults: UserDefaults? = nil, writesShared: Bool = false) {
        store = KeyboardPreferenceStore(defaults: defaults, sharedDefaults: sharedDefaults, writesShared: writesShared)
    }
    public var enabled: Bool { store.object(forKey: "numericKeypadEnabled") as? Bool ?? false }
    public var computer: Bool { store.object(forKey: "computerNumericKeypad") as? Bool ?? false }
    public func setEnabled(_ enabled: Bool) { store.set(enabled, forKey: "numericKeypadEnabled") }
    public func setComputer(_ computer: Bool) { store.set(computer, forKey: "computerNumericKeypad") }
}
