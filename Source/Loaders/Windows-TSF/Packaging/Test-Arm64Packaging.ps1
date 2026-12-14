# Isolated packaging of synthetic PE roles plus the real linker-produced router.
# No executable from a package is launched and no TIP registration is modified.
param(
    [Parameter(Mandatory = $true)][string] $RouterPath,
    [Parameter(Mandatory = $true)][string] $MakensisPath,
    [string] $Python = 'python'
)
$ErrorActionPreference = 'Stop'
$frontend = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$repository = [IO.Path]::GetFullPath((Join-Path $frontend '..\..\..'))
$testRoot = Join-Path $frontend 'out\arm64-packaging-fixtures'
$fixture = Join-Path $testRoot ([Guid]::NewGuid().ToString('N'))
. (Join-Path $PSScriptRoot 'PeValidation.ps1')
Assert-KeyKeyPe -Path $RouterPath -Machine 0xaa64 -Arm64X
function Reject-Package {
    param([scriptblock] $Operation)
    $rejected = $false
    try { & $Operation | Out-Null } catch { $rejected = $true }
    if (-not $rejected) { throw 'An incorrect ARM64 payload was accepted.' }
}
try {
    foreach ($arch in @('x64', 'x86', 'arm64')) {
        $runtime = Join-Path $fixture $arch
        New-Item -ItemType Directory -Path (Join-Path $runtime 'Databases') -Force | Out-Null
        $machine = if ($arch -eq 'x64') { 0x8664 } elseif ($arch -eq 'x86') { 0x014c } else { 0xaa64 }
        $files = @('KeyKeyTsf.dll', 'KeyKeySettings.exe', 'KeyKeySettingsBackend.dll', 'KeyKeyDeployment.exe', 'WinSparkle.dll')
        if ($arch -eq 'x86') { $files += 'KeyKeyRegistration.exe' }
        foreach ($file in $files) {
            $bytes = New-Object byte[] 128
            $bytes[0] = 0x4d; $bytes[1] = 0x5a; $bytes[0x3c] = 0x40
            $bytes[0x40] = 0x50; $bytes[0x41] = 0x45
            $bytes[0x44] = $machine -band 255; $bytes[0x45] = $machine -shr 8
            [IO.File]::WriteAllBytes((Join-Path $runtime $file), $bytes)
        }
        Copy-Item -LiteralPath (Join-Path $repository 'Source\Distributions\Takao\CookedDatabase\KeyKey.db') -Destination (Join-Path $runtime 'Databases\KeyKey.db')
        'isolated updater notices' | Set-Content -LiteralPath (Join-Path $runtime 'WinSparkle-LICENSE.txt')
        New-Item -ItemType Directory -Path (Join-Path $runtime 'guanyinma') -Force | Out-Null
        'isolated core notices' | Set-Content -LiteralPath (Join-Path $runtime 'guanyinma\Guanyinma-NOTICES.txt')
    }
    $routerCopy = Join-Path $fixture 'arm64\KeyKeyTsf_arm64x.dll'
    Copy-Item -LiteralPath $RouterPath -Destination $routerCopy
    $arguments = @{
        Architecture = 'arm64'; BuildDirectory = Join-Path $fixture 'x64'
        X86BuildDirectory = Join-Path $fixture 'x86'; Arm64BuildDirectory = Join-Path $fixture 'arm64'
        OutputDirectory = Join-Path $fixture 'packages'
    }
    & (Join-Path $frontend 'Package-Windows.ps1') @arguments
    $zip = @(Get-ChildItem -LiteralPath $arguments.OutputDirectory -Filter '*-arm64.zip')
    if ($zip.Count -ne 1) { throw 'Missing ARM64 ZIP.' }
    & $Python (Join-Path $PSScriptRoot 'verify-package.py') $zip[0].FullName
    if ($LASTEXITCODE -ne 0) { throw 'ARM64 ZIP verification failed.' }
    & (Join-Path $frontend 'Package-Store-Windows.ps1') @arguments -UnsignedTest -MakensisPath $MakensisPath
    $installer = @(Get-ChildItem -LiteralPath $arguments.OutputDirectory -Filter '*-arm64-setup.unsigned.exe')
    if ($installer.Count -ne 1) { throw 'Missing ARM64 EXE.' }
    $hash = (Get-FileHash -LiteralPath $installer[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    if (-not (Get-Content -LiteralPath ($installer[0].FullName + '.sha256') -Raw).StartsWith($hash)) { throw 'Installer checksum mismatch.' }
    # The package must not accept a normal AA64 DLL as its dual-view router.
    Copy-Item -LiteralPath (Join-Path $fixture 'arm64\KeyKeyTsf.dll') -Destination $routerCopy -Force
    Reject-Package { & (Join-Path $frontend 'Package-Windows.ps1') @arguments }
    Copy-Item -LiteralPath $RouterPath -Destination $routerCopy -Force
    # Both router views must retain their exact implementation targets.
    foreach ($name in @('KeyKeyTsf_arm64.DllGetClassObject', 'KeyKeyTsf_x64.DllGetClassObject')) {
        $bytes = [IO.File]::ReadAllBytes($routerCopy)
        $text = [Text.Encoding]::ASCII.GetString($bytes)
        $at = $text.IndexOf($name, [StringComparison]::Ordinal)
        if ($at -lt 0) { throw 'Missing router target fixture.' }
        $bytes[$at] = [byte][char]'X'
        [IO.File]::WriteAllBytes($routerCopy, $bytes)
        Reject-Package { & (Join-Path $frontend 'Package-Windows.ps1') @arguments }
        Copy-Item -LiteralPath $RouterPath -Destination $routerCopy -Force
    }
    Copy-Item -LiteralPath (Join-Path $fixture 'x64\KeyKeySettingsBackend.dll') -Destination (Join-Path $fixture 'arm64\KeyKeySettingsBackend.dll') -Force
    Reject-Package { & (Join-Path $frontend 'Package-Windows.ps1') @arguments }
    Reject-Package { & (Join-Path $frontend 'Package-Store-Windows.ps1') @arguments -UnsignedTest -MakensisPath $MakensisPath }
    Write-Host 'Passed ARM64 ZIP/NSIS output, PE role separation, both router views and damaged router/backend rejection.'
}
finally {
    if (Test-Path -LiteralPath $fixture) {
        $resolved = (Resolve-Path -LiteralPath $fixture).Path
        if ([IO.Path]::GetDirectoryName($resolved) -ne $testRoot -or [IO.Path]::GetFileName($resolved) -notmatch '^[0-9a-f]{32}$') {
            throw 'Unexpected ARM64 fixture cleanup path.'
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
