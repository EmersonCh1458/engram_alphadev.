#requires -Version 7.0
<#
.SYNOPSIS
  Smoke-test a packaged bundle end to end: extract it outside the repository,
  run the desktop exe, wait for the Core handshake, then GET the console.

.DESCRIPTION
  The bundle must live outside C:\test (the DSH workspace carries a Low
  mandatory level) because the generated apphost does not reach managed Main
  under that ACL. This script extracts to %TEMP% and uses a throwaway
  ENGRAM_HOME so a real ~/.engram is never opened.

.PARAMETER ZipPath
  Path to engram-<version>-win-x64.zip produced by tools/package-win.ps1.

.PARAMETER TimeoutSeconds
  How long to wait for the handshake (default 60).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ZipPath,
    [int]$TimeoutSeconds = 60
)

$ErrorActionPreference = "Stop"
$ZipPath = [IO.Path]::GetFullPath($ZipPath)
if (-not (Test-Path -LiteralPath $ZipPath)) { throw "bundle not found: $ZipPath" }

$work = Join-Path $env:TEMP ("engram-smoke-" + [guid]::NewGuid().ToString("N"))
$engramHome = Join-Path $work "home"
$log = Join-Path $env:TEMP "engram-app.log"
$proc = $null
$ok = $false

try {
    Write-Host "== extract to $work"
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $work -Force
    $exe = Join-Path $work "Engram.exe"
    if (-not (Test-Path -LiteralPath $exe)) { throw "Engram.exe missing from bundle" }

    $env:ENGRAM_HOME = $engramHome
    Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue

    # A missing database makes `serve` exit before the handshake; starting from
    # a throwaway home is exactly the first-run experience we want to test.
    $py = Join-Path $work "runtime\python\python.exe"
    & $py -m engram init --home $engramHome | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "bundle python could not init a fresh home (exit $LASTEXITCODE)" }

    Write-Host "== start Engram.exe with ENGRAM_HOME=$engramHome"
    $proc = Start-Process -FilePath $exe -WorkingDirectory $work -PassThru
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $endpoint = $null
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        if (Test-Path -LiteralPath $log) {
            $line = Select-String -LiteralPath $log -Pattern 'handshake: (\{.*\})' -ErrorAction SilentlyContinue |
                Select-Object -Last 1
            if ($line) {
                $json = [regex]::Match($line.Line, 'handshake: (\{.*\})').Groups[1].Value
                $endpoint = $json | ConvertFrom-Json
                break
            }
        }
        if ($proc.HasExited) { throw "Engram.exe exited early (code $($proc.ExitCode)); see $log" }
    }
    if (-not $endpoint) { throw "no handshake within $TimeoutSeconds s; see $log" }

    Write-Host "== core $($endpoint.url) home=$($endpoint.home)"
    if ([string]::IsNullOrWhiteSpace($endpoint.token)) { throw "handshake carried no token" }
    if ($endpoint.api_version -ne "1") { throw "unexpected api_version: $($endpoint.api_version)" }

    $overview = Invoke-RestMethod -Uri ($endpoint.url + "api/overview") -TimeoutSec 10
    if ($null -eq $overview) { throw "overview returned nothing" }
    $page = Invoke-WebRequest -Uri $endpoint.url -TimeoutSec 10 -UseBasicParsing
    if ($page.StatusCode -ne 200) { throw "console returned $($page.StatusCode)" }
    if ($page.Content -notmatch 'engram-token') { throw "console page did not carry the token meta" }

    Write-Host "== PASS: desktop exe + embedded python + console HTTP 200"
    $ok = $true
}
finally {
    if ($proc -and -not $proc.HasExited) {
        # /T also takes the embedded-Python sidecar down with the shell.
        & taskkill /T /F /PID $proc.Id 2>$null | Out-Null
    }
    Get-Process -Name "Engram" -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like "$work*" } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Remove-Item Env:\ENGRAM_HOME -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
    if (-not $ok) { Write-Host "== FAIL" }
}
