"""Supervised WPF workbench and Windows accessibility executor for its owned window."""
import asyncio
import base64
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from time import time
from uuid import uuid4

from backend.computer_models import Intent, Shortcut
from backend.desktop_actions import system_directory
from backend.vision_windows import OcrUnavailable, run_windows_reader

NATIVE = r"""
using System;
using System.Runtime.InteropServices;
public static class WorkbenchNative {
    [StructLayout(LayoutKind.Sequential)] public struct Point {
        public int X; public int Y;
        public Point(int x, int y) { X=x; Y=y; }
    }
    [DllImport("user32")] public static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);
    [DllImport("user32")] public static extern bool UnregisterHotKey(IntPtr window, int id);
    [DllImport("user32")] public static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32")] public static extern IntPtr GetAncestor(IntPtr window, uint flags);
    [DllImport("user32")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr mode);
    [DllImport("user32")] public static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32")] public static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32")] public static extern bool CloseDesktop(IntPtr desktop);
    [DllImport("user32", CharSet=CharSet.Unicode)] public static extern bool GetUserObjectInformation(IntPtr desktop,
        int id, System.Text.StringBuilder text, uint size, out uint needed);
    [DllImport("kernel32")] public static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
    [DllImport("kernel32")] public static extern uint WaitForSingleObject(IntPtr handle, uint timeout);
    [DllImport("kernel32")] public static extern bool CloseHandle(IntPtr handle);
    [DllImport("user32")] public static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32")] public static extern bool ScreenToClient(IntPtr window, ref Point point);
    [DllImport("user32", SetLastError=true)]
    public static extern IntPtr SendMessageTimeout(IntPtr window, uint message, IntPtr param, IntPtr value,
        uint flags, uint timeout, out IntPtr result);
    public static bool Send(IntPtr window, uint message, int param, int value) {
        IntPtr result;
        return SendMessageTimeout(window, message, (IntPtr)param, (IntPtr)value, 2, 350, out result) != IntPtr.Zero;
    }
    public static bool InputDesktopIsUnlocked() {
        IntPtr desktop = OpenInputDesktop(0, false, 1);
        if (desktop == IntPtr.Zero) return false;
        try {
            var title = new System.Text.StringBuilder(64);
            uint needed;
            return GetUserObjectInformation(desktop, 2, title, 128, out needed) && title.ToString() == "Default";
        } finally { CloseDesktop(desktop); }
    }
}
"""
NATIVE_SCRIPT = "\nAdd-Type -TypeDefinition @'\n" + NATIVE + "\n'@\n"

WORKBENCH = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$choice=ConvertFrom-Json ([Console]::In.ReadToEnd())
Add-Type -AssemblyName PresentationFramework
""" + NATIVE_SCRIPT + r"""
$window=[Windows.Window]::new()
$window.Title=$choice.title
$window.Width=540
$window.Height=590
$window.Topmost=$false
$window.WindowStartupLocation='CenterScreen'
$panel=[Windows.Controls.StackPanel]::new()
$panel.Margin=[Windows.Thickness]::new(20)
$window.Content=$panel
function Add-Text($text,$id) {
    $node=[Windows.Controls.TextBlock]::new()
    $node.Text=$text
    $node.Margin=[Windows.Thickness]::new(0,4,0,8)
    [Windows.Automation.AutomationProperties]::SetAutomationId($node,$id)
    $panel.Children.Add($node) | Out-Null
    return $node
}
function Add-Button($text,$id) {
    $node=[Windows.Controls.Button]::new()
    $node.Content=$text
    $node.Height=30
    [Windows.Automation.AutomationProperties]::SetAutomationId($node,$id)
    $panel.Children.Add($node) | Out-Null
    return $node
}
$null=Add-Text 'TRION Computer Use Workbench · Temporary notes and interaction tests' 'intro'
$stop=Add-Button 'Emergency stop · Close workbench' 'stop'
$stop.Add_Click({$window.Close()})
$settings=Add-Button 'Settings' 'settings'
$settingsResult=Add-Text 'Settings closed' 'settings_result'
$script:settingsCount=0
$settings.Add_Click({$script:settingsCount++; $settingsResult.Text="Settings opened $script:settingsCount"})
$null=Add-Text 'Temporary notes' 'notes_label'
$notes=[Windows.Controls.TextBox]::new()
$notes.MaxLength=180
$notes.Height=30
[Windows.Automation.AutomationProperties]::SetAutomationId($notes,'notes')
$panel.Children.Add($notes) | Out-Null
$keyResult=Add-Text 'Enter count 0' 'key_result'
$script:enterCount=0
$notes.Add_PreviewKeyDown({
    if ($_.Key -eq 'Enter') {
        $script:enterCount++
        $keyResult.Text="Enter count $script:enterCount"
        $_.Handled=$true
    }
})
$tabs=[Windows.Controls.TabControl]::new()
foreach ($name in @('Overview','Details')) {
    $tab=[Windows.Controls.TabItem]::new()
    $tab.Header=$name
    [Windows.Automation.AutomationProperties]::SetAutomationId($tab,$name.ToLowerInvariant())
    $tabs.Items.Add($tab) | Out-Null
}
$panel.Children.Add($tabs) | Out-Null
$scroll=[Windows.Controls.ScrollViewer]::new()
$scroll.VerticalScrollBarVisibility='Visible'
$scroll.Height=85
[Windows.Automation.AutomationProperties]::SetAutomationId($scroll,'scroll')
$content=[Windows.Controls.StackPanel]::new()
foreach ($index in 1..18) {
    $line=[Windows.Controls.TextBlock]::new()
    $line.Text="Workbench document line $index"
    $content.Children.Add($line) | Out-Null
}
$scroll.Content=$content
$panel.Children.Add($scroll) | Out-Null
$pointer=Add-Button 'Pointer test surface' 'pointer'
$result=Add-Text 'Pointer events 0' 'result'
$script:pointerCount=0
$script:registered=$false
$script:source=$null
$script:hwnd=[IntPtr]::Zero
$window.Add_SourceInitialized({
    $script:hwnd=([Windows.Interop.WindowInteropHelper]::new($window)).Handle
    $script:source=[Windows.Interop.HwndSource]::FromHwnd($script:hwnd)
    $hook=[Windows.Interop.HwndSourceHook] {
        param($handle,$message,$wparam,$lparam,[ref]$handled)
        if ($message -eq 0x312 -and $wparam.ToInt32() -eq 23) {
            $handled.Value=$true
            $window.Dispatcher.BeginInvoke([Action]{$window.Close()}) | Out-Null
        }
        # Only tagged messages from the scoped executor are test input. Ordinary user input remains native.
        if ($wparam.ToInt64() -eq 0x54520000 -and $message -in @(0x201,0x202,0x203,0x204,0x205,0x100,0x101)) {
            $handled.Value=$true
            if ($window.IsActive -and $message -in @(0x201,0x203,0x204)) {
                $packed=$lparam.ToInt32()
                $pixel=[Windows.Point]::new(($packed -band 65535), (($packed -shr 16) -band 65535))
                $point=$script:source.CompositionTarget.TransformFromDevice.Transform($pixel)
                $node=$window.InputHitTest($point)
                while ($node -and $node -ne $pointer -and $node -is [Windows.Media.Visual]) {
                    $node=[Windows.Media.VisualTreeHelper]::GetParent($node)
                }
                if ($node -eq $pointer) {
                    $script:pointerCount++
                    $event=switch ($message) {0x203 {'double'} 0x204 {'right'} default {'left'}}
                    $result.Text="Pointer events $script:pointerCount $event"
                }
            }
            if ($message -eq 0x100 -and $lparam.ToInt64() -eq 13 -and $notes.IsKeyboardFocused -and $window.IsActive) {
                $script:enterCount++
                $keyResult.Text="Enter count $script:enterCount"
            }
        }
        return [IntPtr]::Zero
    }
    $script:source.AddHook($hook)
    if ($choice.shortcut -ne 'disabled') {
        $mod=if ($choice.shortcut -eq 'ctrl_shift_f11') {0x4006} else {0x4003}
        $script:registered=[WorkbenchNative]::RegisterHotKey($script:hwnd,23,$mod,0x7A)
    }
})
$window.Add_ContentRendered({
    [Console]::WriteLine((@{hwnd=$script:hwnd.ToInt64(); shortcut=$script:registered} | ConvertTo-Json -Compress))
})
$parent=[WorkbenchNative]::OpenProcess(0x100000,$false,[uint32]$choice.parent)
if ($parent -eq [IntPtr]::Zero) { throw 'Workbench owner unavailable' }
$supervisor=[Windows.Threading.DispatcherTimer]::new()
$supervisor.Interval=[TimeSpan]::FromMilliseconds(400)
$supervisor.Add_Tick({
    if ([WorkbenchNative]::WaitForSingleObject($parent,0) -ne 258) { $window.Close() }
})
$supervisor.Start()
$window.Add_Closed({
    if ($script:registered) { [WorkbenchNative]::UnregisterHotKey($script:hwnd,23) | Out-Null }
    $supervisor.Stop()
    [WorkbenchNative]::CloseHandle($parent) | Out-Null
})
$window.ShowDialog() | Out-Null
"""

EXECUTE = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$inputData=ConvertFrom-Json ([Console]::In.ReadToEnd())
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase
""" + NATIVE_SCRIPT + r"""
$watch=[Diagnostics.Stopwatch]::StartNew()
$validated=0
$submitted=0
$attempted=$false
$observed=$null
$pointerEvents=$null
$window=[IntPtr]([Int64]$inputData.hwnd)
$null=[WorkbenchNative]::SetThreadDpiAwarenessContext([IntPtr](-4))
function Window-Valid {
    [uint32]$actualPid=0
    $null=[WorkbenchNative]::GetWindowThreadProcessId($window,[ref]$actualPid)
    return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() -lt $inputData.deadline -and
        [WorkbenchNative]::InputDesktopIsUnlocked() -and $actualPid -eq $inputData.pid -and [WorkbenchNative]::IsWindowVisible($window) -and
        ![WorkbenchNative]::IsIconic($window) -and
        [Windows.Automation.AutomationElement]::FromHandle($window).Current.Name -ceq $inputData.title
}
function Find-One($name) {
    if (!(Window-Valid)) { throw 'scope changed' }
    $root=[Windows.Automation.AutomationElement]::FromHandle($window)
    $condition=[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,$name)
    $nodes=$root.FindAll([Windows.Automation.TreeScope]::Descendants,$condition)
    if ($nodes.Count -ne 1) { throw 'unique element required' }
    $node=$nodes.Item(0)
    $state=$node.Current
    if ($state.ProcessId -ne $inputData.pid -or $state.IsOffscreen -or $state.IsPassword -or !$state.IsEnabled) {
        throw 'element unavailable'
    }
    return $node
}
function Write-Result($outcome) {
    @{available=$true; outcome=$outcome; discovery_ms=$validated; dispatch_ms=$submitted;
      total_ms=$watch.ElapsedMilliseconds; submitted=($attempted -and $submitted -gt 0);
      observed_utc=$observed; pointer_events=$pointerEvents} | ConvertTo-Json -Compress
}
try {
    $node=Find-One $inputData.element
    $validated=$watch.ElapsedMilliseconds
    $observed=[DateTimeOffset]::UtcNow.ToString('o')
    $invoke=[Windows.Automation.InvokePattern]::Pattern
    $value=[Windows.Automation.ValuePattern]::Pattern
    $selection=[Windows.Automation.SelectionItemPattern]::Pattern
    $scroll=[Windows.Automation.ScrollPattern]::Pattern
    $verify=$null
    switch ($inputData.kind) {
        {$_ -in @('click_element','invoke_element')} {
            if ($inputData.element -ne 'settings') { throw 'wrong element' }
            $before=(Find-One 'settings_result').Current.Name
            if (!(Window-Valid)) { throw 'scope changed' }
            $attempted=$true
            $node.GetCurrentPattern($invoke).Invoke()
            $verify={ (Find-One 'settings_result').Current.Name -ne $before }
        }
        'focus_element' {
            if ($inputData.element -ne 'notes') { throw 'wrong element' }
            $attempted=$true
            $node.SetFocus()
            $verify={ (Find-One 'notes').Current.HasKeyboardFocus }
        }
        'type_text' {
            if ($inputData.element -ne 'notes' -or !$node.Current.HasKeyboardFocus -or
                [WorkbenchNative]::GetForegroundWindow() -ne $window -or $inputData.value.Length -gt 180) {
                throw 'focus changed'
            }
            $pattern=$node.GetCurrentPattern($value)
            if ($pattern.Current.IsReadOnly) { throw 'read only' }
            $attempted=$true
            $pattern.SetValue([string]$inputData.value)
            $verify={ (Find-One 'notes').GetCurrentPattern($value).Current.Value -ceq $inputData.value }
        }
        'select_element' {
            if ($inputData.element -notin @('overview','details')) { throw 'wrong element' }
            $attempted=$true
            $node.GetCurrentPattern($selection).Select()
            $verify={ (Find-One $inputData.element).GetCurrentPattern($selection).Current.IsSelected }
        }
        'scroll' {
            if ($inputData.element -ne 'scroll' -or $inputData.value -notin @('up','down')) { throw 'wrong scroll' }
            $pattern=$node.GetCurrentPattern($scroll)
            $before=$pattern.Current.VerticalScrollPercent
            $direction=if ($inputData.value -eq 'down') {'SmallIncrement'} else {'SmallDecrement'}
            if (!$pattern.Current.VerticallyScrollable) { throw 'not scrollable' }
            $attempted=$true
            $pattern.Scroll('NoAmount',$direction)
            $verify={
                $after=(Find-One 'scroll').GetCurrentPattern($scroll).Current.VerticalScrollPercent
                ($inputData.value -eq 'down' -and $after -gt $before) -or ($inputData.value -eq 'up' -and $after -lt $before)
            }
        }
        'press_key' {
            if ($inputData.element -ne 'notes' -or !$node.Current.HasKeyboardFocus -or
                [WorkbenchNative]::GetForegroundWindow() -ne $window) { throw 'focus changed' }
            $before=(Find-One 'key_result').Current.Name
            if (!(Window-Valid) -or [WorkbenchNative]::GetForegroundWindow() -ne $window) { throw 'focus changed' }
            $attempted=$true
            $sent=[WorkbenchNative]::Send($window,0x100,0x54520000,13)
            if ($sent) { $null=[WorkbenchNative]::Send($window,0x101,0x54520000,13) }
            $verify={ $sent -and (Find-One 'key_result').Current.Name -ne $before }
        }
        {$_ -in @('click_coordinate','double_click','right_click')} {
            if ($inputData.element -ne 'pointer' -or [WorkbenchNative]::GetForegroundWindow() -ne $window) { throw 'focus changed' }
            $before=(Find-One 'result').Current.Name
            $target=Find-One 'pointer'
            $bounds=$target.Current.BoundingRectangle
            if ($bounds.IsEmpty -or $bounds.Width -lt 2 -or $bounds.Height -lt 2) { throw 'invalid bounds' }
            $point=[WorkbenchNative+Point]::new([int]($bounds.X+$bounds.Width/2),[int]($bounds.Y+$bounds.Height/2))
            $hit=[WorkbenchNative]::WindowFromPoint($point)
            $automationHit=[Windows.Automation.AutomationElement]::FromPoint([Windows.Point]::new($point.X,$point.Y))
            $walker=[Windows.Automation.TreeWalker]::ControlViewWalker
            for ($depth=0; $automationHit -and $automationHit.Current.ProcessId -eq $inputData.pid -and
                 $automationHit.Current.AutomationId -ne 'pointer' -and $depth -lt 6; $depth++) {
                $automationHit=$walker.GetParent($automationHit)
            }
            if ($hit -eq [IntPtr]::Zero -or [WorkbenchNative]::GetAncestor($hit,2) -ne $window -or
                !$automationHit -or $automationHit.Current.ProcessId -ne $inputData.pid -or $automationHit.Current.AutomationId -ne 'pointer') {
                throw 'occluded target'
            }
            if (![WorkbenchNative]::ScreenToClient($window,[ref]$point) -or $point.X -lt 0 -or $point.X -gt 32767 -or
                $point.Y -lt 0 -or $point.Y -gt 32767) { throw 'invalid coordinates' }
            $packed=($point.Y -shl 16) -bor $point.X
            $down=switch ($inputData.kind) {'double_click' {0x203} 'right_click' {0x204} default {0x201}}
            $up=if ($down -eq 0x204) {0x205} else {0x202}
            $word=switch ($down) {0x203 {'double'} 0x204 {'right'} default {'left'}}
            if (!(Window-Valid) -or [WorkbenchNative]::GetForegroundWindow() -ne $window) { throw 'focus changed' }
            $attempted=$true
            $sent=[WorkbenchNative]::Send($window,$down,0x54520000,$packed)
            if ($sent) { $null=[WorkbenchNative]::Send($window,$up,0x54520000,$packed) }
            $verify={
                $after=(Find-One 'result').Current.Name
                $sent -and $after -ne $before -and $after.EndsWith($word)
            }
        }
        'wait_for_element' { $verify={ (Find-One 'settings_result').Current.Name.StartsWith('Settings opened') } }
        'inspect_result' {
            if ($node.Current.Name -match '^Pointer events (\d+)(?: (?:left|double|right))?$') {
                $pointerEvents=[int]$Matches[1]
            }
            $verify={ $null -ne $pointerEvents }
        }
        default { throw 'unsupported operation' }
    }
    $submitted=$watch.ElapsedMilliseconds
    $limit=$submitted+500
    do {
        if (& $verify) { Write-Result 'completed'; exit }
        Start-Sleep -Milliseconds 50
    } while ($watch.ElapsedMilliseconds -lt $limit)
    Write-Result 'unverified'
} catch {
    if ($attempted -or $submitted -gt 0) { Write-Result 'unverified' } else { Write-Result 'failed' }
}
"""


@dataclass
class Workspace:
    process: subprocess.Popen
    hwnd: int
    title: str
    shortcut_active: bool

    def is_open(self) -> bool:
        return self.process.poll() is None

    async def close(self) -> None:
        if self.is_open():
            self.process.kill()
            await asyncio.to_thread(self.process.wait)
        if self.process.stdout:
            self.process.stdout.close()

    async def perform(self, intent: Intent) -> dict:
        if not self.is_open():
            return {"outcome": "failed"}
        payload = {"hwnd": self.hwnd, "pid": self.process.pid, "title": self.title,
                   "kind": intent.kind, "element": intent.element, "value": intent.value,
                   "deadline": int(time() * 1000) + 7000}
        try:
            return await run_windows_reader(EXECUTE, json.dumps(payload).encode("ascii"))
        except OcrUnavailable:
            return {"outcome": "unverified"}


async def open_workspace(shortcut: Shortcut) -> Workspace:
    title = "TRION Control Workbench " + uuid4().hex[:10]
    command = base64.b64encode(WORKBENCH.encode("utf-16-le")).decode("ascii")
    powershell = system_directory() / Path("WindowsPowerShell/v1.0/powershell.exe")
    process = subprocess.Popen(
        [str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", command],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=0x08000000,
    )
    workspace = Workspace(process, 0, title, False)
    try:
        process.stdin.write(json.dumps({"title": title, "shortcut": shortcut, "parent": os.getpid()}).encode("ascii"))
        process.stdin.close()
        async with asyncio.timeout(8):
            ready = json.loads(await asyncio.to_thread(process.stdout.readline, 256))
        if type(ready.get("hwnd")) is not int or ready["hwnd"] <= 0:
            raise ValueError("Workbench window unavailable.")
        workspace.hwnd = ready["hwnd"]
        workspace.shortcut_active = ready.get("shortcut") is True
        return workspace
    except BaseException:
        await workspace.close()
        raise
