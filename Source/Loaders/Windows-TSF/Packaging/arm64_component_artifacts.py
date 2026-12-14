#!/usr/bin/env python3
"""Check published ARM64 components without loading their executable code."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import struct
import subprocess
import sys
from urllib.parse import unquote, urlsplit
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[4]
BUNDLE_SIGNATURE = bytes.fromhex("8b1202b96a612038727b930214d7a03213f5b9e6efae3318ee3b2dce24b36aae")
TEST_PROJECTS = ("SettingsModern.Tests", "Deployment.Tests", "DesktopUpdater.Tests", "SettingsModern.UiTests")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def number(data, fmt, offset):
    require(0 <= offset <= len(data) - struct.calcsize(fmt), "Truncated PE structure")
    return struct.unpack_from(fmt, data, offset)[0]


def verify_native(data):
    require(number(data, "<H", 0) == 0x5a4d, "Invalid native DOS header")
    nt = number(data, "<I", 0x3c)
    require(nt >= 64 and number(data, "<I", nt) == 0x4550, "Invalid native PE header")
    require(number(data, "<H", nt + 4) == 0xaa64, "Native PE architecture is not ARM64")


def managed_architecture(data):
    require(data[:2] == b"MZ", "Invalid managed PE")
    nt = number(data, "<I", 0x3c)
    require(number(data, "<I", nt) == 0x4550, "Invalid managed PE signature")
    machine = number(data, "<H", nt + 4)
    require(machine in (0xaa64, 0x14c), "Managed PE is neither ARM64 nor portable IL")
    optional = nt + 24
    magic = number(data, "<H", optional)
    require(magic in (0x10b, 0x20b), "Invalid managed PE optional header")
    directories = optional + (96 if magic == 0x10b else 112)
    cli = number(data, "<I", directories + 14 * 8)
    require(cli != 0, "Bundle assembly has no CLI header")
    for index in range(number(data, "<H", nt + 6)):
        section = optional + number(data, "<H", nt + 20) + index * 40
        rva, raw_size, raw = (number(data, "<I", section + offset) for offset in (12, 16, 20))
        if rva <= cli and cli - rva <= raw_size - 20:
            flags = number(data, "<I", raw + cli - rva + 16)
            require(not flags & 2, "Bundle assembly requires a 32-bit process")
            require(machine != 0x14c or flags & 1, "I386 bundle assembly is not portable IL")
            return "arm64" if machine == 0xaa64 else "portable-il"
    raise ValueError("CLI header is outside the PE sections")


def read_bundle(path):
    # .NET HostModel Manifest.Write/FileEntry.Write, bundle format 6.0.
    data = path.read_bytes()
    verify_native(data)
    signature = data.find(BUNDLE_SIGNATURE)
    require(signature >= 8, "Published EXE is not a .NET single-file bundle")
    header = number(data, "<q", signature - 8)
    require(signature + len(BUNDLE_SIGNATURE) <= header < len(data), "Invalid bundle header offset")
    cursor = header

    def read(fmt):
        nonlocal cursor
        value = number(data, fmt, cursor)
        cursor += struct.calcsize(fmt)
        return value

    def string():
        nonlocal cursor
        length = shift = 0
        for _ in range(5):
            value = read("<B")
            length |= (value & 127) << shift
            if value < 128:
                require(length <= 16383 and cursor + length <= len(data), "Invalid bundle string")
                result = data[cursor:cursor + length].decode("utf-8")
                cursor += length
                return result
            shift += 7
        raise ValueError("Invalid bundle string length")

    major, minor, count = read("<I"), read("<I"), read("<I")
    require((major, minor) == (6, 0) and 0 < count < 4096, "Unsupported bundle format or entry count")
    string()  # Deterministic bundle ID.
    for _ in range(5):
        read("<Q")  # deps/runtimeconfig locations and flags.
    locations, names, total = [], set(), 0
    for _ in range(count):
        offset, size, compressed, kind = read("<q"), read("<q"), read("<q"), read("<B")
        name = string()
        require(name and name not in names and not PureWindowsPath(name).root and
                not PureWindowsPath(name).drive and ".." not in PureWindowsPath(name).parts,
                "Unsafe or duplicate bundle path")
        require(signature + 32 <= offset < header and 0 < size <= 256 * 1024**2 and
                0 <= compressed <= size and offset + (compressed or size) <= header, "Invalid bundle entry bounds")
        total += size
        require(total <= 512 * 1024**2, "Bundle exceeds the inspection size limit")
        names.add(name)
        locations.append((name, kind, offset, size, compressed))
    entries = {}
    for name, kind, offset, size, compressed in locations:
        content = data[offset:offset + (compressed or size)]
        if compressed:
            decoder = zlib.decompressobj(wbits=-15)
            content = decoder.decompress(content, size + 1)
            require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
                    "Invalid compressed bundle entry")
        require(len(content) == size, "Incorrect bundle entry size")
        entries[name] = (kind, content)
    return entries


def verify_sdk(runtime, repository, archive=None):
    lock = json.loads((repository / "update/dependencies.json").read_text())["windows"]
    archive = archive or repository / "update/.cache" / unquote(Path(urlsplit(lock["url"]).path).name)
    require(sha(archive.read_bytes()) == lock["sha256"], "WinSparkle archive checksum mismatch")
    with zipfile.ZipFile(archive) as package:
        names = {name.replace("\\", "/"): name for name in package.namelist()}
        prefix = f"WinSparkle-{lock['version']}/"
        expected = package.read(names[prefix + "ARM64/Release/WinSparkle.dll"])
        actual = (runtime / "WinSparkle.dll").read_bytes()
        require(actual == expected, "Published WinSparkle DLL differs from the pinned SDK")
        verify_native(actual)
        require((runtime / "WinSparkle-LICENSE.txt").read_bytes() == package.read(names[prefix + "COPYING"]),
                "Published WinSparkle license differs from the pinned SDK")
    return {"version": lock["version"], "archive_sha256": lock["sha256"], "dll_sha256": sha(actual)}


def inspect(runtime, repository=ROOT, archive=None, test_artifacts=None):
    report = {"arm64_runtime_executed": False, "published_bundles": [], "test_harnesses": []}
    assemblies = {}
    for name in ("KeyKeySettings", "KeyKeyDeployment"):
        executable = runtime / (name + ".exe")
        entries = read_bundle(executable)
        require(name + ".dll" in entries, "Product assembly missing from bundle")
        assemblies[name] = entries[name + ".dll"][1]
        deps = json.loads(entries[name + ".deps.json"][1])
        config = json.loads(entries[name + ".runtimeconfig.json"][1])["runtimeOptions"]
        require(deps["runtimeTarget"]["name"].endswith("/win-arm64"), "Published dependencies target another architecture")
        frameworks = {item["name"] for item in config.get("includedFrameworks", [])}
        require("framework" not in config and "frameworks" not in config and "Microsoft.NETCore.App" in frameworks,
                "Published EXE is not self-contained")
        if name == "KeyKeySettings":
            require("Microsoft.WindowsDesktop.App" in frameworks, "WPF runtime missing from the bundle")
        counts, native = {"arm64": 0, "portable-il": 0}, []
        for item, (kind, content) in entries.items():
            if kind == 1:
                counts[managed_architecture(content)] += 1
            elif kind == 2:
                verify_native(content)
                native.append(item)
        require("WinSparkle.dll" not in entries, "WinSparkle must remain an external sidecar")
        report["published_bundles"].append(dict(name=executable.name, sha256=sha(executable.read_bytes()),
            bundle_entries=len(entries), managed_pe=counts, native_arm64=native,
            self_contained_frameworks=config["includedFrameworks"]))
    verify_native((runtime / "KeyKeySettingsBackend.dll").read_bytes())
    report["winsparkle"] = verify_sdk(runtime, repository, archive)
    if test_artifacts:
        for project in TEST_PROJECTS:
            directory = test_artifacts / "bin" / project / "release_win-arm64"
            verify_native((directory / (project + ".exe")).read_bytes())
            deps = json.loads((directory / (project + ".deps.json")).read_text())
            require(deps["runtimeTarget"]["name"].endswith("/win-arm64"), "Test harness targets another architecture")
            if project == "DesktopUpdater.Tests":
                require((directory / "WinSparkle.dll").read_bytes() == (runtime / "WinSparkle.dll").read_bytes(),
                        "Test harness uses a different WinSparkle DLL")
            report["test_harnesses"].append({"project": project, "machine": "arm64", "executed": False})
    return report, assemblies


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-directory", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--repository-root", type=Path, default=ROOT)
    parser.add_argument("--sdk-archive", type=Path)
    parser.add_argument("--test-artifacts-directory", type=Path)
    args = parser.parse_args()
    require(not args.output_directory.exists(), "Use a fresh inspection output directory")
    report, assemblies = inspect(args.build_directory, args.repository_root, args.sdk_archive, args.test_artifacts_directory)
    report["source_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.repository_root, text=True).strip()
    args.output_directory.mkdir(parents=True)
    for name, content in assemblies.items():
        (args.output_directory / (name + ".dll")).write_bytes(content)
    (args.output_directory / "component-artifacts.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("Verified ARM64 single-file contents, portable IL and checksum-pinned WinSparkle sidecars; no ARM64 code executed.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, AssertionError, OSError, KeyError, struct.error, zlib.error, zipfile.BadZipFile) as error:
        sys.exit(f"ARM64 component inspection failed: {error}")
