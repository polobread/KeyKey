#!/usr/bin/env python3
"""Build the Windows on Arm COM router without compiling an ARM64EC core."""
import argparse
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--linker", required=True)
    parser.add_argument("--librarian", required=True)
    parser.add_argument("--exports", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    work = output.parent / "arm64x-forwarder"
    work.mkdir(parents=True, exist_ok=True)
    names = []
    for line in args.exports.read_text(encoding="utf-8").split("EXPORTS", 1)[1].splitlines():
        parts = line.split(";", 1)[0].split()
        if parts:
            name = parts[0]
            if not name.isidentifier():
                raise ValueError(f"Invalid forwarder export: {name}")
            names.append(name)
    if not names or len(set(names)) != len(names):
        raise ValueError("Missing or duplicated TSF exports")
    (work / "empty.cpp").write_text("// No code: the Windows loader routes exports.\n", encoding="utf-8")
    for architecture in ("arm64", "x64"):
        (work / f"{architecture}.def").write_text(f"LIBRARY KeyKeyTsf_{architecture}\nEXPORTS\n" + "".join(
            f"    {name} = KeyKeyTsf_{architecture}.{name}\n" for name in names), encoding="utf-8")
        command = [args.compiler, "/nologo", "/c", f"/Fo{architecture}.obj", "empty.cpp"]
        if architecture == "x64":
            command.insert(2, "/arm64EC")
        subprocess.run(command, cwd=work, check=True)
        subprocess.run([args.librarian, "/nologo", f"/machine:{architecture}",
                        f"/def:{architecture}.def", f"/out:{architecture}.lib"], cwd=work, check=True)
    subprocess.run([args.linker, "/nologo", "/dll", "/noentry", "/machine:arm64x",
                    "/defArm64Native:arm64.def", "/def:x64.def", "arm64.obj", "x64.obj",
                    "arm64.lib", "x64.lib", f"/out:{output}"], cwd=work, check=True)


if __name__ == "__main__":
    main()
