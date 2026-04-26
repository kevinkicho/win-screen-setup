"""
Theme constants and zone/layout definitions for the Screen Setup Manager.
Pure data — no imports needed.
"""

# ─── Colors — Perplexity / Comet Browser Inspired ─────────────────────────

BG          = "#0A0A0A"    # Near-black background
SURFACE     = "#141414"    # Dark surface / cards
CARD        = "#1E1E1E"    # Elevated card
ENTRY_BG    = "#262626"    # Input field background
BORDER      = "#2E2E2E"    # Subtle borders
TEXT        = "#F0F0F0"    # Primary text
TEXT_DIM    = "#909090"    # Secondary text
TEXT_MUTED  = "#585858"    # Muted/placeholder text
ACCENT      = "#1FB8CD"    # Perplexity turquoise — primary accent
ACCENT_LT   = "#25D4EB"    # Lighter turquoise for hover
ACCENT_DK   = "#178FA0"    # Darker turquoise
GREEN       = "#1FB8CD"    # Use turquoise for primary action (Comet style)
GREEN_DK    = "#178FA0"    # Hover state
RED         = "#E05555"    # Soft red for destructive actions
AMBER       = "#E0A030"    # Warm amber for selection

FONT        = "Segoe UI"

# App type colors — used on the canvas to visually distinguish apps
TYPE_COLORS = {
    "powershell":    ("#1a6fa0", "#2090c0"),  # blue
    "chrome":        ("#8a6020", "#a87828"),  # amber
    "chrome_pwa":    ("#1a7a5a", "#209868"),  # green
    "executable":    ("#6a3aaa", "#8050c0"),  # purple
    "terminal_grid": ("#0e7490", "#10909a"),  # teal
}
EMPTY_COLOR     = ("#181818", "#222222")
SELECTED_BORDER = "#1FB8CD"


# ─── Zone definitions ──────────────────────────────────────────────────────

ZONE_LABELS = {
    "top_left": "Top Left", "top_right": "Top Right",
    "bottom_left": "Bottom Left", "bottom_right": "Bottom Right",
    "full": "Full Screen",
    "left_half": "Left Half", "right_half": "Right Half",
    "top_half": "Top Half", "bottom_half": "Bottom Half",
    "left_third": "Left Third", "middle_third": "Middle Third", "right_third": "Right Third",
    "left_two_thirds": "Left 2/3", "right_one_third": "Right 1/3",
    "left_one_third": "Left 1/3", "right_two_thirds": "Right 2/3",
    "right_top_quarter": "Right Top", "right_bottom_quarter": "Right Bottom",
}

# Fractional rects (x, y, w, h) for drawing zones on the canvas
ZONE_FRACTS = {
    "top_left": (0, 0, .5, .5), "top_right": (.5, 0, .5, .5),
    "bottom_left": (0, .5, .5, .5), "bottom_right": (.5, .5, .5, .5),
    "full": (0, 0, 1, 1),
    "left_half": (0, 0, .5, 1), "right_half": (.5, 0, .5, 1),
    "top_half": (0, 0, 1, .5), "bottom_half": (0, .5, 1, .5),
    "left_third": (0, 0, 1/3, 1), "middle_third": (1/3, 0, 1/3, 1), "right_third": (2/3, 0, 1/3, 1),
    "left_two_thirds": (0, 0, 2/3, 1), "right_one_third": (2/3, 0, 1/3, 1),
    "left_one_third": (0, 0, 1/3, 1), "right_two_thirds": (1/3, 0, 2/3, 1),
    "right_top_quarter": (.5, 0, .5, .5), "right_bottom_quarter": (.5, .5, .5, .5),
}

# Windows 11 snap layouts: (id, display_name, zone_keys)
SNAP_LAYOUTS = [
    ("full",           "Full Screen",            ["full"]),
    ("halves",         "2 Equal Halves",         ["left_half", "right_half"]),
    ("left_wide",      "Left 2/3 + Right 1/3",   ["left_two_thirds", "right_one_third"]),
    ("right_wide",     "Left 1/3 + Right 2/3",   ["left_one_third", "right_two_thirds"]),
    ("thirds",         "3 Equal Thirds",         ["left_third", "middle_third", "right_third"]),
    ("half_quarters",  "Half + Right Quarters",  ["left_half", "right_top_quarter", "right_bottom_quarter"]),
    ("quarters",       "4 Equal Quarters",       ["top_left", "top_right", "bottom_left", "bottom_right"]),
    ("top_bottom",     "Top + Bottom",           ["top_half", "bottom_half"]),
]

# Backward compat alias
QUADRANT_LABELS = ZONE_LABELS


# ─── App types ─────────────────────────────────────────────────────────────

APP_TYPES = ["(none)", "powershell", "chrome", "chrome_pwa", "executable", "terminal_grid"]

APP_TYPE_DESC = {
    "(none)":        "Remove app from this slot",
    "powershell":    "PowerShell terminal with optional startup command",
    "chrome":        "Google Chrome browser window",
    "chrome_pwa":    "Chrome Progressive Web App (YouTube, etc.)",
    "executable":    "Any .exe application",
    "terminal_grid": "Windows Terminal with 2x2 split panes",
}

# Built-in PowerShell project templates. Variables: {path}, {folder_name}, {wsl_path}
POWERSHELL_TEMPLATES = [
    {
        "name": "Claude project",
        "tab_title": "{folder_name}",
        "command": "cd '{path}'; claude --dangerously-skip-permissions",
    },
    {
        "name": "Ollama opencode (glm-5.1:cloud)",
        "tab_title": "{folder_name}",
        "command": "cd '{path}'; ollama launch opencode --model glm-5.1:cloud",
    },
    {
        "name": "Dev server (npm run dev)",
        "tab_title": "{folder_name}",
        "command": "cd '{path}'; npm run dev",
    },
    {
        "name": "Dev server (npm start)",
        "tab_title": "{folder_name}",
        "command": "cd '{path}'; npm start",
    },
    {
        "name": "WSL in folder",
        "tab_title": "{folder_name}",
        "command": "wsl --cd /mnt/c/{wsl_path}",
    },
]
