"""
Dark camcorder-inspired theme for the Tkinter GUI.

Colors are chosen to evoke a pro-video / camcorder OSD: charcoal panels, an
amber "InfoLITHIUM" accent and a record-red action button.
"""

from __future__ import annotations


class Palette:
    BG        = "#15171c"   # window background (near-black charcoal)
    PANEL     = "#1e222a"   # cards / side panel
    PANEL_2   = "#272c36"   # inputs, raised elements
    PANEL_3   = "#323844"   # hover / active
    STROKE    = "#3a414d"   # borders
    TEXT      = "#e9ecf1"   # primary text
    TEXT_MUTE = "#98a0ad"   # secondary text
    TEXT_DIM  = "#6b7280"   # tertiary / hints
    ACCENT    = "#f0a63c"   # amber accent (sliders, highlights)
    ACCENT_HI = "#ffbe5c"
    REC       = "#e5372b"   # record red (export button)
    REC_HI    = "#ff5347"
    OK        = "#4ec27a"   # success/green
    VIEWFINDER = "#0a0b0d"  # preview background


FONT_UI       = ("DejaVu Sans", 10)
FONT_UI_BOLD  = ("DejaVu Sans", 10, "bold")
FONT_SMALL    = ("DejaVu Sans", 9)
FONT_TINY     = ("DejaVu Sans", 8)
FONT_HEAD     = ("DejaVu Sans", 12, "bold")
FONT_TITLE    = ("DejaVu Sans", 15, "bold")
FONT_MONO     = ("DejaVu Sans Mono", 10)
FONT_MONO_BIG = ("DejaVu Sans Mono", 11, "bold")


def apply_theme(root):
    """Configure ttk styles on the given root and return the Palette."""
    from tkinter import ttk

    p = Palette
    style = ttk.Style(root)
    try:
        style.theme_use("clam")   # most customizable built-in theme
    except Exception:
        pass

    root.configure(bg=p.BG)

    style.configure(".", background=p.PANEL, foreground=p.TEXT,
                    fieldbackground=p.PANEL_2, bordercolor=p.STROKE,
                    font=FONT_UI)

    style.configure("TFrame", background=p.PANEL)
    style.configure("Bg.TFrame", background=p.BG)
    style.configure("Card.TFrame", background=p.PANEL, relief="flat")

    style.configure("TLabel", background=p.PANEL, foreground=p.TEXT)
    style.configure("Bg.TLabel", background=p.BG, foreground=p.TEXT)
    style.configure("Head.TLabel", background=p.PANEL, foreground=p.TEXT,
                    font=FONT_HEAD)
    style.configure("Title.TLabel", background=p.BG, foreground=p.TEXT,
                    font=FONT_TITLE)
    style.configure("Muted.TLabel", background=p.PANEL, foreground=p.TEXT_MUTE,
                    font=FONT_SMALL)
    style.configure("BgMuted.TLabel", background=p.BG, foreground=p.TEXT_MUTE,
                    font=FONT_SMALL)
    style.configure("Value.TLabel", background=p.PANEL, foreground=p.ACCENT,
                    font=FONT_MONO)
    style.configure("Accent.TLabel", background=p.BG, foreground=p.ACCENT,
                    font=FONT_UI_BOLD)

    # Buttons -------------------------------------------------------------- #
    style.configure("TButton", background=p.PANEL_2, foreground=p.TEXT,
                    bordercolor=p.STROKE, focuscolor=p.PANEL_2,
                    padding=(10, 6), relief="flat")
    style.map("TButton",
              background=[("active", p.PANEL_3), ("pressed", p.PANEL_3)],
              foreground=[("disabled", p.TEXT_DIM)])

    style.configure("Accent.TButton", background=p.ACCENT, foreground="#241a05",
                    font=FONT_UI_BOLD, padding=(12, 7))
    style.map("Accent.TButton",
              background=[("active", p.ACCENT_HI), ("pressed", p.ACCENT_HI),
                          ("disabled", p.PANEL_2)],
              foreground=[("disabled", p.TEXT_DIM)])

    style.configure("Rec.TButton", background=p.REC, foreground="#ffffff",
                    font=("DejaVu Sans", 12, "bold"), padding=(16, 10))
    style.map("Rec.TButton",
              background=[("active", p.REC_HI), ("pressed", p.REC_HI),
                          ("disabled", p.PANEL_2)],
              foreground=[("disabled", p.TEXT_DIM)])

    # Notebook ------------------------------------------------------------- #
    style.configure("TNotebook", background=p.PANEL, bordercolor=p.STROKE,
                    tabmargins=(1, 4, 1, 0))
    style.configure("TNotebook.Tab", background=p.PANEL_2, foreground=p.TEXT_MUTE,
                    padding=(8, 6), font=FONT_SMALL)
    style.map("TNotebook.Tab",
              background=[("selected", p.PANEL)],
              foreground=[("selected", p.ACCENT)],
              expand=[("selected", (1, 1, 1, 0))])

    # Scales (sliders) ----------------------------------------------------- #
    style.configure("Horizontal.TScale", background=p.PANEL,
                    troughcolor=p.PANEL_2, bordercolor=p.PANEL_2)
    style.configure("Preview.Horizontal.TScale", background=p.BG,
                    troughcolor=p.PANEL_2)

    # Combobox ------------------------------------------------------------- #
    style.configure("TCombobox", fieldbackground=p.PANEL_2, background=p.PANEL_2,
                    foreground=p.TEXT, arrowcolor=p.TEXT, bordercolor=p.STROKE,
                    padding=6)
    style.map("TCombobox",
              fieldbackground=[("readonly", p.PANEL_2)],
              foreground=[("readonly", p.TEXT)])

    # Checkbutton ---------------------------------------------------------- #
    style.configure("TCheckbutton", background=p.PANEL, foreground=p.TEXT,
                    focuscolor=p.PANEL)
    style.map("TCheckbutton", background=[("active", p.PANEL)],
              foreground=[("disabled", p.TEXT_DIM)])

    # Progressbar ---------------------------------------------------------- #
    style.configure("Horizontal.TProgressbar", background=p.ACCENT,
                    troughcolor=p.PANEL_2, bordercolor=p.PANEL_2,
                    lightcolor=p.ACCENT, darkcolor=p.ACCENT)

    # Separator / Scrollbar ------------------------------------------------ #
    style.configure("TSeparator", background=p.STROKE)
    style.configure("Vertical.TScrollbar", background=p.PANEL_2,
                    troughcolor=p.PANEL, bordercolor=p.PANEL, arrowcolor=p.TEXT_MUTE)

    return p
