[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateScript({ Test-Path -LiteralPath $_ -PathType Leaf })]
    [string] $DllPath,

    [switch] $Unregister
)

$ErrorActionPreference = 'Stop'
$resolvedDll = (Resolve-Path -LiteralPath $DllPath).Path

function Get-PeMachine {
    param([Parameter(Mandatory = $true)][string] $Path)

    $stream = [IO.File]::Open($Path, [IO.FileMode]::Open,
        [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    try {
        $reader = New-Object IO.BinaryReader($stream)
        if ($reader.ReadUInt16() -ne 0x5A4D) {
            throw "Not a Windows PE file: $Path"
        }
        $stream.Position = 0x3C
        $peOffset = $reader.ReadInt32()
        $stream.Position = $peOffset
        if ($reader.ReadUInt32() -ne 0x00004550) {
            throw "Invalid Windows PE signature: $Path"
        }
        return $reader.ReadUInt16()
    }
    finally {
        $stream.Dispose()
    }
}

function Test-Administrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Administrator)) {
    $arguments = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -DllPath "{1}"' `
        -f $PSCommandPath, $resolvedDll
    if ($Unregister) {
        $arguments += ' -Unregister'
    }
    $process = Start-Process -FilePath 'powershell.exe' -ArgumentList $arguments `
        -Verb RunAs -Wait -PassThru
    exit $process.ExitCode
}

$systemDirectory = [Environment]::SystemDirectory
$machine = Get-PeMachine -Path $resolvedDll
if ($machine -notin @(0x014c, 0x8664, 0xaa64)) { throw 'Unsupported TSF PE architecture.' }
if ($machine -eq 0xaa64) {
    if ([IO.Path]::GetFileName($resolvedDll) -ne 'KeyKeyTsf_arm64x.dll') {
        throw 'Register the ARM64X router rather than an ARM64 implementation DLL.'
    }
    . (Join-Path $PSScriptRoot 'Packaging\PeValidation.ps1')
    Assert-KeyKeyPe -Path $resolvedDll -Machine 0xaa64 -Arm64X
}
$regsvr32 = if ($machine -eq 0x014C -and [Environment]::Is64BitOperatingSystem) {
    Join-Path $env:SystemRoot 'SysWOW64\regsvr32.exe'
}
elseif ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
    Join-Path $env:SystemRoot 'Sysnative\regsvr32.exe'
}
else {
    Join-Path $env:SystemRoot 'System32\regsvr32.exe'
}

if (-not $Unregister) {
    # Modern Windows text hosts run with an app-container identity. Grant the
    # built-in ALL APPLICATION PACKAGES SID read-only access to the TIP and its
    # runtime data so Start/Search can load the DLL and open KeyKey.db.
    $moduleDirectory = Split-Path -Parent $resolvedDll
    $icacls = Join-Path $systemDirectory 'icacls.exe'
    $readableFiles = @(
        $resolvedDll,
        (Join-Path $moduleDirectory 'KeyKeySettings.exe')
    )
    if ($machine -eq 0xaa64) {
        $readableFiles += @((Join-Path $moduleDirectory 'KeyKeyTsf_arm64.dll'), (Join-Path $moduleDirectory 'KeyKeyTsf_x64.dll'))
    }
    foreach ($file in $readableFiles) {
        if (Test-Path -LiteralPath $file -PathType Leaf) {
            & $icacls $file /grant '*S-1-15-2-1:(RX)' /q
            if ($LASTEXITCODE -ne 0) {
                throw "Could not grant app-container read access to: $file"
            }
        }
    }

    $databaseDirectory = Join-Path $moduleDirectory 'Databases'
    if (Test-Path -LiteralPath $databaseDirectory -PathType Container) {
        & $icacls $databaseDirectory /grant '*S-1-15-2-1:(OI)(CI)(RX)' /q
        if ($LASTEXITCODE -ne 0) {
            throw "Could not grant app-container read access to: $databaseDirectory"
        }
    }
}

$arguments = @('/s')
if ($Unregister) {
    $arguments += '/u'
}
$argumentString = ($arguments -join ' ') + ' "{0}"' -f $resolvedDll
$registrationProcess = Start-Process -FilePath $regsvr32 `
    -ArgumentList $argumentString -WindowStyle Hidden -Wait -PassThru
if ($registrationProcess.ExitCode -ne 0) {
    throw "regsvr32 failed with exit code $($registrationProcess.ExitCode)."
}

$operation = if ($Unregister) { 'Unregistered' } else { 'Registered' }
# Keep this script ASCII-only because Windows PowerShell 5 treats UTF-8 files
# without a BOM as the current ANSI code page. The registered profile itself
# still uses the Unicode description from Guids.h.
Write-Host "$operation KeyKey TSF: $resolvedDll"
