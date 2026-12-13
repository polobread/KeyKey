[CmdletBinding()]
param(
    [string] $BuildDirectory,

    [string] $X86BuildDirectory,

    [ValidateSet('x64', 'x86', 'arm64')]
    [string] $Architecture = 'x64',

    [ValidatePattern('^[0-9]+(?:\.[0-9]+){1,3}$')]
    [string] $Version,

    [string] $OutputDirectory,

    [switch] $Signed,

    [string] $SignToolPath,

    [string] $Arm64BuildDirectory
)

$ErrorActionPreference = 'Stop'
# Windows PowerShell may not populate PSScriptRoot during parameter defaults.
if (-not $BuildDirectory) { $BuildDirectory = Join-Path $PSScriptRoot 'out\build\x64-ninja' }
if (-not $X86BuildDirectory) { $X86BuildDirectory = Join-Path $PSScriptRoot 'out\build\x86' }
. (Join-Path $PSScriptRoot 'Packaging\New-PackageManifest.ps1')
. (Join-Path $PSScriptRoot 'Packaging\Get-ProductVersion.ps1')
. (Join-Path $PSScriptRoot 'Packaging\Authenticode.ps1')
if (-not $Version) { $Version = Get-KeyKeyProductVersion }

$resolvedBuildDirectory = (Resolve-Path -LiteralPath $BuildDirectory).Path
function Resolve-BuildArtifact {
    param(
        [Parameter(Mandatory = $true)][string] $Directory,
        [Parameter(Mandatory = $true)][string] $RelativePath
    )

    # Multi-config CMake outputs are in Release. A previous single-config
    # database at the build root must never override that DLL's runtime data.
    $cache = Join-Path $Directory 'CMakeCache.txt'
    $multiConfig = (Test-Path -LiteralPath $cache -PathType Leaf) -and
        ((Get-Content -LiteralPath $cache -Raw) -match '(?m)^CMAKE_CONFIGURATION_TYPES:')
    $runtimeDirectory = if ($multiConfig) { Join-Path $Directory 'Release' } else { $Directory }
    foreach ($candidate in @((Join-Path $runtimeDirectory $RelativePath))) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    throw "Required build output was not found under $Directory`: $RelativePath"
}

$databasePath = Resolve-BuildArtifact $resolvedBuildDirectory 'Databases\KeyKey.db'

if (-not (Test-Path -LiteralPath $X86BuildDirectory -PathType Container)) {
    throw "The x86 build directory was not found: $X86BuildDirectory. Build the windows-x86-release preset before packaging so 32-bit applications are supported."
}
$resolvedX86BuildDirectory = (Resolve-Path -LiteralPath $X86BuildDirectory).Path
$x86DllPath = Resolve-BuildArtifact $resolvedX86BuildDirectory 'KeyKeyTsf.dll'
$x86RegistrationPath = Resolve-BuildArtifact $resolvedX86BuildDirectory 'KeyKeyRegistration.exe'
if ($Architecture -eq 'arm64') {
    if (-not $Arm64BuildDirectory) { throw 'The ARM64 package requires -Arm64BuildDirectory.' }
    $resolvedArm64BuildDirectory = (Resolve-Path -LiteralPath $Arm64BuildDirectory).Path
    $arm64DllPath = Resolve-BuildArtifact $resolvedArm64BuildDirectory 'KeyKeyTsf.dll'
    $routerPath = Resolve-BuildArtifact $resolvedArm64BuildDirectory 'KeyKeyTsf_arm64x.dll'
}
$settingsBuildDirectory = if ($Architecture -eq 'x86') {
    $resolvedX86BuildDirectory
} elseif ($Architecture -eq 'arm64') {
    $resolvedArm64BuildDirectory
} else {
    $resolvedBuildDirectory
}
$settingsPath = Resolve-BuildArtifact $settingsBuildDirectory 'KeyKeySettings.exe'
$settingsBackendPath = Resolve-BuildArtifact $settingsBuildDirectory 'KeyKeySettingsBackend.dll'
$deploymentPath = Resolve-BuildArtifact $settingsBuildDirectory 'KeyKeyDeployment.exe'
$updaterPath = Resolve-BuildArtifact $settingsBuildDirectory 'WinSparkle.dll'
$updaterLicense = Resolve-BuildArtifact $settingsBuildDirectory 'WinSparkle-LICENSE.txt'
$guanyinmaNotices = Join-Path $settingsBuildDirectory 'guanyinma/Guanyinma-NOTICES.txt'
if (-not (Test-Path -LiteralPath $guanyinmaNotices -PathType Leaf)) {
    throw 'The Windows build is missing required Guanyinma runtime notices. Rebuild before packaging.'
}
if ($Architecture -in @('x64', 'arm64')) {
    $nativeDllPath = Resolve-BuildArtifact $resolvedBuildDirectory 'KeyKeyTsf.dll'
}
if ($Architecture -eq 'arm64') {
    . (Join-Path $PSScriptRoot 'Packaging\PeValidation.ps1')
    Assert-KeyKeyPe -Path $routerPath -Machine 0xaa64 -Arm64X
    Assert-KeyKeyPe -Path $arm64DllPath -Machine 0xaa64
    Assert-KeyKeyPe -Path $nativeDllPath -Machine 0x8664
    Assert-KeyKeyPe -Path $x86DllPath -Machine 0x014c
    Assert-KeyKeyPe -Path $x86RegistrationPath -Machine 0x014c
    foreach ($pe in @($settingsPath, $settingsBackendPath, $deploymentPath, $updaterPath)) {
        Assert-KeyKeyPe -Path $pe -Machine 0xaa64
    }
    $arm64Database = Resolve-BuildArtifact $resolvedArm64BuildDirectory 'Databases\KeyKey.db'
    if ((Get-FileHash -LiteralPath $databasePath -Algorithm SHA256).Hash -ne
        (Get-FileHash -LiteralPath $arm64Database -Algorithm SHA256).Hash) {
        throw 'ARM64 and x64 builds do not contain the same shared database.'
    }
}

$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
$templateDirectory = Join-Path $PSScriptRoot 'Packaging'
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $PSScriptRoot 'out\package' }
$outputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
$packageName = "chichi77-KeyKey-$Version-windows-$Architecture"
$zipPath = Join-Path $outputDirectory "$packageName.zip"
if ($Signed -and ((Test-Path -LiteralPath $zipPath) -or (Test-Path -LiteralPath "$zipPath.sha256"))) {
    throw 'Signed ZIP output already exists. Use a fresh output directory.'
}
$temporaryRoot = Join-Path ([IO.Path]::GetTempPath()) (
    'chichi77-keykey-package-' + [Guid]::NewGuid().ToString('N'))
$packageRoot = Join-Path $temporaryRoot $packageName
$payloadDirectory = Join-Path $packageRoot 'Payload'
$databaseDirectory = Join-Path $payloadDirectory 'Databases'
$licenseDirectory = Join-Path $packageRoot 'LICENSES'

try {
    New-Item -ItemType Directory -Path $databaseDirectory -Force | Out-Null
    New-Item -ItemType Directory -Path $licenseDirectory -Force | Out-Null
    New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null

    if ($Architecture -in @('x64', 'arm64')) {
        Copy-Item -LiteralPath $nativeDllPath `
            -Destination (Join-Path $payloadDirectory 'KeyKeyTsf_x64.dll')
    }
    if ($Architecture -eq 'arm64') {
        Copy-Item -LiteralPath $arm64DllPath -Destination (Join-Path $payloadDirectory 'KeyKeyTsf_arm64.dll')
        Copy-Item -LiteralPath $routerPath -Destination (Join-Path $payloadDirectory 'KeyKeyTsf_arm64x.dll')
    }
    Copy-Item -LiteralPath $x86DllPath `
        -Destination (Join-Path $payloadDirectory 'KeyKeyTsf_x86.dll')
    Copy-Item -LiteralPath $settingsPath `
        -Destination $payloadDirectory
    Copy-Item -LiteralPath $settingsBackendPath `
        -Destination $payloadDirectory
    Copy-Item -LiteralPath $deploymentPath -Destination $payloadDirectory
    Copy-Item -LiteralPath $updaterPath -Destination $payloadDirectory
    Copy-Item -LiteralPath $updaterLicense -Destination $licenseDirectory
    if (Test-Path -LiteralPath $guanyinmaNotices -PathType Leaf) {
        Copy-Item -LiteralPath $guanyinmaNotices -Destination $licenseDirectory
    }
    Copy-Item -LiteralPath $x86RegistrationPath -Destination (Join-Path $payloadDirectory 'KeyKeyRegistration_x86.exe')
    Copy-Item -LiteralPath $databasePath -Destination $databaseDirectory

    foreach ($template in 'Install.cmd', 'Install.ps1', 'Uninstall.cmd',
             'Uninstall.ps1', 'README.txt') {
        Copy-Item -LiteralPath (Join-Path $templateDirectory $template) `
            -Destination $packageRoot
    }
    $guidePath = Join-Path $packageRoot 'README.txt'
    $guide = [IO.File]::ReadAllText($guidePath).Replace('@KEYKEY_VERSION@', $Version)
    [IO.File]::WriteAllText($guidePath, $guide, [Text.UTF8Encoding]::new($false))

    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'README.md') `
        -Destination (Join-Path $licenseDirectory 'KeyKey-README.md')
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'LICENSE.txt') `
        -Destination (Join-Path $licenseDirectory 'KeyKey-LICENSE.txt')
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'LICENSING.md') `
        -Destination $licenseDirectory
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'LICENSES\MIT.txt') `
        -Destination (Join-Path $licenseDirectory 'MIT-Chui-Ping-Cheng.txt')
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'LICENSE.txt') `
        -Destination (Join-Path $licenseDirectory 'Windows-TSF-LICENSE.txt')
    Copy-Item -LiteralPath (
        Join-Path $repositoryRoot 'DataSource\chichi77Collection\LICENSE.txt') `
        -Destination (Join-Path $licenseDirectory `
            'chichi77Collection-LICENSE.txt')
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'THIRD-PARTY-NOTICES.md') `
        -Destination $licenseDirectory
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'LICENSES\OpenVanilla-HanConvert.txt') `
        -Destination $licenseDirectory
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'Source\Shared\Unicode-LICENSE.txt') `
        -Destination $licenseDirectory
    Copy-Item -LiteralPath $licenseDirectory -Destination $payloadDirectory -Recurse
    if ($Signed) {
        $tool = Resolve-SignTool -RequestedPath $SignToolPath
        $peFiles = @(Get-ChildItem -LiteralPath $payloadDirectory -File -Recurse |
            Where-Object { $_.Extension -in @('.exe', '.dll') })
        $signer = (Get-AuthenticodeSignature -LiteralPath $peFiles[0].FullName).SignerCertificate.Thumbprint
        if (-not $signer) { throw 'ZIP payload is not signed.' }
        foreach ($file in $peFiles) {
            Invoke-VerifySignature -FilePath $file.FullName -ToolPath $tool -ExpectedThumbprint $signer
        }
    }
    New-KeyKeyPackageManifest -PackageDirectory $packageRoot -Version $Version `
        -Architecture $Architecture -Signed ([bool]$Signed)

    [ordered]@{
        name = 'chichi77 KeyKey'
        version = $Version
        architecture = $Architecture
    } | ConvertTo-Json | Set-Content -LiteralPath `
        (Join-Path $packageRoot 'PackageInfo.json') -Encoding UTF8

    if (Test-Path -LiteralPath $zipPath -PathType Leaf) {
        Remove-Item -LiteralPath $zipPath -Force
    }
    Compress-Archive -LiteralPath $packageRoot -DestinationPath $zipPath `
        -CompressionLevel Optimal
    $hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path -Leaf $zipPath)" | Set-Content -LiteralPath "$zipPath.sha256" -Encoding ascii
}
finally {
    if (Test-Path -LiteralPath $temporaryRoot -PathType Container) {
        $resolvedStage = (Resolve-Path -LiteralPath $temporaryRoot).Path
        $resolvedTemp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
        if ([IO.Path]::GetDirectoryName($resolvedStage) -ne $resolvedTemp -or
            [IO.Path]::GetFileName($resolvedStage) -notmatch '^chichi77-keykey-package-[0-9a-f]{32}$' -or
            ((Get-Item -LiteralPath $resolvedStage).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Refusing to remove an unexpected package staging path.'
        }
        Remove-Item -LiteralPath $temporaryRoot -Recurse -Force
    }
}

Write-Host "Created Windows installation package:"
Write-Host $zipPath
