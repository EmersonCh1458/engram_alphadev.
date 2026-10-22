# Capture the real Engram desktop window (not the whole desktop).
#
# The old screenshots for the app were either full-desktop grabs or taken from
# a stale shell. This script always restores and foregrounds the window first
# (a minimized window caps PrintWindow at 160x28), prints the real window, and
# shuts the app down through WM_CLOSE so the sidecar is collected.
#
# Example:
#   pwsh tools/shoot-app.ps1 -Page overview -EngramHome C:\Temp\engram-demo
#   pwsh tools/shoot-app.ps1 -Page memory -Keys "j" -Out docs\shots\app-memory.png
[CmdletBinding()]
param(
    [string]$Page = "overview",
    [string]$Out = "",
    [string]$EngramHome = "",
    [string]$Keys = "",
    [int]$WaitMs = 2500,
    [int]$Width = 0,
    [int]$Height = 0,
    [string]$FocusProposal = "",
    [string]$FocusNode = "",
    [string]$RecallQuery = "",
    [int]$CheckFirstN = 0,
    [string]$InvokeButton = "",
    [int]$PostInvokeWaitMs = 1500,
    [switch]$OpenFirstEvidence,
    [switch]$KeepRunning,
    # Launch through `dotnet Engram.dll`: the apphost path fails on some
    # shell-hosted environments with a Core 503 that the dll path does not.
    [switch]$UseDotnet
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$exe = Join-Path $repo "app\bin\Debug\net10.0\Engram.exe"
if (-not (Test-Path $exe)) {
    throw "Engram.exe not found. Build first: dotnet build app\Engram.App.csproj -c Debug"
}
if ([string]::IsNullOrWhiteSpace($Out)) {
    $Out = Join-Path $repo "docs\shots\app-$Page.png"
}
$outDir = Split-Path -Parent $Out
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class EngramShot
{
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);

    [DllImport("user32.dll")]
    public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);

    [DllImport("user32.dll")]
    public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);

    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern bool SetWindowPos(
        IntPtr hWnd, IntPtr hWndInsertAfter, int x, int y, int cx, int cy, uint flags);
}
'@

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms

$dll = Join-Path $repo "app\bin\Debug\net10.0\Engram.dll"
if ($UseDotnet -and (Test-Path $dll)) {
    $psi = [System.Diagnostics.ProcessStartInfo]::new("dotnet")
    $psi.ArgumentList.Add($dll)
} else {
    $psi = [System.Diagnostics.ProcessStartInfo]::new($exe)
}
$psi.WorkingDirectory = $repo
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.Environment["ENGRAM_REPO"] = $repo
$psi.Environment["ENGRAM_START_PAGE"] = $Page
if (-not [string]::IsNullOrWhiteSpace($EngramHome)) {
    $psi.Environment["ENGRAM_HOME"] = $EngramHome
}
if ($OpenFirstEvidence) {
    $psi.Environment["ENGRAM_OPEN_FIRST_EVIDENCE"] = "1"
}
if (-not [string]::IsNullOrWhiteSpace($FocusProposal)) {
    $psi.Environment["ENGRAM_FOCUS_PROPOSAL"] = $FocusProposal
}
if (-not [string]::IsNullOrWhiteSpace($FocusNode)) {
    $psi.Environment["ENGRAM_FOCUS_NODE"] = $FocusNode
}
if (-not [string]::IsNullOrWhiteSpace($RecallQuery)) {
    $psi.Environment["ENGRAM_RECALL_QUERY"] = $RecallQuery
}

$process = [System.Diagnostics.Process]::Start($psi)
$stdoutTask = $process.StandardOutput.ReadToEndAsync()
$stderrTask = $process.StandardError.ReadToEndAsync()

function Stop-App {
    if ($process.HasExited) { return }
    $null = $process.CloseMainWindow()
    if (-not $process.WaitForExit(6000)) {
        & taskkill.exe /PID $process.Id /T /F 2>$null | Out-Null
        $process.WaitForExit(3000) | Out-Null
    }
}

try {
    $hwnd = [IntPtr]::Zero
    $deadline = (Get-Date).AddSeconds(25)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 200
        $process.Refresh()
        if ($process.HasExited) { break }
        if ($process.MainWindowHandle -ne [IntPtr]::Zero) {
            $hwnd = $process.MainWindowHandle
            break
        }
    }
    if ($hwnd -eq [IntPtr]::Zero) {
        $err = ""
        try { $err = $stderrTask.Result } catch { }
        throw "No main window. exit=$($process.ExitCode) stderr=$err"
    }

    # SW_RESTORE before measuring: minimized windows are 160x28 through
    # PrintWindow and produce useless evidence.
    [EngramShot]::ShowWindowAsync($hwnd, 9) | Out-Null
    [EngramShot]::SetForegroundWindow($hwnd) | Out-Null
    Start-Sleep -Milliseconds 400

    if ($Width -gt 0 -and $Height -gt 0) {
        # SWP_NOMOVE(0x2) | SWP_NOZORDER(0x4) | SWP_NOACTIVATE(0x10)
        [EngramShot]::SetWindowPos($hwnd, [IntPtr]::Zero, 0, 0, $Width, $Height, 0x16) | Out-Null
    }

    Start-Sleep -Milliseconds $WaitMs

    if ($CheckFirstN -gt 0) {
        Add-Type -AssemblyName UIAutomationClient
        Add-Type -AssemblyName UIAutomationTypes
        $root = [System.Windows.Automation.AutomationElement]::RootElement
        $procCond = New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $process.Id)
        $uiaWindow = $root.FindFirst(
            [System.Windows.Automation.TreeScope]::Children, $procCond)
        if ($uiaWindow) {
            $checks = $uiaWindow.FindAll(
                [System.Windows.Automation.TreeScope]::Descendants,
                (New-Object System.Windows.Automation.PropertyCondition(
                    [System.Windows.Automation.AutomationElement]::NameProperty,
                    "选择提案")))
            $count = [Math]::Min($CheckFirstN, $checks.Count)
            for ($i = 0; $i -lt $count; $i++) {
                $toggle = $checks[$i].GetCurrentPattern(
                    [System.Windows.Automation.TogglePattern]::Pattern)
                $toggle.Toggle()
                Start-Sleep -Milliseconds 150
            }
            Write-Output "uia: toggled $count proposal checkbox(es)"
            Start-Sleep -Milliseconds 400
        }
    }

    if (-not [string]::IsNullOrWhiteSpace($InvokeButton)) {
        # Real UI interaction through the accessibility tree. This is used for
        # destructive/persistent actions in screenshots so the script never
        # clicks a guessed pixel coordinate.
        Add-Type -AssemblyName UIAutomationClient
        Add-Type -AssemblyName UIAutomationTypes
        $root = [System.Windows.Automation.AutomationElement]::RootElement
        $procCond = New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $process.Id)
        $uiaWindow = $root.FindFirst(
            [System.Windows.Automation.TreeScope]::Children, $procCond)
        if ($uiaWindow) {
            $buttons = $uiaWindow.FindAll(
                [System.Windows.Automation.TreeScope]::Descendants,
                (New-Object System.Windows.Automation.PropertyCondition(
                    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
                    [System.Windows.Automation.ControlType]::Button)))
            $invoked = $false
            $names = @()
            foreach ($button in $buttons) {
                $name = $button.Current.Name
                $names += $name
                if ($name -eq $InvokeButton) {
                    $pattern = $button.GetCurrentPattern(
                        [System.Windows.Automation.InvokePattern]::Pattern)
                    $pattern.Invoke()
                    $invoked = $true
                    break
                }
            }
            if ($invoked) {
                Write-Output "uia: invoked $InvokeButton"
                Start-Sleep -Milliseconds $PostInvokeWaitMs
            }
            else {
                Write-Output "uia: button '$InvokeButton' not found among $($names.Count): $($names -join ' | ')"
            }
        }
        else {
            Write-Output "uia: no window for process $($process.Id)"
        }
    }

    if (-not [string]::IsNullOrWhiteSpace($Keys)) {
        # SetForegroundWindow is often refused for a child launched by a
        # background process. AppActivate by PID is the reliable fallback;
        # without it SendKeys goes to whatever window happens to be active.
        $activated = $false
        try {
            $wshell = New-Object -ComObject WScript.Shell
            $activated = [bool]$wshell.AppActivate([int]$process.Id)
        }
        catch { }
        if (-not $activated) { [EngramShot]::SetForegroundWindow($hwnd) | Out-Null }
        Start-Sleep -Milliseconds 350
        [System.Windows.Forms.SendKeys]::SendWait($Keys)
        Start-Sleep -Milliseconds 900
    }

    $rect = New-Object EngramShot+RECT
    if (-not [EngramShot]::GetWindowRect($hwnd, [ref]$rect)) {
        throw "GetWindowRect failed"
    }
    $w = $rect.Right - $rect.Left
    $h = $rect.Bottom - $rect.Top
    if ($w -lt 200 -or $h -lt 200) {
        throw "Refusing to save a $w x $h window (minimized or hidden)"
    }

    $bitmap = New-Object System.Drawing.Bitmap $w, $h
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $hdc = $graphics.GetHdc()
    $printed = [EngramShot]::PrintWindow($hwnd, $hdc, 2)
    $graphics.ReleaseHdc($hdc)
    $graphics.Dispose()

    if (-not $printed) {
        # Some GPU/remote-desktop combinations return false. The window is
        # foregrounded and restored, so a screen crop is still real evidence.
        $bitmap.Dispose()
        $bitmap = New-Object System.Drawing.Bitmap $w, $h
        $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
        $graphics.CopyFromScreen($rect.Left, $rect.Top, 0, 0, (New-Object System.Drawing.Size $w, $h))
        $graphics.Dispose()
        Write-Warning "PrintWindow returned false; used CopyFromScreen for $Out"
    }

    $bitmap.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
    $bitmap.Dispose()
    Write-Output "saved $Out ${w}x${h} page=$Page"
}
finally {
    if (-not $KeepRunning) {
        Stop-App
        Start-Sleep -Milliseconds 300
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id)" -ErrorAction SilentlyContinue
        if ($children) {
            Write-Warning "sidecar(s) still alive after close: $($children.ProcessId -join ', ')"
        }
    }
}
