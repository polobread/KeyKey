# Use the same non-loading verifier as the native deployment transaction.
if (-not ('KeyKey.Deployment.PortableExecutable' -as [type])) {
    Add-Type -Path (Join-Path $PSScriptRoot '..\Deployment\PortableExecutable.cs')
}
function Assert-KeyKeyPe {
    param([Parameter(Mandatory = $true)][string] $Path,
          [Parameter(Mandatory = $true)][uint16] $Machine,
          [switch] $Arm64X)
    [KeyKey.Deployment.PortableExecutable]::Verify($Path, $Machine, [bool]$Arm64X)
}
