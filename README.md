# Screen Setup Manager

A zero-dependency Windows 11 tool for configuring and launching multi-monitor workspace layouts. Visually assign apps to monitor zones using a drag-and-drop GUI, save reusable presets, then launch everything in one click — each app positioned exactly where you want it across all your screens.

Built with Python's tkinter and the Win32 API via ctypes. No pip install required.

![Screenshot](screenshot.png)

---

## Features

- **Visual monitor layout** — see all connected monitors drawn to scale on a canvas, divided into snap-layout zones
- **8 snap layouts** — Full Screen, 2 Halves, Top/Bottom, Left 2/3 + Right 1/3, Right 2/3, 3 Thirds, Half + Right Quarters, 4 Quarters
- **5 app types** — PowerShell (with multi-step command sequences), Chrome, Chrome PWA, Windows Terminal 2x2 grid, any .exe
- **Drag-and-drop** — drag apps between zones to rearrange, drag to the preset bar to save, drag presets onto zones to apply, drag off monitors to clear
- **Preset storage** — save fully configured app entries as reusable presets for quick re-assignment
- **Installed app scanner** — scan Start Menu shortcuts to find and assign installed apps
- **File drop** — drag .exe files from Explorer directly onto the window
- **Windows-native editing** — Enter to save, Escape to close, unsaved-change warnings when navigating away
- **One-click launch** — Run Setup reads config.json and launches + positions every app using Win32 window management
- **Dark theme** — Perplexity/Comet-inspired dark UI with Windows 11 title bar theming

---

## Quick Start

1. **Open the GUI** — double-click `run_gui.bat` (or `run_gui_silent.vbs` for no console flash)
2. **Identify your monitors** — click "Identify Monitors" to flash index numbers on each screen
3. **Configure zones** — click any zone on the canvas, choose an app type, fill in the fields, press Enter to save
4. **Run** — click "Run Setup" or press Ctrl+R to launch and position everything

---

## Files

| File | Description |
|------|-------------|
| `gui.py` | Interactive tkinter GUI for visually configuring multi-monitor workspace layouts with drag-and-drop, preset storage, and app assignment. |
| `screen_setup.py` | Headless execution engine that reads config.json, launches each configured app, and positions windows into their assigned monitor zones using Win32 API. |
| `config.json` | User configuration file storing monitor definitions, snap layouts, zone-to-app assignments, and all app-specific settings. |
| `presets.json` | Saved preset storage — fully configured app entries that can be dragged onto any zone for quick reuse. |
| `app_library.json` | Auto-generated cache of discovered/dropped applications with their names, paths, and detected types (created on first use). |
| `run_gui.bat` | Batch launcher that starts the GUI using pythonw (no console window). |
| `run_gui_silent.vbs` | VBScript launcher that starts the GUI completely silently with no window flash. |
| `run_setup.bat` | Batch launcher that runs the workspace setup in a console window with pause at the end. |
| `run_setup_silent.vbs` | VBScript launcher that runs the workspace setup silently in the background. |
| `setup.log` | Stdout log captured when screen_setup.py runs under pythonw (no console attached). |
| `setup_error.log` | Error log for unhandled exceptions during setup execution. |

---

## gui.py — Functions

### Top-Level

| Function | Description |
|----------|-------------|
| `detect_monitors()` | Enumerates all connected monitors using the Win32 `EnumDisplayMonitors` API, returning position, resolution, device name, and primary status sorted left-to-right. |
| `detect_installed_apps()` | Scans Windows Start Menu shortcuts via PowerShell to discover installed applications and their executable paths, caching results for the session. |
| `_hex_to_colorref(hex_color)` | Converts a `#RRGGBB` hex color string to a Win32 COLORREF integer in `0x00BBGGRR` format. |
| `apply_title_bar_theme(root, ...)` | Applies dark title bar colors (caption, text, border) to a tkinter window using the Windows 11 `DwmSetWindowAttribute` API. |
| `enable_file_drop(root, callback)` | Hooks the Win32 `WM_DROPFILES` message on a tkinter window to enable dragging files from Explorer onto the app. |
| `main()` | Entry point — sets DPI awareness, creates the root tkinter window, initializes the App, applies theming, enables file drop, and starts the main loop. |

### Classes

| Class | Description |
|-------|-------------|
| `MONITORINFOEXW` | ctypes Structure wrapping the Win32 MONITORINFOEXW struct for monitor enumeration. |
| `PillButton` | Custom rounded pill-shaped button widget drawn on a tkinter Canvas with hover effects. |
| `CanvasTooltip` | Floating tooltip widget that follows the mouse cursor over the monitor canvas. |
| `App` | Main application class containing all GUI state, configuration management, and user interaction logic. |

### PillButton Methods

| Method | Description |
|--------|-------------|
| `__init__(...)` | Creates a pill button with configurable text, colors, size, radius, and click command. |
| `_lighten(hex_color, amount)` | Static method that lightens a hex color by adding a fixed amount to each RGB channel. |
| `_rounded_rect(...)` | Draws a rounded rectangle on the canvas using a smoothed polygon. |
| `_draw(color)` | Redraws the pill button with the specified background color and centered text. |

### CanvasTooltip Methods

| Method | Description |
|--------|-------------|
| `__init__(canvas)` | Initializes the tooltip attached to a specific canvas widget. |
| `show(text, event)` | Displays the tooltip near the mouse cursor with the given multi-line text. |
| `hide()` | Destroys the tooltip window if it is currently visible. |

### App — Initialization & Config I/O

| Method | Description |
|--------|-------------|
| `__init__(root)` | Initializes the application: loads config, detects monitors, sets up styles, builds the full UI, and configures keyboard shortcuts. |
| `load_config()` | Reads and returns the workspace configuration from config.json, or an empty structure if the file doesn't exist. |
| `save_config(quiet)` | Writes the current configuration to config.json and optionally shows a confirmation dialog. |
| `_load_app_library()` | Loads the saved app library from app_library.json, pruning entries whose executables no longer exist on disk. |
| `_save_app_library()` | Persists the in-memory app library list to app_library.json. |
| `_add_to_app_library(name, path, app_type)` | Adds a new application entry to the library if its path isn't already present, then saves to disk. |
| `_get_app_types()` | Returns the full dropdown list combining built-in app types with saved library app names. |
| `_find_lib_app(name)` | Looks up and returns an app library entry by its display name, or None if not found. |
| `_load_config()` | Opens a file dialog to load an external JSON config file, validates it, and replaces the current configuration. |
| `_cfg_entry(mi)` | Returns the config dict for a specific monitor index, or None if it doesn't exist. |
| `_ensure_cfg(mi)` | Returns the config dict for a monitor index, creating a new empty entry if one doesn't exist yet. |
| `_quad_cfg(mi, qn)` | Returns the app configuration dict for a specific zone on a specific monitor, or empty dict if unset. |

### App — Preset Storage

| Method | Description |
|--------|-------------|
| `_load_presets()` | Reads saved presets from presets.json, returning an empty list if the file doesn't exist or is invalid. |
| `_save_presets()` | Writes the current presets list to presets.json. |
| `_add_preset(cfg)` | Deep-copies an app configuration and appends it to the presets list, then saves and rebuilds the storage panel. |
| `_remove_preset(index)` | Removes a preset by its list index, saves to disk, and rebuilds the storage panel. |

### App — Styles & UI Construction

| Method | Description |
|--------|-------------|
| `_setup_styles()` | Configures ttk widget styles (Combobox, LabelFrame, Scrollbar) to match the dark theme. |
| `_build_ui()` | Constructs the entire GUI layout: title bar, monitor canvas, monitor info bar, preset storage strip, scrollable config editor, and bottom button bar with keyboard shortcuts. |
| `_show_welcome()` | Displays the initial welcome message and tips in the config editor area when no zone is selected. |
| `_build_mon_bar()` | Builds the monitor info bar below the canvas showing each monitor's name, resolution, and snap layout picker. |
| `_update_scroll()` | Shows or hides the config panel scrollbar based on whether content exceeds the visible area. |
| `_status(text)` | Updates the status bar text and auto-clears it after 5 seconds. |

### App — Editor Dirty Tracking

| Method | Description |
|--------|-------------|
| `_snapshot_editor()` | Captures a snapshot of all current editor field values to use as the baseline for dirty-checking. |
| `_get_editor_snapshot()` | Returns the current editor field values as a comparable dict, including pane vars and command steps. |
| `_is_editor_dirty()` | Compares current editor field values against the saved snapshot to determine if anything has changed. |
| `_check_editor_dirty()` | If the editor has unsaved changes, shows a Save/Discard/Cancel dialog; returns True if the user chose to stay. |

### App — Window Lifecycle

| Method | Description |
|--------|-------------|
| `_on_closing()` | Handles window close: checks for unapplied editor changes and unsaved config changes, prompting the user for each. |
| `_deselect(force)` | Clears the current zone selection and returns to the welcome view, optionally skipping the unsaved-changes check. |
| `_request_redraw()` | Schedules a debounced canvas redraw, coalescing rapid events into a single draw at ~60fps. |
| `_do_redraw()` | Executes the actual canvas redraw after the debounce timer fires. |

### App — Monitor Canvas

| Method | Description |
|--------|-------------|
| `_get_layout_zones(entry)` | Returns the list of valid zone names for a monitor config entry based on its snap layout setting. |
| `_draw_canvas()` | Clears and redraws the entire monitor canvas, scaling all monitors to fit and rendering each zone with color-coded app indicators. |
| `_draw_zone(x1, y1, x2, y2, mi, zn, cfg)` | Draws a single zone rectangle on the canvas with fill color, selection border, app name, and type label. |
| `_quad_at(x, y)` | Hit-tests canvas coordinates against all drawn zones and returns the (monitor_index, zone_name) tuple, or None. |
| `_on_canvas_click(event)` | Legacy click handler (no longer bound) that selects the zone under the cursor. |
| `_on_canvas_motion(event)` | Handles mouse hover over the canvas: updates cursor style, hover highlighting, and tooltip content. |
| `_on_canvas_leave(event)` | Clears hover state and hides the tooltip when the mouse leaves the canvas (unless dragging). |

### App — Preset Storage Panel

| Method | Description |
|--------|-------------|
| `_build_storage_panel()` | Builds the horizontal preset strip UI with colored cards for each saved preset, hover effects, drag bindings, and a drop-to-save target. |
| `_clear_all_presets()` | Prompts for confirmation then deletes all saved presets and rebuilds the storage panel. |
| `_preset_context_menu(event, index)` | Shows a right-click context menu on a preset card with Delete and Duplicate options. |

### App — Canvas Drag-and-Drop

| Method | Description |
|--------|-------------|
| `_on_canvas_press(event)` | Records the mouse press position and which zone was hit, preparing for a potential drag operation. |
| `_on_canvas_b1_motion(event)` | Detects when mouse movement exceeds the 8px drag threshold on a configured zone, then initiates drag mode with a floating indicator. |
| `_on_canvas_release(event)` | Completes a drag operation on release, or falls through to normal zone selection if the mouse didn't move enough to drag. |
| `_create_drag_indicator(cfg, x_root, y_root)` | Creates a semi-transparent floating toplevel window showing the app name and type that follows the cursor during drag. |
| `_complete_drag(event)` | Determines the drop target (zone, storage panel, or outside) and applies the appropriate action: move, save preset, or clear slot. |
| `_is_over_storage(x_root, y_root)` | Tests whether screen coordinates fall within the bounds of the preset storage panel. |
| `_update_storage_highlight(event)` | Highlights the storage drop zone with an accent color when dragging over it. |
| `_reset_storage_highlight()` | Resets the storage drop zone back to its default muted appearance. |
| `_bind_preset_drag(widget, preset_idx)` | Attaches press/motion/release event handlers to a preset card widget enabling drag-to-canvas functionality. |

### App — Installed App Picker

| Method | Description |
|--------|-------------|
| `_show_app_picker(mi, qn)` | Shows a searchable popup listing all installed applications detected from Start Menu shortcuts, with click-to-assign functionality. |
| `_fill_detected_fields(path, name)` | Auto-fills the path and title_hint editor fields after a type change triggered by app detection. |

### App — Layout Picker

| Method | Description |
|--------|-------------|
| `_show_layout_picker(mi)` | Displays a popup with visual thumbnails of all 8 snap layouts, allowing the user to change how a monitor's zones are divided. |
| `_apply_layout(mi, layout_id, zones, popup)` | Applies the selected snap layout to a monitor, warning if existing configured zones will be removed. |

### App — Selection & Editor

| Method | Description |
|--------|-------------|
| `_select(mi, qn)` | Selects a zone for editing: checks for unsaved changes, updates headers, builds the editor form, and redraws the canvas. |
| `_build_editor(mi, qn)` | Constructs the full config editor panel for a selected zone with app type dropdown, type-specific fields, action buttons, Enter binding, and dirty-state snapshot. |
| `_build_type_fields()` | Dynamically builds the type-specific input fields (PowerShell commands, Chrome URL, executable path, terminal grid panes, etc.) based on the selected app type. |
| `_browse_file(var)` | Opens a file picker dialog for executables/shortcuts and sets the result into the given StringVar. |
| `_browse_dir(var)` | Opens a directory picker dialog and sets the selected path into the given StringVar. |

### App — Apply / Remove

| Method | Description |
|--------|-------------|
| `_apply_and_save(mi, qn)` | Applies the current editor fields to the zone config, saves to disk, and takes a fresh editor snapshot. |
| `_apply(mi, qn)` | Reads all editor field values, builds the app config dict for the selected zone, and marks the config as unsaved. |
| `_remove(mi, qn)` | Clears the app configuration from a zone, deselects it, and returns to the welcome view. |

### App — Actions

| Method | Description |
|--------|-------------|
| `_run_setup()` | Saves the config and launches screen_setup.py in a new console window to execute the workspace setup. |
| `_identify_monitors()` | Creates a large translucent overlay on each monitor for 3 seconds showing its index number, resolution, and description. |
| `_refresh_monitors()` | Re-enumerates connected monitors, redraws the canvas, and rebuilds the monitor info bar. |
| `_on_file_drop(files)` | Handles .exe files dragged from Explorer onto the window: adds to app library and auto-fills editor fields if a zone is selected. |

---

## screen_setup.py — Functions

### Classes

| Class | Description |
|-------|-------------|
| `KEYBDINPUT` | ctypes Structure wrapping the Win32 KEYBDINPUT struct for synthesizing keyboard input via SendInput. |
| `INPUT` | ctypes Structure wrapping the Win32 INPUT union struct used to send keyboard events. |
| `MONITORINFOEXW` | ctypes Structure wrapping the Win32 MONITORINFOEXW struct for monitor enumeration. |

### Monitor Detection

| Function | Description |
|----------|-------------|
| `get_monitors()` | Enumerates all connected monitors using Win32 `EnumDisplayMonitors`, returning work area coordinates and metadata sorted primary-first then left-to-right. |
| `get_quadrant_rect(monitor, quadrant)` | Calculates the pixel rectangle (x, y, width, height) for any of the 17 supported snap-layout zones within a monitor's work area. |

### Window Management

| Function | Description |
|----------|-------------|
| `get_all_visible_hwnds()` | Returns a set of all visible top-level window handles that have a non-empty title, used as a baseline for detecting newly launched windows. |
| `find_windows_by_pid(pid)` | Finds all visible windows belonging to a specific process ID by enumerating all windows and matching their owning PID. |
| `get_window_title(hwnd)` | Retrieves the title bar text of a window given its handle using Win32 `GetWindowTextW`. |
| `move_window(hwnd, x, y, width, height)` | Restores a window from maximized state if needed, then moves and resizes it to the specified position using `SetWindowPos`. |
| `wait_for_new_window(before_hwnds, title_hint, timeout)` | Polls repeatedly until a new window appears that wasn't in the baseline set, optionally matching a title hint substring. |

### Keyboard Input

| Function | Description |
|----------|-------------|
| `_find_chrome()` | Searches common installation paths for chrome.exe and returns the first one found, or None. |
| `_send_key(vk, scan, flags)` | Sends a single keyboard event (key down or up) via the Win32 `SendInput` API. |
| `type_text(hwnd, text)` | Types a string into a window by bringing it to the foreground and sending individual Unicode key events for each character. |
| `press_enter(hwnd)` | Sends a VK_RETURN key press and release to a window to simulate pressing the Enter key. |
| `send_commands(hwnd, commands)` | Sends a sequence of typed commands to a window, each preceded by an optional delay, simulating terminal input. |

### App Launchers

| Function | Description |
|----------|-------------|
| `launch_powershell(command, tab_title)` | Launches a PowerShell process in a new console window with optional startup command and custom window title. |
| `launch_chrome(url)` | Launches Google Chrome in a new window, optionally navigating to a specific URL. |
| `launch_chrome_pwa(app_id, shortcut_path, title_hint)` | Launches a Chrome Progressive Web App either via its shortcut file or by Chrome app ID. |
| `launch_terminal_grid(panes, tab_title)` | Launches Windows Terminal with a 2x2 split-pane grid, each pane configured with its own directory and startup command. |
| `launch_executable(path, args, title_hint)` | Launches any executable file with optional command-line arguments. |

### Orchestration

| Function | Description |
|----------|-------------|
| `launch_app(app_cfg)` | Dispatches to the appropriate launcher function based on the app type field in the config, returning (pid, title_hint). |
| `position_app(pid, title_hint, before_hwnds, rect, quadrant, delay)` | Waits for a launched app's window to appear, then moves and resizes it into its assigned zone rectangle. |
| `run_setup(config_path)` | Main orchestration loop: reads the config file, iterates over all monitors and zones, launching and positioning each app in sequence. |
| `detect_monitors()` | Prints a formatted table of all detected monitors with index, position, resolution, and device name for manual identification. |
| `main()` | Entry point that routes to either monitor detection (`--detect`) or workspace setup execution based on command-line arguments. |

---

## config.json — Schema

```json
{
  "monitors": [
    {
      "index": 0,
      "description": "Monitor 1 - Primary (1920x1080)",
      "layout": "quarters",
      "quadrants": {
        "top_left": {
          "type": "powershell",
          "name": "My Terminal",
          "launch_delay": 1.0,
          "tab_title": "Dev",
          "command": "cd C:\\projects"
        },
        "top_right": {
          "type": "chrome",
          "name": "Browser",
          "launch_delay": 2.0,
          "url": "https://example.com"
        }
      }
    }
  ]
}
```

### Supported App Types

| Type | Required Fields | Optional Fields |
|------|----------------|-----------------|
| `powershell` | — | `tab_title`, `command`, `commands` (multi-step sequence with delays) |
| `chrome` | — | `url` |
| `chrome_pwa` | `app_id` or `shortcut_path` | `title_hint` |
| `executable` | `path` | `args`, `title_hint` |
| `terminal_grid` | `panes` (list of 4 `{directory, command}`) | `tab_title` |

All types share: `name`, `launch_delay` (seconds to wait before positioning).

---

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Enter` | Apply & save the current zone editor |
| `Escape` | Close the editor / deselect zone (prompts if unsaved) |
| `Ctrl+S` | Save config to disk |
| `Ctrl+R` | Run workspace setup |

---

## Requirements

- Windows 10/11
- Python 3.8+ (uses only standard library)
- No pip packages required
