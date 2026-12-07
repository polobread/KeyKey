import KeyKeyEngine
import UIKit

/// A sibling of KeyboardView. It owns every button and never borrows legacy controls.
final class NumericKeypadView: UIView, UIInputViewAudioFeedback {
    var onKey: ((String) -> Void)?
    var enableInputClicksWhenVisible: Bool { true }
    private(set) var globeButton = UIButton(type: .system)
    private var buttons: [(NumericKeypad.Key, UIButton)] = []
    private var signature: String?
    private var computer = true
    private var showGlobe = false
    private var clicks = true
    private var policy = InputFieldPolicy.default
    private var returnPolicy = ReturnKeyPolicy(hint: .default)
    private let repeater = BackspaceRepeater()
    private var deleting = false

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = Palette.background
        accessibilityIdentifier = "keyboard.numeric-keypad"
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    func configure(computer: Bool, showGlobe: Bool, policy: InputFieldPolicy,
                   returnPolicy: ReturnKeyPolicy, clicks: Bool) {
        self.computer = computer
        self.showGlobe = showGlobe
        self.policy = policy
        self.returnPolicy = returnPolicy
        self.clicks = clicks
        let next = "\(computer):\(showGlobe)"
        if signature != next {
            cancelRepeats()
            signature = next
            buttons.forEach { $0.1.removeFromSuperview() }
            buttons = NumericKeypad.keys(width: 750, height: 400, spacing: 3, computer: computer, showGlobe: showGlobe).map { item in
                let button = item.action == KeyboardLayout.inputModeSwitchKey ? globeButton : UIButton(type: .system)
                button.accessibilityIdentifier = item.action
                button.layer.cornerRadius = 5
                button.titleLabel?.adjustsFontSizeToFitWidth = true
                button.titleLabel?.minimumScaleFactor = 0.35
                if item.action == "BACKSPACE" {
                    button.addTarget(self, action: #selector(deleteDown), for: .touchDown)
                    button.addTarget(self, action: #selector(deleteUp), for: .touchUpInside)
                    button.addTarget(self, action: #selector(cancelRepeats), for: [.touchUpOutside, .touchCancel, .touchDragExit])
                } else if item.action != KeyboardLayout.inputModeSwitchKey {
                    button.addTarget(self, action: #selector(tapped(_:)), for: .touchUpInside)
                }
                addSubview(button)
                return (item, button)
            }
        }
        for (item, button) in buttons {
            let key = item.action
            let control = ["BACKSPACE", "SPACE", "SYMBOL", "SETTINGS", "MODE", "HIDE_KEYBOARD", KeyboardLayout.inputModeSwitchKey].contains(key)
            button.backgroundColor = key == "ENTER" ? .systemBlue : control ? Palette.specialKey : Palette.normalKey
            button.setTitleColor(key == "ENTER" ? .white : Palette.primaryText, for: .normal)
            button.tintColor = key == "ENTER" ? .white : Palette.primaryText
            var title = ["BACKSPACE": "刪除", "SPACE": "空白", "SYMBOL": "符", "SETTINGS": "設", "MODE": "ㄅ/英", "HIDE_KEYBOARD": "▼"][key] ?? key
            if key == "ENTER" { title = returnPolicy.title ?? "↵" }
            button.setTitle(key == KeyboardLayout.inputModeSwitchKey ? nil : title, for: .normal)
            if key == KeyboardLayout.inputModeSwitchKey { button.setImage(UIImage(systemName: "globe"), for: .normal) }
            button.accessibilityLabel = key == "ENTER" ? returnPolicy.accessibilityLabel : key == "HIDE_KEYBOARD" ? "收起鍵盤" : key == KeyboardLayout.inputModeSwitchKey ? "下一個鍵盤" : title
            button.isEnabled = policy.isKeyEnabled(key, mode: .number, shifted: false)
            button.alpha = button.isEnabled ? 1 : 0.36
        }
        setNeedsLayout()
    }
    override func layoutSubviews() {
        super.layoutSubviews()
        let area = safeAreaLayoutGuide.layoutFrame.insetBy(dx: 3, dy: 3)
        let keys = NumericKeypad.keys(width: area.width, height: area.height, spacing: 3,
            computer: computer, showGlobe: showGlobe)
        for (item, pair) in zip(keys, buttons) {
            let button = pair.1
            button.frame = item.frame.offsetBy(dx: area.minX, dy: area.minY)
            let single = item.action.count == 1
            button.titleLabel?.font = .systemFont(ofSize: min(single ? 32 : 18, item.frame.height * 0.45))
        }
    }
    @objc private func tapped(_ sender: UIButton) {
        guard let key = buttons.first(where: { $0.1 === sender })?.0.action else { return }
        if clicks { UIDevice.current.playInputClick() }
        onKey?(key)
    }
    @objc private func deleteDown() {
        deleting = true
        if clicks { UIDevice.current.playInputClick() }
        onKey?("BACKSPACE")
        repeater.start { [weak self] in self?.onKey?("BACKSPACE") }
    }
    @objc private func deleteUp() {
        if !deleting { onKey?("BACKSPACE") }
        cancelRepeats()
    }
    @objc func cancelRepeats() { repeater.stop(); deleting = false }
    override func didMoveToWindow() { super.didMoveToWindow(); if window == nil { cancelRepeats() } }
}
