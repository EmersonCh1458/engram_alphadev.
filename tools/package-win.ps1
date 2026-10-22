#requires -Version 7.0
<#
.SYNOPSIS
  Build the portable Windows bundle: self-contained desktop app + embedded
  Python + the engram package, zipped for double-click use.

.DESCRIPTION
  Layout inside the zip:

    Engram.exe                 desktop shell (self-contained .NET 10)
    runtime\python\*           CPython embeddable distribution
    runtime\site-packages\engram\  the core, imported by the embedded Python
    engram-web.cmd             double-click entry for the browser console
    LICENSE

  The embedded Python is pinned by SHA-256 so a mirrored or tampered archive
  cannot silently enter a release.

.PARAMETER OutDir
  Directory for the zip and SHA256SUMS.txt (default: <repo>\dist).

.PARAMETER Version
  Bundle/file version (default: <Version> from app/Engram.App.csproj).

.PARAMETER PythonVersion
  CPython embeddable version to download.

.PARAMETER PythonSha256
  Expected SHA-256 of the embeddable zip.

.PARAMETER SkipTests
  Skip the Python/Node/desktop test gates (CI runs them separately).
#>
[CmdletBinding()]
param(
    [string]$OutDir,
    [string]$Version,
    [string]$PythonVersion = "3.12.10",
    [string]$PythonSha256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
if (-not $OutDir) { $OutDir = Join-Path $repo "dist" }
$OutDir = [IO.Path]::GetFullPath($OutDir)

if (-not $Version) {
    $csproj = Get-Content -LiteralPath (Join-Path $repo "app/Engram.App.csproj") -Raw
    $m = [regex]::Match($csproj, "<Version>([^<]+)</Version>")
    if (-not $m.Success) { throw "app/Engram.App.csproj has no <Version>" }
    $Version = $m.Groups[1].Value
}

$work = Join-Path $env:TEMP ("engram-package-" + [guid]::NewGuid().ToString("N"))
$appDir = Join-Path $work "app"
New-Item -ItemType Directory -Force -Path $appDir | Out-Null

function Invoke-Gate {
    param([string]$Label, [scriptblock]$Body)
    Write-Host "== $Label"
    & $Body
    if ($LASTEXITCODE -ne 0) { throw "$Label failed (exit $LASTEXITCODE)" }
}

try {
    if (-not $SkipTests) {
        Push-Location $repo
        try {
            Invoke-Gate "python tests" { python -m unittest discover -s tests -q }
            Invoke-Gate "dsh hook tests" { node --test adapters/dsh/test/hook.test.mjs }
            Invoke-Gate "desktop tests" { dotnet test app/Engram.App.Tests/Engram.App.Tests.csproj -c Debug --nologo }
        }
        finally { Pop-Location }
    }

    Write-Host "== publish desktop app ($Version)"
    dotnet publish (Join-Path $repo "app/Engram.App.csproj") `
        -c Release -r win-x64 --self-contained `
        -p:Version=$Version -p:DebugType=None -p:DebugSymbols=false `
        -o $appDir --nologo
    if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed" }

    Write-Host "== fetch embedded Python $PythonVersion"
    $tools = Join-Path $env:TEMP "engram-tools"
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    $pyZip = Join-Path $tools "python-$PythonVersion-embed-amd64.zip"
    if (-not (Test-Path -LiteralPath $pyZip)) {
        $url = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
        Invoke-WebRequest -Uri $url -OutFile $pyZip
    }
    $actual = (Get-FileHash -LiteralPath $pyZip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $PythonSha256.ToLowerInvariant()) {
        throw "embedded Python hash mismatch: expected $PythonSha256, got $actual"
    }

    $pyDir = Join-Path $appDir "runtime/python"
    New-Item -ItemType Directory -Force -Path $pyDir | Out-Null
    Expand-Archive -LiteralPath $pyZip -DestinationPath $pyDir -Force

    # The embeddable distribution is isolated: only paths listed in the ._pth
    # next to python.exe are importable. Add the package root explicitly so
    # `-m engram` works without touching PYTHONPATH.
    $major = $PythonVersion.Split(".")[0]
    $minor = $PythonVersion.Split(".")[1]
    $pth = Join-Path $pyDir "python$major$minor._pth"
    Set-Content -LiteralPath $pth -Encoding ascii -Value @(
        "python$major$minor.zip",
        ".",
        "..\site-packages"
    )

    Write-Host "== stage engram package + launchers"
    $site = Join-Path $appDir "runtime/site-packages"
    New-Item -ItemType Directory -Force -Path $site | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo "engram") -Destination $site -Recurse -Force
    Get-ChildItem -LiteralPath (Join-Path $site "engram") -Recurse -Directory -Filter "__pycache__" |
        Remove-Item -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $repo "LICENSE") -Destination (Join-Path $appDir "LICENSE") -Force
    Copy-Item -LiteralPath (Join-Path $repo "README.md") -Destination (Join-Path $appDir "README.md") -Force

    $webCmd = @'
@echo off
setlocal
set "ROOT=%~dp0"
"%ROOT%runtime\python\python.exe" -m engram init >nul
if errorlevel 1 (
  echo Engram 初始化失败，请查看上方输出。
  pause
  exit /b 1
)
"%ROOT%runtime\python\python.exe" -m engram serve --port 0
pause
'@
    Set-Content -LiteralPath (Join-Path $appDir "engram-web.cmd") -Encoding ascii -Value $webCmd

    # Symbols are useless in the bundle and cost tens of MB.
    Get-ChildItem -LiteralPath $appDir -Recurse -Include *.pdb | Remove-Item -Force

    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    $zipOut = Join-Path $OutDir "engram-$Version-win-x64.zip"
    if (Test-Path -LiteralPath $zipOut) { Remove-Item -LiteralPath $zipOut -Force }
    Write-Host "== zip $(Split-Path -Leaf $zipOut)"
    Compress-Archive -Path (Join-Path $appDir "*") -DestinationPath $zipOut -CompressionLevel Optimal

    $hash = (Get-FileHash -LiteralPath $zipOut -Algorithm SHA256).Hash.ToLowerInvariant()
    $sizeMb = [math]::Round((Get-Item -LiteralPath $zipOut).Length / 1MB, 1)
    "SHA256  $hash  engram-$Version-win-x64.zip" | Set-Content -LiteralPath (Join-Path $OutDir "SHA256SUMS.txt") -Encoding ascii
    Write-Host "== done: $zipOut ($sizeMb MB)"
    Write-Host "   sha256 $hash"
}
finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
