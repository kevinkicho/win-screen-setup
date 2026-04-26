"""
PillButton — rounded canvas-drawn button.
CanvasTooltip — floating tooltip that follows the mouse over a Canvas.
"""

import tkinter as tk

from theme import ACCENT, BG, FONT, TEXT


class PillButton(tk.Canvas):
    """A rounded pill-shaped button drawn on a Canvas."""

    def __init__(self, parent, text, command, bg_color=ACCENT, fg_color="white",
                 hover_color=None, width=130, height=34, radius=17,
                 font_size=10, bold=False, **kw):
        parent_bg = parent.cget("bg") if hasattr(parent, "cget") else BG
        super().__init__(parent, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, **kw)
        self.command = command
        self._bg = bg_color
        self._hover = hover_color or self._lighten(bg_color)
        self._fg = fg_color
        self._r = radius
        self._text = text
        self._font = (FONT, font_size, "bold") if bold else (FONT, font_size)
        self._draw(self._bg)
        self.bind("<Button-1>", lambda e: self.command())
        self.bind("<Enter>", lambda e: self._draw(self._hover))
        self.bind("<Leave>", lambda e: self._draw(self._bg))
        self.configure(cursor="hand2")

    @staticmethod
    def _lighten(hex_color, amount=25):
        hex_color = hex_color.lstrip("#")
        r = min(255, int(hex_color[0:2], 16) + amount)
        g = min(255, int(hex_color[2:4], 16) + amount)
        b = min(255, int(hex_color[4:6], 16) + amount)
        return f"#{r:02x}{g:02x}{b:02x}"

    def _rounded_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [
            x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1,
            x2, y1, x2, y1 + r, x2, y1 + r,
            x2, y2 - r, x2, y2 - r, x2, y2,
            x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y2 - r,
            x1, y1 + r, x1, y1 + r, x1, y1,
        ]
        return self.create_polygon(pts, smooth=True, **kw)

    def _draw(self, color):
        self.delete("all")
        w, h, r = self.winfo_reqwidth(), self.winfo_reqheight(), self._r
        self._rounded_rect(1, 1, w - 1, h - 1, r, fill=color, outline="")
        self.create_text(w / 2, h / 2, text=self._text, fill=self._fg, font=self._font)


class CanvasTooltip:
    """Tooltip that follows the mouse on a Canvas widget."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.tip_win = None

    def show(self, text, event):
        self.hide()
        x = event.x_root + 14
        y = event.y_root + 14
        self.tip_win = tw = tk.Toplevel(self.canvas)
        tw.wm_overrideredirect(True)
        tw.wm_attributes("-topmost", True)
        tw.configure(bg="#333333")
        inner = tk.Frame(tw, bg="#1E1E1E", padx=1, pady=1)
        inner.pack(padx=1, pady=1)
        tk.Label(inner, text=text, bg="#1E1E1E", fg=TEXT, font=(FONT, 9),
                 justify=tk.LEFT, padx=10, pady=6).pack()
        tw.wm_geometry(f"+{x}+{y}")

    def hide(self):
        if self.tip_win:
            self.tip_win.destroy()
            self.tip_win = None
