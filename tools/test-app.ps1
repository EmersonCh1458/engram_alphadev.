# Build and run the Avalonia headless UI tests.
#
# xUnit v3's in-process runner is used directly because the DSH/Windows
# process environment makes the VSTest testhost's parent-exit callback fail
# with access denied. The executable is the supported xUnit v3 runner.
[CmdletBinding()]
param(
    [string]$Filter = ""
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$project = Join-Path $repo "app\Engram.App.Tests\Engram.App.Tests.csproj"
$exe = Join-Path $repo "app\Engram.App.Tests\bin\Debug\net10.0\Engram.App.Tests.exe"

dotnet build $project -c Debug --nologo | Out-Host
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$args = @()
if (-not [string]::IsNullOrWhiteSpace($Filter)) { $args += "--filter"; $args += $Filter }
& $exe @args
exit $LASTEXITCODE
