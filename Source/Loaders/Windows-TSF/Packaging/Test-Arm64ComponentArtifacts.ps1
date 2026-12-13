#requires -Version 7.2
# Inspect published ARM64 bundles and managed/native contracts without loading them.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string] $BuildDirectory,
    [Parameter(Mandatory = $true)][string] $OutputDirectory,
    [string] $Python = 'python',
    [string] $DumpbinPath,
    [string] $RepositoryRoot = ([IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../../..'))),
    [string] $UpdateConfig,
    [string] $SdkArchive,
    [string] $TestArtifactsDirectory
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Reflection.Metadata
$repository = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$build = (Resolve-Path -LiteralPath $BuildDirectory).Path
$runtime = if (Test-Path (Join-Path $build 'KeyKeySettings.exe')) { $build } else { Join-Path $build 'Release' }
$output = [IO.Path]::GetFullPath($OutputDirectory)
if (-not $UpdateConfig) { $UpdateConfig = $env:KEYKEY_UPDATE_CONFIG }
if (-not $UpdateConfig) { $UpdateConfig = Join-Path $repository 'update/config.json' }
if (-not $DumpbinPath) {
    $command = Get-Command dumpbin.exe -ErrorAction SilentlyContinue
    if ($command) { $DumpbinPath = $command.Source }
}
if (-not $DumpbinPath) {
    # Use the toolchain selected by this build, including native ARM64 hosts.
    foreach ($directory in @($build, (Split-Path -Parent $runtime)) | Select-Object -Unique) {
        $cache = Join-Path $directory 'CMakeCache.txt'
        if (-not (Test-Path -LiteralPath $cache)) { continue }
        $linker = Select-String -LiteralPath $cache -Pattern '^CMAKE_LINKER:FILEPATH=(.+)$' | Select-Object -First 1
        if ($linker) {
            $candidate = Join-Path (Split-Path -Parent $linker.Matches[0].Groups[1].Value) 'dumpbin.exe'
            if (Test-Path -LiteralPath $candidate) { $DumpbinPath = $candidate; break }
        }
    }
}
if (-not $DumpbinPath) { throw 'Pass -DumpbinPath or use a configured MSVC build/developer shell.' }
$DumpbinPath = (Get-Command $DumpbinPath -ErrorAction Stop).Source
$arguments = @((Join-Path $PSScriptRoot 'arm64_component_artifacts.py'), '--build-directory', $runtime,
    '--output-directory', $output, '--repository-root', $repository)
if ($SdkArchive) { $arguments += @('--sdk-archive', $SdkArchive) }
if ($TestArtifactsDirectory) { $arguments += @('--test-artifacts-directory', $TestArtifactsDirectory) }
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw 'ARM64 bundle/SDK artifact inspection failed.' }

function Assert-Artifact([bool] $Condition, [string] $Message) {
    if (-not $Condition) { throw $Message }
}
function Read-Metadata([string] $Path) {
    $stream = [IO.File]::OpenRead($Path)
    $pe = [Reflection.PortableExecutable.PEReader]::new($stream)
    try {
        $reader = [Reflection.Metadata.PEReaderExtensions]::GetMetadataReader($pe)
        $assembly = $reader.GetAssemblyDefinition()
        $imports = foreach ($handle in $reader.MethodDefinitions) {
            $method = $reader.GetMethodDefinition($handle)
            if (($method.Attributes -band [Reflection.MethodAttributes]::PinvokeImpl) -eq 0) { continue }
            $import = $method.GetImport()
            [ordered]@{ method = $reader.GetString($method.Name); module = $reader.GetString($reader.GetModuleReference($import.Module).Name)
                entry_point = $reader.GetString($import.Name); attributes = $import.Attributes.ToString() }
        }
        $resources = foreach ($handle in $reader.ManifestResources) {
            $resource = $reader.GetManifestResource($handle)
            if (-not $resource.Implementation.IsNil) { continue }
            $blob = $pe.GetSectionData($pe.PEHeaders.CorHeader.ResourcesDirectory.RelativeVirtualAddress).GetReader()
            $blob.Offset = [int]$resource.Offset
            $length = $blob.ReadInt32()
            $bytes = $blob.ReadBytes($length)
            [ordered]@{ name = $reader.GetString($resource.Name); length = $bytes.Length
                sha256 = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant() }
        }
        return [ordered]@{ name = $reader.GetString($assembly.Name); version = $assembly.Version.ToString()
            imports = @($imports); resources = @($resources) }
    } finally { $pe.Dispose(); $stream.Dispose() }
}
function Read-Exports([string] $Path) {
    $lines = & $DumpbinPath /nologo /exports $Path
    if ($LASTEXITCODE -ne 0) { throw 'dumpbin failed.' }
    foreach ($line in $lines) {
        if ($line -match '^\s+\d+\s+[0-9A-Fa-f]+\s+[0-9A-Fa-f]+\s+(\S+)') { $Matches[1] }
    }
}
function Assert-Resource($Metadata, [string] $Name, [string] $Source) {
    $resource = @($Metadata.resources | Where-Object name -eq $Name)
    Assert-Artifact ($resource.Count -eq 1 -and $resource[0].sha256 -eq
        (Get-FileHash -LiteralPath $Source -Algorithm SHA256).Hash.ToLowerInvariant()) "Embedded resource differs from its source: $Name"
}
$settings = Read-Metadata (Join-Path $output 'KeyKeySettings.dll')
$deployment = Read-Metadata (Join-Path $output 'KeyKeyDeployment.dll')
. (Join-Path $PSScriptRoot 'Get-ProductVersion.ps1')
$parts = @((Get-KeyKeyProductVersion -CMakePath (Join-Path $repository 'Source/Loaders/Windows-TSF/CMakeLists.txt')).Split('.'))
while ($parts.Count -lt 4) { $parts += '0' }
$version = $parts -join '.'
Assert-Artifact ($settings.name -eq 'KeyKeySettings' -and $deployment.name -eq 'KeyKeyDeployment' -and
    $settings.version -eq $version -and $deployment.version -eq $version) 'Unexpected product assembly identity/version.'
Assert-Resource $settings 'KeyKey.UpdateConfig' $UpdateConfig
Assert-Resource $deployment 'KeyKey.ModelManifest.json' (Join-Path $repository 'DataSource/AISyntheticBigram/smart-mandarin-model-manifest.json')
Assert-Artifact (@($settings.resources | Where-Object name -eq 'KeyKeySettings.g.resources').Count -eq 1) 'Compiled WPF resources are missing.'
$checkedImports = foreach ($module in @('WinSparkle.dll', 'KeyKeySettingsBackend.dll')) {
    $imports = @($settings.imports | Where-Object module -eq $module)
    $exports = @(Read-Exports (Join-Path $runtime $module))
    Assert-Artifact ($imports.Count -gt 0 -and $exports.Count -gt 0) "Missing imports/exports for $module."
    foreach ($import in $imports) {
        Assert-Artifact ($exports -ccontains $import.entry_point) "Missing $module export: $($import.entry_point)"
        Assert-Artifact ($import.attributes -match 'CallingConventionCDecl') "Unexpected calling convention: $($import.method)"
    }
    [ordered]@{ module = $module; imports_matched = $imports.Count; exports = $exports.Count }
}
$report = Get-Content (Join-Path $output 'component-artifacts.json') -Raw | ConvertFrom-Json -AsHashtable
$report.managed_assemblies = @($settings, $deployment)
$report.checked_native_imports = @($checkedImports)
$report | ConvertTo-Json -Depth 12 | Set-Content (Join-Path $output 'verification-report.json') -Encoding UTF8
'Passed ARM64 bundle contents, WPF resources, embedded configuration/model and native P/Invoke export contracts.'
