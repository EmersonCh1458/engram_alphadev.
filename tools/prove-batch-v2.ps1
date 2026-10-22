# Prove the V2 batch scope boundary through the real UI:
#   check one row -> open batch confirm -> confirm -> exactly one proposal changes.
# The operation runs on a copy of ui-demo; the real home is never touched.
[CmdletBinding()]
param(
    [string]$Source = "C:\test\engram\.engram\ui-demo",
    [string]$HomeDir = "C:\test\engram\.engram\ui-batch-v2"
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$exe = Join-Path $repo "app\bin\Debug\net10.0\Engram.exe"
if (-not (Test-Path $exe)) { throw "Build first: dotnet build app\Engram.App.csproj -c Debug" }
if (Test-Path $HomeDir) { Remove-Item -LiteralPath $HomeDir -Recurse -Force }
Copy-Item -LiteralPath $Source -Destination $HomeDir -Recurse -Force

$db = Join-Path $HomeDir "engram.db"
$py = @'
import sqlite3, sys
c = sqlite3.connect("file:" + sys.argv[1] + "?mode=ro", uri=True)
rows = c.execute("select status, count(*) from proposal group by status").fetchall()
print("statuses", rows)
print("approved", c.execute("select count(*) from proposal where status='approved'").fetchone()[0])
print("denied", c.execute("select count(*) from proposal where status='denied'").fetchone()[0])
'@
function Show-Counts([string]$label) {
    Write-Output "--- $label"
    $py | python - $db
}
Show-Counts "before"

$psi = [System.Diagnostics.ProcessStartInfo]::new($exe)
$psi.WorkingDirectory = $repo
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.Environment["ENGRAM_REPO"] = $repo
$psi.Environment["ENGRAM_HOME"] = $HomeDir
$psi.Environment["ENGRAM_START_PAGE"] = "sleep"
$process = [System.Diagnostics.Process]::Start($psi)
try {
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $procCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $process.Id)
    $win = $null
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline -and $null -eq $win) {
        Start-Sleep -Milliseconds 300
        $win = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $procCond)
    }
    if ($null -eq $win) { throw "No app window." }

    $checks = $win.FindAll(
        [System.Windows.Automation.TreeScope]::Descendants,
        (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::NameProperty, "选择提案")))
    if ($checks.Count -eq 0) { throw "No proposal checkbox." }
    $checks[0].GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle()
    Start-Sleep -Milliseconds 350

    function Invoke-NamedButton([string]$name) {
        $buttons = $win.FindAll(
            [System.Windows.Automation.TreeScope]::Descendants,
            (New-Object System.Windows.Automation.PropertyCondition(
                [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
                [System.Windows.Automation.ControlType]::Button)))
        foreach ($button in $buttons) {
            if ($button.Current.Name -eq $name) {
                $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
                return
            }
        }
        throw "Button '$name' not found."
    }

    Invoke-NamedButton "通过选中"
    Start-Sleep -Milliseconds 500
    Show-Counts "after-confirm-open (must still be 0 approved)"
    Invoke-NamedButton "确认"
    Start-Sleep -Milliseconds 2200
}
finally {
    if (-not $process.HasExited) {
        $null = $process.CloseMainWindow()
        if (-not $process.WaitForExit(6000)) { & taskkill.exe /PID $process.Id /T /F 2>$null | Out-Null }
    }
}
Show-Counts "after-confirm (must be exactly 1 approved)"
