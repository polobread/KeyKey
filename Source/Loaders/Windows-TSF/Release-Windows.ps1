# Local signing/repackaging only. Build and test with the shared PowerShell in Actions.
[CmdletBinding()]
param(
    [ValidateSet('Sign', 'Publish')][string] $Action = 'Sign',
    [Parameter(Mandatory = $true)][ValidatePattern('^[1-9][0-9]*$')][string] $RunId,
    [Parameter(Mandatory = $true)][ValidatePattern('^v[0-9]+\.[0-9]+\.[0-9]+(?:-beta[1-9][0-9]*)?$')][string] $ReleaseTag,
    [string] $Python = 'python',
    [string] $OutputDirectory,
    [string] $MakensisPath,
    [string] $SignToolPath,
    [ValidateSet('CurrentUser', 'LocalMachine')][string] $CertificateStoreLocation = 'CurrentUser',
    [uri] $TimestampUrl = 'http://time.certum.pl',
    [ValidateSet('desktop', 'arm64')][string] $Profile = 'desktop'
)
$ErrorActionPreference = 'Stop'
$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
$helper = Join-Path $repositoryRoot '.github\scripts\windows-signing.py'
if (-not $OutputDirectory) {
    $suffix = if ($Profile -eq 'arm64') { '-arm64' } else { '' }
    $OutputDirectory = Join-Path $repositoryRoot "update\out\local-release\$RunId-$ReleaseTag$suffix"
}
$releaseDirectory = [IO.Path]::GetFullPath($OutputDirectory)
$ignored = & git -C $repositoryRoot check-ignore -- $releaseDirectory
if ($LASTEXITCODE -ne 0) { throw 'Release output directory must be ignored by Git (use update/out/local-release).' }
function Invoke-ReleaseHelper {
    param([string[]] $Arguments)
    if ($Profile -eq 'arm64') { $Arguments += @('--profile', 'arm64') }
    $helperOutput = & $Python $helper @Arguments
    if ($LASTEXITCODE -ne 0) { throw 'Windows release operation stopped. No signing credentials were recorded.' }
    return $helperOutput
}
if ($Action -eq 'Publish') {
    $context = Get-Content -LiteralPath (Join-Path $releaseDirectory 'context.json') -Raw | ConvertFrom-Json
    if ($context.release_tag -ne $ReleaseTag -or [string]$context.run_id -ne $RunId) { throw 'Release directory belongs to another run/tag.' }
    if (($Profile -eq 'arm64') -ne ($context.profile -eq 'arm64')) { throw 'Release directory belongs to another architecture profile.' }
    $receiptSuffix = if ($Profile -eq 'arm64') { 'windows-arm64-build-info.json' } else { 'windows-build-info.json' }
    $infoPath = Join-Path $releaseDirectory "signed\chichi77-KeyKey-$($context.version)-$receiptSuffix"
    $info = Get-Content -LiteralPath $infoPath -Raw | ConvertFrom-Json
    Write-Host "Release: $ReleaseTag; local source: $($context.source_sha)"
    foreach ($asset in $info.assets) { Write-Host "$($asset.name): $($asset.sha256)" }
    $digest = (Get-FileHash -LiteralPath $infoPath -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Host "Build-info SHA-256 (binds all release files): $digest"
    if ($Profile -eq 'arm64') {
        Write-Host 'Confirm ARM64 EXE and ZIP passed native Windows 11 ARM64 installation, upgrade, input and removal checks.'
    } else {
        Write-Host 'Confirm EXE and both ZIPs passed clean-VM installation, upgrade, input and removal checks.'
    }
    $confirmation = Read-Host "Type PUBLISH $ReleaseTag $digest to upload and request the CDN mirror"
    if ($confirmation -cne "PUBLISH $ReleaseTag $digest") { throw 'Publication was not approved.' }
    Invoke-ReleaseHelper -Arguments @('publish', '--tag', $ReleaseTag, '--directory', $releaseDirectory, '--approved-sha256', $digest)
    return
}
$context = (Invoke-ReleaseHelper -Arguments @('download', '--run-id', $RunId, '--tag', $ReleaseTag, '--directory', $releaseDirectory)) | ConvertFrom-Json
Write-Host "Verified unsigned CI inputs: run $RunId; source $($context.source_sha)"
Invoke-ReleaseHelper -Arguments @('verify-built', '--directory', $releaseDirectory)
$context = Get-Content -LiteralPath (Join-Path $releaseDirectory 'context.json') -Raw | ConvertFrom-Json
if ($context.release_tag -ne $ReleaseTag -or [string]$context.run_id -ne $RunId) { throw 'Release directory belongs to another run/tag.' }
$signedDirectory = Join-Path $releaseDirectory 'signed'
if (Test-Path -LiteralPath $signedDirectory) { throw 'Signing output already exists. Preserve it; use a fresh release directory for a new attempt.' }
. (Join-Path $PSScriptRoot 'Packaging\Authenticode.ps1')
$tool = Resolve-SignTool -RequestedPath $SignToolPath
Write-Host 'Connect SimplySign Desktop using your phone token. Enter any PIN only in the provider dialog.'
$secureThumbprint = Read-SigningCertificateIdentifier -StoreLocation $CertificateStoreLocation
$thumbprintPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureThumbprint)
$thumbprint = $null
try {
    $thumbprint = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($thumbprintPointer) -replace '[^0-9A-Fa-f]', ''
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($thumbprintPointer)
    $secureThumbprint.Dispose()
}
try {
    if ($thumbprint.Length -ne 40) { throw 'Invalid certificate identifier.' }
    Assert-SigningCertificate -Thumbprint $thumbprint -StoreLocation $CertificateStoreLocation
    # Keep the authenticated build snapshot intact; sign disposable copies.
    $signedInputs = Join-Path $releaseDirectory ('signed-inputs-' + [Guid]::NewGuid().ToString('N'))
    Copy-Item -LiteralPath (Join-Path $releaseDirectory 'inputs') -Destination $signedInputs -Recurse
    $peFiles = @(Get-ChildItem -LiteralPath $signedInputs -File -Recurse | Where-Object { $_.Extension -in @('.exe', '.dll') })
    Invoke-SignFiles -FilePath $peFiles.FullName -ToolPath $tool -Thumbprint $thumbprint -Rfc3161TimestampUrl $TimestampUrl -StoreLocation $CertificateStoreLocation
    foreach ($file in $peFiles) {
        Invoke-VerifySignature -FilePath $file.FullName -ToolPath $tool -ExpectedThumbprint $thumbprint
    }
    $packageArguments = @{
        BuildDirectory = Join-Path $signedInputs 'x64'; X86BuildDirectory = Join-Path $signedInputs 'x86'
        OutputDirectory = $signedDirectory; Version = $context.version
        TimestampUrl = $TimestampUrl; CertificateStoreLocation = $CertificateStoreLocation
        CertificateThumbprint = $thumbprint; SignToolPath = $tool; UseSignedPayload = $true
    }
    if ($Profile -eq 'arm64') {
        $packageArguments.Architecture = 'arm64'
        $packageArguments.Arm64BuildDirectory = Join-Path $signedInputs 'arm64'
    }
    if ($MakensisPath) { $packageArguments.MakensisPath = $MakensisPath }
    & (Join-Path $PSScriptRoot 'Package-Store-Windows.ps1') @packageArguments
    $zipArchitectures = if ($Profile -eq 'arm64') { @('arm64') } else { @('x64', 'x86') }
    foreach ($architecture in $zipArchitectures) {
        $zipArguments = @{
            BuildDirectory = Join-Path $signedInputs 'x64'; X86BuildDirectory = Join-Path $signedInputs 'x86'
            OutputDirectory = $signedDirectory; Version = $context.version; Architecture = $architecture
            Signed = $true; SignToolPath = $tool
        }
        if ($Profile -eq 'arm64') { $zipArguments.Arm64BuildDirectory = Join-Path $signedInputs 'arm64' }
        & (Join-Path $PSScriptRoot 'Package-Windows.ps1') @zipArguments
    }
} finally {
    $thumbprint = $null
    if ($packageArguments) { $packageArguments.CertificateThumbprint = $null }
}
Invoke-ReleaseHelper -Arguments @('record', '--directory', $releaseDirectory)
Write-Host "Signed $Profile release files are ready at $signedDirectory"
Write-Host 'Complete VM acceptance, then use -Action Publish with the same run, tag and output directory.'
