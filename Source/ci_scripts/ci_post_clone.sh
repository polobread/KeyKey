#!/bin/bash
set -euo pipefail

if [[ -n "${CI_WORKFLOW:-}" && "$CI_WORKFLOW" != "KeyKey macOS Build & Package" && "$CI_WORKFLOW" != "KeyKey macOS Release" ]]; then
    exit 0
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=${CI_PRIMARY_REPOSITORY_PATH:-$(cd "$script_dir/../.." && pwd)}
cd "$root"

if [[ -n "${CI_WORKFLOW:-}" ]]; then
    : "${CARGO_HOME:?Set the Cloud workflow CARGO_HOME before running Archive}"
    if [[ "${XCODE_XCCONFIG_FILE:-}" != "$root/Source/ci_scripts/macos-archive.xcconfig" ]]; then
        echo "Set the Cloud workflow XCODE_XCCONFIG_FILE to the checked-out macOS xcconfig." >&2
        exit 1
    fi
fi

if [[ $(uname -m) != arm64 || $(uname -s) != Darwin ]]; then
    echo "KeyKey macOS CI requires a native Apple Silicon host." >&2
    exit 1
fi

if ! python3 -B -c 'import tomllib' >/dev/null 2>&1; then
    if ! command -v brew >/dev/null 2>&1; then
        echo "KeyKey macOS CI requires Python 3.11+ or Homebrew." >&2
        exit 1
    fi
    python_home="$(brew --prefix)/opt/python@3.13"
    if [[ ! -x "$python_home/bin/python3.13" ]]; then
        brew install python@3.13
    fi
    export PATH="$python_home/libexec/bin:$PATH"
fi
python3 -B -c 'import tomllib'
python3 --version
python3 -B Source/ci_scripts/macos_cloud.py source
if [[ "${CI_WORKFLOW:-}" == "KeyKey macOS Release" ]] && ! command -v aws >/dev/null 2>&1; then
    brew install awscli
fi

if [[ ! -x /opt/homebrew/opt/openssl@3/bin/openssl ]]; then
    brew install openssl@3
fi
export KEYKEY_TEST_OPENSSL=/opt/homebrew/opt/openssl@3/bin/openssl

scratch=$(mktemp -d "${TMPDIR:-/tmp}/keykey-macos-ci.XXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

export PATH="${CARGO_HOME:-$HOME/.cargo}/bin:$PATH"
if ! command -v rustup >/dev/null 2>&1; then
    # Use the pinned official ARM64 installer and verify it before executing.
    installer="$scratch/rustup-init"
    rustup_url=https://static.rust-lang.org/rustup/archive/1.29.2/aarch64-apple-darwin/rustup-init
    curl --proto '=https' --tlsv1.2 --fail --location --retry 3 --output "$installer" "$rustup_url"
    printf '%s  %s\n' f7c7e11eb2e07f006e532a8aaac77b32f4527d305ac386c0c633ca6133d35ca9 "$installer" | shasum -a 256 --check -
    chmod u+x "$installer"
    "$installer" -y --no-modify-path --profile minimal --default-toolchain none
fi
rust_version=$(python3 -B Source/Guanyinma/tools/ci/configure.py toolchain --platform macos | sed -n 's/^version=//p')
if [[ -z "$rust_version" ]]; then
    echo "Could not read the pinned Guanyinma Rust toolchain." >&2
    exit 1
fi
if ! rustup run "$rust_version" rustc --version >/dev/null 2>&1; then
    rustup toolchain install "$rust_version" --profile minimal --component rust-src
fi
export RUSTUP_TOOLCHAIN="$rust_version"

frontend=Source/Loaders/OSX-IMK/Tests
cooker=Source/Distributions/Takao/DatabaseCooker
sdk=$(xcrun --sdk macosx --show-sdk-path)
source_info=Source/Loaders/OSX-IMK/Takao-Info.plist
version=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$source_info")
env -u KEYKEY_UPDATE_CONFIG python3 -B update/prepare.py select-release \
    --tag "${CI_TAG:-}" --version "$version" --out "$scratch/update.json"
export KEYKEY_UPDATE_CONFIG="$scratch/update.json"

bash .github/scripts/prepare-macos-test-fonts.sh STHeiti LiHeiPro
python3 -B update/prepare.py fetch macos
make -C "$cooker"

failures=0
run_suite() {
    local label=$1
    shift
    printf '\n== %s ==\n' "$label"
    if "$@"; then
        printf 'PASS %s\n' "$label"
    else
        printf 'FAIL %s\n' "$label" >&2
        failures=$((failures + 1))
    fi
}

run_suite "Guanyinma Rust and C ABI smoke" python3 -B Source/Guanyinma/tools/ci/run-ci.py \
    --platform macos --sqlite-provider system --report-id xcode-cloud-macos --smoke
run_suite "IMK and Guanyinma integration" env SQLITE3_LIB_DIR="$sdk/usr/lib" \
    SQLITE3_INCLUDE_DIR="$sdk/usr/include" SQLITE3_STATIC=0 SQLITE3_NO_PKG_CONFIG=1 \
    python3 -B "$frontend/run-guanyinma-tests.py" --suite integration
run_suite "Symbols and native views" python3 -B "$frontend/run-symbol-controller-tests.py"
run_suite "Shift and input modes" python3 -B "$frontend/run-input-mode-tests.py"
run_suite "Candidate selection and focus" python3 -B "$frontend/run-candidate-selection-tests.py"
run_suite "Settings and localized layout" python3 -B "$frontend/run-general-input-mode-tests.py"
run_suite "Updater with selected stable configuration" bash update/test-macos.sh
run_suite "Updater with default configuration" env -u KEYKEY_UPDATE_CONFIG bash update/test-macos.sh
run_suite "Installer input sources" bash Installer/test-input-sources.sh
run_suite "Release metadata" python3 -B -m unittest discover -s update -p test_macos_release.py -v
for suite in test_macos_signing.py test_macos_notarization.py; do
    run_suite "$suite with selected stable configuration" python3 -B -m unittest discover -s update -p "$suite" -v
    run_suite "$suite with default configuration" env -u KEYKEY_UPDATE_CONFIG \
        python3 -B -m unittest discover -s update -p "$suite" -v
done
run_suite "Stable update preparation" python3 -B -m unittest discover -s .github/scripts -p test_prepare_macos_update.py -v

if (( failures > 0 )); then
    printf '%s macOS CI test suite(s) failed.\n' "$failures" >&2
    exit 1
fi
echo "macOS core and frontend tests passed."
