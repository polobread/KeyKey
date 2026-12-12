# Installer

Builds `chichi77KeyKey.pkg` with `pkgbuild` and `productbuild`. The original 1.1
installer was made with PackageMaker, which Apple deprecated and which cannot
sign its output.

## Prerequisites

Xcode, the Rust toolchain pinned in `Source/Guanyinma/rust-toolchain.toml`,
and Homebrew's `openssl@3`:

    brew install openssl@3

## Building from scratch

The macOS input method uses Guanyinma (觀音嬤) as its core. Local packaging is
separate from signed publication and the three required VM installation paths;
see the [1.5.1 release preparation guide](../docs/CROSS_PLATFORM_V1_5_1_RELEASE.md).

From the repository root. `make` verifies the checked-in shared dictionary;
platform builds do not rebuild the production model. Prepare the pinned updater SDK
before building the app.

    cd Source/Distributions/Takao/DatabaseCooker && make && cd -

    python3 update/prepare.py fetch macos

    cd Source
    xcodebuild -project Takao.xcodeproj -target "Takao (Loader OSX-IMK)" \
        -configuration Release -xcconfig Takao-macOS.xcconfig build
    cd -

    cd Installer && ./build.sh

`build.sh` takes the app path as its first argument and defaults to
`../Source/build/Release/chichi77 KeyKey.app`. The app is staged in a temporary
root. Nested code and the app are re-signed ad hoc for local builds after
framework headers are removed. `pkgbuild` assigns root:wheel itself.

It writes two files: `chichi77KeyKey.pkg` to install, and `chichi77KeyKey.pkg.zip`
to attach to a release.

## Local Guanyinma installer

The standard macOS build uses Guanyinma for all four input methods, with the
existing native frontend, target and installer script. The crate's pinned Rust
toolchain is required. The App has no core selector or legacy engine fallback.

From the repository root:

```sh
python3 update/prepare.py fetch macos
make -C Source/Distributions/Takao/DatabaseCooker
(cd Source && xcodebuild -project Takao.xcodeproj \
  -target "Takao (Loader OSX-IMK)" -configuration Release \
  -xcconfig Takao-macOS.xcconfig CODE_SIGNING_ALLOWED=NO build)
(cd Installer && ./build.sh "../Source/build/Release/chichi77 KeyKey.app")
```

When using isolated Xcode output directories, pass that exact verified App path
to `build.sh`. It packages the supplied App; it does not choose or rebuild the
core. Use a separate staging copy of the installer directory if existing local
package outputs must be preserved, and retain the adjacent `update/` signing
helper layout.

The resulting files are a real `.pkg` and `.pkg.zip`, with the standard
installation scripts, arm64 input-source helper, fixed installation path, and
ad hoc-signed payload. Without Developer ID identities and notarization, this
is a local test installer, not an official signed/notarized Release. Building
or expanding it does not install or activate the input method.

## Installing your own build

A package you built locally has no quarantine attribute, so Gatekeeper does not
inspect it and it installs unsigned without any ceremony:

    sudo installer -pkg Installer/chichi77KeyKey.pkg -target / \
      && ls -ld "/Library/Input Methods/chichi77 KeyKey.app"

The `ls` matters. `installer` reports success even when it has written the
payload somewhere else, so confirm the bundle actually landed before going any
further.

The package includes a signed `KeyKeyInputSourceTool` for replacement safety only.
Distribution uses `onConclusion="None"`, so clicking Close returns to the desktop
without logging out or restarting macOS. Before using the new version, save your
work, then log out and back in or restart your Mac. This also applies to in-app
updates. First installations add KeyKey after signing back in; upgrades keep the existing
entry and select it again. The installer never registers, enables, disables or
restores an input source.

For an existing bundle, `preinstall` runs the package's helper in the console
user's GUI session. If KeyKey is selected, it selects an existing enabled ASCII
layout, then normally exits captured fixed-path KeyKey processes. Unreadable
selection, failed fallback or unconfirmed exit aborts before replacement. A
missing bundle skips this preparation; incomplete bundles and dangling symlinks
retain the protection. No enabled-state snapshot or state file is needed.

`postinstall` only normally exits fixed-path processes still holding a replaced
dictionary, comparing descriptor device/inode against the installed database.
This preserves the protection against macOS relaunching IMK during replacement.
Failure is logged without undoing the completed file installation. The user can
close the installer and choose when to log out and back in or restart their Mac;
this is still required before using the new version. No GUI repair dialog or
automatic source setup runs.

Helper invocations use `launchctl asuser`, `sudo -H -u`, then
`env -u __CF_USER_TEXT_ENCODING` to avoid inherited root CoreFoundation state.
No console user or another target volume defers GUI work until login. Other
login sessions remain untouched. Normal exit is limited to 3 seconds per process,
with a 20-second helper deadline. The preflight helper uses a unique temporary
directory removed on exit. See [replacement safety](../docs/MACOS_INPUT_SOURCE_UPGRADE.md).

Run isolated regressions without installing or changing input sources:

```sh
bash Installer/test-input-sources.sh
```

The app payload and standalone helper are arm64 only. The distribution's
installation check blocks Intel Macs with an Apple Silicon requirement in
English or Traditional Chinese before payload installation. `preinstall` repeats
the hardware check before launching any arm64 helper, including when installing
the component package directly. Both checks use `hw.optional.arm64` rather than
the current process architecture, so Rosetta does not misidentify Apple Silicon.
The distribution declares `hostArchitectures="arm64,x86_64"` for Installer's
execution environment. `arm64` prevents an unnecessary Rosetta requirement on a
clean Apple Silicon Mac; `x86_64` lets Intel users reach the localized rejection.
This does not add an Intel payload or permit installation on Intel.
Packaging rejects other app architectures; the isolated tests also compile
explicitly for arm64 and evaluate the distribution script with fake hardware.

## Signing and notarising

Only needed to hand the package to someone else. Both certificates come with an
Apple Developer Program membership; there is no way to obtain a Developer ID
without one.

    DEVELOPER_ID_APPLICATION="Developer ID Application: Your Name (TEAMID)" \
    DEVELOPER_ID_INSTALLER="Developer ID Installer: Your Name (TEAMID)" \
    NOTARY_PROFILE=chichi77 \
    ./build.sh

Each variable is independent and each is a no-op when unset.
`DEVELOPER_ID_APPLICATION` signs the two frameworks and the three helper apps
before the outer bundle, with Hardened Runtime and a secure timestamp, both of
which notarisation requires. `DEVELOPER_ID_INSTALLER` signs the package.
`NOTARY_PROFILE` submits it and staples the ticket, so verification works
offline; store the profile first with

    xcrun notarytool store-credentials chichi77 --apple-id ... --team-id ...

Signing without notarising is not enough. A Developer ID signature alone is
rejected on current macOS.

Before any of that, `build.sh` deletes `Headers` from the staged frameworks. The
framework targets sign their own output while those headers are still in place,
and the app's Copy Files phase then strips them, leaving the seal listing files
that are gone. `codesign --verify --deep --strict` fails on that and the notary
service rejects it. Headers are of no use at runtime.

Local packages re-sign the staged app ad hoc and verify its seal. They remain
unsigned at the installer level and are not notarized.

Release builds use `CODE_SIGN_INJECT_BASE_ENTITLEMENTS[config=Release] = NO`
in `Takao-macOS.xcconfig`; Debug builds keep their debugger access. The signing
helper removes only `com.apple.security.get-task-allow` from existing
entitlements, preserving Sparkle's sandbox/XPC and other runtime permissions.
It checks all Mach-O slices after signing and fails if permissions change or
debug access remains. Different runtime permissions between universal slices
are rejected rather than silently replaced by the runner's native slice.

`NOTARY_PROFILE` uses `update/notarize-macos.py`: it saves the JSON submission
response, stderr and the downloadable Apple report in a separate attempt
directory under `Installer/notarization-logs/` (override with `NOTARY_LOG_DIR`).
It staples and validates only when `submit --wait` exits successfully **and**
the JSON status is `Accepted`. Rejections, timeouts, malformed responses and
missing status stop packaging; a failed log download does not hide the original
rejection. When using a non-default signing keychain, set `KEYCHAIN` too.

Run the isolated regressions from the repository root:

```sh
python3 -m unittest discover -s update -p 'test_macos_signing.py' -v
python3 -m unittest discover -s update -p 'test_macos_notarization.py' -v
```

On macOS, the signing test also compiles temporary universal helper/XPC/framework
fixtures and re-signs them ad hoc. Notarization tests mock Apple responses;
neither test installs an input method, accesses private signing identities,
submits to Apple, or publishes a Release. Successful tests do not prove actual
Developer ID notarization or Gatekeeper installation acceptance.

## Signing in GitHub Actions

The `publish` job of `.github/workflows/package-macos.yml` does the same thing
on a version tag, from a keychain it builds and throws away. Three details are
not obvious:

  - `security set-key-partition-list` has to run after the import, or `codesign`
    and `productbuild` wait for a GUI authorisation that never comes and the job
    hangs until it times out.
  - A `.p12` exported from Keychain Access holds the leaf identities but not the
    Apple intermediate that issued them, so the job also imports
    `https://www.apple.com/certificateauthority/DeveloperIDCA.cer`. Without it
    `codesign` cannot build a chain.
  - `notarytool store-credentials` writes the profile into that same keychain,
    which is also made the default keychain, so the `--keychain-profile` lookup
    above resolves without being passed a path.

The signing job uploads only the `NOTARY_LOG_DIR` diagnostics as
`keykey-macos-notary-VERSION-ATTEMPT` even when signing/notarization fails.
It never uploads the temporary keychain or certificate files. A rejection
cannot proceed to signed installer/Release/CDN publication.

Verifying a `.p12` by hand needs one more: do not put the scratch keychain under
`mktemp -d`. `/var` is a symlink to `private/var`, `securityd` stores the
resolved path, and looking it up again by the `/var` spelling reports
`The specified keychain could not be found`. Use a path under `$HOME`.

## Distributing

`chichi77KeyKey.pkg.zip` is what to attach to a release: browsers and GitHub
handle a zip predictably, and it extracts to `chichi77KeyKey.pkg` with nothing
wrapped around it.

An unsigned package that has been downloaded carries a quarantine attribute and
Gatekeeper refuses it. Since macOS 15 the Control-click and Open shortcut no
longer bypasses this, so the recipient has to go to System Settings, Privacy &
Security and choose Open Anyway, or clear the attribute first:

    xattr -d com.apple.quarantine chichi77KeyKey.pkg

## Why relocation is pinned off

`pkgbuild` marks app bundles relocatable by default. `installer` then looks for
an existing copy of the same bundle identifier anywhere on the disk, writes the
payload over that instead of the path the package specifies, and still reports
that the install succeeded. A build directory is enough to trigger it. An input
method only runs from the path Text Input Services scans, so `build.sh` runs
`pkgbuild --analyze` and sets `BundleIsRelocatable` to false before building.

`PackageInfo` in the finished package should read `relocatable="false"` with an
empty `<relocate/>`.

## Where the version and the minimum OS come from

The package version is read from the app's `Info.plist`. The minimum system
version lives in `distribution.plist` as `allowed-os-versions`; passing
`--product` alongside `--distribution` has no effect, which is why the old
`requirement.plist` never applied.
