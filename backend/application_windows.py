"""Native application probes and a bounded, verified UI Automation executor."""
import asyncio
import ctypes
import json
import os
import re
import subprocess
import time
from pathlib import Path
from uuid import uuid4
from ctypes import wintypes

import psutil

from backend.applications import App, Step
from backend.computer_windows import NATIVE_SCRIPT
from backend.vision_uia import Window, visible_windows
from backend.vision_windows import run_windows_reader, OcrUnavailable

UIA = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$data=ConvertFrom-Json ([Console]::In.ReadToEnd())
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,WindowsBase
""" + NATIVE_SCRIPT + r"""
$watch=[Diagnostics.Stopwatch]::StartNew()
$hwnd=[IntPtr][Int64]$data.hwnd
$null=[WorkbenchNative]::SetThreadDpiAwarenessContext([IntPtr](-4))
$root=[Windows.Automation.AutomationElement]::FromHandle($hwnd)
function Check-Window {
    if (![WorkbenchNative]::InputDesktopIsUnlocked() -or [WorkbenchNative]::GetForegroundWindow() -ne $hwnd -or
        ![WorkbenchNative]::IsWindowVisible($hwnd) -or [WorkbenchNative]::IsIconic($hwnd) -or
        $root.Current.ProcessId -ne $data.frame -or $root.Current.Name -cne $data.title -or
        [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() -ge $data.deadline) {throw 'Target changed'}
    $rect=$root.Current.BoundingRectangle
    if ($rect.IsEmpty -or $rect.Width -lt 40 -or $rect.Height -lt 40) {throw 'Missing bounds'}
    return $rect
}
function Find-Element($id) {
    $condition=[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,$id)
    $matches=$root.FindAll([Windows.Automation.TreeScope]::Descendants,$condition)
    if ($matches.Count -ne 1) { throw 'Ambiguous control' }
    $element=$matches.Item(0)
    $item=$element.Current
    $bounds=Check-Window
    if ($item.ProcessId -ne $data.pid -or $item.IsOffscreen -or !$item.IsEnabled -or $item.IsPassword -or
        $item.BoundingRectangle.IsEmpty -or !$bounds.Contains($item.BoundingRectangle)) {throw 'Control outside target'}
    return $element
}
function Read-Number {
    $display=(Find-Element 'CalculatorResults').Current.Name
    if ($display -notmatch '^Display is (-?[0-9,]+)$') {throw 'Unsupported result'}
    return $Matches[1].Replace(',','')
}
function Invoke-Button($id) {
    $button=Find-Element $id
    if ($button.Current.ControlType -ne [Windows.Automation.ControlType]::Button) {throw 'Unsupported input'}
    $invoke=$button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
    $null=Check-Window
    $invoke.Invoke()
}
$null=Check-Window
$password=[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::IsPasswordProperty,$true)
if ($root.FindFirst([Windows.Automation.TreeScope]::Descendants,$password)) {throw 'Protected interface'}
$action=$data.operation
$result=''
if ($data.app -eq 'calculator') {
    $null=Find-Element 'StandardOperators'
    $before=Read-Number
    if ($action -ne 'equals' -and $before -cne $data.result) {throw 'Display changed'}
    $discovered=$watch.ElapsedMilliseconds
    if ($action -eq 'number') {
        if ($data.value -notmatch '^[0-9]{1,2}$') {throw 'Invalid operand'}
        foreach ($digit in $data.value.ToCharArray()) {
            Invoke-Button ('num'+$digit+'Button')
            Start-Sleep -Milliseconds 65
        }
        $expected=$data.value
    } elseif ($action -eq 'operator' -and $data.value -in @('minus','plus','multiply')) {
        Invoke-Button ($data.value+'Button')
        $expected=$before
    } elseif ($action -eq 'equals') {
        Invoke-Button 'equalButton'
        $expected=$data.result
    } else {throw 'Unsupported action'}
    $dispatched=$watch.ElapsedMilliseconds
    $verified=$false
    do {
        $value=Read-Number
        if ($value -ceq $expected) {$verified=$true;break}
        Start-Sleep -Milliseconds 40
    } while ($watch.ElapsedMilliseconds -lt $dispatched+600)
    if ($verified -and $action -eq 'equals') {$result=$value}
} else {
    $editor=Find-Element $data.editor
    if ($editor.Current.ControlType -notin @([Windows.Automation.ControlType]::Edit,[Windows.Automation.ControlType]::Document)) {throw 'Unsupported editor'}
    $pattern=$editor.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
    if ($pattern.Current.IsReadOnly) {throw 'Read only'}
    $expected=if ($action -in @('select','replace')) {$data.result} else {''}
    if ($pattern.Current.Value -cne $expected) {throw 'Editor changed'}
    $discovered=$watch.ElapsedMilliseconds
    $null=Check-Window
    if ($action -eq 'focus') {
        $editor.SetFocus()
        $verified=$editor.Current.HasKeyboardFocus
    } elseif (!$editor.Current.HasKeyboardFocus) { throw 'Focus changed' }
    elseif ($action -eq 'select') {
        $selection=$editor.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)
        $selection.DocumentRange.Select()
        $verified=$selection.GetSelection()[0].GetText(180) -ceq $data.value
    } elseif ($action -in @('insert','replace')) {
        $pattern.SetValue($data.value)
        $verified=$pattern.Current.Value -ceq $data.value
    } else {throw 'Unknown editor operation'}
    $dispatched=$watch.ElapsedMilliseconds
    if ($verified -and $action -eq 'replace') {$result=$data.value}
}
$null=Check-Window
@{available=$true;verified=$verified;result=$result;discovery_ms=$discovered;dispatch_ms=$dispatched;total_ms=$watch.ElapsedMilliseconds}|ConvertTo-Json -Compress
"""


def child_pid(window: Window) -> int:
    user = ctypes.windll.user32
    user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowExW.restype = wintypes.HWND
    child = user.FindWindowExW(window.hwnd, None, "Windows.UI.Core.CoreWindow", None)
    pid = wintypes.DWORD()
    if not child or not user.GetWindowThreadProcessId(child, ctypes.byref(pid)):
        raise PermissionError
    return pid.value


class NativeAdapter:
    def __init__(self, app: App, executable: Path):
        self.app, self.executable = app, executable
        self.target = None
        self.process = None
        self.editor = ""
        self.title = ""
        self.identity = None
        self.file = None

    def matches(self, window: Window) -> bool:
        if self.app == "calculator":
            return window.app == "ApplicationFrameHost.exe" and window.title == "Calculator"
        return window.app.lower() == self.executable.name.lower() and self.title in window.title

    async def launch(self) -> dict:
        if os.name != "nt":
            raise OSError
        if self.app in ("calculator", "notepad"):
            blocked = {"calculatorapp.exe", "calculator.exe"} if self.app == "calculator" else {"notepad.exe"}
            if any((p.info["name"] or "").lower() in blocked for p in psutil.process_iter(["name"], ad_value=None)):
                raise PermissionError("An existing application is in use.")
        args = [str(self.executable)]
        if self.app != "calculator":
            root = Path.cwd() / "data" / ("app-" + uuid4().hex)
            root.mkdir(parents=True)
            self.file = root / ("TRION-" + uuid4().hex + ".txt")
            self.file.touch(exist_ok=False)
            self.title = self.file.name
            if self.app == "vscode":
                args.extend(["--new-window", "--disable-extensions", "--disable-telemetry",
                             "--skip-welcome", "--skip-release-notes", "--force-renderer-accessibility",
                             "--user-data-dir", str(root / "profile"), "--extensions-dir", str(root / "extensions")])
            args.append(str(self.file))
        start = time.time()
        self.process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 9
        while time.monotonic() < deadline:
            matches = [w for w in visible_windows() if self.matches(w)]
            if len(matches) == 1:
                window = matches[0]
                try:
                    pid = child_pid(window) if self.app == "calculator" else window.pid
                except PermissionError:
                    # The frame can appear before the packaged app attaches its CoreWindow.
                    await asyncio.sleep(.15)
                    continue
                process = psutil.Process(pid)
                path = Path(process.exe())
                if process.create_time() < start - .5:
                    raise PermissionError
                if self.app == "calculator":
                    if path.name != "CalculatorApp.exe" or not re.fullmatch(
                            r"Microsoft.WindowsCalculator_[0-9.]+_x64__8wekyb3d8bbwe", path.parent.name) or (
                            path.parent.parent != Path(os.environ["ProgramFiles"]) / "WindowsApps"):
                        raise PermissionError
                elif self.app == "vscode" and path != self.executable:
                    raise PermissionError
                elif self.app == "notepad" and path != self.executable and (not re.fullmatch(
                        r"Microsoft.WindowsNotepad_[0-9.]+_x64__8wekyb3d8bbwe", path.parent.name)
                        or path.parent.parent != Path(os.environ["ProgramFiles"]) / "WindowsApps"):
                    raise PermissionError
                self.target = window
                self.identity = (pid, process.create_time(), path)
                self.editor = "TextEditor" if self.app == "notepad" else "editor"
                return {"pid": pid, "hwnd": window.hwnd, "title": window.title, "dpi": window.dpi,
                        "executable": path.name, "launch_ms": round((time.time() - start) * 1000)}
            await asyncio.sleep(.15)
        raise TimeoutError

    def current(self) -> Window:
        if not self.target or not self.identity:
            raise PermissionError
        pid, started, path = self.identity
        worker = psutil.Process(pid)
        if worker.create_time() != started or Path(worker.exe()) != path:
            raise PermissionError
        window = next((w for w in visible_windows() if w.hwnd == self.target.hwnd), None)
        if not window or window.pid != self.target.pid or window.started != self.target.started or not self.matches(window):
            raise PermissionError
        if self.app == "calculator" and child_pid(window) != pid:
            raise PermissionError
        return window

    async def perform(self, step: Step) -> dict:
        try:
            window = self.current()
        except psutil.Error as exc:
            raise PermissionError("The target process changed.") from exc
        if not window.foreground or window.dpi != self.target.dpi or (
                window.x, window.y, window.width, window.height) != (
                self.target.x, self.target.y, self.target.width, self.target.height):
            raise PermissionError
        payload = {"hwnd":window.hwnd, "frame":window.pid, "title":window.title, "pid":self.identity[0],
                   "editor":self.editor, "app":self.app, "operation":step.operation, "value":step.value,
                   "result":step.result or step.value, "deadline":int(time.time()*1000)+6500}
        try:
            result = await run_windows_reader(UIA, json.dumps(payload).encode("ascii"))
        except OcrUnavailable as exc:
            raise RuntimeError("Target or UI Automation unavailable") from exc
        try:
            if not self.current().foreground:
                raise PermissionError
        except psutil.Error as exc:
            raise PermissionError("The target process ended.") from exc
        return result

    async def close(self) -> None:
        if not self.target:
            return
        try:
            window = self.current()
            if self.app != "calculator" and window.title != self.target.title:
                return
            ctypes.windll.user32.PostMessageW(window.hwnd, 0x10, 0, 0)
        except (psutil.Error, OSError):
            return


def adapter(app: App, executable: Path):
    if app in ("edge", "chrome"):
        from backend.application_browser import BrowserAdapter
        return BrowserAdapter(executable)
    return NativeAdapter(app, executable)
