# Native ARM64 build/test/unsigned packaging. The desktop release entry stays independent.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string] $OutputDirectory,
    [string] $Python = 'python',
    [string] $OpenSslPath,
    [string] $MakensisPath,
    [ValidatePattern('^(?:|v[0-9]+\.[0-9]+\.[0-9]+(?:-beta[1-9][0-9]*)?)$')][string] $ReleaseTag = ''
)
$ErrorActionPreference = 'Stop'
$Python = (Get-Command $Python -ErrorAction Stop).Source
$repository = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
$output = [IO.Path]::GetFullPath($OutputDirectory)
if ($output.Length -gt 120) { throw 'Use a shorter ARM64 build output path.' }
if (Test-Path -LiteralPath $output) { throw 'Build output exists. Preserve it and use a fresh output directory.' }
foreach ($program in @('cmake', 'ctest', 'ruby', 'dotnet', 'rustup', 'powershell.exe', 'pwsh', 'git')) { $null = Get-Command $program -ErrorAction Stop }
if (-not $OpenSslPath) { $OpenSslPath = Join-Path $env:ProgramFiles 'Git/usr/bin/openssl.exe' }
if (-not (Test-Path -LiteralPath $OpenSslPath -PathType Leaf)) { throw 'OpenSSL 3 is required.' }
if (-not $MakensisPath) {
    $command = Get-Command makensis.exe -ErrorAction SilentlyContinue
    if ($command) { $MakensisPath = $command.Source }
}
if (-not $MakensisPath -or -not (Test-Path -LiteralPath $MakensisPath -PathType Leaf)) { throw 'Pass the NSIS 3.12 makensis path.' }
$nsisVersion = (& $MakensisPath /VERSION 2>&1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $nsisVersion -notmatch '^v?3\.12(?:\D|$)') { throw 'NSIS 3.12 is required.' }
. (Join-Path $PSScriptRoot 'Packaging/Get-ProductVersion.ps1')
$version = Get-KeyKeyProductVersion
if (-not $ReleaseTag) { $ReleaseTag = "v$version" }
$checks = [Collections.Generic.List[object]]::new()
$testResults = @{}
$previousConfig = $env:KEYKEY_UPDATE_CONFIG
$previousTemp = $env:TEMP
$previousTmp = $env:TMP
$previousShortPaths = $env:KEYKEY_TEST_REQUIRE_SHORT_PATHS
$compilerEnvironment = @{}
foreach ($name in @('UseSharedCompilation', 'MSBUILDDISABLENODEREUSE', 'DOTNET_CLI_USE_MSBUILD_SERVER')) {
    $compilerEnvironment[$name] = [Environment]::GetEnvironmentVariable($name)
}
$testTemp = $null
$buildFailure = $null

function Invoke-Checked {
    param([string] $Name, [string] $Program, [string[]] $Arguments)
    Write-Host "Windows ARM64 release check: $Name"
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Windows ARM64 release check failed: $Name" }
    $checks.Add([ordered]@{ name = $Name; passed = $true })
}
function Get-Arm64BuildHost {
    if ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ne 'Arm64') {
        throw 'Run ARM64 release checks on Windows ARM64.'
    }
    $pythonArchitecture = (& $Python -c 'import platform; print(platform.machine().lower())' | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $pythonArchitecture) { throw 'Cannot record the Python orchestration architecture.' }
    $channel = (& $Python -c "import sys,tomllib; print(tomllib.load(open(sys.argv[1], 'rb'))['toolchain']['channel'])" (Join-Path $repository 'Source/Guanyinma/rust-toolchain.toml') | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read the locked Rust toolchain.' }
    $cargo = (& rustup run "$channel-aarch64-pc-windows-msvc" cargo --version --verbose | Out-String)
    if ($LASTEXITCODE -ne 0 -or $cargo -notmatch '(?m)^host:\s*aarch64-pc-windows-msvc\s*$') { throw 'The locked native ARM64 Cargo toolchain is required.' }
    $dotnetInfo = (& dotnet --info | Out-String)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot record the .NET orchestration environment.' }
    $dotnetArchitecture = if ($dotnetInfo -match '(?im)^\s*Architecture:\s+(\S+)\s*$') { $Matches[1].ToLowerInvariant() } else { 'unknown' }
    return [ordered]@{ os = 'windows'; os_architecture = 'arm64'; process_architecture = [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture.ToString().ToLowerInvariant(); python_architecture = $pythonArchitecture; cargo_host = 'aarch64-pc-windows-msvc'; rust_toolchain = $channel; dotnet_architecture = $dotnetArchitecture; required_managed_runtime = 'win-arm64' }
}
function Remove-OwnedArm64TestTemp {
    param([string] $Path)
    $resolved = [IO.Path]::GetFullPath($Path)
    if ([IO.Path]::GetFileName($resolved) -notmatch '^KeyKey ARM64 tests [a-f0-9]{32}$' -or
        -not [IO.Path]::IsPathRooted($resolved) -or [IO.Path]::GetPathRoot($resolved) -eq $resolved) {
        throw 'Refusing cleanup of an unowned ARM64 test directory.'
    }
    if (Test-Path -LiteralPath $resolved) { Remove-Item -LiteralPath $resolved -Recurse -Force }
}
function New-Arm64TestTemp {
    # Hosted ARM64 workspaces may use ReFS. Keep required 8.3 cases on an owned
    # NTFS fixture; never change a volume's global short-name configuration.
    if (-not ('KeyKeyArm64Build.ShortPathProbe' -as [type])) {
        Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
using System.Text;
namespace KeyKeyArm64Build {
    public static class ShortPathProbe {
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        public static extern uint GetShortPathName(string path, StringBuilder result, uint size);
    }
}
'@
    }
    foreach ($parent in @([IO.Path]::GetTempPath(), $env:ProgramData) | Select-Object -Unique) {
        if (-not $parent -or -not (Test-Path -LiteralPath $parent -PathType Container)) { continue }
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot([IO.Path]::GetFullPath($parent)))
        if ($drive.DriveFormat -ne 'NTFS') { continue }
        $candidate = Join-Path $parent ('KeyKey ARM64 tests ' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $candidate | Out-Null
        $short = [Text.StringBuilder]::new(32768)
        if ([KeyKeyArm64Build.ShortPathProbe]::GetShortPathName($candidate, $short, 32768) -ne 0 -and
            $short.ToString() -ne $candidate -and [IO.Path]::GetFileName($short.ToString()).Contains('~')) { return $candidate }
        Remove-OwnedArm64TestTemp $candidate
    }
    throw 'Required short-path smoke needs a writable NTFS test directory with 8.3 aliases enabled.'
}
function Read-RequiredCTestResults {
    param([string] $Path, [string[]] $Required)
    [xml]$results = Get-Content -LiteralPath $Path -Raw
    $cases = @($results.SelectNodes('//testcase') | ForEach-Object {
        [ordered]@{ name = $_.GetAttribute('name'); status = if ($_.SelectSingleNode('skipped')) { 'skipped' } elseif ($_.SelectSingleNode('failure|error')) { 'failed' } else { 'passed' } }
    })
    $names = @($cases | ForEach-Object { $_.name })
    if ($cases.Count -ne $Required.Count -or @($names | Select-Object -Unique).Count -ne $Required.Count -or
        @($Required | Where-Object { $_ -notin $names }).Count -or @($cases | Where-Object { $_.status -ne 'passed' }).Count) {
        throw 'Required ARM64/compatibility CTest cases must all execute and pass; skipped or missing cases are not acceptance.'
    }
    return $cases
}

Push-Location $PSScriptRoot
try {
    # Persistent Roslyn/MSBuild processes must not retain analyzer DLLs under
    # this invocation's owned TEMP. Do not shut down unrelated build servers.
    $env:UseSharedCompilation = 'false'
    $env:MSBUILDDISABLENODEREUSE = '1'
    $env:DOTNET_CLI_USE_MSBUILD_SERVER = '0'
    $hostEvidence = Get-Arm64BuildHost
    $checks.Add([ordered]@{ name = 'native-arm64-host'; passed = $true })
    $testTemp = New-Arm64TestTemp
    $env:TEMP = $testTemp
    $env:TMP = $testTemp
    $env:KEYKEY_TEST_REQUIRE_SHORT_PATHS = '1'
    $checks.Add([ordered]@{ name = 'ntfs-short-paths'; passed = $true })
    New-Item -ItemType Directory -Path $output | Out-Null
    $config = Join-Path $output 'update-config.json'
    Invoke-Checked 'update-config' $Python @('../../../update/prepare.py', 'select-release', '--tag', $ReleaseTag, '--version', $version, '--out', $config)
    $env:KEYKEY_UPDATE_CONFIG = $config
    Invoke-Checked 'updater-sdk' $Python @('../../../update/prepare.py', 'fetch', 'windows')
    $arm64 = Join-Path $output 'arm64'
    Invoke-Checked 'configure-arm64' 'cmake' @('--preset', 'windows-arm64', '-B', $arm64, "-DPython3_EXECUTABLE=$Python")
    Invoke-Checked 'build-arm64' 'cmake' @('--build', $arm64, '--config', 'Release', '--parallel')
    Invoke-Checked 'arm64-managed-artifacts' 'pwsh' @('-NoProfile', '-File', 'Packaging/Test-Arm64ComponentArtifacts.ps1',
        '-BuildDirectory', $arm64, '-OutputDirectory', (Join-Path $output 'managed-artifacts'), '-Python', $Python)
    $requiredArm64 = @('KeyKeyGuanyinmaAdapter', 'KeyKeyGuanyinmaUserData', 'KeyKeyGuanyinmaTsfHostEffects',
        'KeyKeyTsfConfigureInterface', 'KeyKeyTsfRegistrationIsolated', 'KeyKeySharedDataProtection',
        'KeyKeyGuanyinmaSettingsControls', 'KeyKeyModuleLifetime', 'KeyKeyArm64XForwarderRuntime', 'KeyKeyArm64XForwarderStructure')
    $testReport = Join-Path $output 'ctest-arm64.xml'
    Invoke-Checked 'ctest-arm64' 'ctest' @('--test-dir', $arm64, '-C', 'Release', '-R', ('^(' + ($requiredArm64 -join '|') + ')$'), '--output-on-failure', '--no-tests=error', '--output-junit', $testReport)
    $testResults['arm64'] = @(Read-RequiredCTestResults $testReport $requiredArm64)
    $requiredCompat = @('KeyKeyTsfConfigureInterface', 'KeyKeyTsfRegistrationIsolated')
    foreach ($architecture in @('x64', 'x86')) {
        $preset = if ($architecture -eq 'x64') { 'windows-x64-vs2026' } else { 'windows-x86' }
        $build = Join-Path $output $architecture
        Invoke-Checked "configure-$architecture" 'cmake' @('--preset', $preset, '-B', $build, "-DPython3_EXECUTABLE=$Python")
        $targets = @('KeyKeyTsf', 'KeyKeyTsfInterfaceSmokeTest', 'KeyKeyTsfRegistrationIntegrationTest', 'KeyKeySharedDataProtectionTest')
        if ($architecture -eq 'x86') { $targets += 'KeyKeyRegistration' }
        if ($architecture -eq 'x64') { $targets += 'KeyKeyArm64XForwarderTest' }
        Invoke-Checked "build-$architecture-compat" 'cmake' (@('--build', $build, '--config', 'Release', '--parallel', '--target') + $targets)
        $testReport = Join-Path $output "ctest-$architecture-compat.xml"
        Invoke-Checked "ctest-$architecture-compat" 'ctest' @('--test-dir', $build, '-C', 'Release', '-R', ('^(' + ($requiredCompat -join '|') + ')$'), '--output-on-failure', '--no-tests=error', '--output-junit', $testReport)
        $testResults[$architecture] = @(Read-RequiredCTestResults $testReport $requiredCompat)
    }
    $forwarderStage = Join-Path $output 'forwarder-runtime'
    New-Item -ItemType Directory -Path $forwarderStage | Out-Null
    Copy-Item -LiteralPath (Join-Path $arm64 'Release/KeyKeyTsf_arm64x.dll') -Destination $forwarderStage
    Copy-Item -LiteralPath (Join-Path $arm64 'Release/KeyKeyTsf.dll') -Destination (Join-Path $forwarderStage 'KeyKeyTsf_arm64.dll')
    Copy-Item -LiteralPath (Join-Path $output 'x64/Release/KeyKeyTsf.dll') -Destination (Join-Path $forwarderStage 'KeyKeyTsf_x64.dll')
    Invoke-Checked 'arm64x-x64-runtime' (Join-Path $output 'x64/Release/KeyKeyArm64XForwarderTest.exe') @((Join-Path $forwarderStage 'KeyKeyTsf_arm64x.dll'), '--runtime')
    $testResults['x64'] += [ordered]@{ name = 'KeyKeyArm64XForwarderX64Runtime'; status = 'passed' }
    Invoke-Checked 'settings' 'dotnet' @('run', '--project', 'SettingsModern.Tests/SettingsModern.Tests.csproj', '--configuration', 'Release')
    Invoke-Checked 'deployment' 'dotnet' @('run', '--project', 'Deployment.Tests/Deployment.Tests.csproj', '--configuration', 'Release', '--', '--arm64-router', (Join-Path $arm64 'Release/KeyKeyTsf_arm64x.dll'))
    $native = Join-Path $arm64 'Release/KeyKeySharedDataProtectionTest.exe'
    foreach ($architecture in @('x64', 'x86')) {
        $peer = Join-Path $output "$architecture/Release/KeyKeySharedDataProtectionTest.exe"
        Invoke-Checked "shared-arm64-$architecture" $native @($peer)
        Invoke-Checked "shared-$architecture-arm64" $peer @($native)
    }
    $managed = Join-Path $PSScriptRoot 'SettingsModern.Tests/bin/Release/net10.0/SettingsModern.Tests.dll'
    $dotnet = (Get-Command dotnet -ErrorAction Stop).Source
    Invoke-Checked 'shared-managed-arm64' $native @('--managed', $dotnet, $managed)
    $previousOpenSsl = $env:KEYKEY_TEST_OPENSSL
    try {
        $env:KEYKEY_TEST_OPENSSL = $OpenSslPath
        Push-Location (Join-Path $repository 'update')
        try { Invoke-Checked 'update-metadata' $Python @('-m', 'unittest', '-v', 'test_channels', 'test_metadata') }
        finally { Pop-Location }
        Invoke-Checked 'updater-arm64' 'dotnet' @('run', '--project', 'DesktopUpdater.Tests/DesktopUpdater.Tests.csproj', '--configuration', 'Release', '-r', 'win-arm64', '--self-contained', '--', '--native', '--openssl', $OpenSslPath)
    } finally { $env:KEYKEY_TEST_OPENSSL = $previousOpenSsl }
    Invoke-Checked 'release-transport' $Python @('-m', 'unittest', 'discover', '-s', '../../../.github/scripts', '-p', 'test_windows_signing.py', '-v')
    Invoke-Checked 'signing-policy' 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'Packaging/Test-Signing.ps1', '-Python', $Python)
    Invoke-Checked 'arm64-packaging' 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'Packaging/Test-Arm64Packaging.ps1',
        '-RouterPath', (Join-Path $arm64 'Release/KeyKeyTsf_arm64x.dll'), '-MakensisPath', $MakensisPath, '-Python', $Python)
    $unsigned = Join-Path $output 'unsigned'
    $directories = @('-BuildDirectory', (Join-Path $output 'x64'), '-X86BuildDirectory', (Join-Path $output 'x86'), '-Arm64BuildDirectory', $arm64)
    Invoke-Checked 'unsigned-arm64-zip' 'powershell.exe' (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'Package-Windows.ps1') + $directories + @('-Architecture', 'arm64', '-Version', $version, '-OutputDirectory', $unsigned))
    Invoke-Checked 'unsigned-arm64-setup' 'powershell.exe' (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'Package-Store-Windows.ps1') + $directories + @('-Architecture', 'arm64', '-Version', $version, '-OutputDirectory', $unsigned, '-MakensisPath', $MakensisPath, '-UnsignedTest'))
    Invoke-Checked 'unsigned-packages' $Python @('Packaging/verify-package.py', (Join-Path $unsigned "chichi77-KeyKey-$version-windows-arm64.zip"))
    $source = (& git -C $repository rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve build source.' }
    [ordered]@{ schema = 1; profile = 'arm64'; source_sha = $source; host = $hostEvidence; compatibility_execution = 'x64/x86 emulation on Windows ARM64'; checks = @($checks.ToArray()); test_results = $testResults } |
        ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $output 'build-checks.json') -Encoding UTF8
} catch {
    $buildFailure = $_
    throw
} finally {
    $env:KEYKEY_UPDATE_CONFIG = $previousConfig
    $env:TEMP = $previousTemp
    $env:TMP = $previousTmp
    $env:KEYKEY_TEST_REQUIRE_SHORT_PATHS = $previousShortPaths
    foreach ($name in $compilerEnvironment.Keys) {
        if ($null -eq $compilerEnvironment[$name]) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
        else { Set-Item -LiteralPath "Env:$name" -Value $compilerEnvironment[$name] }
    }
    Pop-Location
    if ($testTemp) {
        try { Remove-OwnedArm64TestTemp $testTemp }
        catch {
            if (-not $buildFailure) { throw }
            Write-Warning "ARM64 test TEMP cleanup also failed; retaining the original build failure: $($_.Exception.Message)"
        }
    }
}
# A cleanup failure must not leave a staged signing input behind.
& $Python (Join-Path $repository '.github/scripts/windows-signing.py') stage --profile arm64 --directory (Join-Path $output 'artifact') --build $output --tag $ReleaseTag
if ($LASTEXITCODE -ne 0) { throw 'ARM64 unsigned artifact staging failed.' }
