# Prove that closing the window collects the Python sidecar (no orphan serve).
[CmdletBinding()]
param(
    [string]$SourceHome = "C:\test\engram\.engram\ui-demo",
    [string]$DataHome = "C:\test\engram\.engram\ui-sidecar-proof",
    [string]$EvidenceDir = "C:\test\engram\docs\evidence\sidecar",
    [string]$Repo = "C:\test\engram"
)

$ErrorActionPreference = "Stop"
$exe = Join-Path $Repo "app\bin\Debug\net10.0\Engram.exe"
if (-not (Test-Path $exe)) { throw "Build the app first: dotnet build app\Engram.App.csproj -c Debug" }
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
if (Test-Path $DataHome) { Remove-Item $DataHome -Recurse -Force }
Copy-Item $SourceHome $DataHome -Recurse

$psi = [System.Diagnostics.ProcessStartInfo]::new($exe)
$psi.WorkingDirectory = $Repo
$psi.UseShellExecute = $false
$psi.Environment["ENGRAM_HOME"] = $DataHome
$psi.Environment["ENGRAM_REPO"] = $Repo
$psi.Environment["ENGRAM_START_PAGE"] = "overview"
$app = [System.Diagnostics.Process]::Start($psi)
$log = [System.Collections.Generic.List[string]]::new()
try {
    $deadline = (Get-Date).AddSeconds(25)
    while ($app.MainWindowHandle -eq [IntPtr]::Zero -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        $app.Refresh()
        if ($app.HasExited) { throw "App exited before it showed a window" }
    }
    if ($app.MainWindowHandle -eq [IntPtr]::Zero) { throw "No app window" }
    Start-Sleep -Seconds 3

    $children = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ParentProcessId -eq $app.Id -and $_.CommandLine -match "engram.*serve"
    })
    if ($children.Count -eq 0) { throw "No sidecar found as a child of $($app.Id)" }
    $sidecars = @($children | ForEach-Object { $_.ProcessId })
    $log.Add("app pid: $($app.Id)")
    $log.Add("sidecar pid: $($sidecars -join ', ')")
    $log.Add("sidecar command: $($children[0].CommandLine)")

    $null = $app.CloseMainWindow()
    if (-not $app.WaitForExit(8000)) {
        throw "App did not exit within 8s after WM_CLOSE"
    }
    Start-Sleep -Seconds 2
    $alive = @($sidecars | Where-Object {
        $null -ne (Get-Process -Id $_ -ErrorAction SilentlyContinue)
    })
    if ($alive.Count -gt 0) {
        $log.Add("FAIL: sidecar still alive: $($alive -join ', ')")
        foreach ($pid in $alive) {
            Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue
        }
        throw "Sidecar survived app exit"
    }
    $log.Add("PASS: app exited and every sidecar pid is gone")
}
catch {
    $log.Add("FAIL: $($_.Exception.Message)")
    throw
}
finally {
    $log | Set-Content (Join-Path $EvidenceDir "exit-proof.log") -Encoding utf8
    if (-not $app.HasExited) {
        try { $app.Kill($true) } catch { }
    }
}
