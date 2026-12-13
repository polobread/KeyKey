# Exercise ARM orchestration, a real C# compiler-lifetime probe and receipt staging.
param([string] $Python = 'python')
$ErrorActionPreference = 'Stop'
$frontend = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$repository = [IO.Path]::GetFullPath((Join-Path $frontend '..\..\..'))
$testRoot = Join-Path $frontend 'out\arm64-workflow-fixtures'
$fixture = Join-Path $testRoot ([Guid]::NewGuid().ToString('N').Substring(0, 8))
$fixtureFrontend = Join-Path $fixture 'Source\Loaders\Windows-TSF'
$oldActions = $env:GITHUB_ACTIONS
$oldConfig = $env:KEYKEY_UPDATE_CONFIG
$oldTemp = $env:TEMP
$oldTmp = $env:TMP
$oldShortPaths = $env:KEYKEY_TEST_REQUIRE_SHORT_PATHS
$oldCompilerEnvironment = @{}
foreach ($name in @('UseSharedCompilation', 'MSBUILDDISABLENODEREUSE', 'DOTNET_CLI_USE_MSBUILD_SERVER')) {
    $oldCompilerEnvironment[$name] = [Environment]::GetEnvironmentVariable($name)
}
$compilerProbeDotnet = (Get-Command dotnet -ErrorAction Stop).Source
$global:keykeyArm64FixtureCalls = [Collections.Generic.List[string]]::new()
$global:keykeyArm64FixtureFault = ''
$global:keykeyArm64FixtureLock = $null
try {
    foreach ($relative in @('Source/Loaders/Windows-TSF/CMakeLists.txt', 'Source/Loaders/Windows-TSF/Packaging/Get-ProductVersion.ps1',
        '.github/scripts/windows-signing.py', 'update/prepare.py', 'update/channels.py', 'update/config.json')) {
        $target = Join-Path $fixture $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $repository $relative) -Destination $target
    }
    $scriptPath = Join-Path $frontend 'Build-WindowsArm64Release.ps1'
    $tokens = $null; $errors = $null
    $ast = [Management.Automation.Language.Parser]::ParseFile($scriptPath, [ref]$tokens, [ref]$errors)
    if ($errors.Count) { throw 'ARM64 build script has parse errors.' }
    $replacements = @{
        'Get-Arm64BuildHost' = @'
function Get-Arm64BuildHost {
    return @{ os = 'windows'; os_architecture = 'arm64'; process_architecture = 'arm64'; cargo_host = 'aarch64-pc-windows-msvc' }
}
'@
        'New-Arm64TestTemp' = @'
function New-Arm64TestTemp {
    $directory = Join-Path $repository ('KeyKey ARM64 tests ' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    return $directory
}
'@
        'Invoke-Checked' = @'
function Invoke-Checked {
    param([string] $Name, [string] $Program, [string[]] $Arguments)
    $global:keykeyArm64FixtureCalls.Add($Name)
    if ($Name -eq 'update-config') {
        & $Program @Arguments
        if ($LASTEXITCODE -ne 0) { throw 'Fixture update configuration failed.' }
    } elseif ($Name -eq 'build-arm64' -or $Name -like 'build-*-compat') {
        $arch = if ($Name -eq 'build-arm64') { 'arm64' } else { $Name.Split('-')[1] }
        $names = if ($arch -eq 'arm64') {
            @('KeyKeyTsf.dll','KeyKeyTsf_arm64x.dll','KeyKeySettings.exe','KeyKeySettingsBackend.dll','KeyKeyDeployment.exe',
                'WinSparkle.dll','WinSparkle-LICENSE.txt','Databases/KeyKey.db')
        } elseif ($arch -eq 'x64') { @('KeyKeyTsf.dll','KeyKeyRegistration.exe','Databases/KeyKey.db') }
        else { @('KeyKeyTsf.dll','KeyKeyRegistration.exe') }
        foreach ($runtimeName in $names) {
            $path = Join-Path $output "$arch/Release/$runtimeName"
            New-Item -ItemType Directory -Path (Split-Path -Parent $path) -Force | Out-Null
            [IO.File]::WriteAllText($path, "synthetic $arch/$runtimeName")
        }
        if ($arch -eq 'arm64') {
            $path = Join-Path $output 'arm64/guanyinma/Guanyinma-NOTICES.txt'
            New-Item -ItemType Directory -Path (Split-Path -Parent $path) -Force | Out-Null
            [IO.File]::WriteAllText($path, 'synthetic core notices')
        } elseif ($Arguments -contains 'KeyKeySettings' -or $Arguments -notcontains '--target') {
            throw 'Compatibility builds must select only the required native targets.'
        }
    } elseif ($Name -eq 'arm64-managed-artifacts') {
        if ($Arguments -notcontains 'Packaging/Test-Arm64ComponentArtifacts.ps1' -or
            $Arguments[[Array]::IndexOf($Arguments, '-BuildDirectory') + 1] -ne (Join-Path $output 'arm64')) {
            throw 'Published ARM64 component validation was not connected to the ARM64 build.'
        }
        if ($global:keykeyArm64FixtureFault -in @('locked-cleanup', 'primary-and-cleanup')) {
            $global:keykeyArm64FixtureLock = [IO.File]::Open((Join-Path $env:TEMP 'locked analyzer.dll'),
                [IO.FileMode]::Create, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        }
        if ($global:keykeyArm64FixtureFault -in @('managed-artifacts', 'primary-and-cleanup')) {
            throw 'Fixture component validation failed.'
        }
    } elseif ($Name -eq 'settings' -and -not $global:keykeyArm64FixtureFault) {
        # Publish/test commands must propagate the compiler lifetime policy to
        # a real child MSBuild. Its analyzer TEMP must be removable afterwards.
        $probe = Join-Path $env:TEMP 'compiler probe'
        New-Item -ItemType Directory -Path $probe | Out-Null
        '<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net10.0</TargetFramework><NuGetAudit>false</NuGetAudit></PropertyGroup>
  <Target Name="RecordCompilerPolicy" BeforeTargets="CoreCompile">
    <WriteLinesToFile File="$(MSBuildProjectDirectory)/compiler-policy.txt"
      Lines="$(UseSharedCompilation)|$(MSBUILDDISABLENODEREUSE)|$(DOTNET_CLI_USE_MSBUILD_SERVER)" Overwrite="true" />
  </Target>
</Project>' | Set-Content -LiteralPath (Join-Path $probe 'probe.csproj')
        'public static class Probe { public static int Value => 42; }' | Set-Content -LiteralPath (Join-Path $probe 'Probe.cs')
        & $compilerProbeDotnet build (Join-Path $probe 'probe.csproj') --configuration Release *> (Join-Path $output 'compiler-probe.log')
        if ($LASTEXITCODE -ne 0) { throw 'Real compiler lifetime probe did not build.' }
        if ((Get-Content (Join-Path $probe 'compiler-policy.txt') -Raw).Trim() -ne 'false|1|0') {
            throw 'Child MSBuild did not receive the bounded compiler/server lifetime policy.'
        }
    } elseif ($Name -like 'ctest-*') {
        $path = $Arguments[[Array]::IndexOf($Arguments, '--output-junit') + 1]
        $required = if ($Name -eq 'ctest-arm64') { $requiredArm64 } else { $requiredCompat }
        $xml = '<testsuite>'
        foreach ($test in $required) {
            if ($Name -eq 'ctest-arm64' -and $test -eq $required[0] -and $global:keykeyArm64FixtureFault -eq 'missing') { continue }
            $xml += '<testcase name="' + $test + '">'
            if ($Name -eq 'ctest-arm64' -and $test -eq $required[0] -and $global:keykeyArm64FixtureFault -eq 'skip') { $xml += '<skipped/>' }
            $xml += '</testcase>'
        }
        $xml += '</testsuite>'
        [IO.File]::WriteAllText($path, $xml)
    } elseif ($Name -in @('unsigned-arm64-zip', 'unsigned-arm64-setup')) {
        foreach ($option in @('-BuildDirectory','-X86BuildDirectory','-Arm64BuildDirectory')) {
            if ($Arguments -notcontains $option) { throw "Missing package build directory: $option" }
        }
        if ($Arguments[[Array]::IndexOf($Arguments, '-Architecture') + 1] -ne 'arm64') { throw 'Wrong package architecture.' }
        if ($Name -eq 'unsigned-arm64-setup' -and $Arguments -notcontains '-UnsignedTest') { throw 'Fixture requested real signing.' }
        $suffix = if ($Name -eq 'unsigned-arm64-zip') { '.zip' } else { '-setup.unsigned.exe' }
        $path = Join-Path $output "unsigned/chichi77-KeyKey-$version-windows-arm64$suffix"
        New-Item -ItemType Directory -Path (Split-Path -Parent $path) -Force | Out-Null
        [IO.File]::WriteAllText($path, 'synthetic unsigned package')
        [IO.File]::WriteAllText($path + '.sha256', 'synthetic checksum')
    } elseif ($Name -eq 'updater-arm64') {
        if ($Arguments[[Array]::IndexOf($Arguments, '-r') + 1] -ne 'win-arm64' -or $Arguments -notcontains '--native') {
            throw 'ARM updater tests must execute the native ARM64 runtime.'
        }
    } elseif ($Name -eq 'deployment' -and $Arguments -notcontains '--arm64-router') {
        throw 'Deployment checks must validate the linker-produced ARM64X router.'
    }
    $checks.Add([ordered]@{ name = $Name; passed = $true })
}
'@
    }
    $text = [IO.File]::ReadAllText($scriptPath)
    $functions = @($ast.FindAll({ param($node)
        $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -in $replacements.Keys
    }, $true) | Sort-Object { $_.Extent.StartOffset } -Descending)
    if ($functions.Count -ne $replacements.Count) { throw 'Cannot isolate ARM build orchestration dependencies.' }
    foreach ($function in $functions) {
        $text = $text.Substring(0, $function.Extent.StartOffset) + $replacements[$function.Name] + $text.Substring($function.Extent.EndOffset)
    }
    $fixtureScript = Join-Path $fixtureFrontend 'Build-WindowsArm64Release.ps1'
    [IO.File]::WriteAllText($fixtureScript, $text, [Text.UTF8Encoding]::new($false))
    $nsis = Join-Path $fixture 'nsis.ps1'
    "'v3.12'; `$global:LASTEXITCODE = 0" | Set-Content -LiteralPath $nsis
    function cmake {}
    function ctest {}
    function ruby {}
    function dotnet {}
    function rustup {}
    $env:GITHUB_ACTIONS = 'false'
    foreach ($fault in @('', 'skip', 'missing', 'managed-artifacts', 'locked-cleanup', 'primary-and-cleanup')) {
        $global:keykeyArm64FixtureFault = $fault
        $global:keykeyArm64FixtureCalls.Clear()
        $output = Join-Path $fixture $(if ($fault) { $fault } else { 'ok' })
        $failed = $false
        try { & $fixtureScript -OutputDirectory $output -Python $Python -MakensisPath $nsis }
        catch {
            $expected = switch ($fault) {
                'skip' { 'must all execute and pass' }
                'missing' { 'must all execute and pass' }
                'managed-artifacts' { 'Fixture component validation failed' }
                'locked-cleanup' { 'RemoveFileSystemItem|UnauthorizedAccess|IOException' }
                'primary-and-cleanup' { 'Fixture component validation failed' }
                default { '^$' }
            }
            $actual = if ($fault -eq 'locked-cleanup') { $_.FullyQualifiedErrorId + ' ' + $_.Exception.GetType().FullName } else { $_.Exception.Message }
            if (-not $fault -or $actual -notmatch $expected) { throw }
            $failed = $true
        } finally {
            if ($global:keykeyArm64FixtureLock) {
                $global:keykeyArm64FixtureLock.Dispose()
                $global:keykeyArm64FixtureLock = $null
            }
        }
        if ($env:KEYKEY_UPDATE_CONFIG -ne $oldConfig -or $env:TEMP -ne $oldTemp -or $env:TMP -ne $oldTmp -or $env:KEYKEY_TEST_REQUIRE_SHORT_PATHS -ne $oldShortPaths) {
            throw 'ARM orchestration leaked its isolated test environment.'
        }
        foreach ($name in $oldCompilerEnvironment.Keys) {
            if ([Environment]::GetEnvironmentVariable($name) -cne $oldCompilerEnvironment[$name]) {
                throw "ARM orchestration leaked compiler environment: $name"
            }
        }
        if ($fault) {
            if (-not $failed -or (Test-Path (Join-Path $output 'artifact'))) { throw 'Failed validation/cleanup reached the signing artifact.' }
            continue
        }
        $manifest = Get-Content (Join-Path $output 'artifact/signing-inputs.json') -Raw | ConvertFrom-Json
        $report = Get-Content (Join-Path $output 'artifact/build-checks.json') -Raw | ConvertFrom-Json
        if ($manifest.profile -ne 'arm64' -or $manifest.schema -ne 4 -or $manifest.build_source -ne 'local') { throw 'ARM artifact lost its architecture profile.' }
        $names = @($manifest.files.PSObject.Properties.Name)
        if ($names -notcontains 'inputs/arm64/KeyKeyTsf_arm64x.dll' -or $names -notcontains 'inputs/x64/KeyKeyTsf.dll' -or
            $names -notcontains 'inputs/x86/KeyKeyRegistration.exe' -or @($names | Where-Object { $_ -like 'unsigned/*' }).Count -ne 4) {
            throw 'ARM artifact omitted its compatibility payload or contains desktop packages.'
        }
        if (@($report.test_results.arm64).Count -ne 10 -or @($report.test_results.x64).Count -ne 3 -or @($report.test_results.x86).Count -ne 2) { throw 'Required architecture reports were not preserved.' }
        foreach ($required in @('configure-arm64','build-arm64','arm64-managed-artifacts','ctest-arm64','build-x64-compat','ctest-x64-compat','build-x86-compat','ctest-x86-compat',
            'arm64x-x64-runtime','shared-arm64-x64','shared-x64-arm64','shared-arm64-x86','shared-x86-arm64','shared-managed-arm64','updater-arm64',
            'arm64-packaging','unsigned-arm64-zip','unsigned-arm64-setup','unsigned-packages')) {
            if (@($global:keykeyArm64FixtureCalls | Where-Object { $_ -eq $required }).Count -ne 1) { throw "Missing/duplicated ARM64 step: $required" }
        }
    }
} finally {
    $env:GITHUB_ACTIONS = $oldActions
    $env:KEYKEY_UPDATE_CONFIG = $oldConfig
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    $env:KEYKEY_TEST_REQUIRE_SHORT_PATHS = $oldShortPaths
    foreach ($name in $oldCompilerEnvironment.Keys) {
        if ($null -eq $oldCompilerEnvironment[$name]) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
        else { Set-Item -LiteralPath "Env:$name" -Value $oldCompilerEnvironment[$name] }
    }
    if ($global:keykeyArm64FixtureLock) { $global:keykeyArm64FixtureLock.Dispose() }
    Remove-Variable keykeyArm64FixtureCalls, keykeyArm64FixtureFault, keykeyArm64FixtureLock -Scope Global -ErrorAction SilentlyContinue
    Remove-Item Function:\cmake, Function:\ctest, Function:\ruby, Function:\dotnet, Function:\rustup -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $fixture) {
        $resolved = [IO.Path]::GetFullPath($fixture)
        if ([IO.Path]::GetDirectoryName($resolved) -ne $testRoot -or [IO.Path]::GetFileName($resolved) -notmatch '^[0-9a-f]{8}$') { throw 'Unexpected ARM workflow fixture cleanup path.' }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
Write-Host 'Passed ARM64 receipt staging, compiler TEMP cleanup, locked-cleanup/primary failure preservation and required-check isolation tests.'
