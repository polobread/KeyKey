#!/bin/bash
set -euo pipefail

if [[ -n "${CI_WORKFLOW:-}" && "$CI_WORKFLOW" != "KeyKey macOS Build & Package" && "$CI_WORKFLOW" != "KeyKey macOS Release" ]]; then
    exit 0
fi
if [[ "${CI_XCODEBUILD_ACTION:-}" != archive || "${CI_XCODEBUILD_EXIT_CODE:-}" != 0 ]]; then
    echo "Skipping packaging because the macOS Archive action did not succeed."
    exit 0
fi

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=${CI_PRIMARY_REPOSITORY_PATH:-$(cd "$script_dir/../.." && pwd)}
cd "$root"

if ! python3 -B -c 'import tomllib' >/dev/null 2>&1; then
    python_home="$(brew --prefix)/opt/python@3.13"
    export PATH="$python_home/libexec/bin:$PATH"
fi
python3 -B -c 'import tomllib'

archive=${CI_ARCHIVE_PATH:?Xcode did not provide the macOS archive path}
products="$archive/Products"
if [[ ! -d "$products" ]]; then
    echo "Xcode archive has no Products directory: $archive" >&2
    exit 1
fi
apps=()
while IFS= read -r -d '' app; do
    apps+=("$app")
done < <(find "$products" -type d -name 'chichi77 KeyKey.app' -prune -print0)
if [[ ${#apps[@]} -ne 1 ]]; then
    echo "Expected one KeyKey app in the Xcode archive." >&2
    exit 1
fi

source_commit=$(git rev-parse HEAD)
if [[ "${CI_COMMIT:-$source_commit}" != "$source_commit" ]]; then
    echo "Xcode Cloud commit and the checked-out revision differ." >&2
    exit 1
fi

scratch=$(mktemp -d "${TMPDIR:-/tmp}/keykey-macos-package.XXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
app="$scratch/chichi77 KeyKey.app"
ditto "${apps[0]}" "$app"

source_info=Source/Loaders/OSX-IMK/Takao-Info.plist
read_plist() {
    /usr/bin/plutil -extract "$1" raw "$2"
}
version=$(read_plist CFBundleShortVersionString "$source_info")
app_info="$app/Contents/Info.plist"
if [[ "$(read_plist CFBundleIdentifier "$app_info")" != "$(read_plist CFBundleIdentifier "$source_info")" ||
      "$(read_plist CFBundleShortVersionString "$app_info")" != "$version" ]]; then
    echo "Archived app identity or product version does not match the source." >&2
    exit 1
fi
env -u KEYKEY_UPDATE_CONFIG python3 -B update/prepare.py select-release \
    --tag "${CI_TAG:-}" --version "$version" --out "$scratch/update.json"
KEYKEY_UPDATE_CONFIG="$scratch/update.json" python3 -B update/prepare.py stamp-macos "$app"


db=Source/Distributions/Takao/CookedDatabase/KeyKey.db
model=DataSource/AISyntheticBigram/smart-mandarin-model-manifest.json
packaged_db="$app/Contents/Resources/Databases/KeyKey.db"
test -s "$app/Contents/Resources/GuanyinmaNotices.txt"
cmp "$db" "$packaged_db"
python3 -B Source/Distributions/Takao/DatabaseCooker/verify-smart-mandarin-db.py "$packaged_db"

if [[ "${CI_WORKFLOW:-}" == "KeyKey macOS Release" ]]; then
    export KEYKEY_TEST_OPENSSL=/opt/homebrew/opt/openssl@3/bin/openssl
    out=${KEYKEY_MACOS_PACKAGE_DIR:-"$root/artifacts/xcode-cloud-macos-release-$CI_BUILD_ID"}
    python3 -B Source/ci_scripts/macos_cloud.py produce --app "$app" --directory "$out"
    exit 0
fi

test "$(read_plist CFBundleVersion "$app_info")" = "$(read_plist CFBundleVersion "$source_info")"

# This workflow produces unsigned test installers. The staged application is signed ad hoc by build.sh.
(
    cd Installer
    env -u DEVELOPER_ID_APPLICATION -u DEVELOPER_ID_INSTALLER -u NOTARY_PROFILE -u KEYCHAIN ./build.sh "$app"
)

out=${KEYKEY_MACOS_PACKAGE_DIR:-"$root/artifacts/xcode-cloud-macos"}
mkdir -p "$out"
out=$(cd "$out" && pwd)
package="chichi77-KeyKey-$version-macos-arm64.pkg.zip"
cp Installer/chichi77KeyKey.pkg.zip "$out/$package"
(
    cd "$out"
    shasum -a 256 "$package" > "$package.sha256"
)
python3 -B - "$out" "$package" "$version" "$source_commit" "$db" "$model" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import sys

directory, package, version, revision, database, model = sys.argv[1:]
output = Path(directory)
def sha256(file):
    with open(file, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

receipt = {
    "package": package,
    "package_sha256": (output / (package + ".sha256")).read_text().split()[0],
    "database_sha256": sha256(database),
    "model_manifest_sha256": sha256(model),
    "product_version": version,
    "source_commit": revision,
    "cloud_build": os.environ.get("CI_BUILD_NUMBER"),
    "architecture": "arm64",
    "package_signature": "unsigned",
}
(output / "build-info.json").write_text(json.dumps(receipt, indent=2) + "\n")
PY
(
    cd "$out"
    rm -f "keykey-macos-cloud-artifacts.zip"
    /usr/bin/zip -q "keykey-macos-cloud-artifacts.zip" "$package" "$package.sha256" build-info.json
    shasum -a 256 "$package" "keykey-macos-cloud-artifacts.zip"
)

if [[ -n "${CI_WORKFLOW:-}" ]]; then
    : "${KEYKEY_MACOS_UPLOAD_URL:?Set a secret, short-lived S3 PUT URL for this build}"
    # Pass the URL through stdin so the authorization stays out of curl's command line.
    python3 -B -c '
import os
from urllib.parse import urlsplit

url = os.environ["KEYKEY_MACOS_UPLOAD_URL"]
parsed = urlsplit(url)
if (parsed.scheme != "https" or not parsed.hostname
        or not parsed.hostname.endswith(".amazonaws.com")
        or parsed.username or parsed.password or parsed.fragment
        or "X-Amz-Signature=" not in parsed.query
        or any(char.isspace() or char in (chr(34), chr(92)) for char in url)):
    raise SystemExit("Expected an HTTPS presigned S3 PUT URL.")
print(f"url = {chr(34)}{url}{chr(34)}")
' | curl --config - --proto '=https' --tlsv1.2 --fail --silent --show-error \
        --upload-file "$out/keykey-macos-cloud-artifacts.zip" --output /dev/null
    echo "Uploaded the unsigned macOS package and checksums to private staging."
fi
