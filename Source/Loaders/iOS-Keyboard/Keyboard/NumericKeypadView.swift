import KeyKeyEngine
import UIKit

/// Only the four numeric input rows. The original keyboard keeps its controls.
final class NumericKeypadView: UIView, UIInputViewAudioFeedback {
    var onKey: ((String) -> Void)?
    var enableInputClicksWhenVisible: Bool { true }
    private var buttons: [(String, KeyboardKeyButton)] = []
    private var keys: [NumericKeypad.Key] = []
    private var clicks = true
    weak var systemKeyButton: UIButton?
    private var computer = true
    private var shifted = false
    private var policy = InputFieldPolicy.default
    private var capArea = KeyboardKeycapArea.small
    private var fontSize = KeyboardKeyFontSize.normal
    private var capInset: CGFloat = 0
    private var pointSize = 18.0
    private var spacing = 3.0
    private var split = false

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        accessibilityIdentifier = "keyboard.numeric-keypad"
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    func configure(computer: Bool, shifted: Bool, policy: InputFieldPolicy, clicks: Bool,
                   capArea: KeyboardKeycapArea, fontSize: KeyboardKeyFontSize,
                   capInset: CGFloat, pointSize: Double, spacing: Double, split: Bool = false) {
        self.computer = computer
        self.shifted = shifted
        self.policy = policy
        self.clicks = clicks
        self.capArea = capArea
        self.fontSize = fontSize
        self.capInset = capInset
        self.pointSize = pointSize
        self.spacing = spacing
        self.split = split
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard let systemKeyButton else { return }
        let systemKeyLeft = systemKeyButton.convert(systemKeyButton.bounds, to: self).minX
        keys = split
            ? NumericKeypad.splitKeys(width: bounds.width, height: bounds.height,
                spacing: spacing, computer: computer, shifted: shifted)
            : NumericKeypad.keys(width: bounds.width, height: bounds.height,
                spacing: spacing, computer: computer, shifted: shifted, systemKeyLeft: systemKeyLeft)
        if buttons.map(\.0) != keys.map(\.action) {
            buttons.forEach { $0.1.removeFromSuperview() }
            buttons = keys.map { key in
                let button = KeyboardKeyButton(type: .system)
                button.usesGlyphLabels = true
                button.glyph.text = key.action
                button.glyph.textColor = Palette.primaryText
                button.hint.isHidden = true
                button.keycap.backgroundColor = split && ["，", "。", "、", "？"].contains(key.action)
                    ? Palette.specialKey : Palette.normalKey
                button.accessibilityIdentifier = key.action
                button.accessibilityLabel = key.action
                button.addTarget(self, action: #selector(tapped(_:)), for: .touchUpInside)
                addSubview(button)
                return (key.action, button)
            }
        }
        for (key, pair) in zip(keys, buttons) {
            let button = pair.1
            button.frame = key.frame
            button.capArea = capArea
            button.capInset = capInset
            button.fontSize = fontSize
            button.sharedPointSize = pointSize
            button.isEnabled = policy.isKeyEnabled(key.action, mode: .number, shifted: shifted)
            button.alpha = button.isEnabled ? 1 : 0.36
            button.setNeedsLayout()
        }
    }
    // The fourth-row system key belongs to the existing view underneath.
    override func point(inside point: CGPoint, with event: UIEvent?) -> Bool {
        keys.contains { $0.frame.contains(point) }
    }
    @objc private func tapped(_ sender: UIButton) {
        guard let key = buttons.first(where: { $0.1 === sender })?.0 else { return }
        if clicks { UIDevice.current.playInputClick() }
        onKey?(key)
    }
    func cancelPresses() { buttons.forEach { $0.1.isHighlighted = false } }
}
