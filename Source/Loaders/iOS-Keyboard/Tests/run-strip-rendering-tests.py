#!/usr/bin/env python3
"""Run production strips, keycaps, and resized keyboard typography in UIKit.

Requires an explicitly selected, booted iOS Simulator and the pinned Rust
toolchain. No product app, keyboard preference, or Xcode project is changed. Source declarations are read
from the working tree on every run; there is no second renderer implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import platform
import shutil
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[4]
IOS = ROOT / "Source/Loaders/iOS-Keyboard"
BUTTON_SOURCE = IOS / "Keyboard/KeyboardView.swift"
FONT_SOURCE = IOS / "KeyKeyEngine/Sources/KeyKeyEngine/KeyboardLayoutProfile.swift"
C_MODULE = IOS / "KeyKeyEngine/Sources/CGuanyinma/include"
CORE_BUILDER = ROOT / "Source/Guanyinma/tools/build-ios-core.sh"
BUNDLE_ID = "io.github.polobread.keykey.strip-rendering-tests"


def declaration(source: str, marker: str) -> str:
    """Copy one complete production declaration, including its nested bodies."""
    if source.count(marker) != 1:
        raise ValueError(f"Expected one production declaration: {marker}")
    start = source.index(marker)
    opening = source.index("{", start)
    depth = 1
    cursor = opening + 1
    while depth:
        if cursor == len(source):
            raise ValueError(f"Unclosed production declaration: {marker}")
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[start:cursor]


def run(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, text=True, **kwargs)


SWIFT_TESTS = r'''
import QuartzCore

// This extension observes the actual production instance. Retain the native
// UILabel before layout: reading UIButton.titleLabel again can itself update
// its hidden state and conceal this regression from the test.
private extension KeyboardStripButton {
    func retainedLabels() -> [UILabel] { [titleLabel!, primaryLabel, indexLabel] }
}

@MainActor
private final class StripRenderingChecks {
    let container: UIView
    var results = [[String: Any]]()
    init(container: UIView) { self.container = container }

    func inkPixels(_ button: UIView) -> Int {
        let width = max(1, Int(button.bounds.width))
        let height = max(1, Int(button.bounds.height))
        var pixels = [UInt8](repeating: 255, count: width * height * 4)
        return pixels.withUnsafeMutableBytes { bytes in
            let context = CGContext(data: bytes.baseAddress, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: width * 4,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.setFillColor(UIColor.white.cgColor)
            context.fill(CGRect(x: 0, y: 0, width: width, height: height))
            button.layer.render(in: context)
            let data = bytes.bindMemory(to: UInt8.self)
            return stride(from: 0, to: data.count, by: 4).reduce(0) { total, offset in
                total + (min(data[offset], data[offset + 1], data[offset + 2]) < 220 ? 1 : 0)
            }
        }
    }

    func configure(_ button: KeyboardStripButton, text: String,
                   role: String, font: KeyboardKeyFontSize) {
        if role == "candidate" {
            let attributed = text.isEmpty ? nil : NSAttributedString(
                string: text + "\n1", attributes: [.font: UIFont.systemFont(ofSize: 18),
                                                    .foregroundColor: UIColor.black])
            button.setAttributedTitle(attributed, for: .normal)
        } else {
            button.setTitle(text, for: .normal)
        }
        button.configureText(primary: text,
            index: role == "candidate" && !text.isEmpty ? "1" : nil,
            fontSize: font, baseSize: 18, indexSize: 10,
            primaryColor: .black, indexColor: .black)
        button.setNeedsLayout()
        button.layoutIfNeeded()
    }

    func check(_ button: KeyboardStripButton, labels: [UILabel],
               empty: Bool, name: String, failures: inout [String], samples: inout [[String: Any]]) async {
        try? await Task.sleep(nanoseconds: UInt64(RENDER_SETTLE_MS) * 1_000_000)
        let visible = labels.filter { !$0.isHidden && $0.alpha > 0 && !($0.text ?? "").isEmpty }
        let ink = inkPixels(button)
        samples.append(["step": name, "expectedEmpty": empty, "inkPixels": ink,
                        "visibleText": visible.map { $0.text ?? "" }])
        if empty && (!visible.isEmpty || ink != 0) {
            failures.append("\(name): empty cell has visible labels=\(visible.map { $0.text ?? "" }), ink=\(ink)")
        }
        if !empty && (visible.isEmpty || ink == 0) {
            let details = button.subviews.compactMap { $0 as? UILabel }.map { "text=\($0.text ?? "nil"),hidden=\($0.isHidden),alpha=\($0.alpha),frame=\($0.frame)" }
            failures.append("\(name): nonempty cell has no visible text (ink=\(ink), labels=\(details))")
        }
    }

    func scenario(role: String, enabled: Bool, from: KeyboardKeyFontSize,
                  to: KeyboardKeyFontSize) async {
        let button = KeyboardStripButton(type: .system)
        button.frame = CGRect(x: 0, y: 0, width: 100, height: 50)
        button.backgroundColor = .white
        button.setTitleColor(.black, for: .normal)
        button.setTitleColor(.black, for: .disabled)
        button.titleLabel?.font = .systemFont(ofSize: 18)
        button.isEnabled = enabled
        container.addSubview(button)
        let labels = button.retainedLabels()
        var failures = [String]()
        var samples = [[String: Any]]()
        configure(button, text: "ㄛ", role: role, font: from)
        await check(button, labels: labels, empty: false, name: "insert", failures: &failures, samples: &samples)
        configure(button, text: "ㄛ", role: role, font: to)
        await check(button, labels: labels, empty: false, name: "font-switch", failures: &failures, samples: &samples)
        configure(button, text: "", role: role, font: to)
        await check(button, labels: labels, empty: true, name: "clear", failures: &failures, samples: &samples)
        // Re-layout the same empty cell at wide and tall bounds. This tests
        // renderer layout invalidation, not actual device rotation behavior.
        for size in [CGSize(width: 160, height: 32), CGSize(width: 100, height: 50)] {
            button.bounds.size = size
            button.setNeedsLayout()
            button.layoutIfNeeded()
            await check(button, labels: labels, empty: true, name: "empty-relayout", failures: &failures, samples: &samples)
        }
        configure(button, text: "ㄅ", role: role, font: to)
        await check(button, labels: labels, empty: false, name: "reinsert", failures: &failures, samples: &samples)
        configure(button, text: "", role: role, font: to)
        await check(button, labels: labels, empty: true, name: "clear-again", failures: &failures, samples: &samples)
        results.append(["role": role, "enabled": enabled, "fromFont": from.rawValue,
                        "toFont": to.rawValue, "passed": failures.isEmpty, "failures": failures, "samples": samples])
        button.removeFromSuperview()
    }

    func run() async -> [[String: Any]] {
        for role in ["composition", "candidate"] {
            for enabled in [true, false] {
                for font in KeyboardKeyFontSize.allCases {
                    await scenario(role: role, enabled: enabled, from: font, to: font)
                }
                for font in KeyboardKeyFontSize.allCases where font != .normal {
                    await scenario(role: role, enabled: enabled, from: .normal, to: font)
                    await scenario(role: role, enabled: enabled, from: font, to: .normal)
                }
            }
        }
        return results
    }
}

// Use an independent native UILabel as the centering reference. Its font and
// fitting behavior match the actual button label; typographic side bearings
// (particularly ， and 。) need not put the ink at the button's midpoint.
@MainActor
private final class FunctionCenteringChecks {
    let container: UIView
    init(container: UIView) { self.container = container }

    private func inkBounds(_ view: UIView) -> CGRect? {
        let width = max(1, Int(view.bounds.width))
        let height = max(1, Int(view.bounds.height))
        var pixels = [UInt8](repeating: 255, count: width * height * 4)
        return pixels.withUnsafeMutableBytes { bytes in
            let context = CGContext(data: bytes.baseAddress, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: width * 4,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.setFillColor(UIColor.white.cgColor)
            context.fill(CGRect(x: 0, y: 0, width: width, height: height))
            view.layer.render(in: context)
            let data = bytes.bindMemory(to: UInt8.self)
            var left = width, right = -1, top = height, bottom = -1
            for y in 0..<height {
                for x in 0..<width {
                    let offset = (y * width + x) * 4
                    if min(data[offset], data[offset + 1], data[offset + 2]) < 220 {
                        left = min(left, x); right = max(right, x)
                        top = min(top, y); bottom = max(bottom, y)
                    }
                }
            }
            return right < left ? nil : CGRect(x: left, y: top,
                width: right - left + 1, height: bottom - top + 1)
        }
    }

    private func values(_ rect: CGRect?) -> Any {
        guard let rect else { return NSNull() }
        return [rect.minX, rect.minY, rect.width, rect.height]
    }

    func run() async -> [[String: Any]] {
        var results = [[String: Any]]()
        for font in KeyboardKeyFontSize.allCases {
            for width: CGFloat in [44, 176] {
                for caption in ["符", "設", "空白", "，", "。", "ㄅ/英", "英/數", "數/ㄅ"] {
                    let button = KeyboardKeyButton(type: .system)
                    button.frame = CGRect(x: 0, y: 0, width: width, height: 44)
                    button.backgroundColor = .white
                    button.keycap.backgroundColor = .white
                    button.setTitleColor(.black, for: .normal)
                    let title = button.titleLabel!
                    title.font = .systemFont(ofSize: 18)
                    title.adjustsFontSizeToFitWidth = true
                    title.minimumScaleFactor = 0.6
                    button.sharedPointSize = font.keyPointSize(normal: 18, largeFit: 28)
                    button.fontSize = font
                    button.setTitle(caption, for: .normal)
                    container.addSubview(button)
                    button.setNeedsLayout()
                    button.layoutIfNeeded()
                    try? await Task.sleep(nanoseconds: UInt64(RENDER_SETTLE_MS) * 1_000_000)

                    let reference = UIView(frame: button.bounds)
                    reference.backgroundColor = .white
                    let label = UILabel(frame: CGRect(origin: .zero, size: title.bounds.size))
                    label.center = CGPoint(x: reference.bounds.midX, y: reference.bounds.midY)
                    label.font = title.font
                    label.text = caption
                    label.textColor = .black
                    label.textAlignment = .center
                    label.adjustsFontSizeToFitWidth = title.adjustsFontSizeToFitWidth
                    label.minimumScaleFactor = title.minimumScaleFactor
                    label.numberOfLines = title.numberOfLines
                    label.lineBreakMode = title.lineBreakMode
                    label.baselineAdjustment = title.baselineAdjustment
                    reference.addSubview(label)
                    container.addSubview(reference)
                    reference.layoutIfNeeded()
                    label.layer.displayIfNeeded()
                    let actual = inkBounds(button)
                    let expected = inkBounds(reference)
                    var failures = [String]()
                    if caption.contains("/") {
                        let measured = caption.size(withAttributes: [.font: title.font!])
                        if measured.width > title.bounds.width + 0.01 || title.lineBreakMode != .byClipping {
                            failures.append("Mode caption must fit completely without an ellipsis")
                        }
                    }
                    if let actual, let expected {
                        if abs(actual.midX - expected.midX) > 1 || abs(actual.midY - expected.midY) > 1 {
                            failures.append("Caption center differs from native centered UILabel: actual=\(actual), reference=\(expected)")
                        }
                    } else {
                        failures.append("Both production caption and reference must render ink: actual=\(String(describing: actual)), reference=\(String(describing: expected))")
                    }
                    if title.text != caption || title.isHidden || title.alpha <= 0 {
                        failures.append("The production caption must remain visible: text=\(title.text ?? "nil"), hidden=\(title.isHidden), alpha=\(title.alpha)")
                    }
                    results.append(["role": "function-centering", "caption": caption,
                        "font": font.rawValue, "width": width, "titlePointSize": title.font.pointSize,
                        "titleAlignment": title.textAlignment.rawValue,
                        "titleFrame": values(title.frame), "actualInk": values(actual),
                        "referenceInk": values(expected), "passed": failures.isEmpty, "failures": failures])
                    reference.removeFromSuperview()
                    button.removeFromSuperview()
                }
            }
        }
        return results
    }
}

@MainActor
private final class KeyTypographyChecks {
    func run() -> [[String: Any]] {
        var results = [[String: Any]]()
        // Available slots cover narrow phones, wide tablets and short landscape
        // rows; no assumed device-specific pixel cap enters production sizing.
        for width: CGFloat in [23, 31, 44, 76, 110] {
            for height: CGFloat in [22, 36, 52, 76] {
                for inset: CGFloat in [0, 1] {
                    let size = CGSize(width: width, height: height)
                    let endpoints = KeyboardKeyTypography.endpoints(in: size, capInset: inset)
                    let box = KeyboardKeyTypography.box(in: size, capInset: inset)
                    let full = KeyboardKeyTypography.referenceSize(at: endpoints.full)
                    let standard = KeyboardKeyTypography.referenceSize(at: endpoints.normal)
                    let hint = KeyboardKeyTypography.hintSize(at: endpoints.normal)
                    var failures = [String]()
                    if full.width > box.width + 0.01 || full.height > box.height + 0.01 {
                        failures.append("XL radical exceeds its slot")
                    }
                    if min(abs(full.width - box.width), abs(full.height - box.height)) > 0.05 {
                        failures.append("XL must fill one limiting axis of the radical slot")
                    }
                    if standard.width + hint.width + KeyboardKeyTypography.gap > box.width + 0.05
                        || standard.height + hint.height + KeyboardKeyTypography.gap > box.height + 0.05 {
                        failures.append("Normal must reserve the secondary label's space")
                    }
                    let levels = KeyboardKeyFontSize.allCases.map {
                        $0.keyPointSize(normal: endpoints.normal, largeFit: endpoints.full)
                    }
                    for (level, target) in zip(KeyboardKeyFontSize.allCases, levels) {
                        for inline in [false, true] {
                            for caption in ["ㄖ", "ㄅ", "日", "重", "A", "w", "0", "@", "（", "）", "，", "。"] {
                                let button = KeyboardKeyButton(frame: CGRect(origin: .zero, size: size))
                                button.usesGlyphLabels = true
                                button.capInset = inset
                                button.sharedPointSize = target
                                button.fontSize = level
                                button.inlineHints = inline
                                button.glyph.text = caption
                                button.hint.text = "b"
                                button.hint.isHidden = !level.showsKeyHints
                                for area in KeyboardKeycapArea.allCases {
                                    button.capArea = area
                                    button.layoutIfNeeded()
                                    let width = caption.size(withAttributes: [.font: button.glyph.font!]).width
                                    if width > button.glyph.bounds.width + 0.01 {
                                        failures.append("Primary text width exceeds its UILabel: \(caption) \(level) \(width) > \(button.glyph.bounds.width)")
                                    }
                                    if abs(button.glyph.font.pointSize - target) > 0.001 {
                                        failures.append("Primary size changed for \(caption), \(level), \(area)")
                                    }
                                }
                                if level.showsKeyHints && caption == "ㄖ" {
                                    let g = button.glyph.frame, h = button.hint.frame
                                    if inline ? g.midX >= h.midX : g.maxY > h.minY + 0.05 {
                                        failures.append("Secondary label overlaps the radical")
                                    }
                                }
                            }
                        }
                        var spaces = [Double]()
                        for spaceWidth in [width * 2, width * 3] {
                            let button = KeyboardKeyButton(frame: CGRect(x: 0, y: 0, width: spaceWidth, height: height))
                            button.sharedPointSize = target
                            button.setTitle("空白", for: .normal)
                            button.layoutIfNeeded()
                            spaces.append(button.titleLabel!.font.pointSize)
                        }
                        if spaces.contains(where: { abs($0 - target) > 0.001 }) {
                            failures.append("Split space labels must use the same primary size")
                        }
                        let tone = KeyboardKeyButton(frame: CGRect(origin: .zero, size: size))
                        tone.usesGlyphLabels = true
                        tone.glyph.text = "ˇ"
                        tone.glyphScale = 1.8
                        tone.sharedPointSize = target
                        tone.hint.isHidden = true
                        tone.layoutIfNeeded()
                        if abs(tone.glyph.font.pointSize - target * 1.8) > 0.001 {
                            failures.append("Tone's established relative scale changed")
                        }
                    }
                    results.append(["role": "key-typography", "width": width, "height": height,
                        "capInset": inset, "pointSizes": levels,
                        "passed": failures.isEmpty, "failures": failures])
                }
            }
        }
        return results
    }
}

@main
private final class RenderingTestApplication: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let controller = UIViewController()
        controller.view.backgroundColor = .white
        let window = UIWindow(frame: UIScreen.main.bounds)
        window.rootViewController = controller
        window.makeKeyAndVisible()
        self.window = window
        Task { @MainActor in
            let checks = StripRenderingChecks(container: controller.view)
            let stripCases = await checks.run()
            let centeringCases = await FunctionCenteringChecks(container: controller.view).run()
            let typographyCases = KeyTypographyChecks().run()
            let cases = stripCases + centeringCases + typographyCases
            let failed = cases.filter { $0["passed"] as? Bool != true }.count
            let report: [String: Any] = ["runToken": RUN_TOKEN, "cases": cases,
                "caseCount": cases.count, "failedCount": failed, "settleMilliseconds": RENDER_SETTLE_MS,
                "typographyCaseCount": typographyCases.count,
                "stripCaseCount": stripCases.count,
                "stripFailedCount": stripCases.filter { $0["passed"] as? Bool != true }.count,
                "centeringCaseCount": centeringCases.count,
                "centeringFailedCount": centeringCases.filter { $0["passed"] as? Bool != true }.count,
                "systemVersion": UIDevice.current.systemVersion,
                "scope": "Actual production UIKit button rendering; no engine or input-host integration"]
            let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("strip-rendering-report.json")
            do {
                try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
                    .write(to: url, options: .atomic)
                print("STRIP_RENDERING cases=\(cases.count) failed=\(failed)")
                fflush(stdout)
                exit(failed == 0 ? 0 : 1)
            } catch {
                fputs("Could not write rendering report: \(error)\n", stderr)
                exit(2)
            }
        }
        return true
    }
}
'''


def execute(source: Path, output: Path, device: str, core_archive: Path, architecture: str) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    source_bytes = source.read_bytes()
    font_bytes = FONT_SOURCE.read_bytes()
    button_text = source_bytes.decode()
    font_text = font_bytes.decode()
    extracted = [declaration(font_text, "public enum KeyboardKeyFontSize:"),
                 declaration(font_text, "public enum KeyboardKeycapArea:"),
                 "@MainActor\n" + declaration(button_text, "private enum KeyboardKeyTypography {"),
                 "@MainActor\n" + declaration(button_text, "private enum KeyboardTextFitting {"),
                 "@MainActor\n" + declaration(button_text, "private final class KeyboardStripButton:"),
                 "@MainActor\n" + declaration(button_text, "final class KeyboardKeyButton:")]
    token = str(uuid.uuid4())
    generated = "import CGuanyinma\nimport UIKit\n" + "\n\n".join(extracted) + "\nlet RUN_TOKEN = " + json.dumps(token) + "\nlet RENDER_SETTLE_MS = 350\n" + SWIFT_TESTS
    swift = output / "StripRendering.swift"
    swift.write_text(generated)
    app = output / "KeyKeyStripRenderingTests.app"
    app.mkdir(exist_ok=True)
    executable = app / "KeyKeyStripRenderingTests"
    sdk = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path", capture_output=True).stdout.strip()
    with (output / "compile.log").open("w") as log:
        run("xcrun", "--sdk", "iphonesimulator", "swiftc", "-sdk", sdk, "-target", f"{architecture}-apple-ios17.0-simulator",
            "-module-cache-path", str(output / "ModuleCache"), "-parse-as-library",
            "-I", str(C_MODULE), str(swift), str(core_archive), "-lsqlite3", "-liconv",
            "-framework", "UIKit", "-o", str(executable), stdout=log, stderr=subprocess.STDOUT)
    (app / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": BUNDLE_ID, "CFBundleName": "KeyKeyStripRenderingTests",
        "CFBundleExecutable": executable.name, "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
        "MinimumOSVersion": "17.0", "LSRequiresIPhoneOS": True,
        "UILaunchScreen": {}, "UIUserInterfaceStyle": "Light",
        "UISupportedInterfaceOrientations": ["UIInterfaceOrientationPortrait", "UIInterfaceOrientationLandscapeLeft"]
    }))
    run("codesign", "--force", "--sign", "-", str(app), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run("xcrun", "simctl", "install", device, str(app))
    # --console waits for this small application to finish; its exit is not the
    # result oracle because simctl versions differ in forwarding child status.
    with (output / "runtime.log").open("w") as log:
        launched = subprocess.run(["xcrun", "simctl", "launch", "--console", "--terminate-running-process",
                                   device, BUNDLE_ID], text=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)
    container = Path(run("xcrun", "simctl", "get_app_container", device, BUNDLE_ID, "data", capture_output=True).stdout.strip())
    report = json.loads((container / "Documents/strip-rendering-report.json").read_text())
    if report["runToken"] != token:
        raise RuntimeError("Simulator returned a report from an earlier run")
    report.update({"source": str(source), "sourceSHA256": hashlib.sha256(source_bytes).hexdigest(),
                   "fontSourceSHA256": hashlib.sha256(font_bytes).hexdigest(),
                   "generatedSHA256": hashlib.sha256(swift.read_bytes()).hexdigest(),
                   "executableSHA256": hashlib.sha256(executable.read_bytes()).hexdigest(),
                   "runnerSHA256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   "device": device, "sdk": sdk, "simctlExitCode": launched.returncode})
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f"{source.name}: {report['caseCount']} cases, {report['failedCount']} failed ({output / 'report.json'})")
    return report



STATUS_TESTS = r"""
@MainActor
private final class StatusChecks {
    let container: UIView
    init(_ container: UIView) { self.container = container }
    func descendants(_ view: UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
    func visible(_ view: UIView) -> Bool {
        var next: UIView? = view
        while let current = next { if current.isHidden || current.alpha == 0 { return false }; next = current.superview }
        return view.window != nil && !view.bounds.isEmpty
    }
    func run() async -> [[String:Any]] {
        var results = [[String:Any]]()
        let now=Date(timeIntervalSince1970:2_000_000_000)
        for profile in KeyboardLayoutProfile.available {
            for landscape in [false,true] {
                let keyboard=KeyboardView(needsInputModeSwitch:false,layoutProfile:profile)
                let orientation: KeyboardLayoutProfile.Orientation=landscape ? .landscape : .portrait
                let metrics=profile.metrics(compactHeight:landscape,isPad:false,regularWidth:false)
                keyboard.setLayoutOrientation(orientation);keyboard.setMetrics(metrics)
                keyboard.frame=CGRect(x:0,y:50,width:landscape ? 874:430,height:metrics.contentHeight)
                container.addSubview(keyboard)
                var state=KeyboardView.State()
                let scenarios=["cold-english","smart-idle-before30","smart-idle-after30","smart-active","smart-pending","smart-candidates","english-after-smart","uppercase","numbers","smart-idle-paid","traditional","cangjie","simplex"]
                for name in scenarios {
                    state=KeyboardView.State()
                    state.mode = name.contains("english") || name == "uppercase" ? .english : name == "numbers" ? .number : .bopomofo
                    if name == "traditional" { state.chineseInputMethod = .traditional }
                    if name == "cangjie" { state.chineseInputMethod = .cangjie }
                    if name == "simplex" { state.chineseInputMethod = .simplex }
                    state.smartMode=state.mode == .bopomofo && state.chineseInputMethod == .smart
                    state.shifted=name == "uppercase"
                    state.supportPromptVisible=SupporterState.shouldShowSupportPrompt(firstUse:now.addingTimeInterval(-Double(["smart-idle-before30","smart-pending"].contains(name) ? 29:31)*86400),now:now,supporter:name == "smart-idle-paid")
                    if ["smart-active","smart-candidates"].contains(name) { state.reading="你";state.smartCells=["你"];state.smartEditableCount=1 }
                    if name == "smart-pending" { state.pendingSmartReading="ㄑ" }
                    if name == "smart-candidates" { state.candidates=["你","妳"] }
                    keyboard.apply(state,force:true);keyboard.setNeedsLayout();keyboard.layoutIfNeeded()
                    try? await Task.sleep(for:.milliseconds(40))
                    let views=descendants(keyboard)
                    let labels=views.compactMap{$0 as? UILabel}.filter{visible($0)}
                    let keys=views.compactMap{$0 as? KeyboardKeyButton}.filter{$0.usesGlyphLabels && visible($0)}
                    let firstFrame=keys.map{$0.convert($0.bounds,to:keyboard)}.min{$0.minY<$1.minY}!
                    var failures=[String]()
                    let idle=name.contains("idle")
                    let buttons=views.compactMap{$0 as? UIButton}.filter{visible($0)}
                    let modeWords=labels.filter{["標準","注音"].contains($0.text ?? "")}
                    if idle {
                        var cells=[CGRect]()
                        for word in ["標準","注音"] {
                            let wordLabels=modeWords.filter{$0.text==word}
                            if wordLabels.isEmpty { failures.append("Missing mode cell: \(word)") }
                            if let label=wordLabels.first, let cell=buttons.first(where:{
                                $0.accessibilityIdentifier?.hasPrefix("keyboard.smart-cell.") == true && $0.accessibilityLabel == word
                            }) {
                                let bounds=cell.convert(cell.bounds,to:keyboard)
                                cells.append(bounds)
                                if !bounds.insetBy(dx:-1,dy:-1).contains(label.convert(label.bounds,to:keyboard)) { failures.append("Mode text crosses cell") }
                                if cell.isEnabled { failures.append("Mode hint is selectable") }
                                if bounds.maxY > firstFrame.minY+1 { failures.append("Mode cell is below first key row") }
                            } else { failures.append("Mode hint is not in an original cell: \(word)") }
                        }
                        if cells.count == 2 && cells[0].maxX > cells[1].minX+1 { failures.append("Mode cells overlap") }
                    } else if !modeWords.isEmpty { failures.append("Mode hint overlaps input or another mode") }
                    if !state.smartMode {
                        let hint=state.chineseInputMethod.isTable && state.mode == .bopomofo
                            ? state.chineseInputMethod.displayName
                            : KeyboardLayout.statusText(reading:"",mode:state.mode,shifted:state.shifted,temporaryEnglish:false)
                        let hints=labels.filter{($0.text ?? "").contains(hint)}
                        if hints.isEmpty { failures.append("Missing idle/mode status: \(hint)") }
                        for label in hints where label.convert(label.bounds,to:keyboard).maxY > firstFrame.minY+1 { failures.append("Status is below first key row") }
                    }
                    let prompts=labels.filter{["歡迎","付費","支持"].contains($0.text ?? "")}
                    if name == "smart-idle-after30" {
                        for (offset,word) in ["歡迎","付費","支持"].enumerated() {
                            if !prompts.contains(where:{$0.text==word}) { failures.append("Missing prompt: \(word)") }
                            let cellCount=profile.compositionCellCount
                            if !buttons.contains(where:{
                                $0.accessibilityIdentifier == "keyboard.smart-cell.\(cellCount-2+offset)" && $0.accessibilityLabel == word && !$0.isEnabled
                            }) { failures.append("Support prompt is not in its original last-three cell") }
                        }
                        if labels.contains(where:{($0.text ?? "").contains("歡迎付費支持")}) { failures.append("Support prompt moved out of its cells") }
                    } else if !prompts.isEmpty { failures.append("Support prompt overlaps active/early/paid state") }
                    if profile.id == "standard" && !landscape && ["smart-idle-before30","smart-idle-after30"].contains(name) {
                        let image=UIGraphicsImageRenderer(bounds:keyboard.bounds).image{keyboard.layer.render(in:$0.cgContext)}
                        let directory=FileManager.default.urls(for:.documentDirectory,in:.userDomainMask)[0]
                        try? image.pngData()?.write(to:directory.appendingPathComponent(name+".png"))
                    }
                    if name == "smart-pending" && !labels.contains(where:{$0.text=="ㄑ"}) { failures.append("Pending phonetic not visible") }
                    results.append(["profile":profile.id,"landscape":landscape,"scenario":name,"passed":failures.isEmpty,"failures":failures,"visibleText":labels.compactMap(\.text),"firstKeyY":firstFrame.minY])
                }
                keyboard.removeFromSuperview()
            }
        }
        return results
    }
}
@main
private final class StatusApplication: UIResponder, UIApplicationDelegate {
    var window:UIWindow?
    func application(_ application:UIApplication,didFinishLaunchingWithOptions options:[UIApplication.LaunchOptionsKey:Any]?) -> Bool {
        let controller=UIViewController();let window=UIWindow(frame:UIScreen.main.bounds);window.rootViewController=controller;window.makeKeyAndVisible();self.window=window
        Task { @MainActor in
            let cases=await StatusChecks(controller.view).run()
            let count=cases.filter{$0["passed"] as? Bool != true}.count
            let report:[String:Any]=["runToken":RUN_TOKEN,"cases":cases,"caseCount":cases.count,"failedCount":count]
            let directory=FileManager.default.urls(for:.documentDirectory,in:.userDomainMask)[0]
            try! JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys]).write(to:directory.appendingPathComponent("layout-rendering-report.json"))
            exit(count == 0 ? 0:1)
        }
        return true
    }
}

"""

LAYOUT_TESTS = r"""
@MainActor
private final class KeyboardLayoutChecks {
    let container: UIView
    init(container: UIView) { self.container = container }

    func descendants<T: UIView>(_ view: UIView, of type: T.Type) -> [T] {
        view.subviews.flatMap { child in
            ((child as? T).map { [$0] } ?? [])
                + descendants(child, of: type)
        }
    }

    func run() async -> [[String: Any]] {
        var results = [[String: Any]]()
        let profiles: [KeyboardLayoutProfile] = [.standard, .aligned, .alignedSplit]
        // Resize the real production view through phone rotation, tablet
        // rotation, and narrow/wide inner-display transitions. This checks
        // UIKit layout consumption, not an input-host orientation callback.
        let displays: [(String, CGFloat, CGFloat, Bool)] = [
            ("phone", 402, 874, false), ("tablet", 810, 1080, true),
            ("wide-phone", 466, 1050, true)
        ]
        for profile in profiles {
            for font in KeyboardKeyFontSize.allCases {
                for (display, portraitWidth, landscapeWidth, regularHeight) in displays {
                    let keyboard = KeyboardView(needsInputModeSwitch: false,
                        layoutProfile: profile, fontSize: font)
                    var state = KeyboardView.State()
                    state.smartMode = true
                    state.smartCells = ["你", "好"]
                    state.smartEditableCount = 2
                    keyboard.apply(state, force: true)
                    container.addSubview(keyboard)
                    for (index, landscape) in [false, true, false].enumerated() {
                        let orientation: KeyboardLayoutProfile.Orientation = landscape ? .landscape : .portrait
                        let metrics = profile.metrics(compactHeight: landscape && !regularHeight,
                            isPad: display == "tablet", regularWidth: regularHeight)
                        keyboard.setLayoutOrientation(orientation)
                        keyboard.setMetrics(metrics)
                        keyboard.frame = CGRect(x: 0, y: 100,
                            width: landscape ? landscapeWidth : portraitWidth,
                            height: metrics.contentHeight)
                        keyboard.setNeedsLayout()
                        keyboard.layoutIfNeeded()
                        if index == 0 {
                            // Start from a settled keyboard, matching the
                            // already-visible view before a real rotation.
                            keyboard.setNeedsLayout()
                            keyboard.layoutIfNeeded()
                        }
                        try? await Task.sleep(for: .milliseconds(50))
                        for gap in [0.0, 60.0, 0.0] {
                            keyboard.setBottomGap(gap)
                            // Observe native constraint-driven descendant layout,
                            // without explicitly invalidating the outer keyboard.
                            try? await Task.sleep(for: .milliseconds(100))
                        let keys = descendants(keyboard, of: KeyboardKeyButton.self)
                        let reference = keys.first { $0.accessibilityIdentifier == "b" }!
                        let endpoints = KeyboardKeyTypography.endpoints(in: reference.bounds.size,
                            capInset: reference.capInset)
                        let expected = font.keyPointSize(normal: endpoints.normal, largeFit: endpoints.full)
                        let actual = reference.glyph.font.pointSize / reference.glyphScale
                        var failures = [String]()
                        if abs(actual - expected) > 0.01 {
                            failures.append("Final key bounds require \(expected)pt; rendered \(actual)pt")
                        }
                        if reference.bounds.width <= 0 || reference.bounds.height <= 0 {
                            failures.append("Reference key has no final layout")
                        }
                        for button in keys where !button.isHidden {
                            if button.frame.minY < -0.01 || button.frame.maxY > button.superview!.bounds.height + 0.01 {
                                failures.append("Key exceeds its final row: \(button.accessibilityIdentifier ?? "?")")
                            }
                        }
                        results.append(["role": "keyboard-layout-typography", "display": display,
                            "profile": profile.id, "font": String(describing: font), "step": index, "bottomGap": gap,
                            "landscape": landscape, "keyWidth": reference.bounds.width,
                            "keyHeight": reference.bounds.height, "expectedPointSize": expected,
                            "actualPointSize": actual, "passed": failures.isEmpty, "failures": failures])
                        }
                    }
                    let reference = descendants(keyboard, of: KeyboardKeyButton.self)
                        .first { $0.accessibilityIdentifier == "b" }!
                    let originalFrame = keyboard.frame
                    let frozenPointSize = reference.glyph.font.pointSize
                    keyboard.setHeightDragPreview(true)
                    keyboard.setBottomGap(60)
                    keyboard.frame.size.height += 30
                    try? await Task.sleep(for: .milliseconds(100))
                    var hidden = false
                    var ancestor: UIView? = reference
                    while let view = ancestor {
                        hidden = hidden || view.isHidden
                        ancestor = view.superview
                    }
                    var frozenFailures = [String]()
                    if !hidden { frozenFailures.append("Keycaps remained visible during height drag") }
                    if abs(reference.glyph.font.pointSize - frozenPointSize) > 0.01 {
                        frozenFailures.append("Hidden drag preview recalculated key typography")
                    }
                    results.append(["role": "height-drag-typography", "display": display,
                        "profile": profile.id, "font": String(describing: font), "phase": "suspended",
                        "passed": frozenFailures.isEmpty, "failures": frozenFailures])
                    keyboard.setHeightDragPreview(false)
                    keyboard.setBottomGap(0)
                    keyboard.frame = originalFrame
                    try? await Task.sleep(for: .milliseconds(100))
                    let endpoints = KeyboardKeyTypography.endpoints(in: reference.bounds.size,
                        capInset: reference.capInset)
                    let expected = font.keyPointSize(normal: endpoints.normal, largeFit: endpoints.full)
                    let actual = reference.glyph.font.pointSize / reference.glyphScale
                    var resumedFailures = [String]()
                    if abs(actual - expected) > 0.01 {
                        resumedFailures.append("Released preview requires \(expected)pt; rendered \(actual)pt")
                    }
                    if keyboard.subviews.contains(where: \.isHidden) {
                        resumedFailures.append("Keycap subtree stayed hidden after releasing height drag")
                    }
                    results.append(["role": "height-drag-typography", "display": display,
                        "profile": profile.id, "font": String(describing: font), "phase": "resumed",
                        "expectedPointSize": expected, "actualPointSize": actual,
                        "passed": resumedFailures.isEmpty, "failures": resumedFailures])
                    keyboard.removeFromSuperview()
                }
            }
        }
        return results
    }
}

@main
private final class LayoutRenderingApplication: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let controller = UIViewController()
        let window = UIWindow(frame: UIScreen.main.bounds)
        window.rootViewController = controller
        window.makeKeyAndVisible()
        self.window = window
        Task { @MainActor in
            let cases = await KeyboardLayoutChecks(container: controller.view).run()
            let failures = cases.filter { $0["passed"] as? Bool != true }.count
            let report: [String: Any] = ["runToken": RUN_TOKEN, "cases": cases,
                "caseCount": cases.count, "failedCount": failures,
                "systemVersion": UIDevice.current.systemVersion,
                "scope": "Production KeyboardView final UIKit row bounds, UIFont, and suspended height-drag previews; no input-host integration"]
            let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("layout-rendering-report.json")
            do {
                try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
                    .write(to: url, options: .atomic)
                exit(failures == 0 ? 0 : 1)
            } catch { exit(2) }
        }
        return true
    }
}
"""



NUMERIC_TESTS = r"""
@MainActor
private final class NumericDelegate: KeyboardViewDelegate {
    var events = [String]()
    func keyboardView(_ view: KeyboardView, didPress key: String) { events.append(key) }
    func keyboardView(_ view: KeyboardView, didSelectCandidateAt index: Int) {}
    func keyboardView(_ view: KeyboardView, didSelectSmartCellAt index: Int) {}
    func keyboardView(_ view: KeyboardView, didChangePageBy delta: Int) {}
}
private extension KeyboardView {
    func verifyNumeric(container: UIView, computer: Bool, display: String) async -> [[String: Any]] {
        var state = State(); state.mode = .number
        apply(state, force: true); layoutIfNeeded()
        let original = keyViews.flatMap { $0.map(\.button) }
        let controls = functionButtons.map(\.button).filter { $0.superview != nil && !$0.isHidden }
            + [keyViews.last!.last!.button]
        let frames = controls.map { $0.convert($0.bounds, to: self) }
        func pixels(_ button: UIView) -> Data? {
            UIGraphicsImageRenderer(bounds: button.bounds).image { button.layer.render(in: $0.cgContext) }.pngData()
        }
        let caps = controls.map(pixels)
        let delegate = NumericDelegate(); self.delegate = delegate
        var cases = [[String: Any]]()
        for shifted in [false, true] {
            state.shifted = shifted; apply(state)
            setNumericKeypad(true, computer: computer); setNeedsLayout(); layoutIfNeeded()
            try? await Task.sleep(for: .milliseconds(60))
            layoutIfNeeded()
            var errors = [String]()
            for (index, button) in controls.enumerated() {
                if button.isHidden || button.convert(button.bounds, to: self) != frames[index] {
                    errors.append("Original control moved or hidden: \(button.accessibilityIdentifier ?? "")")
                }
                if pixels(button) != caps[index] { errors.append("Original control pixels changed: \(button.accessibilityIdentifier ?? "")") }
            }
            let actual = numericKeypadView.convert(numericKeypadView.bounds, to: keyboardContent)
            let firstRow = keyRows.first!.convert(keyRows.first!.bounds, to: keyboardContent)
            let lastRow = keyRows.last!.convert(keyRows.last!.bounds, to: keyboardContent)
            if abs(actual.minY-firstRow.minY)>0.01 || abs(actual.maxY-lastRow.maxY)>0.01 {
                errors.append("Numeric overlay must stay within the original four rows")
            }
            let modeButton = functionButtons.first { $0.key == "MODE" }!.button
            let modePoint = modeButton.convert(CGPoint(x:modeButton.bounds.midX,y:modeButton.bounds.midY),to:keyboardContent)
            if keyboardContent.hitTest(modePoint,with:nil) !== modeButton {
                errors.append("Numeric overlay intercepted the original mode key")
            }
            let buttons = numericKeypadView.subviews.compactMap { $0 as? KeyboardKeyButton }
            let isSplit = layoutProfile.splitGeometry != nil
            let expectedCount = isSplit ? 31 : 27
            if buttons.count != expectedCount { errors.append("Expected \(expectedCount) numeric keys, got \(buttons.count)") }
            if isSplit {
                let half = (numericKeypadView.bounds.width - min(80, numericKeypadView.bounds.width * 0.1)) / 2
                let right = numericKeypadView.bounds.width - half
                for (row, value) in ["，","。","、","？"].enumerated() {
                    guard let button = buttons.first(where: { $0.accessibilityIdentifier == value }) else {
                        errors.append("Missing full-width punctuation: \(value)"); continue
                    }
                    if button.keycap.backgroundColor != keyViews.last!.last!.button.keycap.backgroundColor {
                        errors.append("Full-width punctuation must use the system-key background")
                    }
                    if abs(button.frame.minX-right)>0.01 { errors.append("Punctuation must be the first right column") }
                    if abs(button.frame.minY-Double(row)*(numericKeypadView.bounds.height+layoutProfile.keySpacing)/4)>0.01 {
                        errors.append("Punctuation must follow the four rows")
                    }
                    delegate.events=[]; button.sendActions(for:.touchUpInside)
                    if delegate.events != [value] { errors.append("Wrong full-width punctuation action") }
                }
                for button in buttons {
                    if button.frame.minX < right-0.01 && button.frame.maxX > half+0.01 { errors.append("Key crosses the original centre gap") }
                    if "0123456789.=".contains(button.accessibilityIdentifier ?? "?") && button.frame.maxX > half+0.01 {
                        errors.append("Numeric input must stay on the left")
                    }
                }
                if numericKeypadView.point(inside:CGPoint(x:numericKeypadView.bounds.midX,y:numericKeypadView.bounds.midY),with:nil) {
                    errors.append("Centre gap must not accept a key")
                }
            }
            let expected = shifted ? ["&","|","{","}",";","^","\"","'","\\","@","_"]
                : ["(",")","<",">",":","?","~","!","$","#","%"]
            for action in expected + ["0","1","7","/","*","-",".","=","+"] {
                guard let button = buttons.first(where: { $0.accessibilityIdentifier == action }) else {
                    errors.append("Missing \(action)"); continue
                }
                delegate.events = []; button.sendActions(for: .touchUpInside)
                if delegate.events != [action] { errors.append("Wrong action: \(action)") }
            }
            let bottomOrder = computer ? ["0",".","="] : [".","0","="]
            let bottomButtons = buttons.filter { bottomOrder.contains($0.accessibilityIdentifier ?? "") }
                .sorted { $0.frame.minX < $1.frame.minX }
            if bottomButtons.map(\.accessibilityIdentifier) != bottomOrder.map(Optional.some) {
                errors.append("Wrong bottom numeric order")
            }
            let digit = buttons.first { $0.accessibilityIdentifier == "1" }!
            let narrow = buttons.first { $0.accessibilityIdentifier == expected[0] }!
            if abs(digit.frame.width - narrow.frame.width * 2 - layoutProfile.keySpacing) > 0.01 {
                errors.append("Digit is not two columns")
            }
            for button in buttons where "0123456789/*-.=+".contains(button.accessibilityIdentifier ?? "?") {
                if abs(button.frame.width-digit.frame.width)>0.01 { errors.append("Unequal wide key") }
                if abs(button.glyph.font.pointSize - keyViews.last!.last!.button.glyph.font.pointSize)>0.01 {
                    errors.append("Numeric key did not retain the original font size")
                }
            }
            let seven = buttons.first { $0.accessibilityIdentifier == "7" }!
            if computer ? seven.frame.minY >= digit.frame.minY : digit.frame.minY >= seven.frame.minY { errors.append("Wrong numeric order") }
            let system = keyViews.last!.last!.button
            let systemRect = system.convert(system.bounds, to: numericKeypadView)
            if numericKeypadView.point(inside: CGPoint(x:systemRect.midX,y:systemRect.midY), with:nil) { errors.append("Numeric view covers original system key") }
            if ["aligned", "aligned-split"].contains(layoutProfile.id) && layoutOrientation == .portrait && deleteShiftPosition == .leftOfEnter {
                let image=UIGraphicsImageRenderer(bounds:bounds).image { layer.render(in:$0.cgContext) }
                let dir=FileManager.default.urls(for:.documentDirectory,in:.userDomainMask)[0]
                let prefix = isSplit ? "split-numeric" : "numeric"
                try? image.pngData()?.write(to:dir.appendingPathComponent("\(prefix)-\(computer ? "computer" : "phone")-\(shifted ? "shift" : "base").png"))
            }
            cases.append(["display":display,"computer":computer,"shifted":shifted,"passed":errors.isEmpty,"failures":errors])
        }
        setNumericKeypad(false, computer:computer); state.shifted=false; apply(state); layoutIfNeeded()
        if original.contains(where: \.isHidden) { cases.append(["display":display,"passed":false,"failures":["Legacy keys stayed hidden"]]) }
        return cases
    }
}
@main
private final class NumericApplication: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application:UIApplication,didFinishLaunchingWithOptions options:[UIApplication.LaunchOptionsKey:Any]?) -> Bool {
        let controller=UIViewController(); let window=UIWindow(frame:UIScreen.main.bounds)
        window.rootViewController=controller; window.makeKeyAndVisible(); self.window=window
        Task { @MainActor in
            var cases=[[String:Any]]()
            for profile in KeyboardLayoutProfile.available {
                for orientation in [KeyboardLayoutProfile.Orientation.portrait,.landscape] {
                    for position in KeyboardDeleteShiftPosition.allCases {
                        for computer in [true,false] {
                            let view=KeyboardView(needsInputModeSwitch:true,layoutProfile:profile,deleteShiftPosition:position)
                            view.frame=CGRect(x:0,y:0,width:orientation == .portrait ? 430 : 844,height:orientation == .portrait ? 330 : 230)
                            controller.view.addSubview(view); view.setLayoutOrientation(orientation)
                            cases += await view.verifyNumeric(container:controller.view,computer:computer,display:"\(profile.id)/\(orientation)/\(position)")
                            view.removeFromSuperview()
                        }
                    }
                }
            }
            let report:[String:Any]=["runToken":RUN_TOKEN,"caseCount":cases.count,"failedCount":cases.filter{$0["passed"] as? Bool != true}.count,"cases":cases]
            let path=FileManager.default.urls(for:.documentDirectory,in:.userDomainMask)[0].appendingPathComponent("layout-rendering-report.json")
            try! JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys]).write(to:path)
            exit(report["failedCount"] as! Int == 0 ? 0 : 1)
        }
        return true
    }
}
"""

def execute_layout(source: Path, output: Path, device: str | None, core_archive: Path,
                   architecture: str, compile_only: bool = False, status_only: bool = False, numeric_only: bool = False) -> dict:
    """Compile the entire production view, not a second layout implementation."""
    output.mkdir(parents=True, exist_ok=True)
    sdk = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path", capture_output=True).stdout.strip()
    target = f"{architecture}-apple-ios17.0-simulator"
    engine_sources = sorted((IOS / "KeyKeyEngine/Sources/KeyKeyEngine").glob("*.swift"))
    engine_object = output / "KeyKeyEngine.o"
    module = output / "KeyKeyEngine.swiftmodule"
    with (output / "engine-compile.log").open("w") as log:
        run("xcrun", "--sdk", "iphonesimulator", "swiftc", "-sdk", sdk, "-target", target,
            "-swift-version", "6", "-module-name", "KeyKeyEngine", "-parse-as-library",
            "-emit-module", "-emit-module-path", str(module), "-emit-object", "-whole-module-optimization",
            "-module-cache-path", str(output / "ModuleCache"), "-I", str(C_MODULE),
            *map(str, engine_sources), "-o", str(engine_object), stdout=log, stderr=subprocess.STDOUT)
    token = str(uuid.uuid4())
    support_sources = [IOS / "Keyboard/Palette.swift", IOS / "Keyboard/EnterGlyph.swift"]
    if "NumericKeypadView" in source.read_text():
        support_sources.append(IOS / "Keyboard/NumericKeypadView.swift")
    swift = output / "KeyboardLayoutRendering.swift"
    swift.write_text(source.read_text() + "\n" + "\n".join(path.read_text() for path in support_sources)
                     + "\nlet RUN_TOKEN = " + json.dumps(token) + "\n" + (NUMERIC_TESTS if numeric_only else STATUS_TESTS if status_only else LAYOUT_TESTS))
    app = output / "KeyKeyLayoutRenderingTests.app"
    app.mkdir(exist_ok=True)
    executable = app / "KeyKeyLayoutRenderingTests"
    with (output / "compile.log").open("w") as log:
        run("xcrun", "--sdk", "iphonesimulator", "swiftc", "-sdk", sdk, "-target", target,
            "-swift-version", "6", "-module-cache-path", str(output / "ModuleCache"), "-parse-as-library",
            "-I", str(output), "-I", str(C_MODULE), str(swift), str(engine_object), str(core_archive),
            "-lsqlite3", "-liconv", "-framework", "UIKit", "-o", str(executable),
            stdout=log, stderr=subprocess.STDOUT)
    identifier = BUNDLE_ID + ".layout"
    (app / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": identifier, "CFBundleName": "KeyKeyLayoutRenderingTests",
        "CFBundleExecutable": executable.name, "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
        "MinimumOSVersion": "17.0", "LSRequiresIPhoneOS": True,
        "UILaunchScreen": {}, "UIUserInterfaceStyle": "Light"
    }))
    run("codesign", "--force", "--sign", "-", str(app), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    metadata = {"source": str(source), "sourceSHA256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "generatedSHA256": hashlib.sha256(swift.read_bytes()).hexdigest(),
        "executableSHA256": hashlib.sha256(executable.read_bytes()).hexdigest(), "sdk": sdk,
        "supportSourceSHA256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in support_sources + engine_sources},
        "runnerSHA256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if compile_only:
        metadata.update({"compiledOnly": True, "scope": "Build evidence only; UIKit runtime not executed"})
        (output / "build-report.json").write_text(json.dumps(metadata, indent=2) + "\n")
        return metadata
    run("xcrun", "simctl", "install", device, str(app))
    with (output / "runtime.log").open("w") as log:
        launched = subprocess.run(["xcrun", "simctl", "launch", "--console", "--terminate-running-process",
            device, identifier], text=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)
    container = Path(run("xcrun", "simctl", "get_app_container", device, identifier, "data", capture_output=True).stdout.strip())
    report = json.loads((container / "Documents/layout-rendering-report.json").read_text())
    if numeric_only:
        for name in ["numeric-computer-base.png", "numeric-computer-shift.png", "numeric-phone-base.png", "numeric-phone-shift.png",
                     "split-numeric-computer-base.png", "split-numeric-computer-shift.png", "split-numeric-phone-base.png", "split-numeric-phone-shift.png"]:
            image = container / "Documents" / name
            if image.exists():
                shutil.copy2(image, output / name)
    if status_only:
        for name in ["smart-idle-before30.png", "smart-idle-after30.png"]:
            image = container / "Documents" / name
            if image.exists():
                shutil.copy2(image, output / name)
    if report["runToken"] != token:
        raise RuntimeError("Simulator returned a layout report from an earlier run")
    report.update(metadata | {"device": device, "simctlExitCode": launched.returncode})
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f"{source.name}: {report['caseCount']} full-view layout cases, {report['failedCount']} failed")
    return report

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", help="Explicit booted iOS Simulator UDID (not a real device)")
    parser.add_argument("--status-only", action="store_true", help="Only native mode-status order, empty Chinese hint and supporter prompt transitions")
    parser.add_argument("--numeric-only", action="store_true", help="Only four-row numeric pages and original control/frame/font/pixel preservation")
    parser.add_argument("--compile-only", action="store_true", help="Compile the production full-view regression without booting or accessing Simulator")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--negative-control", type=Path, help="Optional pre-fix KeyboardView.swift; must fail")
    args = parser.parse_args()
    output = args.output or Path(tempfile.mkdtemp(prefix="keykey-strip-rendering-"))
    if not args.compile_only:
        devices = json.loads(run("xcrun", "simctl", "list", "devices", "available", "--json", capture_output=True).stdout)
        matches = [item for group in devices["devices"].values() for item in group if item["udid"] == args.device]
        if len(matches) != 1 or matches[0]["state"] != "Booted":
            parser.error("--device must identify one already booted, available Simulator")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    core_output = output / "Guanyinma"
    architecture = "arm64" if platform.machine() == "arm64" else "x86_64"
    with (output / "core-build.log").open("w") as log:
        run("env", "PLATFORM_NAME=iphonesimulator", f"ARCHS={architecture}",
            f"GUANYINMA_OUTPUT_DIR={core_output}", "bash", str(CORE_BUILDER), stdout=log, stderr=subprocess.STDOUT)
    core_archive = core_output / "libguanyinma.a"
    if args.compile_only:
        execute_layout(BUTTON_SOURCE, output / "layout-compile", None, core_archive, architecture, compile_only=True)
        return 0
    if args.numeric_only:
        report = execute_layout(BUTTON_SOURCE, output / "numeric", args.device, core_archive, architecture, numeric_only=True)
        (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 1 if report["failedCount"] else 0
    if args.status_only:
        report = execute_layout(BUTTON_SOURCE, output / "status", args.device, core_archive, architecture, status_only=True)
        negative = None
        if args.negative_control:
            negative = execute_layout(args.negative_control.resolve(), output / "status-negative-control",
                args.device, core_archive, architecture, status_only=True)
        (output / "summary.json").write_text(json.dumps({"current": report, "negativeControl": negative},
            ensure_ascii=False, indent=2) + "\n")
        return 1 if report["failedCount"] or (negative is not None and negative["failedCount"] == 0) else 0
    reports = {}
    if args.negative_control:
        reports["negativeControl"] = execute(args.negative_control.resolve(), output / "negative-control",
            args.device, core_archive, architecture)
    reports["current"] = execute(BUTTON_SOURCE, output / "current", args.device, core_archive, architecture)
    if args.negative_control:
        reports["negativeControlLayout"] = execute_layout(args.negative_control.resolve(), output / "negative-control-layout",
            args.device, core_archive, architecture)
    reports["currentLayout"] = execute_layout(BUTTON_SOURCE, output / "current-layout", args.device, core_archive, architecture)
    (output / "summary.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2) + "\n")
    current_failed = reports["current"]["failedCount"] + reports["currentLayout"]["failedCount"]
    negative_failed = sum(reports[key]["failedCount"] for key in ["negativeControl", "negativeControlLayout"] if key in reports)
    return 1 if current_failed or (args.negative_control and negative_failed == 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
