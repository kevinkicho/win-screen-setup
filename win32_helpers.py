"""
Win32 / OS helpers for the GUI:
  - atomic JSON writes
  - monitor enumeration via EnumDisplayMonitors
  - installed-app detection via PowerShell Start Menu scan
  - Windows 11 dark title bar theming via DwmSetWindowAttribute
  - .exe drag-and-drop via DragAcceptFiles + WM_DROPFILES window proc subclass
  - WM_DISPLAYCHANGE notifications for monitor connect/disconnect
"""

import ctypes
import ctypes.wintypes
import json
import os
import subprocess

from theme import BG, SURFACE, TEXT


# ─── Atomic JSON Write ──────────────────────────────────────────────────────

def atomic_write_json(path, data):
    """Write JSON atomically: tmp file + os.replace. Crash-safe."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


# ─── Monitor Detection ──────────────────────────────────────────────────────

class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", ctypes.wintypes.RECT),
        ("rcWork", ctypes.wintypes.RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("szDevice", ctypes.c_wchar * 32),
    ]


_user32 = ctypes.windll.user32
_MONITORENUMPROC = ctypes.WINFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.POINTER(ctypes.wintypes.RECT), ctypes.c_longlong,
)


def detect_monitors():
    monitors = []

    def cb(hMon, hdc, lprc, data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if _user32.GetMonitorInfoW(hMon, ctypes.byref(info)):
            rc = info.rcWork
            monitors.append({
                "left": rc.left, "top": rc.top,
                "right": rc.right, "bottom": rc.bottom,
                "width": rc.right - rc.left, "height": rc.bottom - rc.top,
                "device": info.szDevice,
                "primary": bool(info.dwFlags & 1),
            })
        return True

    _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(cb), 0)
    monitors.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    return monitors


# ─── Installed App Detection ────────────────────────────────────────────────

_detected_apps_cache = None  # one-shot per session


def installed_apps_scanned():
    """True if detect_installed_apps() has been called at least once this session."""
    return _detected_apps_cache is not None


def detect_installed_apps():
    """Scan Start Menu shortcuts to find installed apps and their exe paths.
    Returns a sorted list of dicts: [{name, path}, ...]
    """
    global _detected_apps_cache
    if _detected_apps_cache is not None:
        return _detected_apps_cache

    ps_script = r"""
$shell = New-Object -ComObject WScript.Shell
$dirs = @(
    "$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
    "$env:AppData\Microsoft\Windows\Start Menu\Programs"
)
$seen = @{}
$results = @()
foreach ($dir in $dirs) {
    if (Test-Path $dir) {
        Get-ChildItem $dir -Filter *.lnk -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
            try {
                $s = $shell.CreateShortcut($_.FullName)
                $target = $s.TargetPath
                if ($target -and $target.EndsWith('.exe') -and -not $seen.ContainsKey($target.ToLower())) {
                    $seen[$target.ToLower()] = $true
                    $results += [PSCustomObject]@{
                        name = $_.BaseName
                        path = $target
                    }
                }
            } catch {}
        }
    }
}
$results | ConvertTo-Json -Compress
"""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True, text=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW)
        raw = result.stdout.strip()
        if not raw:
            _detected_apps_cache = []
            return []
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        apps = [{"name": a["name"], "path": a["path"]}
                for a in data if a.get("path")]
        apps.sort(key=lambda a: a["name"].lower())
        _detected_apps_cache = apps
        return apps
    except Exception:
        _detected_apps_cache = []
        return []


# ─── Windows 11 Title Bar Theming ───────────────────────────────────────────

def _hex_to_colorref(hex_color):
    """Convert '#RRGGBB' to COLORREF int (0x00BBGGRR)."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def apply_title_bar_theme(root, bg_hex=BG, text_hex=TEXT, border_hex=SURFACE):
    """Apply dark title bar colors using DwmSetWindowAttribute (Windows 11+)."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        dwmapi = ctypes.windll.dwmapi

        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        DWMWA_CAPTION_COLOR = 35
        DWMWA_TEXT_COLOR = 36
        DWMWA_BORDER_COLOR = 34

        val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE,
                                     ctypes.byref(val), ctypes.sizeof(val))
        color = ctypes.c_int(_hex_to_colorref(bg_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR,
                                     ctypes.byref(color), ctypes.sizeof(color))
        color = ctypes.c_int(_hex_to_colorref(text_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_TEXT_COLOR,
                                     ctypes.byref(color), ctypes.sizeof(color))
        color = ctypes.c_int(_hex_to_colorref(border_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR,
                                     ctypes.byref(color), ctypes.sizeof(color))
    except Exception:
        pass  # Older Windows — silently fall back


# ─── Win32 File Drag-and-Drop ───────────────────────────────────────────────

_WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_longlong, ctypes.wintypes.HWND, ctypes.wintypes.UINT,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
)
_WM_DROPFILES = 0x0233
_WM_DISPLAYCHANGE = 0x007E
_GWL_WNDPROC = -4


def enable_file_drop(root, callback):
    """Enable dragging .exe files onto the window. callback(list_of_paths)."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.shell32.DragAcceptFiles(hwnd, True)

        get_wndproc = ctypes.windll.user32.GetWindowLongPtrW
        set_wndproc = ctypes.windll.user32.SetWindowLongPtrW
        call_wndproc = ctypes.windll.user32.CallWindowProcW
        get_wndproc.restype = ctypes.c_longlong
        call_wndproc.restype = ctypes.c_longlong

        old_proc = get_wndproc(hwnd, _GWL_WNDPROC)

        @_WNDPROC
        def new_proc(h, msg, wp, lp):
            if msg == _WM_DROPFILES:
                count = ctypes.windll.shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                files = []
                for i in range(count):
                    buf = ctypes.create_unicode_buffer(260)
                    ctypes.windll.shell32.DragQueryFileW(wp, i, buf, 260)
                    files.append(buf.value)
                ctypes.windll.shell32.DragFinish(wp)
                if files:
                    root.after(10, lambda: callback(files))
                return 0
            return call_wndproc(old_proc, h, msg, wp, lp)

        # Prevent GC of the callback
        root._wndproc_ref = new_proc
        set_wndproc(hwnd, _GWL_WNDPROC, ctypes.cast(new_proc, ctypes.c_void_p).value)
    except Exception:
        pass


def enable_display_change(root, callback):
    """Detect monitor connect/disconnect via WM_DISPLAYCHANGE. Debounced."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())

        get_wndproc = ctypes.windll.user32.GetWindowLongPtrW
        set_wndproc = ctypes.windll.user32.SetWindowLongPtrW
        call_wndproc = ctypes.windll.user32.CallWindowProcW
        get_wndproc.restype = ctypes.c_longlong
        call_wndproc.restype = ctypes.c_longlong

        old_proc = get_wndproc(hwnd, _GWL_WNDPROC)
        debounce_id = [None]

        @_WNDPROC
        def new_proc(h, msg, wp, lp):
            if msg == _WM_DISPLAYCHANGE:
                if debounce_id[0] is not None:
                    root.after_cancel(debounce_id[0])
                debounce_id[0] = root.after(1000, lambda: callback())
            return call_wndproc(old_proc, h, msg, wp, lp)

        root._wndproc_display_ref = new_proc
        set_wndproc(hwnd, _GWL_WNDPROC, ctypes.cast(new_proc, ctypes.c_void_p).value)
    except Exception:
        pass
