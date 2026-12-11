#!/usr/bin/env python3
"""wraith_organic.py — 3.8.0 THE LIVING DEN: organic UI primitives.

Pure-tkinter geometry laws. The console theme passes colors at call
time; curves live here:

  mix(c1, c2, t)        — hex color interpolation (tkinter has no alpha;
                           every glow is color math)
  round_rect(...)       — smooth-cornered body via smooth=True polygon
  halo_round_rect(...)  — concentric stepped-ring glow, body on top
  PillButton            — capsule control, hover-halo + press-squash
"""

import tkinter as tk
import tkinter.font as tkfont


def mix(c1, c2, t):
    """Blend two #rrggbb colors; t=0 -> c1, t=1 -> c2."""
    c1, c2 = c1.lstrip("#"), c2.lstrip("#")
    r1, g1, b1 = int(c1[0:2], 16), int(c1[2:4], 16), int(c1[4:6], 16)
    r2, g2, b2 = int(c2[0:2], 16), int(c2[2:4], 16), int(c2[4:6], 16)
    return "#{:02x}{:02x}{:02x}".format(
        int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t),
        int(b1 + (b2 - b1) * t))


def round_rect(c, x0, y0, x1, y1, r=14, **kw):
    """Rounded rectangle as one smooth polygon — canvas smooth=True
    interpolates the spline through corner-arc points. Returns item id."""
    points = [
        x0 + r, y0,
        x1 - r, y0,
        x1, y0 + r,
        x1, y1 - r,
        x1 - r, y1,
        x0 + r, y1,
        x0, y1 - r,
        x0, y0 + r,
    ]
    return c.create_polygon(points, smooth=True, **kw)


def halo_round_rect(c, x0, y0, x1, y1, r=14, body="#151827",
                    backdrop="#0a0b10", rings=3, spread=2, glow="#e8842a"):
    """Glow via concentric rings stepping body->backdrop (alpha faked in
    hex). Rings drawn under the body. Returns the body id."""
    for i in range(rings, 0, -1):
        g = i * spread
        col = mix(glow, backdrop, 0.55 + 0.12 * i)
        round_rect(c, x0 - g, y0 - g, x1 + g, y1 + g, r + g,
                   fill="", outline=col, width=1)
    return round_rect(c, x0, y0, x1, y1, r, fill=body,
                       outline=mix(glow, backdrop, 0.78), width=1)


class PillButton(tk.Canvas):
    """Capsule button — organic replacement for tk.Button. Hover blooms
    a halo, press squashes the body and deepens fill, release springs.
    Font is measured from the GIVEN root (never a throwaway Tk — that
    bug is why this rewrite exists)."""

    def __init__(self, master, text, command=None,
                 fg="#e8ecf4", body="#151827", accent="#e8842a",
                 backdrop="#0a0b10", font=("DejaVu Sans Mono", 9),
                 flat=False, padx=14, pady=6, **kw):
        # NEVER name an attribute _root/_w/_tk on a tkinter widget —
        # these are reserved method names; shadowing them detonates the
        # mainloop's exception machinery ('Tk' object is not callable).
        # Two collisions, one lesson, both paid in crashes tonight.
        self._top_root = master.winfo_toplevel()
        self._fontspec = font
        fnt = tkfont.Font(root=self._top_root, font=font)
        tw = fnt.measure(text)
        th = fnt.metrics("linespace")
        w = tw + 2 * padx + 10
        h = th + 2 * pady + 8
        self._bw, self._bh = w, h
        self._text = text
        self._fg, self._body = fg, body
        self._accent, self._backdrop = accent, backdrop
        self._flat = flat
        self._command = command
        self._pressed = False
        self._hover = False
        tk.Canvas.__init__(self, master, width=w, height=h,
                           bg=backdrop, highlightthickness=0, **kw)
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _fill_color(self):
        if self._flat:
            if self._pressed:
                return mix(self._backdrop, self._accent, 0.18)
            if self._hover:
                return mix(self._backdrop, self._accent, 0.10)
            return self._backdrop
        if self._pressed:
            return mix(self._body, "#000000", 0.25)
        if self._hover:
            return mix(self._body, self._accent, 0.14)
        return self._body

    def _draw(self):
        self.delete("all")
        squash = 2 if self._pressed else 0
        x0, y0 = 3, 3 + squash
        x1, y1 = self._bw - 3, self._bh - 3 - squash
        if self._hover or self._pressed:
            for i in (3, 2, 1):
                g = i * 2
                col = mix(self._accent, self._backdrop, 0.62 + 0.08 * i)
                round_rect(self, x0 - g, y0 - g, x1 + g, y1 + g,
                           (y1 - y0) / 2 + g, fill="", outline=col,
                           width=1)
        body_col = self._fill_color()
        rim = mix(self._accent, body_col, 0.82 if not (
            self._hover or self._pressed) else 0.45)
        round_rect(self, x0, y0, x1, y1, (y1 - y0) / 2,
                   fill=body_col, outline=rim, width=1)
        if self._flat and not (self._hover or self._pressed):
            txt_col = mix(self._fg, self._backdrop, 0.25)
        else:
            txt_col = self._fg
        self.create_text(self._bw / 2, self._bh / 2 + squash,
                         text=self._text, fill=txt_col, font=self._fontspec)

    def _on_enter(self, _e):
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e):
        self._pressed = True
        self._draw()

    def _on_release(self, _e):
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._command:
            try:
                self._command()
            except Exception:
                pass
