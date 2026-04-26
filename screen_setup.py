"""
Windows Screen Setup - Automated multi-monitor workspace launcher.
Launches and positions apps across monitors based on config.json.
No external dependencies - uses only Python stdlib + Win32 API via ctypes.

Usage:
    python screen_setup.py                    # Run workspace setup from config.json
    python screen_setup.py --detect           # Show detected monitors (run this first!)
    python screen_setup.py --dry-run          # Print launch plan without launching anything
    python screen_setup.py --profile "Heavy AI"   # Run a named profile from profiles/
    python screen_setup.py my_config.json     # Use a custom config file
"""

import ctypes
import ctypes.wintypes
import subprocess
import time
import json
import sys
import os

# Always log errors to setup_error.log; also redirect stdout when no console (pythonw)
import logging as _logging
_script_dir = os.path.dirname(os.path.abspath(__file__))
_logging.basicConfig(
    filename=os.path.join(_script_dir, "setup_error.log"),
    level=_logging.ERROR,
    format="%(asctime)s  %(levelname)s  %(message)s",
)

if sys.stdout is None or sys.stderr is None:
    _log_path = os.path.join(_script_dir, "setup.log")
    _log = open(_log_path, "w", encoding="utf-8")
    sys.stdout = _log
    sys.stderr = _log


# ─── Snap Layout Definitions ────────────────────────────────────────────────
# Maps layout IDs to valid zone names. Used to filter quadrants when a layout
# is explicitly set in config. Backward compatible: no layout = all keys used.

LAYOUT_ZONES = {
    "full":           {"full"},
    "halves":         {"left_half", "right_half"},
    "top_bottom":     {"top_half", "bottom_half"},
    "left_wide":      {"left_two_thirds", "right_one_third"},
    "right_wide":     {"left_one_third", "right_two_thirds"},
    "thirds":         {"left_third", "middle_third", "right_third"},
    "half_quarters":  {"left_half", "right_top_quarter", "right_bottom_quarter"},
    "quarters":       {"top_left", "top_right", "bottom_left", "bottom_right"},
}


# ─── Win32 API Definitions ──────────────────────────────────────────────────

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SW_RESTORE = 9
SW_MAXIMIZE = 3
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040
HWND_TOP = 0

# SendInput structures for typing keystrokes
INPUT_KEYBOARD = 1
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002
VK_RETURN = 0x0D


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class INPUT(ctypes.Structure):
    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT),
                     ("padding", ctypes.c_byte * 24)]  # covers mi/hi
    _fields_ = [("type", ctypes.wintypes.DWORD),
                ("union", _INPUT_UNION)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", ctypes.wintypes.RECT),
        ("rcWork", ctypes.wintypes.RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("szDevice", ctypes.c_wchar * 32),
    ]


MONITORENUMPROC = ctypes.WINFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.POINTER(ctypes.wintypes.RECT), ctypes.c_longlong,
)

WNDENUMPROC = ctypes.WINFUNCTYPE(
    ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
)


# ─── Monitor Detection ──────────────────────────────────────────────────────

def get_monitors():
    """Enumerate all connected monitors, sorted: primary first, then left-to-right."""
    monitors = []

    def callback(hMonitor, hdcMonitor, lprcMonitor, dwData):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hMonitor, ctypes.byref(info)):
            rc = info.rcWork  # work area excludes taskbar
            monitors.append({
                "handle": hMonitor,
                "left": rc.left, "top": rc.top,
                "right": rc.right, "bottom": rc.bottom,
                "width": rc.right - rc.left,
                "height": rc.bottom - rc.top,
                "device": info.szDevice,
                "primary": bool(info.dwFlags & 1),
            })
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(callback), 0)
    monitors.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    return monitors


def resolve_monitor(monitors, mon_cfg):
    """Find the monitor matching this config entry.
    Prefers `device` (DISPLAY1/2/3) — survives reordering — then falls back to `index`."""
    device = mon_cfg.get("device")
    if device:
        for m in monitors:
            if m.get("device") == device:
                return m
    idx = mon_cfg.get("index", 0)
    if 0 <= idx < len(monitors):
        return monitors[idx]
    return None


def get_quadrant_rect(monitor, quadrant):
    """Return (x, y, width, height) for a zone within a monitor's work area.
    Supports all Windows 11 snap layout zones plus the original quadrants."""
    l, t = monitor["left"], monitor["top"]
    w, h = monitor["width"], monitor["height"]
    hw, hh = w // 2, h // 2
    tw = w // 3  # third width

    return {
        # 4 Equal Quarters (original)
        "top_left":     (l,      t,      hw,      hh),
        "top_right":    (l + hw, t,      w - hw,  hh),
        "bottom_left":  (l,      t + hh, hw,      h - hh),
        "bottom_right": (l + hw, t + hh, w - hw,  h - hh),
        "full":         (l,      t,      w,       h),
        # Left/Right Halves
        "left_half":    (l,      t,      hw,      h),
        "right_half":   (l + hw, t,      w - hw,  h),
        # Top/Bottom Halves
        "top_half":     (l,      t,      w,       hh),
        "bottom_half":  (l,      t + hh, w,       h - hh),
        # 3 Equal Thirds
        "left_third":   (l,          t,  tw,          h),
        "middle_third": (l + tw,     t,  tw,          h),
        "right_third":  (l + 2*tw,   t,  w - 2*tw,   h),
        # Left 2/3 + Right 1/3
        "left_two_thirds":  (l,          t,  2*tw,        h),
        "right_one_third":  (l + 2*tw,   t,  w - 2*tw,   h),
        # Left 1/3 + Right 2/3
        "left_one_third":   (l,          t,  tw,          h),
        "right_two_thirds": (l + tw,     t,  w - tw,      h),
        # Left Half + Right Top/Bottom Quarters
        "right_top_quarter":    (l + hw, t,      w - hw, hh),
        "right_bottom_quarter": (l + hw, t + hh, w - hw, h - hh),
    }.get(quadrant)


# ─── Window Management ──────────────────────────────────────────────────────

def get_all_visible_hwnds():
    """Return a set of all visible top-level window handles that have a title."""
    hwnds = set()

    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            hwnds.add(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return hwnds


def find_windows_by_pid(pid):
    """Find visible windows belonging to a specific process ID."""
    windows = []

    def callback(hwnd, _):
        proc_id = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        if proc_id.value == pid and user32.IsWindowVisible(hwnd):
            if user32.GetWindowTextLengthW(hwnd) > 0:
                windows.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return windows


def get_window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length == 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def move_window(hwnd, x, y, width, height):
    """Restore (if maximized) then move/resize a window."""
    user32.ShowWindow(hwnd, SW_RESTORE)
    time.sleep(0.05)
    user32.SetWindowPos(hwnd, HWND_TOP, x, y, width, height,
                        SWP_NOZORDER | SWP_SHOWWINDOW)


def wait_for_new_window(before_hwnds, title_hint=None, timeout=10):
    """Poll until a new window appears that wasn't in before_hwnds."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = get_all_visible_hwnds()
        new = current - before_hwnds
        if new:
            if title_hint:
                hint = title_hint.lower()
                for h in new:
                    if hint in get_window_title(h).lower():
                        return h
            else:
                return next(iter(new))
        time.sleep(0.3)
    return None


# ─── App Launchers ───────────────────────────────────────────────────────────

CHROME_PATHS = [
    os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome", "Application", "chrome.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
]


def _find_chrome():
    for p in CHROME_PATHS:
        if os.path.isfile(p):
            return p
    return None


def _send_key(vk=0, scan=0, flags=0):
    """Send a single key event via SendInput."""
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki.wVk = vk
    inp.union.ki.wScan = scan
    inp.union.ki.dwFlags = flags
    inp.union.ki.time = 0
    inp.union.ki.dwExtraInfo = None
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


user32.GetForegroundWindow.restype = ctypes.c_void_p


def _focus_is(hwnd):
    """Check if the foreground window is still the target hwnd."""
    return user32.GetForegroundWindow() == hwnd


def type_text(hwnd, text):
    """Type a string into a window. Aborts if focus moves to another window mid-typing.
    Returns True if all characters were sent, False if aborted."""
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.1)
    for i, ch in enumerate(text):
        # Re-verify focus before each char so a stray click can't redirect typing
        if not _focus_is(hwnd):
            sent = text[:i]
            remaining = text[i:]
            print(f"    [!] Focus changed during typing — aborted after {len(sent)} char(s)")
            print(f"    [!]   Sent: {sent!r}")
            print(f"    [!]   Not sent: {remaining!r}")
            return False
        scan = ord(ch)
        _send_key(scan=scan, flags=KEYEVENTF_UNICODE)
        _send_key(scan=scan, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
        time.sleep(0.005)
    return True


def press_enter(hwnd):
    """Press Enter in a window. Aborts if focus moved away. Returns True on success."""
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.05)
    if not _focus_is(hwnd):
        print(f"    [!] Focus changed before Enter — aborted")
        return False
    _send_key(vk=VK_RETURN)
    _send_key(vk=VK_RETURN, flags=KEYEVENTF_KEYUP)
    return True


def send_commands(hwnd, commands):
    """Send a sequence of commands to a window, each with an optional delay.
    commands: list of {"command": str, "delay": float}
    Returns False if aborted by focus change."""
    for step in commands:
        cmd = step.get("command", "").strip()
        delay = step.get("delay", 0)
        if delay > 0:
            time.sleep(delay)
        if cmd:
            if not type_text(hwnd, cmd):
                return False
            time.sleep(0.05)
            if not press_enter(hwnd):
                return False
    return True


def launch_powershell(command=None, tab_title=None):
    args = ["powershell.exe", "-NoExit"]
    if tab_title:
        # Escape single quotes by doubling — PowerShell single-quote string syntax
        safe_title = tab_title.replace("'", "''")
        title_cmd = f"$Host.UI.RawUI.WindowTitle = '{safe_title}'"
        if command:
            args.extend(["-Command", f"{title_cmd}; {command}"])
        else:
            args.extend(["-Command", title_cmd])
    elif command:
        args.extend(["-Command", command])
    proc = subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_CONSOLE)
    return proc.pid, tab_title or "powershell"


def launch_chrome(url=None):
    chrome = _find_chrome()
    if not chrome:
        print("    [!] Chrome not found")
        return None, "chrome"
    args = [chrome, "--new-window"]
    if url:
        args.append(url)
    subprocess.Popen(args)
    return None, "chrome"  # PID unreliable when Chrome already running


def launch_chrome_pwa(app_id=None, shortcut_path=None, title_hint=""):
    if shortcut_path and os.path.isfile(shortcut_path):
        os.startfile(shortcut_path)
        return None, title_hint

    chrome = _find_chrome()
    if not chrome:
        print("    [!] Chrome not found for PWA launch")
        return None, title_hint

    if app_id:
        subprocess.Popen([chrome, f"--profile-directory=Default", f"--app-id={app_id}"])
        return None, title_hint

    print("    [!] PWA: set app_id or shortcut_path in config")
    return None, title_hint


def launch_terminal_grid(panes, tab_title=None):
    """Launch Windows Terminal with a 2x2 split pane grid.

    panes: list of up to 4 dicts, each with optional "command" and/or "directory".
    Layout order: top-left, top-right, bottom-left, bottom-right.

    wt sequence to build 2x2:
      new-tab (top-left)
      split-pane -H (bottom — focus moves down)
      move-focus up
      split-pane -V (top-right — focus moves right)
      move-focus down
      split-pane -V (bottom-right)
    """
    panes = (panes or []) + [{}] * 4  # pad to at least 4
    panes = panes[:4]

    def pane_args(pane):
        parts = []
        d = pane.get("directory", "")
        if d:
            parts.extend(["-d", d])
        cmd = pane.get("command", "")
        if cmd:
            parts.extend(["powershell", "-NoExit", "-Command", cmd])
        return parts

    # Build the wt command line
    # Pane 0: top-left (the initial new-tab)
    args = ["wt", "new-tab"]
    if tab_title:
        args.extend(["--title", tab_title])
    args += pane_args(panes[0])
    # Split horizontal → bottom pane (pane 2: bottom-left)
    args += [";", "split-pane", "-H"] + pane_args(panes[2])
    # Move focus up → back to top-left
    args += [";", "move-focus", "up"]
    # Split vertical → top-right (pane 1)
    args += [";", "split-pane", "-V"] + pane_args(panes[1])
    # Move focus down → bottom-left
    args += [";", "move-focus", "down"]
    # Split vertical → bottom-right (pane 3)
    args += [";", "split-pane", "-V"] + pane_args(panes[3])

    proc = subprocess.Popen(args)
    return proc.pid, tab_title or "windows terminal"


def launch_executable(path, args=None, title_hint=""):
    if not os.path.isfile(path):
        print(f"    [!] Not found: {path}")
        return None, title_hint
    cmd = [path] + (args or [])
    proc = subprocess.Popen(cmd)
    return proc.pid, title_hint


# ─── Orchestration ───────────────────────────────────────────────────────────

def launch_app(app_cfg):
    """Launch an app per config, return (pid_or_None, title_hint)."""
    t = app_cfg.get("type", "")

    if t == "powershell":
        tab_title = app_cfg.get("tab_title")
        # If using command sequence, launch without initial command
        if app_cfg.get("commands"):
            return launch_powershell(None, tab_title=tab_title)
        return launch_powershell(app_cfg.get("command") or None, tab_title=tab_title)

    if t == "chrome":
        return launch_chrome(app_cfg.get("url"))

    if t == "chrome_pwa":
        return launch_chrome_pwa(
            app_id=app_cfg.get("app_id"),
            shortcut_path=app_cfg.get("shortcut_path"),
            title_hint=app_cfg.get("title_hint", ""),
        )

    if t == "terminal_grid":
        return launch_terminal_grid(app_cfg.get("panes", []), tab_title=app_cfg.get("tab_title"))

    if t == "executable":
        return launch_executable(
            app_cfg["path"],
            args=app_cfg.get("args"),
            title_hint=app_cfg.get("title_hint", ""),
        )

    print(f"    [!] Unknown app type: {t}")
    return None, ""


def position_app(pid, title_hint, before_hwnds, rect, quadrant, delay):
    """Find the launched window and move it into place."""
    x, y, w, h = rect
    time.sleep(delay)

    hwnd = None

    # Try PID-based lookup first (reliable for PowerShell)
    if pid:
        windows = find_windows_by_pid(pid)
        if windows:
            hwnd = windows[0]

    # Fallback: find new window by title hint
    if not hwnd and title_hint:
        hwnd = wait_for_new_window(before_hwnds, title_hint, timeout=8)

    # Last resort: any new window
    if not hwnd:
        hwnd = wait_for_new_window(before_hwnds, timeout=5)

    if hwnd:
        if quadrant == "full":
            move_window(hwnd, x, y, w, h)
            user32.ShowWindow(hwnd, SW_MAXIMIZE)
        else:
            move_window(hwnd, x, y, w, h)
        title = get_window_title(hwnd)
        print(f"    -> Positioned: {title[:60]}")
        return hwnd
    else:
        print(f"    [!] Could not find window")
        return None


def run_setup(config_path, dry_run=False):
    """Main entry: read config, launch & position every app.
    If dry_run=True, prints the launch plan without executing anything."""
    with open(config_path, "r") as f:
        config = json.load(f)

    monitors = get_monitors()
    if dry_run:
        print(f"DRY RUN — no apps will be launched\n")
    print(f"Detected {len(monitors)} monitor(s)\n")

    for mon_cfg in config.get("monitors", []):
        idx = mon_cfg.get("index", 0)
        desc = mon_cfg.get("description", f"Monitor {idx}")

        monitor = resolve_monitor(monitors, mon_cfg)
        if monitor is None:
            dev = mon_cfg.get("device", "")
            id_str = f"device={dev}" if dev else f"index={idx}"
            print(f"[!] Monitor not found ({id_str}). Skipping: {desc}")
            continue

        match_kind = "device" if mon_cfg.get("device") == monitor.get("device") and mon_cfg.get("device") else "index"
        print(f"--- {desc}  (matched by {match_kind}) ---")
        print(f"    Work area: ({monitor['left']},{monitor['top']}) "
              f"{monitor['width']}x{monitor['height']}\n")

        quadrants = mon_cfg.get("quadrants", {})
        layout = mon_cfg.get("layout")
        if layout:
            valid_zones = LAYOUT_ZONES.get(layout)
            if valid_zones:
                quadrants = {k: v for k, v in quadrants.items() if k in valid_zones}
        for quadrant_name, app_cfg in quadrants.items():
            if not app_cfg:
                continue

            rect = get_quadrant_rect(monitor, quadrant_name)
            if not rect:
                print(f"    [!] Unknown quadrant: {quadrant_name}")
                continue

            name = app_cfg.get("name", app_cfg.get("type", "?"))
            x, y, w, h = rect
            print(f"  [{quadrant_name}] {name}  ->  ({x},{y}) {w}x{h}")

            if dry_run:
                _print_dry_run(app_cfg)
                print()
                continue

            before = get_all_visible_hwnds()
            pid, title_hint = launch_app(app_cfg)
            delay = app_cfg.get("launch_delay", 1.5)
            hwnd = position_app(pid, title_hint, before, rect, quadrant_name, delay)

            # Send command sequence after positioning (PowerShell)
            commands = app_cfg.get("commands")
            if hwnd and commands:
                print(f"    -> Sending {len(commands)} command(s)...")
                send_commands(hwnd, commands)

            print()

    print("Dry run complete." if dry_run else "Setup complete!")


def _print_dry_run(app_cfg):
    """Print what would happen for one app without launching it."""
    t = app_cfg.get("type", "")
    delay = app_cfg.get("launch_delay", 1.5)
    print(f"    Type: {t}  |  launch_delay: {delay}s")
    if t == "powershell":
        if app_cfg.get("tab_title"):
            print(f"    Tab title: {app_cfg['tab_title']}")
        if app_cfg.get("command"):
            print(f"    Command: {app_cfg['command']}")
        for i, step in enumerate(app_cfg.get("commands", []), 1):
            d = step.get("delay", 0)
            c = step.get("command", "")
            print(f"    Step {i}: wait {d}s, then run: {c}")
    elif t == "chrome":
        print(f"    URL: {app_cfg.get('url') or '(default startup)'}")
    elif t == "chrome_pwa":
        if app_cfg.get("app_id"):
            print(f"    App ID: {app_cfg['app_id']}")
        if app_cfg.get("shortcut_path"):
            print(f"    Shortcut: {app_cfg['shortcut_path']}")
    elif t == "executable":
        print(f"    Path: {app_cfg.get('path', '(missing)')}")
        if app_cfg.get("args"):
            print(f"    Args: {app_cfg['args']}")
    elif t == "terminal_grid":
        for i, pane in enumerate(app_cfg.get("panes", []), 1):
            d = pane.get("directory", "")
            c = pane.get("command", "")
            print(f"    Pane {i}: dir={d or '(default)'}  cmd={c or '(none)'}")


# ─── Detect Mode ─────────────────────────────────────────────────────────────

def detect_monitors():
    monitors = get_monitors()
    print(f"\nDetected {len(monitors)} monitor(s):\n")
    print(f"  {'Index':<7} {'Primary':<9} {'Position (x,y)':<20} "
          f"{'Work Area':<15} {'Device'}")
    print(f"  {'-'*75}")
    for i, m in enumerate(monitors):
        pos = f"({m['left']}, {m['top']})"
        size = f"{m['width']}x{m['height']}"
        pri = "  *" if m["primary"] else ""
        print(f"  {i:<7} {pri:<9} {pos:<20} {size:<15} {m['device']}")

    print(f"""
How to use:
  1. Match each index above to your physical monitor.
     - Index 0 is your primary (laptop) display.
     - Others are sorted left-to-right by position.
  2. Edit config.json and set the correct "index" for each monitor entry.
  3. Run:  python screen_setup.py
""")


# ─── Entry Point ─────────────────────────────────────────────────────────────

def main():
    if "--detect" in sys.argv:
        detect_monitors()
        return

    dry_run = "--dry-run" in sys.argv

    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(script_dir, "config.json")

    # Build a set of args that are "consumed" by named flags so we can skip them
    # when scanning for a positional file path.
    consumed = set()

    # --profile NAME → load profiles/<name>.json
    if "--profile" in sys.argv:
        i = sys.argv.index("--profile")
        if i + 1 < len(sys.argv):
            profile_name = sys.argv[i + 1]
            config_path = os.path.join(script_dir, "profiles", f"{profile_name}.json")
            consumed.add(sys.argv[i + 1])

    # Positional file path overrides
    for arg in sys.argv[1:]:
        if not arg.startswith("-") and arg not in consumed:
            config_path = arg
            break

    if not os.path.isfile(config_path):
        print(f"Config not found: {config_path}")
        print("Run with --detect first to identify your monitors, then create config.json")
        return

    run_setup(config_path, dry_run=dry_run)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _logging.exception("Unhandled error during setup")
        raise
