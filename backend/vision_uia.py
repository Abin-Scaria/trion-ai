"""Separately selected window inspection. UI Automation patterns are read as metadata only."""
import ctypes
import json
import os
from ctypes import wintypes
from dataclasses import dataclass

from backend.vision_windows import run_windows_reader

UIA_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$args = ConvertFrom-Json ([Console]::In.ReadToEnd())
$root = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]([int64]$args.hwnd))
if (!$root -or $root.Current.ProcessId -ne $args.pid) { throw 'Window changed' }
$walker = [Windows.Automation.TreeWalker]::ControlViewWalker
$queue = [Collections.Generic.Queue[object]]::new()
$queue.Enqueue(@{node=$root; depth=0; parent=$null})
$rows = [Collections.Generic.List[object]]::new()
$seen = 0
$sensitive = $false
$labels = @('ControlType.Button','ControlType.CheckBox','ControlType.ComboBox','ControlType.Edit',
    'ControlType.Hyperlink','ControlType.MenuItem','ControlType.RadioButton','ControlType.TabItem','ControlType.Text',
    'ControlType.Window','ControlType.Group','ControlType.ToolBar','ControlType.List','ControlType.Pane')
$patterns = @{
    10000='Invoke'; 10001='Selection'; 10002='Value'; 10005='ExpandCollapse'; 10010='SelectionItem'; 10015='Toggle'
}
while ($queue.Count -and $seen -lt 160 -and $rows.Count -lt 48) {
    $entry = $queue.Dequeue()
    $seen++
    $node = $entry.node
    $item = $node.Current
    if ($item.IsPassword) { $sensitive=$true; break }
    if ($item.IsOffscreen -or $item.ProcessId -ne $args.pid) { continue }
    $rect = $item.BoundingRectangle
    if ($rect.IsEmpty) { continue }
    $left = [Math]::Max($rect.Left, [double]$args.x)
    $top = [Math]::Max($rect.Top, [double]$args.y)
    $right = [Math]::Min($rect.Right, [double]($args.x + $args.width))
    $bottom = [Math]::Min($rect.Bottom, [double]($args.y + $args.height))
    if ($right -le $left -or $bottom -le $top) { continue }
    $type = $item.ControlType.ProgrammaticName
    $parent = $entry.parent
    if ($type -in $labels) {
        $name = [string]$item.Name
        if ($name.Length -gt 100) { $name = $name.Substring(0,100) }
        $supported = @(foreach ($pattern in $node.GetSupportedPatterns()) {
            if ($patterns.ContainsKey($pattern.Id)) { $patterns[$pattern.Id] }
        })
        $id = $rows.Count
        $rows.Add(@{id=$id; parent=$parent; name=$name; type=$type.Replace('ControlType.',''); enabled=$item.IsEnabled;
                    x=$left; y=$top; width=$right-$left; height=$bottom-$top; patterns=$supported})
        $parent = $id
    }
    if ($entry.depth -lt 8) {
        $child = $walker.GetFirstChild($node)
        while ($child -and $queue.Count -lt 160) {
            $queue.Enqueue(@{node=$child; depth=$entry.depth+1; parent=$parent})
            $child = $walker.GetNextSibling($child)
        }
    }
}
if ($sensitive) { $rows.Clear() }
@{available=$true; sensitive=$sensitive; elements=@($rows.ToArray()); truncated=($queue.Count -gt 0)} |
  ConvertTo-Json -Depth 5 -Compress
"""


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    started: float
    title: str
    app: str
    x: int
    y: int
    width: int
    height: int
    dpi: int
    monitor: int
    foreground: bool


def visible_windows() -> list[Window]:
    if os.name != "nt":
        return []
    import psutil

    user = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi
    holder = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    user.MonitorFromWindow.restype = wintypes.HMONITOR
    user.GetDpiForWindow.argtypes = (wintypes.HWND,)
    user.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
    user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    hwnd_arg = (wintypes.HWND,)
    user.IsWindowVisible.argtypes = hwnd_arg
    user.IsIconic.argtypes = hwnd_arg
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    user.GetWindowDisplayAffinity.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    dwm.DwmGetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    user.EnumWindows.argtypes = (holder, wintypes.LPARAM)
    items = []
    foreground = user.GetForegroundWindow()

    @holder
    def add_window(hwnd, _):
        if len(items) >= 30:
            return False
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return True
        rect, affinity, cloak, pid = wintypes.RECT(), wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        if user.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity)) and affinity.value:
            return True
        if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloak), ctypes.sizeof(cloak)) or cloak.value:
            return True
        title = ctypes.create_unicode_buffer(161)
        if not user.GetWindowTextW(hwnd, title, len(title)) or not user.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        monitor, dpi = user.MonitorFromWindow(hwnd, 0), user.GetDpiForWindow(hwnd)
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if not monitor or not dpi or width <= 20 or height <= 20:
            return True
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            process = psutil.Process(pid.value)
            app, start = process.name(), process.create_time()
        except psutil.Error:
            return True
        items.append(Window(hwnd, pid.value, start, title.value, app, rect.left, rect.top, width, height,
                            dpi, monitor, hwnd == foreground))
        return True

    old = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    if not old:
        return []
    try:
        user.EnumWindows(add_window, 0)
    finally:
        user.SetThreadDpiAwarenessContext(old)
    return items


async def inspect_window(window: Window) -> dict:
    data = {key: getattr(window, key) for key in ("hwnd", "pid", "x", "y", "width", "height")}
    return await run_windows_reader(UIA_SCRIPT, json.dumps(data).encode("ascii"))
