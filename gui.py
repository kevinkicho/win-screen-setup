"""
Screen Setup Manager - Visual GUI for configuring multi-monitor workspace layouts.
No external dependencies - tkinter + Win32 API via ctypes.
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import copy
import json
import os
import subprocess
import sys
import ctypes
import ctypes.wintypes

from theme import (
    BG, SURFACE, CARD, ENTRY_BG, BORDER,
    TEXT, TEXT_DIM, TEXT_MUTED,
    ACCENT, ACCENT_LT, ACCENT_DK,
    GREEN, GREEN_DK, RED, AMBER,
    FONT,
    TYPE_COLORS, EMPTY_COLOR, SELECTED_BORDER,
    ZONE_LABELS, ZONE_FRACTS, SNAP_LAYOUTS, QUADRANT_LABELS,
    APP_TYPES, APP_TYPE_DESC, POWERSHELL_TEMPLATES,
)
from pill_button import PillButton, CanvasTooltip
from win32_helpers import (
    atomic_write_json as _atomic_write_json,
    detect_monitors,
    detect_installed_apps, installed_apps_scanned,
    apply_title_bar_theme,
    enable_file_drop, enable_display_change,
)


# ─── Main Application ───────────────────────────────────────────────────────

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("Screen Setup Manager")
        self.root.geometry("1150x890")
        self.root.minsize(950, 720)
        self.root.configure(bg=BG)

        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        self.config_path = os.path.join(self.script_dir, "config.json")
        self.app_lib_path = os.path.join(self.script_dir, "app_library.json")
        self.profiles_dir = os.path.join(self.script_dir, "profiles")
        self.active_profile_path = os.path.join(self.script_dir, "active_profile.json")
        self._migrate_to_profiles()
        self.active_profile = self._load_active_profile()
        self.config = self.load_config()
        self.app_library = self._load_app_library()
        self.monitors = detect_monitors()

        self.field_vars = {}
        self.pane_vars = []
        self.canvas_quads = []    # (x1,y1,x2,y2, mon_idx, quad_name, rect_id)
        self.hovered_quad = None  # (mon_idx, quad_name)
        self.sel_mon = None
        self.sel_quad = None
        self.presets_path = os.path.join(self.script_dir, "presets.json")
        self.presets = self._load_presets()
        self._drag_data = None
        self._drag_win = None
        self._press_x = 0
        self._press_y = 0
        self._press_hit = None
        self._dragging = False
        self._editor_snapshot = None   # snapshot of field values when editor opened
        self._editor_dirty = False     # True if user changed fields since last apply
        self.tooltip = None
        self._unsaved = False
        self._redraw_id = None    # debounce timer for canvas redraw
        self._zone_clipboard = None  # copied zone cfg for paste
        self._undo_stack = []      # ring buffer of (config, presets) snapshots
        self._undo_max = 20

        self._setup_styles()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)
        self.root.after(100, self._draw_canvas)

    # ─── Config I/O ──────────────────────────────────────────────────────

    # --- Profile management ---

    def _migrate_to_profiles(self):
        if not os.path.isdir(self.profiles_dir):
            os.makedirs(self.profiles_dir, exist_ok=True)
            if os.path.isfile(self.config_path):
                with open(self.config_path) as f:
                    data = json.load(f)
                _atomic_write_json(os.path.join(self.profiles_dir, "Default.json"), data)
            else:
                _atomic_write_json(os.path.join(self.profiles_dir, "Default.json"),
                                    {"monitors": []})

    def _load_active_profile(self):
        if os.path.isfile(self.active_profile_path):
            try:
                with open(self.active_profile_path) as f:
                    data = json.load(f)
                name = data.get("active")
                if name and os.path.isfile(self._profile_path(name)):
                    return name
            except (json.JSONDecodeError, OSError):
                pass
        profs = self._list_profiles()
        return profs[0] if profs else "Default"

    def _save_active_profile(self):
        _atomic_write_json(self.active_profile_path, {"active": self.active_profile})

    def _profile_path(self, name):
        return os.path.join(self.profiles_dir, f"{name}.json")

    def _list_profiles(self):
        if not os.path.isdir(self.profiles_dir):
            return []
        names = []
        for fname in os.listdir(self.profiles_dir):
            if fname.endswith(".json"):
                names.append(fname[:-5])
        return sorted(names)

    def load_config(self):
        path = self._profile_path(self.active_profile)
        if os.path.isfile(path):
            with open(path) as f:
                return json.load(f)
        if os.path.isfile(self.config_path):
            with open(self.config_path) as f:
                return json.load(f)
        return {"monitors": []}

    def save_config(self, quiet=False):
        path = self._profile_path(self.active_profile)
        _atomic_write_json(path, self.config)
        _atomic_write_json(self.config_path, self.config)
        self._save_active_profile()
        self._unsaved = False
        if not quiet:
            messagebox.showinfo("Saved",
                f"Profile '{self.active_profile}' saved.")
        self._status(f"Saved profile: {self.active_profile}")

    def _switch_profile(self, name):
        if name == self.active_profile:
            return
        if self._unsaved:
            answer = messagebox.askyesnocancel(
                "Unsaved Changes",
                f"You have unsaved changes in '{self.active_profile}'.\n\n"
                f"Save before switching to '{name}'?",
                parent=self.root)
            if answer is None:
                return
            if answer:
                self.save_config(quiet=True)
        self.active_profile = name
        self._save_active_profile()
        self.config = self.load_config()
        _atomic_write_json(self.config_path, self.config)
        self._unsaved = False
        self._undo_stack.clear()
        self.sel_mon = None
        self.sel_quad = None
        self._draw_canvas()
        self._build_mon_bar()
        self._show_welcome()
        self.cfg_header.configure(text="Click a quadrant above to configure it")
        self.cfg_subheader.configure(text="")
        self._update_profile_label()
        self._status(f"Switched to profile: {name}")

    def _new_profile(self):
        name = self._prompt_profile_name("New Profile", "Name for new profile:")
        if not name:
            return
        if os.path.isfile(self._profile_path(name)):
            messagebox.showerror("Exists", f"Profile '{name}' already exists.", parent=self.root)
            return
        if self._unsaved:
            self.save_config(quiet=True)
        _atomic_write_json(self._profile_path(name), {"monitors": []})
        self.active_profile = name
        self._save_active_profile()
        self.config = {"monitors": []}
        _atomic_write_json(self.config_path, self.config)
        self._unsaved = False
        self._undo_stack.clear()
        self.sel_mon = None
        self.sel_quad = None
        self._draw_canvas()
        self._build_mon_bar()
        self._show_welcome()
        self._update_profile_label()
        self._status(f"Created profile: {name}")

    def _duplicate_profile(self):
        name = self._prompt_profile_name("Duplicate Profile",
                                         f"Copy '{self.active_profile}' to new profile named:")
        if not name:
            return
        if os.path.isfile(self._profile_path(name)):
            messagebox.showerror("Exists", f"Profile '{name}' already exists.", parent=self.root)
            return
        if self._unsaved:
            self.save_config(quiet=True)
        _atomic_write_json(self._profile_path(name), self.config)
        self.active_profile = name
        self._save_active_profile()
        self._update_profile_label()
        self._status(f"Duplicated as: {name}")

    def _rename_profile(self):
        new = self._prompt_profile_name("Rename Profile",
                                        f"New name for '{self.active_profile}':",
                                        initial=self.active_profile)
        if not new or new == self.active_profile:
            return
        if os.path.isfile(self._profile_path(new)):
            messagebox.showerror("Exists", f"Profile '{new}' already exists.", parent=self.root)
            return
        os.rename(self._profile_path(self.active_profile), self._profile_path(new))
        self.active_profile = new
        self._save_active_profile()
        self._update_profile_label()
        self._status(f"Renamed to: {new}")

    def _delete_profile(self):
        profs = self._list_profiles()
        if len(profs) <= 1:
            messagebox.showerror("Cannot Delete",
                                 "Cannot delete the only profile.", parent=self.root)
            return
        ok = messagebox.askyesno(
            "Delete Profile",
            f"Delete profile '{self.active_profile}'?\n\nThis cannot be undone.",
            parent=self.root)
        if not ok:
            return
        os.remove(self._profile_path(self.active_profile))
        remaining = [p for p in self._list_profiles() if p != self.active_profile]
        self.active_profile = remaining[0]
        self._save_active_profile()
        self.config = self.load_config()
        _atomic_write_json(self.config_path, self.config)
        self._unsaved = False
        self._undo_stack.clear()
        self.sel_mon = None
        self.sel_quad = None
        self._draw_canvas()
        self._build_mon_bar()
        self._show_welcome()
        self._update_profile_label()
        self._status(f"Deleted; switched to: {self.active_profile}")

    def _prompt_profile_name(self, title, prompt, initial=""):
        popup = tk.Toplevel(self.root)
        popup.title(title)
        popup.configure(bg=BG)
        popup.transient(self.root)
        popup.grab_set()
        popup.resizable(False, False)
        pw, ph = 420, 160
        px = self.root.winfo_x() + (self.root.winfo_width() - pw) // 2
        py = self.root.winfo_y() + (self.root.winfo_height() - ph) // 2
        popup.geometry(f"{pw}x{ph}+{px}+{py}")
        apply_title_bar_theme(popup)

        tk.Label(popup, text=prompt, bg=BG, fg=TEXT,
                 font=(FONT, 10)).pack(padx=20, pady=(20, 8), anchor="w")

        var = tk.StringVar(value=initial)
        entry = tk.Entry(popup, textvariable=var, bg=ENTRY_BG, fg=TEXT,
                         insertbackground=TEXT, font=(FONT, 11), relief="flat", bd=6)
        entry.pack(fill=tk.X, padx=20, pady=(0, 16))
        entry.focus_set()
        entry.select_range(0, tk.END)

        result = [None]

        def ok_action():
            n = var.get().strip()
            if not n:
                return
            n = "".join(c for c in n if c not in '\\/:*?"<>|').strip(". ")
            if not n:
                return
            result[0] = n
            popup.destroy()

        def cancel_action():
            popup.destroy()

        bf = tk.Frame(popup, bg=BG)
        bf.pack(fill=tk.X, padx=20, pady=(0, 16))
        PillButton(bf, "OK", ok_action, bg_color="#1a3a3a", fg_color=ACCENT_LT,
                   hover_color="#224848", width=80, height=30, font_size=10).pack(side=tk.RIGHT, padx=(8, 0))
        PillButton(bf, "Cancel", cancel_action, bg_color=ENTRY_BG, fg_color=TEXT_DIM,
                   hover_color="#333333", width=80, height=30, font_size=10).pack(side=tk.RIGHT)

        popup.bind("<Return>", lambda e: ok_action())
        popup.bind("<Escape>", lambda e: cancel_action())
        self.root.wait_window(popup)
        return result[0]

    def _show_profile_menu(self, anchor):
        menu = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT,
                       activebackground=ACCENT, activeforeground="white",
                       font=(FONT, 9), bd=0)
        for name in self._list_profiles():
            mark = "✓" if name == self.active_profile else " "
            label = f"  {mark} {name}"
            menu.add_command(label=label,
                             command=lambda n=name: self._switch_profile(n))
        menu.add_separator()
        menu.add_command(label="New profile...", command=self._new_profile)
        menu.add_command(label=f"Duplicate '{self.active_profile}'...",
                         command=self._duplicate_profile)
        menu.add_command(label=f"Rename '{self.active_profile}'...",
                         command=self._rename_profile)
        menu.add_separator()
        menu.add_command(label=f"Delete '{self.active_profile}'...",
                         command=self._delete_profile)
        x = anchor.winfo_rootx()
        y = anchor.winfo_rooty() + anchor.winfo_height()
        menu.tk_popup(x, y)

    def _update_profile_label(self):
        if hasattr(self, "_profile_btn"):
            self._profile_btn._text = f"Profile: {self.active_profile} ▾"
            self._profile_btn._draw(self._profile_btn._bg)

    def _load_app_library(self):
        """Load saved app library from disk, pruning entries with missing executables."""
        if os.path.isfile(self.app_lib_path):
            try:
                with open(self.app_lib_path) as f:
                    data = json.load(f)
                # Prune dead paths
                valid = [a for a in data if os.path.isfile(a.get("path", ""))]
                if len(valid) < len(data):
                    _atomic_write_json(self.app_lib_path, valid)
                return valid
            except (json.JSONDecodeError, OSError):
                pass
        return []

    def _save_app_library(self):
        """Persist app library to disk."""
        _atomic_write_json(self.app_lib_path, self.app_library)

    def _add_to_app_library(self, name, path, app_type):
        """Add an app to the library if not already present."""
        for entry in self.app_library:
            if entry.get("path", "").lower() == path.lower():
                return  # already saved
        self.app_library.append({"name": name, "path": path, "type": app_type})
        self.app_library.sort(key=lambda a: a["name"].lower())
        self._save_app_library()

    # ─── Preset Storage I/O ─────────────────────────────────────────────

    def _load_presets(self):
        if os.path.isfile(self.presets_path):
            try:
                with open(self.presets_path) as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        return []

    def _save_presets(self):
        _atomic_write_json(self.presets_path, self.presets)

    def _add_preset(self, cfg):
        preset = copy.deepcopy(cfg)
        self.presets.append(preset)
        self._save_presets()
        self._build_storage_panel()

    def _remove_preset(self, index):
        if 0 <= index < len(self.presets):
            self._push_undo()
            self.presets.pop(index)
            self._save_presets()
            self._build_storage_panel()

    def _get_app_types(self):
        """Return the full dropdown list: built-in types + saved apps."""
        types = list(APP_TYPES)
        if self.app_library:
            types.append("───────────")  # separator
            for app in self.app_library:
                if app["name"] not in types:
                    types.append(app["name"])
        return types

    def _find_lib_app(self, name):
        """Find a library app entry by display name."""
        for app in self.app_library:
            if app["name"] == name:
                return app
        return None

    def _load_config(self):
        path = filedialog.askopenfilename(
            title="Load Config",
            initialdir=self.script_dir,
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path) as f:
                data = json.load(f)
            if "monitors" not in data:
                messagebox.showerror("Invalid Config", "File does not contain a 'monitors' key.")
                return
            self.config = data
            self.config_path = path
            self._unsaved = False
            self.sel_mon = None
            self.sel_quad = None
            self._draw_canvas()
            self._build_mon_bar()
            self._show_welcome()
            self.cfg_header.configure(text="Click a quadrant above to configure it")
            self.cfg_subheader.configure(text="")
            self._status(f"Loaded: {os.path.basename(path)}")
        except (json.JSONDecodeError, OSError) as e:
            messagebox.showerror("Load Error", f"Could not load config:\n{e}")

    def _cfg_entry(self, mi):
        for e in self.config.get("monitors", []):
            if e.get("index") == mi:
                return e
        return None

    def _ensure_cfg(self, mi):
        e = self._cfg_entry(mi)
        if e is None:
            mon = self.monitors[mi] if mi < len(self.monitors) else {}
            e = {"index": mi,
                 "description": f"Monitor {mi} ({mon.get('width','?')}x{mon.get('height','?')})",
                 "device": mon.get("device", ""),
                 "quadrants": {}}
            self.config.setdefault("monitors", []).append(e)
        elif not e.get("device") and mi < len(self.monitors):
            # Backfill device on existing entries so identity survives reordering
            e["device"] = self.monitors[mi].get("device", "")
        return e

    def _quad_cfg(self, mi, qn):
        e = self._cfg_entry(mi)
        if e:
            return e.get("quadrants", {}).get(qn, {})
        return {}

    # ─── Styles ──────────────────────────────────────────────────────────

    def _setup_styles(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("TCombobox", fieldbackground=ENTRY_BG, background=ENTRY_BG,
                     foreground=TEXT, arrowcolor=TEXT_DIM, selectbackground=ACCENT,
                     selectforeground="white", borderwidth=0, padding=6)
        s.map("TCombobox", fieldbackground=[("readonly", ENTRY_BG)],
              bordercolor=[("focus", ACCENT), ("!focus", BORDER)])
        s.configure("TLabelframe", background=SURFACE, foreground=TEXT_DIM,
                     borderwidth=1, relief="flat")
        s.configure("TLabelframe.Label", background=SURFACE, foreground=TEXT_DIM,
                     font=(FONT, 9))
        s.configure("Vertical.TScrollbar", background=ENTRY_BG, troughcolor=BG,
                     borderwidth=0, arrowcolor=TEXT_MUTED, relief="flat",
                     gripcount=0, width=8)
        s.map("Vertical.TScrollbar",
              background=[("active", BORDER), ("pressed", TEXT_MUTED)],
              arrowcolor=[("active", TEXT_DIM), ("pressed", TEXT)])

    # ─── Build UI ────────────────────────────────────────────────────────

    def _build_ui(self):
        # ── Title bar ──
        title_f = tk.Frame(self.root, bg=SURFACE)
        title_f.pack(fill=tk.X, padx=0, pady=0)
        tk.Label(title_f, text="  Screen Setup Manager", bg=SURFACE, fg=TEXT,
                 font=(FONT, 14, "bold")).pack(side=tk.LEFT, padx=8, pady=10)

        # Profile picker (clickable button next to the title)
        self._profile_btn = PillButton(
            title_f, f"Profile: {self.active_profile} ▾",
            lambda: self._show_profile_menu(self._profile_btn),
            bg_color="#1a2a3a", fg_color="#7ec8e3", hover_color="#223848",
            width=220, height=28, font_size=9)
        self._profile_btn.pack(side=tk.LEFT, padx=(8, 0), pady=10)

        info = f"{len(self.monitors)} monitors detected"
        self.info_lbl = tk.Label(title_f, text=info, bg=SURFACE, fg=TEXT_DIM,
                                  font=(FONT, 9))
        self.info_lbl.pack(side=tk.RIGHT, padx=16)

        # ── Monitor canvas ──
        cv_frame = tk.Frame(self.root, bg=SURFACE)
        cv_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(8, 4))

        cv_header = tk.Frame(cv_frame, bg=SURFACE)
        cv_header.pack(fill=tk.X, padx=10, pady=(6, 0))
        tk.Label(cv_header, text="Monitor Layout", bg=SURFACE, fg=TEXT,
                 font=(FONT, 11, "bold")).pack(side=tk.LEFT)
        tk.Label(cv_header, text="Click to configure  \u2022  Drag to move or save as preset",
                 bg=SURFACE, fg=TEXT_MUTED, font=(FONT, 9)).pack(side=tk.LEFT, padx=12)

        # Legend
        leg = tk.Frame(cv_header, bg=SURFACE)
        leg.pack(side=tk.RIGHT)
        for tname, (col, _) in TYPE_COLORS.items():
            tk.Canvas(leg, width=10, height=10, bg=col, highlightthickness=0
                      ).pack(side=tk.LEFT, padx=(6, 2))
            tk.Label(leg, text=tname, bg=SURFACE, fg=TEXT_DIM,
                     font=(FONT, 8)).pack(side=tk.LEFT)

        self.canvas = tk.Canvas(cv_frame, bg=SURFACE, highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True, padx=10, pady=(6, 4))
        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_b1_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.canvas.bind("<Button-3>", self._on_canvas_right_click)
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.canvas.bind("<Configure>", lambda e: self._request_redraw())
        self.tooltip = CanvasTooltip(self.canvas)

        # ── Monitor info bar (below canvas, inside cv_frame) ──
        self.mon_bar = tk.Frame(cv_frame, bg=SURFACE)
        self.mon_bar.pack(fill=tk.X, padx=10, pady=(0, 8))
        self._build_mon_bar()

        # ── Preset Storage Strip ──
        self.storage_outer = tk.Frame(self.root, bg=SURFACE)
        self.storage_outer.pack(fill=tk.X, padx=12, pady=(0, 4))
        self._build_storage_panel()

        # ── Config panel (bottom half) ──
        cfg_outer = tk.Frame(self.root, bg=BG)
        cfg_outer.pack(fill=tk.BOTH, expand=True, padx=12, pady=(4, 4))

        self.cfg_header = tk.Label(cfg_outer, text="Click a quadrant above to configure it",
                                    bg=BG, fg=TEXT, font=(FONT, 12, "bold"))
        self.cfg_header.pack(anchor="w", padx=6, pady=(4, 2))
        self.cfg_subheader = tk.Label(cfg_outer, text="", bg=BG, fg=TEXT_DIM,
                                       font=(FONT, 9))
        self.cfg_subheader.pack(anchor="w", padx=6, pady=(0, 6))

        # Scrollable config content
        scroll_outer = tk.Frame(cfg_outer, bg=BG)
        scroll_outer.pack(fill=tk.BOTH, expand=True)
        self.cfg_canvas = tk.Canvas(scroll_outer, bg=BG, highlightthickness=0)
        self.cfg_sb = ttk.Scrollbar(scroll_outer, orient="vertical", command=self.cfg_canvas.yview)
        self.cfg_frame = tk.Frame(self.cfg_canvas, bg=BG)
        self.cfg_frame.bind("<Configure>", lambda e: self._update_scroll())
        self.cfg_canvas.create_window((0, 0), window=self.cfg_frame, anchor="nw", tags="cfg_win")
        self.cfg_canvas.configure(yscrollcommand=self.cfg_sb.set)
        self.cfg_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # Scrollbar starts hidden — shown only when content overflows
        self._sb_visible = False

        def _cfg_resize(e):
            self.cfg_canvas.itemconfig("cfg_win", width=e.width)
            self._update_scroll()
        self.cfg_canvas.bind("<Configure>", _cfg_resize)

        def _mousewheel(e):
            self.cfg_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        self.root.bind_all("<MouseWheel>", _mousewheel)

        # Initial empty state
        self._show_welcome()

        # ── Button bar ──
        bar = tk.Frame(self.root, bg=SURFACE)
        bar.pack(fill=tk.X, padx=0, pady=0)

        bl = tk.Frame(bar, bg=SURFACE)
        bl.pack(side=tk.LEFT, padx=10, pady=8)
        PillButton(bl, "Run Setup", self._run_setup, bg_color="#1a3a3a", fg_color=ACCENT_LT,
                   hover_color="#224848", width=120, height=34, font_size=10, bold=True).pack(side=tk.LEFT, padx=(0, 6))
        PillButton(bl, "Save Config", lambda: self.save_config(), bg_color="#1a2a3a", fg_color="#7ec8e3",
                   hover_color="#223848", width=120, height=34, font_size=10).pack(side=tk.LEFT, padx=(0, 6))
        PillButton(bl, "Load Config", self._load_config, bg_color="#1a2a3a", fg_color="#7ec8e3",
                   hover_color="#223848", width=120, height=34, font_size=10).pack(side=tk.LEFT, padx=(0, 6))
        PillButton(bl, "Identify Monitors", self._identify_monitors, bg_color=ENTRY_BG, fg_color=TEXT_DIM,
                   hover_color="#333333", width=150, height=34, font_size=10).pack(side=tk.LEFT, padx=(0, 6))
        PillButton(bl, "Refresh", self._refresh_monitors, bg_color=ENTRY_BG, fg_color=TEXT_DIM,
                   hover_color="#333333", width=100, height=34, font_size=10).pack(side=tk.LEFT)

        self.status_lbl = tk.Label(bar, text="Ctrl+S save  |  Ctrl+R run  |  Ctrl+Z undo", bg=SURFACE,
                                    fg=TEXT_MUTED, font=(FONT, 9))
        self.status_lbl.pack(side=tk.RIGHT, padx=14)

        self.root.bind("<Control-s>", lambda e: self.save_config())
        self.root.bind("<Control-r>", lambda e: self._run_setup())
        self.root.bind("<Control-z>", lambda e: self._undo())
        self.root.bind("<Escape>", lambda e: self._deselect())

    def _on_closing(self):
        """Warn about unsaved changes before closing."""
        # Check editor-level dirty first
        if self._is_editor_dirty():
            answer = messagebox.askyesnocancel(
                "Unsaved Editor Changes",
                "The current zone editor has unapplied changes.\n\n"
                "Apply and save before closing?",
                parent=self.root)
            if answer is None:
                return
            if answer and self.sel_mon is not None and self.sel_quad is not None:
                self._apply(self.sel_mon, self.sel_quad)
                self._unsaved = True
        # Check config-level dirty
        if self._unsaved:
            answer = messagebox.askyesnocancel(
                "Unsaved Changes",
                "You have unsaved changes. Save before closing?",
                parent=self.root)
            if answer is None:  # Cancel
                return
            if answer:  # Yes
                self.save_config(quiet=True)
        self.root.destroy()

    def _deselect(self, force=False):
        """Clear zone selection and show welcome. Warns if editor has unsaved changes."""
        if not force and self._check_editor_dirty():
            return  # user chose to stay
        self.sel_mon = None
        self.sel_quad = None
        self._editor_snapshot = None
        self._editor_dirty = False
        # Unbind Enter key when no editor is open
        if hasattr(self, '_enter_binding') and self._enter_binding:
            self.root.unbind("<Return>")
            self._enter_binding = None
        self._draw_canvas()
        self._show_welcome()
        self.cfg_header.configure(text="Click a quadrant above to configure it")
        self.cfg_subheader.configure(text="")

    def _snapshot_editor(self):
        """Capture current editor field values for dirty-checking."""
        snap = {}
        for k, v in self.field_vars.items():
            snap[k] = v.get()
        # Capture pane vars for terminal_grid
        snap["_panes"] = [(p["directory"].get(), p["command"].get()) for p in self.pane_vars]
        # Capture command steps for powershell
        if hasattr(self, "_cmd_steps") and self._cmd_steps:
            snap["_cmd_steps"] = [(s["command"].get(), s["delay"].get()) for s in self._cmd_steps]
        self._editor_snapshot = snap
        self._editor_dirty = False

    def _get_editor_snapshot(self):
        """Get current editor field values as a comparable dict."""
        snap = {}
        for k, v in self.field_vars.items():
            try:
                snap[k] = v.get()
            except Exception:
                snap[k] = ""
        snap["_panes"] = [(p["directory"].get(), p["command"].get()) for p in self.pane_vars]
        if hasattr(self, "_cmd_steps") and self._cmd_steps:
            snap["_cmd_steps"] = [(s["command"].get(), s["delay"].get()) for s in self._cmd_steps]
        return snap

    def _is_editor_dirty(self):
        """Check if editor fields differ from the snapshot taken when the editor opened."""
        if self._editor_snapshot is None:
            return False
        return self._get_editor_snapshot() != self._editor_snapshot

    def _check_editor_dirty(self):
        """If editor has unsaved changes, ask user what to do.
        Returns True if user wants to stay (cancel navigation), False to proceed."""
        if not self._is_editor_dirty():
            return False
        answer = messagebox.askyesnocancel(
            "Unsaved Changes",
            "You have unsaved changes in this zone.\n\n"
            "Save before leaving?",
            parent=self.root)
        if answer is None:  # Cancel — stay in current editor
            return True
        if answer:  # Yes — apply & save, then proceed
            if self.sel_mon is not None and self.sel_quad is not None:
                self._apply(self.sel_mon, self.sel_quad)
                self.save_config(quiet=True)
        # No — discard changes, proceed
        self._editor_snapshot = None
        self._editor_dirty = False
        return False

    def _push_undo(self):
        """Snapshot current config + presets onto the undo stack. Call before each mutation."""
        snap = (copy.deepcopy(self.config), copy.deepcopy(self.presets))
        self._undo_stack.append(snap)
        # Cap stack size — drop oldest when over limit
        if len(self._undo_stack) > self._undo_max:
            self._undo_stack.pop(0)

    def _undo(self):
        """Restore the most recent snapshot from the undo stack."""
        if not self._undo_stack:
            self._status("Nothing to undo")
            return
        cfg, presets = self._undo_stack.pop()
        self.config = cfg
        self.presets = presets
        self._save_presets()  # presets persist immediately, mirror that on undo
        self._unsaved = True
        # If selected zone no longer exists, deselect
        if self.sel_mon is not None and self.sel_quad is not None:
            cur = self._quad_cfg(self.sel_mon, self.sel_quad)
            if not cur:
                self._deselect(force=True)
            else:
                self._build_editor(self.sel_mon, self.sel_quad)
        self._draw_canvas()
        self._build_mon_bar()
        self._build_storage_panel()
        self._status(f"Undone ({len(self._undo_stack)} more available)")

    def _request_redraw(self):
        """Debounced canvas redraw — coalesces rapid events into one draw."""
        if self._redraw_id is not None:
            self.root.after_cancel(self._redraw_id)
        self._redraw_id = self.root.after(16, self._do_redraw)  # ~60fps cap

    def _do_redraw(self):
        self._redraw_id = None
        self._draw_canvas()

    def _show_welcome(self):
        for w in self.cfg_frame.winfo_children():
            w.destroy()
        f = tk.Frame(self.cfg_frame, bg=BG)
        f.pack(padx=20, pady=20, fill=tk.X)
        tk.Label(f, text="Welcome! Click any zone to configure, or drag apps between zones.",
                 bg=BG, fg=TEXT_DIM, font=(FONT, 11)).pack(anchor="w")
        tk.Label(f, text='Tip: Drag configured zones to the Presets bar to save them for reuse. Drag presets back onto any zone.',
                 bg=BG, fg=TEXT_MUTED, font=(FONT, 9)).pack(anchor="w", pady=(6, 0))
        tk.Label(f, text='Use "Identify Monitors" to flash a number on each screen so you know which is which.',
                 bg=BG, fg=TEXT_MUTED, font=(FONT, 9)).pack(anchor="w", pady=(2, 0))

    def _build_mon_bar(self):
        """Build the monitor info bar below the canvas — name, resolution, layout picker."""
        for w in self.mon_bar.winfo_children():
            w.destroy()
        self._layout_buttons = {}  # mi -> label widget for click handling

        cfg_map = {e.get("index"): e for e in self.config.get("monitors", [])}

        for mi, mon in enumerate(self.monitors):
            entry = cfg_map.get(mi)
            desc = entry.get("description", f"Monitor {mi}") if entry else f"Monitor {mi}"
            if mon["primary"]:
                desc += "  [Primary]"
            res = f"{mon['width']}x{mon['height']}"
            # Strip "\\.\DISPLAY" prefix for compactness
            dev = mon.get("device", "").replace("\\\\.\\", "")

            layout_id = entry.get("layout", "") if entry else ""
            layout_name = "4 Equal Quarters"
            for lid, lname, _ in SNAP_LAYOUTS:
                if lid == layout_id:
                    layout_name = lname
                    break

            # Card for each monitor
            card = tk.Frame(self.mon_bar, bg=CARD, padx=10, pady=5)
            card.pack(side=tk.LEFT, padx=(0, 6), fill=tk.Y)

            # Index badge
            idx_lbl = tk.Label(card, text=str(mi), bg=ACCENT_DK, fg="white",
                               font=(FONT, 8, "bold"), width=2)
            idx_lbl.pack(side=tk.LEFT, padx=(0, 8))

            # Text info
            info = tk.Frame(card, bg=CARD)
            info.pack(side=tk.LEFT)
            tk.Label(info, text=desc, bg=CARD, fg=TEXT,
                     font=(FONT, 8, "bold"), anchor="w").pack(anchor="w")
            # Resolution + layout on same line
            bottom = tk.Frame(info, bg=CARD)
            bottom.pack(anchor="w")
            tk.Label(bottom, text=res, bg=CARD, fg=TEXT_MUTED,
                     font=(FONT, 7), anchor="w").pack(side=tk.LEFT)
            if dev:
                tk.Label(bottom, text=f"  \u2022  {dev}", bg=CARD, fg=TEXT_MUTED,
                         font=(FONT, 7)).pack(side=tk.LEFT)
            tk.Label(bottom, text="  \u2022  ", bg=CARD, fg=TEXT_MUTED,
                     font=(FONT, 7)).pack(side=tk.LEFT)
            lay_lbl = tk.Label(bottom, text=f"{layout_name} \u25BC", bg=CARD, fg=ACCENT_LT,
                               font=(FONT, 7, "bold"), cursor="hand2")
            lay_lbl.pack(side=tk.LEFT)
            lay_lbl.bind("<Button-1>", lambda e, m=mi: self._show_layout_picker(m))
            lay_lbl.bind("<Enter>", lambda e, l=lay_lbl: l.configure(fg="white"))
            lay_lbl.bind("<Leave>", lambda e, l=lay_lbl: l.configure(fg=ACCENT_LT))

    def _update_scroll(self):
        """Show scrollbar only when content overflows the visible area."""
        self.cfg_canvas.configure(scrollregion=self.cfg_canvas.bbox("all"))
        # Compare content height vs visible height
        content_h = self.cfg_frame.winfo_reqheight()
        visible_h = self.cfg_canvas.winfo_height()
        needs_scroll = content_h > visible_h
        if needs_scroll and not self._sb_visible:
            self.cfg_sb.pack(side=tk.RIGHT, fill=tk.Y)
            self._sb_visible = True
        elif not needs_scroll and self._sb_visible:
            self.cfg_sb.pack_forget()
            self._sb_visible = False

    def _status(self, text):
        self.status_lbl.configure(text=text)
        # Auto-clear after 5s
        self.root.after(5000, lambda: self.status_lbl.configure(text="Ctrl+S save  |  Ctrl+R run  |  Ctrl+Z undo"))

    # ─── Monitor Canvas Drawing ──────────────────────────────────────────

    def _get_layout_zones(self, entry):
        """Get the list of zone names for a monitor config entry."""
        if not entry:
            return ["top_left", "top_right", "bottom_left", "bottom_right"]
        layout_id = entry.get("layout")
        if layout_id:
            for lid, _, zones in SNAP_LAYOUTS:
                if lid == layout_id:
                    return zones
        # Infer from existing quadrant keys
        keys = set(entry.get("quadrants", {}).keys())
        if keys:
            for lid, _, zones in SNAP_LAYOUTS:
                if keys == set(zones) or keys.issubset(set(zones)):
                    return zones
        return ["top_left", "top_right", "bottom_left", "bottom_right"]

    def _draw_canvas(self):
        self.canvas.delete("all")
        self.canvas_quads = []
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw < 30 or ch < 30 or not self.monitors:
            self.canvas.create_text(cw // 2, ch // 2, text="No monitors detected",
                                     fill=TEXT_DIM, font=(FONT, 14))
            return

        mons = self.monitors
        cfg_map = {e.get("index"): e for e in self.config.get("monitors", [])}

        min_x = min(m["left"] for m in mons)
        min_y = min(m["top"] for m in mons)
        max_x = max(m["left"] + m["width"] for m in mons)
        max_y = max(m["top"] + m["height"] for m in mons)
        tw, th = max(max_x - min_x, 1), max(max_y - min_y, 1)

        pad = 16
        scale = min((cw - 2 * pad) / tw, (ch - 2 * pad) / th)
        ox = pad + (cw - 2 * pad - tw * scale) / 2
        oy = pad + (ch - 2 * pad - th * scale) / 2

        for mi, mon in enumerate(mons):
            x1 = ox + (mon["left"] - min_x) * scale
            y1 = oy + (mon["top"] - min_y) * scale
            x2 = x1 + mon["width"] * scale
            y2 = y1 + mon["height"] * scale
            mw, mh = x2 - x1, y2 - y1

            # Monitor outer frame
            self.canvas.create_rectangle(x1, y1, x2, y2, fill="#111111", outline=BORDER, width=2)

            entry = cfg_map.get(mi)
            quads = entry.get("quadrants", {}) if entry else {}

            # Draw zones
            gap = 2
            layout_zones = self._get_layout_zones(entry)
            for zone_name in layout_zones:
                fract = ZONE_FRACTS.get(zone_name)
                if not fract:
                    continue
                fx, fy, fw, fh = fract
                zx1 = x1 + fx * mw + gap
                zy1 = y1 + fy * mh + gap
                zx2 = x1 + (fx + fw) * mw - gap
                zy2 = y1 + (fy + fh) * mh - gap
                cfg = quads.get(zone_name)
                self._draw_zone(zx1, zy1, zx2, zy2, mi, zone_name, cfg)

            # Small index badge in top-left corner of monitor
            bsz = 16
            self.canvas.create_rectangle(x1 + 2, y1 + 2, x1 + 2 + bsz, y1 + 2 + bsz,
                                          fill=ACCENT_DK, outline="")
            self.canvas.create_text(x1 + 2 + bsz / 2, y1 + 2 + bsz / 2, text=str(mi),
                                     fill="white", font=(FONT, 7, "bold"))

    def _draw_zone(self, x1, y1, x2, y2, mi, zn, cfg):
        is_sel = (self.sel_mon == mi and self.sel_quad == zn)
        is_hov = (self.hovered_quad == (mi, zn))
        app_type = cfg.get("type", "") if cfg else ""
        colors = TYPE_COLORS.get(app_type, EMPTY_COLOR)
        fill = colors[1] if is_hov else colors[0]

        rid = self.canvas.create_rectangle(x1, y1, x2, y2, fill=fill, outline="", width=0)

        if is_sel:
            self.canvas.create_rectangle(x1, y1, x2, y2, fill="", outline=SELECTED_BORDER, width=3)

        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        w, h = x2 - x1, y2 - y1

        if cfg:
            name = cfg.get("name", cfg.get("type", ""))
            max_chars = max(int(w / 7), 4)
            self.canvas.create_text(cx, cy - 6, text=name[:max_chars], fill="white",
                                     font=(FONT, 8, "bold"), anchor="center")
            self.canvas.create_text(cx, cy + 8, text=app_type, fill="#b0b0d0",
                                     font=(FONT, 7), anchor="center")
        else:
            self.canvas.create_text(cx, cy - 2, text="+", fill=TEXT_MUTED,
                                     font=(FONT, 14), anchor="center")
            if h > 40:
                self.canvas.create_text(cx, cy + 14, text="empty", fill=TEXT_MUTED,
                                         font=(FONT, 7), anchor="center")

        self.canvas_quads.append((x1, y1, x2, y2, mi, zn, rid))

    def _quad_at(self, x, y):
        for (qx1, qy1, qx2, qy2, mi, qn, _) in self.canvas_quads:
            if qx1 <= x <= qx2 and qy1 <= y <= qy2:
                return (mi, qn)
        return None

    def _on_canvas_click(self, event):
        hit = self._quad_at(event.x, event.y)
        if hit:
            mi, qn = hit
            self._select(mi, qn)

    def _on_canvas_motion(self, event):
        hit = self._quad_at(event.x, event.y)

        self.canvas.configure(cursor="hand2" if hit else "")

        if hit != self.hovered_quad:
            self.hovered_quad = hit
            self._request_redraw()
        # Tooltip
        if hit:
            mi, qn = hit
            cfg = self._quad_cfg(mi, qn)
            if cfg:
                lines = [f"{cfg.get('name', '')}  ({cfg.get('type', '')})",
                         f"Zone: {ZONE_LABELS.get(qn, qn)}"]
                if cfg.get("command"):
                    lines.append(f"Command: {cfg['command']}")
                if cfg.get("path"):
                    lines.append(f"Path: {cfg['path']}")
                if cfg.get("type") == "terminal_grid":
                    n_panes = len(cfg.get("panes", []))
                    lines.append(f"Panes: {n_panes} (2x2 grid)")
                self.tooltip.show("\n".join(lines), event)
            else:
                self.tooltip.show(f"Empty slot - {ZONE_LABELS.get(qn, qn)}\nClick to configure", event)
        else:
            self.tooltip.hide()

    def _on_canvas_leave(self, event):
        if not self._dragging:
            self.hovered_quad = None
            self.canvas.configure(cursor="")
            self.tooltip.hide()
            self._request_redraw()

    def _on_canvas_right_click(self, event):
        """Show context menu for the zone under the cursor."""
        hit = self._quad_at(event.x, event.y)
        if not hit:
            return
        mi, qn = hit
        cfg = self._quad_cfg(mi, qn)
        has_cfg = bool(cfg and cfg.get("type"))
        has_clip = self._zone_clipboard is not None

        menu = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT,
                       activebackground=ACCENT, activeforeground="white",
                       font=(FONT, 9), bd=0)

        zone_label = ZONE_LABELS.get(qn, qn)
        menu.add_command(label=f"Monitor {mi} / {zone_label}", state="disabled")
        menu.add_separator()

        if has_cfg:
            menu.add_command(label="Copy",
                             command=lambda: self._copy_zone(mi, qn))
        if has_clip:
            clip_name = self._zone_clipboard.get("name", self._zone_clipboard.get("type", ""))
            menu.add_command(label=f"Paste here  ({clip_name})",
                             command=lambda: self._paste_zone(mi, qn))
        if has_cfg:
            menu.add_command(label="Save as preset",
                             command=lambda: (self._add_preset(cfg),
                                              self._status(f"Saved preset: {cfg.get('name', cfg.get('type', ''))}")))
            menu.add_separator()
            menu.add_command(label="Clear",
                             command=lambda: self._clear_zone(mi, qn))
        menu.tk_popup(event.x_root, event.y_root)

    def _copy_zone(self, mi, qn):
        cfg = self._quad_cfg(mi, qn)
        if cfg and cfg.get("type"):
            self._zone_clipboard = copy.deepcopy(cfg)
            name = cfg.get("name", cfg.get("type", ""))
            self._status(f"Copied: {name}")

    def _paste_zone(self, mi, qn):
        if self._zone_clipboard is None:
            return
        self._push_undo()
        entry = self._ensure_cfg(mi)
        entry.setdefault("quadrants", {})[qn] = copy.deepcopy(self._zone_clipboard)
        self._unsaved = True
        self._draw_canvas()
        # Refresh editor if this zone is selected
        if self.sel_mon == mi and self.sel_quad == qn:
            self._build_editor(mi, qn)
        name = self._zone_clipboard.get("name", self._zone_clipboard.get("type", ""))
        self._status(f"Pasted: {name} → Monitor {mi} / {ZONE_LABELS.get(qn, qn)}")

    def _clear_zone(self, mi, qn):
        """Clear a zone via context menu (no need for it to be selected)."""
        entry = self._cfg_entry(mi)
        if entry and entry.get("quadrants", {}).get(qn):
            self._push_undo()
            entry.get("quadrants", {}).pop(qn, None)
        self._unsaved = True
        self._draw_canvas()
        # If this was the selected zone, refresh the editor view
        if self.sel_mon == mi and self.sel_quad == qn:
            self._deselect(force=True)
        self._status(f"Cleared: Monitor {mi} / {ZONE_LABELS.get(qn, qn)}")

    # ─── Preset Storage Panel ────────────────────────────────────────────

    def _build_storage_panel(self):
        for w in self.storage_outer.winfo_children():
            w.destroy()

        header = tk.Frame(self.storage_outer, bg=SURFACE)
        header.pack(fill=tk.X, padx=10, pady=(4, 0))
        tk.Label(header, text="Presets", bg=SURFACE, fg=TEXT,
                 font=(FONT, 10, "bold")).pack(side=tk.LEFT)
        tk.Label(header, text="Drag to/from monitor zones  \u2022  Right-click to delete",
                 bg=SURFACE, fg=TEXT_MUTED, font=(FONT, 8)).pack(side=tk.LEFT, padx=8)
        if self.presets:
            clear_lbl = tk.Label(header, text="Clear All", bg=SURFACE, fg=RED,
                                 font=(FONT, 8), cursor="hand2")
            clear_lbl.pack(side=tk.RIGHT, padx=8)
            clear_lbl.bind("<Button-1>", lambda e: self._clear_all_presets())
            clear_lbl.bind("<Enter>", lambda e: clear_lbl.configure(fg="#ff8888"))
            clear_lbl.bind("<Leave>", lambda e: clear_lbl.configure(fg=RED))

        # Horizontal strip with cards
        strip = tk.Frame(self.storage_outer, bg=SURFACE)
        strip.pack(fill=tk.X, padx=10, pady=(4, 6))

        for i, preset in enumerate(self.presets):
            app_type = preset.get("type", "")
            name = preset.get("name", app_type)
            color = TYPE_COLORS.get(app_type, EMPTY_COLOR)[0]
            hover_color = TYPE_COLORS.get(app_type, EMPTY_COLOR)[1]

            card = tk.Frame(strip, bg=color, padx=10, pady=5, cursor="hand2")
            card.pack(side=tk.LEFT, padx=(0, 4))

            name_lbl = tk.Label(card, text=name[:20], bg=color, fg="white",
                                font=(FONT, 8, "bold"))
            name_lbl.pack(anchor="w")
            type_lbl = tk.Label(card, text=app_type, bg=color, fg="#c0c0c0",
                                font=(FONT, 7))
            type_lbl.pack(anchor="w")

            # Hover effect
            def bind_hover(c=card, nl=name_lbl, tl=type_lbl, col=color, hcol=hover_color):
                c.bind("<Enter>", lambda e: [c.configure(bg=hcol),
                                              nl.configure(bg=hcol), tl.configure(bg=hcol)])
                c.bind("<Leave>", lambda e: [c.configure(bg=col),
                                              nl.configure(bg=col), tl.configure(bg=col)])
            bind_hover()

            # Drag bindings on card and children
            self._bind_preset_drag(card, i)
            for child in card.winfo_children():
                self._bind_preset_drag(child, i)

            # Right-click to delete
            card.bind("<Button-3>", lambda e, idx=i: self._preset_context_menu(e, idx))
            for child in card.winfo_children():
                child.bind("<Button-3>", lambda e, idx=i: self._preset_context_menu(e, idx))

        # Drop zone at the end
        self._storage_drop = tk.Label(strip, text="  \u2795  Drop here to save  ",
                                       bg=ENTRY_BG, fg=TEXT_MUTED, font=(FONT, 8),
                                       padx=14, pady=8)
        self._storage_drop.pack(side=tk.LEFT, padx=(8, 0))

        if not self.presets:
            tk.Label(strip, text="  Drag apps from monitor zones here to save as reusable presets",
                     bg=SURFACE, fg=TEXT_MUTED, font=(FONT, 8)).pack(side=tk.LEFT, padx=8)

    def _clear_all_presets(self):
        if not self.presets:
            return
        ok = messagebox.askyesno("Clear Presets",
                                  f"Delete all {len(self.presets)} saved presets?",
                                  parent=self.root)
        if ok:
            self._push_undo()
            self.presets.clear()
            self._save_presets()
            self._build_storage_panel()
            self._status("All presets cleared")

    def _preset_context_menu(self, event, index):
        menu = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT,
                        activebackground=ACCENT, activeforeground="white",
                        font=(FONT, 9))
        name = self.presets[index].get("name", "preset")
        menu.add_command(label=f"Delete \"{name}\"",
                         command=lambda: self._remove_preset(index))
        menu.add_command(label="Duplicate",
                         command=lambda: self._add_preset(self.presets[index]))
        menu.tk_popup(event.x_root, event.y_root)

    # ─── Canvas Drag-and-Drop ────────────────────────────────────────────

    def _on_canvas_press(self, event):
        """Record press position for potential drag."""
        self._press_x = event.x
        self._press_y = event.y
        self._press_hit = self._quad_at(event.x, event.y)
        self._dragging = False

    def _on_canvas_b1_motion(self, event):
        """Handle drag motion on canvas."""
        if self._dragging:
            if self._drag_win:
                self._drag_win.geometry(f"+{event.x_root + 12}+{event.y_root + 12}")
            # Update hover highlight on canvas
            hit = self._quad_at(event.x, event.y)
            if hit != self.hovered_quad:
                self.hovered_quad = hit
                self._request_redraw()
            # Highlight storage drop zone if hovering over it
            self._update_storage_highlight(event)
            return

        if self._press_hit is None:
            return

        # Check drag threshold (8px)
        dx = abs(event.x - self._press_x)
        dy = abs(event.y - self._press_y)
        if dx + dy > 8:
            mi, qn = self._press_hit
            cfg = self._quad_cfg(mi, qn)
            if cfg and cfg.get("type"):
                self._dragging = True
                self._drag_data = {
                    "source": "canvas", "mi": mi, "qn": qn,
                    "cfg": copy.deepcopy(cfg)
                }
                self._create_drag_indicator(cfg, event.x_root, event.y_root)
                self.tooltip.hide()

    def _on_canvas_release(self, event):
        """Complete drag or normal click."""
        if self._dragging:
            self._complete_drag(event)
            self._dragging = False
            self._drag_data = None
        elif self._press_hit:
            mi, qn = self._press_hit
            self._select(mi, qn)
        self._press_hit = None

    # ─── Drag Helpers ────────────────────────────────────────────────────

    def _create_drag_indicator(self, cfg, x_root, y_root):
        """Create floating indicator window that follows cursor during drag."""
        app_type = cfg.get("type", "")
        name = cfg.get("name", app_type)
        color = TYPE_COLORS.get(app_type, EMPTY_COLOR)[0]

        self._drag_win = tw = tk.Toplevel(self.root)
        tw.overrideredirect(True)
        tw.attributes("-topmost", True)
        try:
            tw.attributes("-alpha", 0.88)
        except Exception:
            pass
        tw.configure(bg=color)

        f = tk.Frame(tw, bg=color, padx=10, pady=4)
        f.pack()
        tk.Label(f, text=name, bg=color, fg="white",
                 font=(FONT, 9, "bold")).pack()
        tk.Label(f, text=app_type, bg=color, fg="#d0d0d0",
                 font=(FONT, 7)).pack()

        tw.geometry(f"+{x_root + 12}+{y_root + 12}")

    def _complete_drag(self, event):
        """Determine drop target and apply the drag operation."""
        if self._drag_win:
            self._drag_win.destroy()
            self._drag_win = None

        drag = self._drag_data
        if not drag:
            self._draw_canvas()
            return

        cfg = drag["cfg"]

        # Check if dropped on a canvas zone
        if drag["source"] == "canvas":
            target = self._quad_at(event.x, event.y)
        else:
            cx = event.x_root - self.canvas.winfo_rootx()
            cy = event.y_root - self.canvas.winfo_rooty()
            target = self._quad_at(cx, cy)

        # Check if dropped on storage panel
        on_storage = self._is_over_storage(event.x_root, event.y_root)

        name = cfg.get("name", cfg.get("type", ""))

        if target:
            mi, qn = target
            self._push_undo()
            entry = self._ensure_cfg(mi)
            entry.setdefault("quadrants", {})[qn] = copy.deepcopy(cfg)

            # If source was canvas, remove from source (move operation)
            if drag["source"] == "canvas":
                src_mi, src_qn = drag["mi"], drag["qn"]
                if (src_mi, src_qn) != (mi, qn):
                    src_entry = self._cfg_entry(src_mi)
                    if src_entry:
                        src_entry.get("quadrants", {}).pop(src_qn, None)

            self._unsaved = True
            self._draw_canvas()
            verb = "Moved" if drag["source"] == "canvas" else "Applied"
            self._status(f"{verb}: {name} \u2192 Monitor {mi} / {ZONE_LABELS.get(qn, qn)}")

        elif on_storage and drag["source"] == "canvas":
            self._push_undo()
            self._add_preset(cfg)
            self._status(f"Saved preset: {name}")

        elif drag["source"] == "canvas":
            # Dropped outside any zone and outside storage — clear the source slot
            self._push_undo()
            src_mi, src_qn = drag["mi"], drag["qn"]
            src_entry = self._cfg_entry(src_mi)
            if src_entry:
                src_entry.get("quadrants", {}).pop(src_qn, None)
            self._unsaved = True
            self._draw_canvas()
            # If this was the selected zone, deselect
            if self.sel_mon == src_mi and self.sel_quad == src_qn:
                self._deselect(force=True)
            self._status(f"Cleared: {name} (dragged out of monitor area)")

        else:
            self._draw_canvas()

        self.hovered_quad = None
        self._reset_storage_highlight()
        self._request_redraw()

    def _is_over_storage(self, x_root, y_root):
        """Check if screen coordinates are over the storage panel."""
        sx = x_root - self.storage_outer.winfo_rootx()
        sy = y_root - self.storage_outer.winfo_rooty()
        return (0 <= sx <= self.storage_outer.winfo_width() and
                0 <= sy <= self.storage_outer.winfo_height())

    def _update_storage_highlight(self, event):
        """Highlight storage drop zone when dragging over it."""
        if self._is_over_storage(event.x_root, event.y_root):
            if hasattr(self, '_storage_drop') and self._storage_drop.winfo_exists():
                self._storage_drop.configure(bg=ACCENT_DK, fg="white")
        else:
            self._reset_storage_highlight()

    def _reset_storage_highlight(self):
        if hasattr(self, '_storage_drop') and self._storage_drop.winfo_exists():
            self._storage_drop.configure(bg=ENTRY_BG, fg=TEXT_MUTED)

    # ─── Preset Card Drag ────────────────────────────────────────────────

    def _bind_preset_drag(self, widget, preset_idx):
        """Bind drag events to a preset card widget."""
        def on_press(e):
            self._press_x = e.x_root
            self._press_y = e.y_root
            self._dragging = False
            self._press_hit = None

        def on_motion(e):
            if self._dragging:
                if self._drag_win:
                    self._drag_win.geometry(f"+{e.x_root + 12}+{e.y_root + 12}")
                cx = e.x_root - self.canvas.winfo_rootx()
                cy = e.y_root - self.canvas.winfo_rooty()
                hit = self._quad_at(cx, cy)
                if hit != self.hovered_quad:
                    self.hovered_quad = hit
                    self._request_redraw()
                return
            dx = abs(e.x_root - self._press_x)
            dy = abs(e.y_root - self._press_y)
            if dx + dy > 8 and preset_idx < len(self.presets):
                self._dragging = True
                preset = self.presets[preset_idx]
                self._drag_data = {
                    "source": "storage", "index": preset_idx,
                    "cfg": copy.deepcopy(preset)
                }
                self._create_drag_indicator(preset, e.x_root, e.y_root)

        def on_release(e):
            if self._dragging:
                cx = e.x_root - self.canvas.winfo_rootx()
                cy = e.y_root - self.canvas.winfo_rooty()
                target = self._quad_at(cx, cy)

                if self._drag_win:
                    self._drag_win.destroy()
                    self._drag_win = None

                if target and self._drag_data:
                    mi, qn = target
                    cfg = copy.deepcopy(self._drag_data["cfg"])
                    entry = self._ensure_cfg(mi)
                    entry.setdefault("quadrants", {})[qn] = cfg
                    self._unsaved = True
                    self._draw_canvas()
                    name = cfg.get("name", cfg.get("type", ""))
                    self._status(f"Applied preset: {name} \u2192 Monitor {mi} / {ZONE_LABELS.get(qn, qn)}")
                else:
                    self._draw_canvas()

                self._dragging = False
                self._drag_data = None
                self.hovered_quad = None
            self._press_hit = None

        widget.bind("<ButtonPress-1>", on_press)
        widget.bind("<B1-Motion>", on_motion)
        widget.bind("<ButtonRelease-1>", on_release)

    # ─── Installed App Picker ────────────────────────────────────────────

    def _show_app_picker(self, mi, qn):
        """Show consent, scan installed apps, then present a picker dialog."""
        # First-time consent
        if not installed_apps_scanned():
            ok = messagebox.askyesno(
                "Scan Installed Apps",
                "This will scan your Start Menu shortcuts to find installed "
                "applications and their executable paths.\n\n"
                "No data is sent anywhere — it stays on your machine.\n\n"
                "Proceed?",
                parent=self.root)
            if not ok:
                return

        # Show scanning status
        self._status("Scanning installed apps...")
        self.root.update_idletasks()

        apps = detect_installed_apps()
        if not apps:
            messagebox.showinfo("No Apps Found",
                                "Could not detect installed apps.\n"
                                "You can still set paths manually using the executable type.",
                                parent=self.root)
            self._status("App scan complete — no apps found")
            return

        # Build picker popup
        popup = tk.Toplevel(self.root)
        popup.title("Installed Apps")
        popup.configure(bg=BG)
        popup.transient(self.root)
        popup.grab_set()
        popup.resizable(True, True)

        pw, ph = 600, 500
        px = self.root.winfo_x() + (self.root.winfo_width() - pw) // 2
        py = self.root.winfo_y() + (self.root.winfo_height() - ph) // 2
        popup.geometry(f"{pw}x{ph}+{px}+{py}")
        popup.minsize(400, 300)
        apply_title_bar_theme(popup)

        # Header
        hdr = tk.Frame(popup, bg=SURFACE)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=f"  {len(apps)} apps detected", bg=SURFACE, fg=TEXT,
                 font=(FONT, 12, "bold")).pack(side=tk.LEFT, padx=8, pady=10)

        # Search bar
        search_f = tk.Frame(popup, bg=BG)
        search_f.pack(fill=tk.X, padx=12, pady=(10, 4))
        tk.Label(search_f, text="Search:", bg=BG, fg=TEXT_DIM,
                 font=(FONT, 9)).pack(side=tk.LEFT, padx=(0, 8))
        search_var = tk.StringVar()
        search_entry = tk.Entry(search_f, textvariable=search_var, bg=ENTRY_BG, fg=TEXT,
                                insertbackground=TEXT, font=(FONT, 10), relief="flat", bd=4)
        search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        search_entry.focus_set()

        # App list (scrollable)
        list_frame = tk.Frame(popup, bg=BG)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)

        list_canvas = tk.Canvas(list_frame, bg=BG, highlightthickness=0)
        list_sb = ttk.Scrollbar(list_frame, orient="vertical", command=list_canvas.yview)
        inner = tk.Frame(list_canvas, bg=BG)
        inner.bind("<Configure>",
                    lambda e: list_canvas.configure(scrollregion=list_canvas.bbox("all")))
        list_canvas.create_window((0, 0), window=inner, anchor="nw", tags="inner")
        list_canvas.configure(yscrollcommand=list_sb.set)
        list_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        list_sb.pack(side=tk.RIGHT, fill=tk.Y)

        def _lc_resize(e):
            list_canvas.itemconfig("inner", width=e.width)
        list_canvas.bind("<Configure>", _lc_resize)

        def _lc_wheel(e):
            if list_canvas.winfo_exists():
                list_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        popup.bind_all("<MouseWheel>", _lc_wheel)

        def _on_popup_close():
            # Restore main mousewheel binding before destroying
            self.root.bind_all("<MouseWheel>",
                               lambda e: self.cfg_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))
            popup.destroy()
        popup.protocol("WM_DELETE_WINDOW", _on_popup_close)

        app_rows = []  # (frame, name_lower) for filtering

        def select_app(app):
            """Fill the editor fields with the selected app and close picker."""
            _on_popup_close()

            name = app["name"]
            path = app["path"]
            path_lower = path.lower()

            # Auto-detect type from exe path
            if "powershell" in path_lower or "pwsh" in path_lower:
                app_type = "powershell"
            elif "windowsterminal" in path_lower.replace(" ", "").replace("\\", "") or "wt.exe" in path_lower:
                app_type = "terminal_grid"
            elif "chrome.exe" in path_lower:
                app_type = "chrome"
            else:
                app_type = "executable"

            self.field_vars["type"].set(app_type)
            self.field_vars["name"].set(name)

            # Save to library for future quick access
            self._add_to_app_library(name, path, app_type)
            # Refresh the dropdown to include the new app
            self._type_combo.configure(values=self._get_app_types())

            # Set path/title_hint after type change rebuilds fields
            self.root.after(50, lambda: self._fill_detected_fields(path, name))
            self._status(f"Selected: {name} (saved to app library)")

        def populate(filter_text=""):
            for w in inner.winfo_children():
                w.destroy()
            app_rows.clear()
            ft = filter_text.lower()
            shown = 0
            for app in apps:
                if ft and ft not in app["name"].lower() and ft not in app["path"].lower():
                    continue
                shown += 1
                row_f = tk.Frame(inner, bg=CARD, cursor="hand2")
                row_f.pack(fill=tk.X, padx=2, pady=1)

                tk.Label(row_f, text=app["name"], bg=CARD, fg=TEXT,
                         font=(FONT, 9, "bold"), anchor="w").pack(side=tk.LEFT, padx=(10, 6), pady=6)
                tk.Label(row_f, text=app["path"], bg=CARD, fg=TEXT_MUTED,
                         font=(FONT, 8), anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True, pady=6)

                # Hover + click on entire row
                def bind_row(widget, a=app):
                    widget.bind("<Button-1>", lambda e: select_app(a))
                    widget.bind("<Enter>", lambda e, f=row_f: [
                        w.configure(bg=ENTRY_BG) for w in [f] + list(f.winfo_children())])
                    widget.bind("<Leave>", lambda e, f=row_f: [
                        w.configure(bg=CARD) for w in [f] + list(f.winfo_children())])
                for widget in [row_f] + list(row_f.winfo_children()):
                    bind_row(widget)

            if shown == 0:
                tk.Label(inner, text="No matching apps found", bg=BG, fg=TEXT_MUTED,
                         font=(FONT, 10)).pack(pady=20)

        populate()
        search_var.trace_add("write", lambda *_: populate(search_var.get()))

    def _fill_detected_fields(self, path, name):
        """Fill path/title_hint fields after type-specific fields are rebuilt."""
        if "path" in self.field_vars:
            self.field_vars["path"].set(path)
        if "title_hint" in self.field_vars:
            self.field_vars["title_hint"].set(name)

    # ─── Layout Picker Popup ─────────────────────────────────────────────

    def _show_layout_picker(self, mi):
        popup = tk.Toplevel(self.root)
        popup.title("Choose Snap Layout")
        popup.configure(bg=BG)
        popup.transient(self.root)
        popup.grab_set()
        popup.resizable(False, False)

        # Center on parent
        pw, ph = 740, 300
        px = self.root.winfo_x() + (self.root.winfo_width() - pw) // 2
        py = self.root.winfo_y() + (self.root.winfo_height() - ph) // 2
        popup.geometry(f"{pw}x{ph}+{px}+{py}")
        apply_title_bar_theme(popup)

        entry = self._cfg_entry(mi)
        desc = entry.get("description", f"Monitor {mi}") if entry else f"Monitor {mi}"
        current_layout = entry.get("layout", "") if entry else ""

        tk.Label(popup, text=f"Choose snap layout for: {desc}", bg=BG, fg=TEXT,
                 font=(FONT, 12, "bold")).pack(padx=16, pady=(14, 4))
        tk.Label(popup, text="This changes how zones are divided on this monitor.",
                 bg=BG, fg=TEXT_DIM, font=(FONT, 9)).pack(padx=16, pady=(0, 10))

        grid = tk.Frame(popup, bg=BG)
        grid.pack(padx=16, pady=(0, 16))

        for i, (layout_id, layout_name, zones) in enumerate(SNAP_LAYOUTS):
            is_current = (layout_id == current_layout) or \
                         (not current_layout and layout_id == "quarters")

            frame = tk.Frame(grid, bg=ACCENT if is_current else SURFACE, cursor="hand2",
                             padx=3, pady=3)
            frame.grid(row=i // 4, column=i % 4, padx=5, pady=5)

            # Thumbnail canvas
            tw, th = 120, 70
            thumb = tk.Canvas(frame, width=tw, height=th, bg=SURFACE, highlightthickness=0)
            thumb.pack(padx=2, pady=(2, 0))

            for zone_name in zones:
                fract = ZONE_FRACTS.get(zone_name)
                if not fract:
                    continue
                fx, fy, fw, fh = fract
                g = 2
                zx1 = fx * tw + g
                zy1 = fy * th + g
                zx2 = (fx + fw) * tw - g
                zy2 = (fy + fh) * th - g
                color = ACCENT_LT if is_current else "#333333"
                thumb.create_rectangle(zx1, zy1, zx2, zy2, fill=color, outline="")

            lbl = tk.Label(frame, text=layout_name, bg=ACCENT if is_current else SURFACE,
                           fg="white" if is_current else TEXT_DIM,
                           font=(FONT, 8), pady=2)
            lbl.pack()

            # Bind click on all parts
            def on_click(e, lid=layout_id, z=zones):
                self._apply_layout(mi, lid, z, popup)
            for widget in (frame, thumb, lbl):
                widget.bind("<Button-1>", on_click)

    def _apply_layout(self, mi, layout_id, zones, popup):
        entry = self._ensure_cfg(mi)

        # Check if any configured zones will be lost
        old_quads = entry.get("quadrants", {})
        losing = [ZONE_LABELS.get(k, k) for k in old_quads if k not in zones and old_quads[k]]
        if losing:
            names = ", ".join(losing)
            ok = messagebox.askyesno(
                "Zones Will Be Removed",
                f"Changing layout will remove these configured zones:\n\n"
                f"{names}\n\nContinue?",
                parent=popup)
            if not ok:
                return

        self._push_undo()
        entry["layout"] = layout_id
        new_quads = {k: v for k, v in old_quads.items() if k in zones}
        entry["quadrants"] = new_quads

        popup.destroy()
        self._unsaved = True
        self._draw_canvas()
        self._build_mon_bar()
        self._status(f"Layout changed to: {layout_id} (not saved yet)")

    # ─── Selection ───────────────────────────────────────────────────────

    def _select(self, mi, qn):
        # Warn if switching away from a dirty editor
        if self.sel_mon is not None and (self.sel_mon != mi or self.sel_quad != qn):
            if self._check_editor_dirty():
                return  # user chose to stay

        self.sel_mon = mi
        self.sel_quad = qn

        entry = self._cfg_entry(mi)
        mon_name = entry.get("description", f"Monitor {mi}") if entry else f"Monitor {mi}"
        self.cfg_header.configure(text=f"{mon_name}  >  {QUADRANT_LABELS.get(qn, qn)}")

        mon = self.monitors[mi] if mi < len(self.monitors) else {}
        self.cfg_subheader.configure(
            text=f"Index {mi}  |  {mon.get('width', '?')}x{mon.get('height', '?')}  |  "
                 f"{'Primary' if mon.get('primary') else 'Secondary'}")

        self._build_editor(mi, qn)
        self._draw_canvas()

    # ─── Config Editor ───────────────────────────────────────────────────

    def _build_editor(self, mi, qn):
        for w in self.cfg_frame.winfo_children():
            w.destroy()
        self.field_vars = {}
        self.pane_vars = []

        cfg = self._quad_cfg(mi, qn)
        c = self.cfg_frame

        # ── Row helper ──
        def row(parent=c):
            f = tk.Frame(parent, bg=BG)
            f.pack(fill=tk.X, padx=14, pady=3)
            return f

        def label(parent, text, **kw):
            return tk.Label(parent, text=text, bg=BG, fg=TEXT_DIM, font=(FONT, 9),
                            width=15, anchor="w", **kw)

        def entry(parent, var, width=0):
            e = tk.Entry(parent, textvariable=var, bg=ENTRY_BG, fg=TEXT, insertbackground=TEXT,
                         font=(FONT, 10), relief="flat", bd=4)
            if width:
                e.configure(width=width)
            return e

        def section(text):
            sf = tk.Frame(c, bg=BG)
            sf.pack(fill=tk.X, padx=14, pady=(12, 4))
            tk.Label(sf, text=text, bg=BG, fg=ACCENT_LT, font=(FONT, 10, "bold")).pack(side=tk.LEFT)
            tk.Frame(sf, bg=BORDER, height=1).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 0), pady=1)

        def divider():
            tk.Frame(c, bg=BORDER, height=1).pack(fill=tk.X, padx=14, pady=8)

        # ── App Type ──
        section("App Type")

        r = row()
        label(r, "Type")
        cfg_type = cfg.get("type", "(none)")
        type_var = tk.StringVar(value=cfg_type)
        self.field_vars["type"] = type_var
        self._type_combo = ttk.Combobox(r, textvariable=type_var,
                                         values=self._get_app_types(),
                                         state="readonly", width=24)
        self._type_combo.pack(side=tk.LEFT, padx=(0, 10))

        desc = APP_TYPE_DESC.get(cfg_type, "")
        if not desc:
            lib_entry = self._find_lib_app(cfg_type)
            if lib_entry:
                desc = lib_entry["path"]
        self.type_desc_lbl = tk.Label(r, text=desc,
                                       bg=BG, fg=TEXT_MUTED, font=(FONT, 8))
        self.type_desc_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        PillButton(r, "Browse Installed Apps",
                   lambda: self._show_app_picker(mi, qn),
                   bg_color="#1a2a3a", fg_color="#7ec8e3", hover_color="#223848",
                   width=160, height=28, font_size=9).pack(side=tk.RIGHT)

        # Name and launch delay are created here but displayed inside type-specific sections
        self.field_vars["name"] = tk.StringVar(value=cfg.get("name", ""))
        self.field_vars["launch_delay"] = tk.StringVar(value=str(cfg.get("launch_delay", "1.5")))

        # ── Type-specific fields ──
        self.type_frame = tk.Frame(c, bg=BG)
        self.type_frame.pack(fill=tk.X)
        self._current_cfg = cfg

        self._prev_type = cfg_type

        def on_type_change(*_):
            val = type_var.get()
            # Ignore separator — revert to previous value
            if val == "───────────":
                type_var.set(self._prev_type)
                return
            self._prev_type = val
            # Check if it's a library app
            lib_app = self._find_lib_app(val)
            if lib_app:
                desc = lib_app["path"]
                # Auto-fill fields from library
                self.field_vars["name"].set(lib_app["name"])
                real_type = lib_app["type"]
                # Switch to the real underlying type without re-triggering
                type_var.set(real_type)
                self.root.after(50, lambda: self._fill_detected_fields(lib_app["path"], lib_app["name"]))
                return
            else:
                desc = APP_TYPE_DESC.get(val, "")
            self.type_desc_lbl.configure(text=desc)
            self._build_type_fields()
        type_var.trace_add("write", on_type_change)
        self._build_type_fields()

        # ── Action buttons ──
        divider()
        bf = tk.Frame(c, bg=BG)
        bf.pack(fill=tk.X, padx=14, pady=(4, 16))

        PillButton(bf, "Apply & Save", lambda: self._apply_and_save(mi, qn),
                   bg_color="#1a3a3a", fg_color=ACCENT_LT, hover_color="#224848",
                   width=130, height=32, font_size=10, bold=True).pack(side=tk.LEFT, padx=(0, 8))
        PillButton(bf, "Test Launch", lambda: self._test_launch(mi, qn),
                   bg_color="#2a2a3a", fg_color="#a0b0d0", hover_color="#353548",
                   width=110, height=32, font_size=10).pack(side=tk.LEFT, padx=(0, 8))
        PillButton(bf, "Clear Slot", lambda: self._remove(mi, qn),
                   bg_color="#2a1a1a", fg_color="#e08888", hover_color="#3a2222",
                   width=100, height=32, font_size=10).pack(side=tk.LEFT)

        # Keyboard shortcut hint
        tk.Label(bf, text="  Enter = save  |  Esc = close", bg=BG, fg=TEXT_MUTED,
                 font=(FONT, 8)).pack(side=tk.LEFT, padx=12)

        # Bind Enter to apply & save
        self._enter_binding = self.root.bind("<Return>", lambda e: self._apply_and_save(mi, qn))

        # Take snapshot after a brief delay (let type-specific fields populate)
        self.root.after(100, self._snapshot_editor)

    def _build_type_fields(self):
        for w in self.type_frame.winfo_children():
            w.destroy()
        cfg = self._current_cfg
        app_type = self.field_vars.get("type", tk.StringVar()).get()
        c = self.type_frame

        def row(parent=c):
            f = tk.Frame(parent, bg=BG)
            f.pack(fill=tk.X, padx=14, pady=3)
            return f

        def lbl(parent, text):
            return tk.Label(parent, text=text, bg=BG, fg=TEXT_DIM, font=(FONT, 9),
                            width=15, anchor="w")

        def ent(parent, var, w=0):
            e = tk.Entry(parent, textvariable=var, bg=ENTRY_BG, fg=TEXT,
                         insertbackground=TEXT, font=(FONT, 10), relief="flat", bd=4)
            if w:
                e.configure(width=w)
            return e

        def section(text):
            sf = tk.Frame(c, bg=BG)
            sf.pack(fill=tk.X, padx=14, pady=(12, 4))
            tk.Label(sf, text=text, bg=BG, fg=ACCENT_LT, font=(FONT, 10, "bold")).pack(side=tk.LEFT)
            tk.Frame(sf, bg=BORDER, height=1).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10, 0), pady=1)

        def hint(text):
            tk.Label(c, text=text, bg=BG, fg=TEXT_MUTED, font=(FONT, 8)).pack(anchor="w", padx=30)

        def name_and_delay(default_name="", default_delay="1.5"):
            """Add Name and Launch Delay fields inside the current type section."""
            r = row()
            lbl(r, "Name").pack(side=tk.LEFT)
            ent(r, self.field_vars["name"]).pack(side=tk.LEFT, fill=tk.X, expand=True)
            if not self.field_vars["name"].get():
                self.field_vars["name"].set(default_name)

            r = row()
            lbl(r, "Launch Delay").pack(side=tk.LEFT)
            ent(r, self.field_vars["launch_delay"], w=8).pack(side=tk.LEFT)
            tk.Label(r, text="sec  (wait before positioning window)", bg=BG, fg=TEXT_MUTED,
                     font=(FONT, 8)).pack(side=tk.LEFT, padx=6)

        if app_type == "powershell":
            section("PowerShell")

            # Quick template picker — fills name/tab_title/command from a chosen folder
            tmpl_row = row()
            lbl(tmpl_row, "Templates").pack(side=tk.LEFT)
            tmpl_btn = PillButton(tmpl_row, "Quick Template ▾",
                                   lambda: self._show_powershell_templates(tmpl_btn),
                                   bg_color="#1a2a3a", fg_color="#7ec8e3",
                                   hover_color="#223848",
                                   width=170, height=26, font_size=9)
            tmpl_btn.pack(side=tk.LEFT)
            tk.Label(tmpl_row, text="  Pick a folder to auto-fill name, tab title, and command",
                     bg=BG, fg=TEXT_MUTED, font=(FONT, 8)).pack(side=tk.LEFT, padx=8)

            name_and_delay("PowerShell", "1.0")

            r = row()
            lbl(r, "Tab Title").pack(side=tk.LEFT)
            self.field_vars["tab_title"] = tk.StringVar(value=cfg.get("tab_title", ""))
            ent(r, self.field_vars["tab_title"]).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Custom name for the PowerShell tab/window title (leave blank to skip)")

            # Build command steps from config
            # Backward compat: single "command" → one step, "commands" → multi-step
            commands = cfg.get("commands", [])
            if not commands and cfg.get("command"):
                commands = [{"command": cfg["command"], "delay": 0}]
            if not commands:
                commands = [{"command": "", "delay": 0}]

            self._cmd_steps = []
            self._cmd_frame = tk.Frame(c, bg=BG)
            self._cmd_frame.pack(fill=tk.X)

            def rebuild_steps():
                for w in self._cmd_frame.winfo_children():
                    w.destroy()
                self._cmd_steps = []
                for i, step in enumerate(commands):
                    sf = tk.Frame(self._cmd_frame, bg=CARD, pady=4, padx=6)
                    sf.pack(fill=tk.X, padx=14, pady=2)

                    # Step number
                    tk.Label(sf, text=f"Step {i+1}", bg=CARD, fg=ACCENT_LT,
                             font=(FONT, 8, "bold"), width=5).pack(side=tk.LEFT, padx=(0, 4))

                    # Delay before this step
                    delay_var = tk.StringVar(value=str(step.get("delay", 0)))
                    tk.Label(sf, text="wait", bg=CARD, fg=TEXT_MUTED,
                             font=(FONT, 8)).pack(side=tk.LEFT)
                    delay_ent = tk.Entry(sf, textvariable=delay_var, bg=ENTRY_BG, fg=TEXT,
                                         insertbackground=TEXT, font=(FONT, 9),
                                         relief="flat", bd=3, width=4)
                    delay_ent.pack(side=tk.LEFT, padx=2)
                    tk.Label(sf, text="sec, then run:", bg=CARD, fg=TEXT_MUTED,
                             font=(FONT, 8)).pack(side=tk.LEFT, padx=(0, 6))

                    # Remove button
                    if len(commands) > 1:
                        rm_btn = tk.Label(sf, text="\u2212", bg=CARD, fg=RED,
                                          font=(FONT, 10, "bold"), cursor="hand2", padx=4)
                        rm_btn.pack(side=tk.RIGHT)
                        rm_btn.bind("<Enter>", lambda e, l=rm_btn: l.configure(fg="#ff8888"))
                        rm_btn.bind("<Leave>", lambda e, l=rm_btn: l.configure(fg=RED))
                        rm_btn.bind("<Button-1>", lambda e, idx=i: remove_step(idx))

                    # Command entry (second row inside the card)
                    cmd_row = tk.Frame(sf, bg=CARD)
                    cmd_row.pack(fill=tk.X, pady=(4, 0))
                    tk.Label(cmd_row, text="     ", bg=CARD).pack(side=tk.LEFT)  # indent
                    cmd_var = tk.StringVar(value=step.get("command", ""))
                    cmd_ent = tk.Entry(cmd_row, textvariable=cmd_var, bg=ENTRY_BG, fg=TEXT,
                                        insertbackground=TEXT, font=(FONT, 9),
                                        relief="flat", bd=3)
                    cmd_ent.pack(side=tk.LEFT, fill=tk.X, expand=True)

                    self._cmd_steps.append({"command": cmd_var, "delay": delay_var})

                # Add step button
                add_f = tk.Frame(self._cmd_frame, bg=BG)
                add_f.pack(fill=tk.X, padx=14, pady=(4, 2))
                add_lbl = tk.Label(add_f, text="+ Add Step", bg=BG, fg=ACCENT_LT,
                                    font=(FONT, 9, "bold"), cursor="hand2")
                add_lbl.pack(side=tk.LEFT)
                add_lbl.bind("<Enter>", lambda e: add_lbl.configure(fg="white"))
                add_lbl.bind("<Leave>", lambda e: add_lbl.configure(fg=ACCENT_LT))
                add_lbl.bind("<Button-1>", lambda e: add_step())

            def add_step():
                commands.append({"command": "", "delay": 1})
                rebuild_steps()

            def remove_step(idx):
                commands.pop(idx)
                rebuild_steps()

            rebuild_steps()
            hint('e.g.  wsl --cd /mnt/c/Users/kevin/projects')

        elif app_type == "chrome":
            section("Chrome Browser")
            name_and_delay("Chrome", "2.0")
            r = row()
            lbl(r, "URL (optional)").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("url", ""))
            self.field_vars["url"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Leave empty to open Chrome with default startup pages")

        elif app_type == "chrome_pwa":
            section("Chrome PWA")
            name_and_delay("PWA", "2.0")
            r = row()
            lbl(r, "App ID").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("app_id", ""))
            self.field_vars["app_id"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Chrome > chrome://apps > right-click app > App info to find the ID")

            r = row()
            lbl(r, "Shortcut Path").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("shortcut_path", ""))
            self.field_vars["shortcut_path"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
            tk.Button(r, text="Browse...", bg=ENTRY_BG, fg=TEXT_DIM, relief="flat",
                      activebackground=BORDER, activeforeground=TEXT,
                      font=(FONT, 8), cursor="hand2",
                      command=lambda: self._browse_file(v)).pack(side=tk.RIGHT)

            r = row()
            lbl(r, "Title Hint").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("title_hint", ""))
            self.field_vars["title_hint"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Window title to match (e.g. YouTube)")

        elif app_type == "executable":
            section("Executable")
            name_and_delay("App", "2.0")

            # Drop zone
            drop = tk.Frame(c, bg=BG)
            drop.pack(fill=tk.X, padx=14, pady=(4, 2))
            self._drop_zone = tk.Label(drop, text="Drop .exe here  or  use Browse / Installed Apps",
                                        bg=ENTRY_BG, fg=TEXT_MUTED, font=(FONT, 9),
                                        relief="flat", pady=14, cursor="hand2")
            self._drop_zone.pack(fill=tk.X)
            self._drop_zone.bind("<Button-1>", lambda e: self._browse_file(self.field_vars.get("path")))

            r = row()
            lbl(r, "Path").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("path", ""))
            self.field_vars["path"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
            tk.Button(r, text="Browse...", bg=ENTRY_BG, fg=TEXT_DIM, relief="flat",
                      activebackground=BORDER, activeforeground=TEXT,
                      font=(FONT, 8), cursor="hand2",
                      command=lambda: self._browse_file(v)).pack(side=tk.RIGHT)

            r = row()
            lbl(r, "Arguments").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("args", ""))
            self.field_vars["args"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Optional command-line arguments passed to the executable")

            r = row()
            lbl(r, "Title Hint").pack(side=tk.LEFT)
            v = tk.StringVar(value=cfg.get("title_hint", ""))
            self.field_vars["title_hint"] = v
            ent(r, v).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Part of the window title to help find it after launch")

        elif app_type == "terminal_grid":
            section("Terminal Grid  (2x2 Split Panes)")
            name_and_delay("Terminal Grid", "1.5")

            r = row()
            lbl(r, "Tab Title").pack(side=tk.LEFT)
            self.field_vars["tab_title"] = tk.StringVar(value=cfg.get("tab_title", ""))
            ent(r, self.field_vars["tab_title"]).pack(side=tk.LEFT, fill=tk.X, expand=True)
            hint("Custom name for the Windows Terminal window title (leave blank to skip)")

            hint("Windows Terminal with 4 PowerShell panes. Set a directory and/or command for each.")

            panes = cfg.get("panes", [{}, {}, {}, {}])
            while len(panes) < 4:
                panes.append({})
            self.pane_vars = []

            pane_labels = ["Top Left", "Top Right", "Bottom Left", "Bottom Right"]
            for i, pl in enumerate(pane_labels):
                pane = panes[i] if i < len(panes) else {}
                pf = tk.LabelFrame(c, text=f"  Pane {i+1}: {pl}  ", bg=BG, fg=TEXT_DIM,
                                    font=(FONT, 9), relief="groove", bd=1)
                pf.pack(fill=tk.X, padx=14, pady=3)

                dir_var = tk.StringVar(value=pane.get("directory", ""))
                cmd_var = tk.StringVar(value=pane.get("command", ""))

                r1 = tk.Frame(pf, bg=BG)
                r1.pack(fill=tk.X, padx=8, pady=(4, 2))
                tk.Label(r1, text="Dir:", bg=BG, fg=TEXT_DIM, font=(FONT, 8),
                         width=5, anchor="e").pack(side=tk.LEFT)
                tk.Entry(r1, textvariable=dir_var, bg=ENTRY_BG, fg=TEXT,
                         insertbackground=TEXT, font=(FONT, 9),
                         relief="flat", bd=3).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
                tk.Button(r1, text="...", bg=ENTRY_BG, fg=TEXT_DIM, relief="flat",
                          activebackground=BORDER, activeforeground=TEXT,
                          font=(FONT, 7), width=3, cursor="hand2",
                          command=lambda v=dir_var: self._browse_dir(v)).pack(side=tk.RIGHT)

                r2 = tk.Frame(pf, bg=BG)
                r2.pack(fill=tk.X, padx=8, pady=(0, 5))
                tk.Label(r2, text="Cmd:", bg=BG, fg=TEXT_DIM, font=(FONT, 8),
                         width=5, anchor="e").pack(side=tk.LEFT)
                tk.Entry(r2, textvariable=cmd_var, bg=ENTRY_BG, fg=TEXT,
                         insertbackground=TEXT, font=(FONT, 9),
                         relief="flat", bd=3).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

                self.pane_vars.append({"directory": dir_var, "command": cmd_var})

    def _show_powershell_templates(self, anchor):
        """Pop up a menu of built-in PowerShell project templates."""
        menu = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT,
                       activebackground=ACCENT, activeforeground="white",
                       font=(FONT, 9), bd=0)
        for tmpl in POWERSHELL_TEMPLATES:
            menu.add_command(label=tmpl["name"],
                             command=lambda t=tmpl: self._apply_powershell_template(t))
        x = anchor.winfo_rootx()
        y = anchor.winfo_rooty() + anchor.winfo_height()
        menu.tk_popup(x, y)

    def _apply_powershell_template(self, tmpl):
        """Open folder picker, then fill the editor fields with template substitutions."""
        path = filedialog.askdirectory(title=f"Choose folder for: {tmpl['name']}")
        if not path:
            return
        folder_name = os.path.basename(path.rstrip("\\/")) or "project"
        # Translate Windows path to WSL: C:\foo\bar -> foo/bar (without drive)
        wsl_path = ""
        if len(path) >= 3 and path[1:3] == ":\\":
            wsl_path = path[3:].replace("\\", "/")

        subs = {"path": path, "folder_name": folder_name, "wsl_path": wsl_path}

        if "name" in self.field_vars:
            self.field_vars["name"].set(folder_name)
        if "tab_title" in self.field_vars:
            try:
                self.field_vars["tab_title"].set(tmpl["tab_title"].format(**subs))
            except KeyError:
                pass
        try:
            cmd_text = tmpl["command"].format(**subs)
        except KeyError as e:
            messagebox.showerror("Template Error", f"Missing variable: {e}")
            return
        if hasattr(self, "_cmd_steps") and self._cmd_steps:
            self._cmd_steps[0]["command"].set(cmd_text)
        self._status(f"Template applied: {tmpl['name']}")

    def _browse_file(self, var):
        p = filedialog.askopenfilename(title="Select File",
            filetypes=[("Executables", "*.exe"), ("Shortcuts", "*.lnk"), ("All", "*.*")])
        if p:
            var.set(p)

    def _browse_dir(self, var):
        p = filedialog.askdirectory(title="Select Directory")
        if p:
            var.set(p)

    # ─── Apply / Remove ─────────────────────────────────────────────────

    def _apply_and_save(self, mi, qn):
        """Apply changes and save config, then update snapshot."""
        self._apply(mi, qn)
        self.save_config(quiet=True)
        self._snapshot_editor()

    def _build_cfg_from_fields(self):
        """Build a cfg dict from current editor field values. Returns None for (none)."""
        app_type = self.field_vars.get("type", tk.StringVar()).get()
        if app_type == "(none)" or not app_type:
            return None
        new = {"type": app_type}

        name = self.field_vars.get("name", tk.StringVar()).get()
        if name:
            new["name"] = name
        try:
            new["launch_delay"] = float(self.field_vars.get("launch_delay", tk.StringVar()).get())
        except ValueError:
            new["launch_delay"] = 1.5

        tab_title = self.field_vars.get("tab_title", tk.StringVar()).get().strip()
        if tab_title:
            new["tab_title"] = tab_title

        if app_type == "powershell":
            if hasattr(self, "_cmd_steps") and self._cmd_steps:
                steps = []
                for step in self._cmd_steps:
                    cmd = step["command"].get().strip()
                    try:
                        delay = float(step["delay"].get())
                    except ValueError:
                        delay = 0
                    steps.append({"command": cmd, "delay": delay})
                # Single step with no delay → legacy "command" for backward compat
                if len(steps) == 1 and steps[0]["delay"] == 0:
                    new["command"] = steps[0]["command"]
                else:
                    new["commands"] = steps
            else:
                new["command"] = self.field_vars.get("command", tk.StringVar()).get()
        elif app_type == "chrome":
            v = self.field_vars.get("url", tk.StringVar()).get()
            if v:
                new["url"] = v
        elif app_type == "chrome_pwa":
            for k in ("app_id", "shortcut_path", "title_hint"):
                v = self.field_vars.get(k, tk.StringVar()).get()
                if v:
                    new[k] = v
        elif app_type == "executable":
            for k in ("path", "args", "title_hint"):
                v = self.field_vars.get(k, tk.StringVar()).get()
                if v:
                    new[k] = v
        elif app_type == "terminal_grid":
            new["panes"] = [{"directory": p["directory"].get(), "command": p["command"].get()}
                            for p in self.pane_vars]
        return new

    def _apply(self, mi, qn):
        new = self._build_cfg_from_fields()
        if new is None:
            self._remove(mi, qn)
            return
        self._push_undo()
        entry = self._ensure_cfg(mi)
        quads = entry.setdefault("quadrants", {})
        quads[qn] = new
        self._unsaved = True
        self._editor_dirty = False
        self._draw_canvas()
        self._status("Changes applied  (not yet saved to disk)")

    def _test_launch(self, mi, qn):
        """Launch just this one zone for testing — does not save config."""
        cfg = self._build_cfg_from_fields()
        if cfg is None:
            self._status("Nothing to test — pick an app type first")
            return
        if mi >= len(self.monitors):
            messagebox.showerror("No Monitor", f"Monitor index {mi} not detected.")
            return

        import screen_setup
        import threading

        monitor = self.monitors[mi]
        rect = screen_setup.get_quadrant_rect(monitor, qn)
        if not rect:
            messagebox.showerror("Bad Zone", f"Unknown zone: {qn}")
            return

        name = cfg.get("name", cfg.get("type", ""))

        def worker():
            try:
                before = screen_setup.get_all_visible_hwnds()
                pid, title_hint = screen_setup.launch_app(cfg)
                delay = cfg.get("launch_delay", 1.5)
                hwnd = screen_setup.position_app(pid, title_hint, before, rect, qn, delay)
                commands = cfg.get("commands")
                if hwnd and commands:
                    screen_setup.send_commands(hwnd, commands)
                msg = f"Test launched: {name}" if hwnd else f"Launched but window not positioned: {name}"
            except Exception as e:
                msg = f"Test launch error: {e}"
            self.root.after(0, lambda: self._status(msg))

        self._status(f"Test launching: {name}...")
        threading.Thread(target=worker, daemon=True).start()

    def _remove(self, mi, qn):
        entry = self._cfg_entry(mi)
        if entry and entry.get("quadrants", {}).get(qn):
            self._push_undo()
            entry.get("quadrants", {}).pop(qn, None)
        self._unsaved = True
        self.sel_quad = None
        self._draw_canvas()
        self._show_welcome()
        self.cfg_header.configure(text="Slot cleared")
        self.cfg_subheader.configure(text="")
        self._status("Slot cleared  (not yet saved to disk)")

    # ─── Actions ─────────────────────────────────────────────────────────

    def _run_setup(self):
        self.save_config(quiet=True)
        script = os.path.join(self.script_dir, "screen_setup.py")
        subprocess.Popen([sys.executable, script], cwd=self.script_dir,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        self._status("Setup launched!")

    def _identify_monitors(self):
        """Flash a large index number on each monitor for 3 seconds."""
        for mi, mon in enumerate(self.monitors):
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            try:
                win.attributes("-alpha", 0.88)
            except Exception:
                pass
            w, h = mon["width"], mon["height"]
            win.geometry(f"{w}x{h}+{mon['left']}+{mon['top']}")
            win.configure(bg=BG)

            frame = tk.Frame(win, bg=BG)
            frame.place(relx=0.5, rely=0.5, anchor="center")

            entry = self._cfg_entry(mi)
            desc = entry.get("description", "") if entry else ""
            pri = "  (Primary)" if mon.get("primary") else ""

            tk.Label(frame, text=str(mi), bg=BG, fg=ACCENT,
                     font=(FONT, 180, "bold")).pack()
            tk.Label(frame, text=f"Monitor Index {mi}{pri}\n{mon['width']}x{mon['height']}\n{desc}",
                     bg=BG, fg=TEXT_DIM, font=(FONT, 22), justify=tk.CENTER).pack(pady=(10, 0))

            win.after(3000, win.destroy)

    def _refresh_monitors(self, auto=False):
        old_count = len(self.monitors)
        self.monitors = detect_monitors()
        new_count = len(self.monitors)
        self._draw_canvas()
        self._build_mon_bar()
        self.info_lbl.configure(text=f"{new_count} monitors detected")
        if auto and old_count != new_count:
            self._status(f"Display change detected: {old_count} → {new_count} monitors")
        elif auto:
            self._status(f"Display change detected: {new_count} monitors (resolution changed)")
        else:
            self._status(f"Refreshed: {new_count} monitors found")

    def _on_file_drop(self, files):
        """Handle .exe files dropped onto the window."""
        exe_files = [f for f in files if f.lower().endswith(".exe")]
        if not exe_files:
            self._status("Drop ignored — only .exe files are supported")
            return

        path = exe_files[0]
        name = os.path.splitext(os.path.basename(path))[0]

        # Add to app library
        self._add_to_app_library(name, path, "executable")

        # If a zone is selected, fill in the fields
        if self.sel_mon is not None and self.sel_quad is not None:
            self.field_vars["type"].set("executable")
            self.field_vars["name"].set(name)
            self.root.after(50, lambda: self._fill_detected_fields(path, name))
            # Refresh dropdown
            if hasattr(self, "_type_combo"):
                self._type_combo.configure(values=self._get_app_types())
            self._status(f"Dropped: {name} (saved to app library)")
        else:
            # No zone selected — just save to library
            self._status(f"Added to app library: {name} — select a zone to use it")

        # Update drop zone visual if visible
        if hasattr(self, "_drop_zone") and self._drop_zone.winfo_exists():
            self._drop_zone.configure(text=f"Dropped: {name}", fg=ACCENT_LT)
            self.root.after(3000, lambda: (
                self._drop_zone.configure(text="Drop .exe here  or  use Browse / Installed Apps", fg=TEXT_MUTED)
                if self._drop_zone.winfo_exists() else None))


# ─── Entry Point ─────────────────────────────────────────────────────────────

def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    app = App(root)
    apply_title_bar_theme(root)
    enable_file_drop(root, app._on_file_drop)
    enable_display_change(root, lambda: app._refresh_monitors(auto=True))
    root.mainloop()


if __name__ == "__main__":
    main()
