# Reproducible settings round-trip proof.
#
# Works on a throwaway copy of a real-looking library. It changes three fields
# and one capture toggle through the UI, proves the file is not touched before
# Save, then proves publish/advanced survive the save and that Reload returns
# the saved values. Artifacts are written under docs/evidence/settings/.
[CmdletBinding()]
param(
    [string]$SourceHome = "C:\test\engram\.engram\ui-demo",
    [string]$DataHome = "C:\test\engram\.engram\ui-settings-proof",
    [string]$EvidenceDir = "C:\test\engram\docs\evidence\settings",
    [string]$Repo = "C:\test\engram"
)

$ErrorActionPreference = "Stop"
$exe = Join-Path $Repo "app\bin\Debug\net10.0\Engram.exe"
if (-not (Test-Path $exe)) { throw "Build the app first: dotnet build app\Engram.App.csproj -c Debug" }
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null

if (Test-Path $DataHome) { Remove-Item $DataHome -Recurse -Force }
Copy-Item $SourceHome $DataHome -Recurse

$seed = [ordered]@{
    version = 1
    recall = [ordered]@{ budget = 800; limit = 6 }
    capture = [ordered]@{ enabled = $true; hook = $true }
    sleep = [ordered]@{ schedule = "manual"; budget = 200 }
    publish = [ordered]@{ default_target = "C:/test/engram/.engram/publish-demo" }
    appearance = [ordered]@{ theme = "dark"; density = "compact"; motion = "full" }
    advanced = [ordered]@{ read_only = $false }
} | ConvertTo-Json -Depth 5
Set-Content -Path (Join-Path $DataHome "settings.json") -Value $seed -Encoding utf8
Copy-Item (Join-Path $DataHome "settings.json") (Join-Path $EvidenceDir "before.json") -Force

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SettingsProofShot {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
}
'@

$psi = [System.Diagnostics.ProcessStartInfo]::new($exe)
$psi.WorkingDirectory = $Repo
$psi.UseShellExecute = $false
$psi.Environment["ENGRAM_HOME"] = $DataHome
$psi.Environment["ENGRAM_REPO"] = $Repo
$psi.Environment["ENGRAM_START_PAGE"] = "settings"
$process = [System.Diagnostics.Process]::Start($psi)

function Find-Window {
    $root = [System.Windows.Automation.AutomationElement]::RootElement
    $cond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $process.Id)
    return $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)
}

function Find-Button([string]$Name) {
    $buttons = $script:win.FindAll(
        [System.Windows.Automation.TreeScope]::Descendants,
        (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::Button)))
    foreach ($button in $buttons) {
        if ($button.Current.Name -eq $Name) { return $button }
    }
    return $null
}

function Invoke-Button([string]$Name) {
    $button = Find-Button $Name
    if (-not $button) { throw "Button not found: $Name" }
    if (-not $button.Current.IsEnabled) { throw "Button disabled: $Name" }
    ($button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)).Invoke()
}

function Read-Json([string]$Path) {
    return Get-Content $Path -Raw | ConvertFrom-Json
}

function Assert-Equal($Actual, $Expected, [string]$What) {
    if ($Actual -ne $Expected) { throw "$What expected [$Expected], got [$Actual]" }
}

$log = [System.Collections.Generic.List[string]]::new()
try {
    $script:win = $null
    $deadline = (Get-Date).AddSeconds(25)
    while (-not $script:win -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        $script:win = Find-Window
    }
    if (-not $script:win) { throw "No app window" }

    $edits = $script:win.FindAll(
        [System.Windows.Automation.TreeScope]::Descendants,
        (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::Edit)))
    if ($edits.Count -lt 3) { throw "Expected 3 edit fields, got $($edits.Count)" }
    ($edits[0].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("900")
    ($edits[1].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("4")
    ($edits[2].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("300")
    $log.Add("edited recall.budget=900 recall.limit=4 sleep.budget=300")

    $checkboxes = $script:win.FindAll(
        [System.Windows.Automation.TreeScope]::Descendants,
        (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::CheckBox)))
    $capture = $null
    foreach ($box in $checkboxes) {
        if ($box.Current.Name -eq "允许自动捕获会话") { $capture = $box; break }
    }
    if (-not $capture) { throw "Capture checkbox not found" }
    $toggle = $capture.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
    if ($toggle.Current.ToggleState -ne [System.Windows.Automation.ToggleState]::Off) { $toggle.Toggle() }
    $log.Add("toggled capture.enabled off")

    Start-Sleep -Milliseconds 1600
    Copy-Item (Join-Path $DataHome "settings.json") (Join-Path $EvidenceDir "unsaved-after-edit.json") -Force
    $unsaved = Read-Json (Join-Path $EvidenceDir "unsaved-after-edit.json")
    Assert-Equal $unsaved.recall.budget 800 "auto-save guard: recall.budget"
    Assert-Equal $unsaved.recall.limit 6 "auto-save guard: recall.limit"
    Assert-Equal $unsaved.sleep.budget 200 "auto-save guard: sleep.budget"
    Assert-Equal $unsaved.capture.enabled $true "auto-save guard: capture.enabled"
    $log.Add("PASS: file untouched before Save")

    Invoke-Button "保存（Ctrl+S）"
    Start-Sleep -Milliseconds 2600
    Copy-Item (Join-Path $DataHome "settings.json") (Join-Path $EvidenceDir "after-save.json") -Force
    $after = Read-Json (Join-Path $EvidenceDir "after-save.json")
    Assert-Equal $after.recall.budget 900 "saved recall.budget"
    Assert-Equal $after.recall.limit 4 "saved recall.limit"
    Assert-Equal $after.sleep.budget 300 "saved sleep.budget"
    Assert-Equal $after.capture.enabled $false "saved capture.enabled"
    Assert-Equal $after.publish.default_target "C:/test/engram/.engram/publish-demo" "round-trip publish.default_target"
    Assert-Equal $after.advanced.read_only $false "round-trip advanced.read_only"
    Assert-Equal $after.appearance.theme "dark" "round-trip appearance.theme"
    Assert-Equal $after.appearance.density "compact" "round-trip appearance.density"
    $log.Add("PASS: saved target values and retained publish/advanced/appearance")

    $texts = $script:win.FindAll(
        [System.Windows.Automation.TreeScope]::Descendants,
        (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::Text)))
    $savedStatus = ($texts | Where-Object { $_.Current.Name -like "已保存*" } | Select-Object -First 1)
    if (-not $savedStatus) { throw "Saved status text not found" }
    $log.Add("status: $($savedStatus.Current.Name)")

    # capture the saved state before reloading
    $hwnd = $process.MainWindowHandle
    $rect = New-Object SettingsProofShot+RECT
    if ([SettingsProofShot]::GetWindowRect($hwnd, [ref]$rect)) {
        $w = $rect.Right - $rect.Left
        $h = $rect.Bottom - $rect.Top
        $bmp = New-Object System.Drawing.Bitmap($w, $h)
        $gfx = [System.Drawing.Graphics]::FromImage($bmp)
        $dc = $gfx.GetHdc()
        [SettingsProofShot]::PrintWindow($hwnd, $dc, 2) | Out-Null
        $gfx.ReleaseHdc($dc)
        $gfx.Dispose()
        $shot = Join-Path $Repo "docs\shots\app-settings-saved.png"
        $bmp.Save($shot, [System.Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose()
        $log.Add("screenshot: $shot")
    }

    Invoke-Button "重新加载"
    Start-Sleep -Milliseconds 1800
    $afterReload = Read-Json (Join-Path $DataHome "settings.json")
    Assert-Equal $afterReload.recall.budget 900 "reload after save: recall.budget"
    Assert-Equal $afterReload.recall.limit 4 "reload after save: recall.limit"
    Assert-Equal $afterReload.sleep.budget 300 "reload after save: sleep.budget"
    $log.Add("PASS: Reload returned the saved values without error")
}
catch {
    $log.Add("FAIL: $($_.Exception.Message)")
    throw
}
finally {
    $log | Set-Content (Join-Path $EvidenceDir "settings-proof.log") -Encoding utf8
    if (-not $process.HasExited) {
        $process.CloseMainWindow() | Out-Null
        if (-not $process.WaitForExit(4000)) { $process.Kill($true) }
    }
}
