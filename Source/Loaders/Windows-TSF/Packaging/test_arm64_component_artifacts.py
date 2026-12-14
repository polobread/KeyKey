import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib

import arm64_component_artifacts as artifacts


def pe(machine=0xaa64, managed=False, flags=1):
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3c, 0x80)
    struct.pack_into("<IHH", data, 0x80, 0x4550, machine, 1)
    optional_size = 224 if machine == 0x14c else 240
    struct.pack_into("<H", data, 0x80 + 20, optional_size)
    struct.pack_into("<H", data, 0x98, 0x10b if machine == 0x14c else 0x20b)
    struct.pack_into("<IIII", data, 0x98 + optional_size + 8, 512, 0x1000, 512, 512)
    if managed:
        directory = 0x98 + (96 if machine == 0x14c else 112)
        struct.pack_into("<II", data, directory + 14 * 8, 0x1000, 72)
        struct.pack_into("<I", data, 512 + 16, flags)
    return bytes(data)


def string(value):
    encoded = value.encode()
    length = len(encoded)
    prefix = bytearray()
    while length >= 128:
        prefix.append((length & 127) | 128)
        length >>= 7
    return bytes(prefix) + bytes([length]) + encoded


def bundle(path, name, extra=(), rid="win-arm64", self_contained=True, compressed=False):
    frameworks = [{"name": "Microsoft.NETCore.App", "version": "10.0.0"}]
    if name == "KeyKeySettings":
        frameworks.append({"name": "Microsoft.WindowsDesktop.App", "version": "10.0.0"})
    options = {"includedFrameworks": frameworks} if self_contained else {"framework": frameworks[0]}
    files = [(name + ".dll", 1, pe(0x14c, managed=True)),
             (name + ".deps.json", 3, json.dumps({"runtimeTarget": {"name": "net10.0/" + rid}}).encode()),
             (name + ".runtimeconfig.json", 4, json.dumps({"runtimeOptions": options}).encode()), *extra]
    data = bytearray(pe())
    data[0x50:0x70] = artifacts.BUNDLE_SIGNATURE
    entries = bytearray()
    for relative, kind, content in files:
        stored = zlib.compress(content, wbits=-15) if compressed else content
        use_compression = compressed and len(stored) < len(content)
        if not use_compression:
            stored = content
        entries += struct.pack("<qqqB", len(data), len(content), len(stored) if use_compression else 0, kind) + string(relative)
        data += stored
    header = len(data)
    data += struct.pack("<III", 6, 0, len(files)) + string("fixture-id") + bytes(40) + entries
    struct.pack_into("<q", data, 0x48, header)
    path.write_bytes(data)


class ComponentArtifactsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="KeyKey component test ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "custom runtime"
        self.runtime.mkdir()
        self.archive = self.root / "update/.cache/future-sdk.zip"
        self.archive.parent.mkdir(parents=True)
        with zipfile.ZipFile(self.archive, "w") as package:
            package.writestr("WinSparkle-9.8.7/ARM64/Release/WinSparkle.dll", pe())
            package.writestr("WinSparkle-9.8.7/COPYING", b"fixture license")
        lock = {"windows": {"version": "9.8.7", "url": "https://example.invalid/future-sdk.zip",
                            "sha256": hashlib.sha256(self.archive.read_bytes()).hexdigest()}}
        (self.root / "update/dependencies.json").write_text(json.dumps(lock))
        (self.runtime / "WinSparkle.dll").write_bytes(pe())
        (self.runtime / "WinSparkle-LICENSE.txt").write_bytes(b"fixture license")
        (self.runtime / "KeyKeySettingsBackend.dll").write_bytes(pe())
        self.settings = self.runtime / "KeyKeySettings.exe"
        bundle(self.settings, "KeyKeySettings", extra=[("wpf.dll", 2, pe())])
        bundle(self.runtime / "KeyKeyDeployment.exe", "KeyKeyDeployment")

    def inspect(self):
        return artifacts.inspect(self.runtime, self.root)

    def test_published_bundles_and_future_pinned_sdk_in_paths_with_spaces(self):
        report, assemblies = self.inspect()
        self.assertFalse(report["arm64_runtime_executed"])
        self.assertEqual(report["winsparkle"]["version"], "9.8.7")
        self.assertEqual(report["published_bundles"][0]["native_arm64"], ["wpf.dll"])
        self.assertEqual(set(assemblies), {"KeyKeySettings", "KeyKeyDeployment"})

    def test_compressed_entries_are_checked_after_decompression(self):
        bundle(self.settings, "KeyKeySettings", compressed=True)
        self.assertEqual(artifacts.read_bundle(self.settings)["KeyKeySettings.dll"][1], pe(0x14c, True))
        self.inspect()

    def test_wrong_native_or_ready_to_run_architecture_is_rejected(self):
        for machine, kind in ((0x8664, 1), (0x8664, 2), (0x14c, 2)):
            with self.subTest(machine=machine, kind=kind):
                bundle(self.settings, "KeyKeySettings", extra=[("wrong.dll", kind, pe(machine, kind == 1))])
                with self.assertRaises(ValueError):
                    self.inspect()

    def test_x86_required_il_and_native_disguised_as_managed_are_rejected(self):
        for content in (pe(0x14c, True, flags=3), pe()):
            bundle(self.settings, "KeyKeySettings", extra=[("wrong.dll", 1, content)])
            with self.assertRaises(ValueError):
                self.inspect()

    def test_bundle_paths_must_be_unique_and_relative(self):
        for name in ("../escape.dll", "C:\\escape.dll", "\\escape.dll", "KeyKeySettings.dll"):
            with self.subTest(name=name):
                bundle(self.settings, "KeyKeySettings", extra=[(name, 1, pe(0x14c, True))])
                with self.assertRaises(ValueError):
                    self.inspect()

    def test_truncated_manifest_or_bad_header_is_rejected(self):
        original = self.settings.read_bytes()
        for data in (original[:-4], original[:200], pe(), original[:0x48] + bytes(8) + original[0x50:]):
            self.settings.write_bytes(data)
            with self.assertRaises(ValueError):
                self.inspect()

    def test_wrong_runtime_and_framework_dependent_publish_are_rejected(self):
        for options in ({"rid": "win-x64"}, {"self_contained": False}):
            bundle(self.settings, "KeyKeySettings", **options)
            with self.assertRaises(ValueError):
                self.inspect()

    def test_sdk_archive_dll_license_and_embedded_sidecar_are_bound(self):
        for name in ("WinSparkle.dll", "WinSparkle-LICENSE.txt"):
            path = self.runtime / name
            before = path.read_bytes()
            path.write_bytes(before + b"tampered")
            with self.assertRaises(ValueError):
                self.inspect()
            path.write_bytes(before)
        self.archive.write_bytes(self.archive.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.inspect()

    def test_winsparkle_cannot_be_hidden_inside_the_bundle(self):
        bundle(self.settings, "KeyKeySettings", extra=[("WinSparkle.dll", 2, pe())])
        with self.assertRaisesRegex(ValueError, "sidecar"):
            self.inspect()

    def test_explicit_test_artifacts_require_all_arm64_harnesses(self):
        for project in artifacts.TEST_PROJECTS:
            directory = self.root / "harnesses/bin" / project / "release_win-arm64"
            directory.mkdir(parents=True)
            (directory / (project + ".exe")).write_bytes(pe())
            (directory / (project + ".deps.json")).write_text(json.dumps({"runtimeTarget": {"name": "net10.0/win-arm64"}}))
            if project == "DesktopUpdater.Tests":
                (directory / "WinSparkle.dll").write_bytes(pe())
        report, _ = artifacts.inspect(self.runtime, self.root, test_artifacts=self.root / "harnesses")
        self.assertEqual(len(report["test_harnesses"]), 4)
        (directory / (project + ".exe")).write_bytes(pe(0x8664))
        with self.assertRaises(ValueError):
            artifacts.inspect(self.runtime, self.root, test_artifacts=self.root / "harnesses")

    def test_architecture_gate_is_not_disabled_by_python_optimization(self):
        process = subprocess.run([sys.executable, "-O", "-c",
            "import arm64_component_artifacts as a; a.verify_native(bytes.fromhex(__import__('sys').argv[1]))", pe(0x8664).hex()],
            cwd=Path(artifacts.__file__).parent, capture_output=True)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b"not ARM64", process.stderr)


if __name__ == "__main__":
    unittest.main()
