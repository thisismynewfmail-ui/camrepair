"""
Tkinter desktop application for the Handycam converter.

A dark, camcorder-styled UI with:
  * a live "viewfinder" preview that updates as you drag any control,
  * a scrubber to pick which source frame you're previewing + before/after,
  * tabbed effect controls (Lens / Color / Noise / Format / OSD / Audio),
  * built-in presets plus save/load of custom looks,
  * a threaded export with a progress bar and a working Cancel button.

Run with:  ``python -m handycam.gui``  or  ``python handycam_app.py``.
"""

from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

from . import __version__, ffmpeg_io
from .config import HandycamSettings
from .presets import DEFAULT_PRESET, get_preset, preset_names
from .processor import process_video, render_preview_frame, suggested_output_path
from .theme import (FONT_HEAD, FONT_MONO, FONT_MONO_BIG, FONT_SMALL, FONT_TINY,
                    FONT_TITLE, FONT_UI_BOLD, Palette, apply_theme)


# Preview canvas nominal size (the tape frame is drawn to fit inside this).
PREVIEW_W, PREVIEW_H = 640, 480


class SliderRow:
    """A labeled slider bound to one float field of HandycamSettings.

    Shows the field's live value and reports changes through ``on_change``.
    """

    def __init__(self, parent, label, field, lo, hi, app, fmt="{:.2f}"):
        self.app = app
        self.field = field
        self.lo, self.hi = lo, hi
        self.fmt = fmt

        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", padx=10, pady=(6, 0))

        top = ttk.Frame(row, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text=label).pack(side="left")
        self.value_lbl = ttk.Label(top, text="", style="Value.TLabel")
        self.value_lbl.pack(side="right")

        self.var = tk.DoubleVar(value=getattr(app.settings, field))
        self.scale = ttk.Scale(row, from_=lo, to=hi, variable=self.var,
                               orient="horizontal", command=self._on_slide)
        self.scale.pack(fill="x", pady=(1, 0))
        app.register_slider(field, self)
        self._refresh_label()

    def _on_slide(self, _val):
        setattr(self.app.settings, self.field, float(self.var.get()))
        self._refresh_label()
        self.app.mark_custom()
        self.app.schedule_preview()

    def _refresh_label(self):
        self.value_lbl.config(text=self.fmt.format(float(self.var.get())))

    def set_value(self, v):
        self.var.set(v)
        self._refresh_label()


class HandycamApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.pal: Palette = apply_theme(root)
        root.title("Handycam Studio — 2003 Sony Disc Handycam look")
        root.geometry("1180x760")
        root.minsize(1040, 680)

        # --- state -------------------------------------------------------- #
        self.settings = get_preset(DEFAULT_PRESET)
        self.input_path: str | None = None
        self.info: ffmpeg_io.VideoInfo | None = None
        self.ffmpeg_path: str | None = None
        self._source_cache: dict[int, np.ndarray] = {}   # frame_idx -> RGB
        self._cur_source: np.ndarray | None = None
        self._preview_after = None
        self._preview_gen = 0
        self._show_before = False
        self._sliders: dict[str, SliderRow] = {}
        self._checks: dict[str, tk.BooleanVar] = {}
        self._tk_img = None
        self._exporting = False
        self._cancel_flag = False
        self._msg_q: queue.Queue = queue.Queue()
        self._last_dir = os.path.expanduser("~")

        try:
            self.ffmpeg_path = ffmpeg_io.find_ffmpeg()
        except ffmpeg_io.FFmpegNotFound:
            self.ffmpeg_path = None

        self._build_menu()
        self._build_layout()
        self._poll_queue()
        self._show_placeholder()

        if self.ffmpeg_path is None:
            self.root.after(300, lambda: messagebox.showwarning(
                "ffmpeg not found",
                "No ffmpeg binary was found.\n\nInstall it with:\n"
                "  pip install imageio-ffmpeg\n\nor install a system ffmpeg. "
                "Preview and export need it."))

    # ------------------------------------------------------------------ #
    #  Layout                                                            #
    # ------------------------------------------------------------------ #
    def _build_menu(self):
        pal = self.pal
        menubar = tk.Menu(self.root, bg=pal.PANEL, fg=pal.TEXT,
                          activebackground=pal.ACCENT, activeforeground="#241a05",
                          bd=0)
        filem = tk.Menu(menubar, tearoff=0, bg=pal.PANEL_2, fg=pal.TEXT,
                        activebackground=pal.ACCENT, activeforeground="#241a05")
        filem.add_command(label="Open video…", accelerator="Ctrl+O",
                          command=self.open_video)
        filem.add_command(label="Export…", accelerator="Ctrl+E",
                          command=self.export)
        filem.add_separator()
        filem.add_command(label="Load look (.json)…", command=self.load_look)
        filem.add_command(label="Save look (.json)…", command=self.save_look)
        filem.add_separator()
        filem.add_command(label="Quit", accelerator="Ctrl+Q", command=self.root.quit)
        menubar.add_cascade(label="File", menu=filem)

        helpm = tk.Menu(menubar, tearoff=0, bg=pal.PANEL_2, fg=pal.TEXT,
                        activebackground=pal.ACCENT, activeforeground="#241a05")
        helpm.add_command(label="About", command=self._about)
        menubar.add_cascade(label="Help", menu=helpm)
        self.root.config(menu=menubar)

        self.root.bind("<Control-o>", lambda e: self.open_video())
        self.root.bind("<Control-e>", lambda e: self.export())
        self.root.bind("<Control-q>", lambda e: self.root.quit())
        # Hold B to peek the untouched source.
        self.root.bind("<KeyPress-b>", lambda e: self._set_before(True))
        self.root.bind("<KeyRelease-b>", lambda e: self._set_before(False))

    def _build_layout(self):
        pal = self.pal
        root = self.root

        # Header bar --------------------------------------------------------
        header = ttk.Frame(root, style="Bg.TFrame")
        header.pack(fill="x", side="top", padx=16, pady=(12, 6))
        ttk.Label(header, text="●", foreground=pal.REC, background=pal.BG,
                  font=("DejaVu Sans", 16)).pack(side="left")
        ttk.Label(header, text=" HANDYCAM STUDIO", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="  2003 Sony Disc Handycam look",
                  style="BgMuted.TLabel").pack(side="left", padx=(4, 0))
        ttk.Label(header, text=f"v{__version__}",
                  style="BgMuted.TLabel").pack(side="right")

        # Main split --------------------------------------------------------
        body = ttk.Frame(root, style="Bg.TFrame")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        left = ttk.Frame(body, style="Bg.TFrame")
        left.pack(side="left", fill="both", expand=True)
        right = ttk.Frame(body, style="Card.TFrame", width=406)
        right.pack(side="right", fill="y", padx=(14, 0))
        right.pack_propagate(False)

        self._build_preview(left)
        self._build_controls(right)
        self._build_statusbar(root)

    # ------------------------------------------------------------------ #
    #  Preview (left)                                                    #
    # ------------------------------------------------------------------ #
    def _build_preview(self, parent):
        pal = self.pal
        wrap = ttk.Frame(parent, style="Bg.TFrame")
        wrap.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(wrap, bg=pal.VIEWFINDER, width=PREVIEW_W,
                                height=PREVIEW_H, highlightthickness=1,
                                highlightbackground=pal.STROKE, bd=0)
        self.canvas.pack(fill="both", expand=True, pady=(0, 8))

        # Scrubber + before/after row
        bar = ttk.Frame(parent, style="Bg.TFrame")
        bar.pack(fill="x")

        self.scrub_var = tk.DoubleVar(value=0.0)
        self.scrub = ttk.Scale(bar, from_=0.0, to=1.0, variable=self.scrub_var,
                               orient="horizontal", style="Preview.Horizontal.TScale",
                               command=self._on_scrub)
        self.scrub.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.scrub.state(["disabled"])

        self.pos_lbl = ttk.Label(bar, text="—:—", style="Accent.TLabel")
        self.pos_lbl.pack(side="left", padx=(0, 12))

        self.before_var = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(bar, text="Show original", variable=self.before_var,
                             command=lambda: self._set_before(self.before_var.get()),
                             style="TCheckbutton")
        cb.pack(side="left")
        ttk.Label(bar, text="(hold B)", style="BgMuted.TLabel").pack(side="left", padx=(4, 0))

    def _show_placeholder(self):
        self.canvas.delete("all")
        w = self.canvas.winfo_width() or PREVIEW_W
        h = self.canvas.winfo_height() or PREVIEW_H
        self.canvas.create_text(
            w // 2, h // 2 - 12, fill=self.pal.TEXT_MUTE, font=FONT_HEAD,
            text="◉  Open a video to begin", tags="ph")
        self.canvas.create_text(
            w // 2, h // 2 + 16, fill=self.pal.TEXT_DIM, font=FONT_SMALL,
            text="File ▸ Open video…    (Ctrl+O)", tags="ph")

    # ------------------------------------------------------------------ #
    #  Controls (right)                                                  #
    # ------------------------------------------------------------------ #
    def _build_controls(self, parent):
        pal = self.pal

        # Source card
        src = ttk.Frame(parent, style="Card.TFrame")
        src.pack(fill="x", padx=12, pady=(12, 6))
        ttk.Label(src, text="SOURCE", style="Head.TLabel").pack(anchor="w")
        self.file_lbl = ttk.Label(src, text="No file loaded", style="Muted.TLabel")
        self.file_lbl.pack(anchor="w", pady=(2, 6))
        openb = ttk.Button(src, text="Open video…", command=self.open_video)
        openb.pack(fill="x")

        ttk.Separator(parent).pack(fill="x", padx=12, pady=8)

        # Preset row
        pr = ttk.Frame(parent, style="Card.TFrame")
        pr.pack(fill="x", padx=12)
        ttk.Label(pr, text="LOOK / PRESET", style="Head.TLabel").pack(anchor="w")
        prow = ttk.Frame(pr, style="Card.TFrame")
        prow.pack(fill="x", pady=(4, 0))
        self.preset_var = tk.StringVar(value=DEFAULT_PRESET)
        self.preset_combo = ttk.Combobox(prow, textvariable=self.preset_var,
                                         values=preset_names(), state="readonly")
        self.preset_combo.pack(side="left", fill="x", expand=True)
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset)
        ttk.Button(prow, text="Reset", width=7,
                   command=self._reset_preset).pack(side="left", padx=(6, 0))

        # Tabs of effect controls
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True, padx=12, pady=(10, 6))
        self._build_tab_lens(nb)
        self._build_tab_color(nb)
        self._build_tab_noise(nb)
        self._build_tab_format(nb)
        self._build_tab_osd(nb)
        self._build_tab_audio(nb)

    def _tab(self, nb, title):
        f = ttk.Frame(nb, style="Card.TFrame")
        nb.add(f, text=title)
        return f

    def _build_tab_lens(self, nb):
        f = self._tab(nb, "Lens")
        SliderRow(f, "Resolution loss", "resolution_loss", 0, 1, self)
        SliderRow(f, "Lens softness", "softness", 0, 1, self)
        SliderRow(f, "Edge sharpening (halos)", "sharpen", 0, 1, self)
        SliderRow(f, "Chromatic aberration", "chroma_aberration", 0, 1, self)
        SliderRow(f, "Highlight bloom", "bloom", 0, 1, self)
        SliderRow(f, "Vignette", "vignette", 0, 1, self)

    def _build_tab_color(self, nb):
        f = self._tab(nb, "Color")
        SliderRow(f, "Warmth (WB)", "warmth", -1, 1, self)
        SliderRow(f, "Tint (green↔magenta)", "tint", -1, 1, self)
        SliderRow(f, "Saturation", "saturation", 0, 2, self)
        SliderRow(f, "Contrast", "contrast", 0.4, 1.6, self)
        SliderRow(f, "Brightness", "brightness", -0.5, 0.5, self)
        SliderRow(f, "Black lift (milky)", "black_lift", 0, 0.25, self)
        SliderRow(f, "Shadow tint amount", "shadow_tint", 0, 1, self)
        SliderRow(f, "Highlight tint amount", "highlight_tint", 0, 1, self)

    def _build_tab_noise(self, nb):
        f = self._tab(nb, "Noise")
        ttk.Label(f, text="CCD sensor noise", style="Muted.TLabel").pack(
            anchor="w", padx=10, pady=(8, 0))
        SliderRow(f, "Luma grain", "luma_noise", 0, 1, self)
        SliderRow(f, "Chroma speckle", "chroma_noise", 0, 1, self)
        SliderRow(f, "Low-light gain", "lowlight_gain", 0, 1, self)
        SliderRow(f, "Temporal stability (less flicker)", "noise_stability", 0, 1, self)
        ttk.Label(f, text="Low-light gain ramps noise up in the shadows —\n"
                          "the signature dim-room camcorder look.\n"
                          "Raise stability if the grain flickers too much.",
                  style="Muted.TLabel", justify="left").pack(
            anchor="w", padx=10, pady=(10, 0))

    def _build_tab_format(self, nb):
        f = self._tab(nb, "Format")
        pal = self.pal

        def labeled_combo(label, values, initial, cb):
            r = ttk.Frame(f, style="Card.TFrame")
            r.pack(fill="x", padx=10, pady=(8, 0))
            ttk.Label(r, text=label).pack(anchor="w")
            var = tk.StringVar(value=initial)
            combo = ttk.Combobox(r, textvariable=var, values=values, state="readonly")
            combo.pack(fill="x", pady=(2, 0))
            combo.bind("<<ComboboxSelected>>", lambda e: cb(var.get()))
            return var

        self.size_var = labeled_combo(
            "Frame size",
            ["720x480 (NTSC DVD)", "720x576 (PAL DVD)", "640x480 (VGA)",
             "352x480 (LP disc)"],
            "720x480 (NTSC DVD)", self._on_size)

        self.codec_var = labeled_combo(
            "Output format",
            ["MP4 (H.264) — compatible", "MPEG-2 (.mpg) — authentic disc"],
            "MP4 (H.264) — compatible", self._on_codec)

        self.mode_var = labeled_combo(
            "Recording mode (quality)",
            ["HQ — high quality", "SP — standard play", "LP — long play"],
            "SP — standard play", self._on_mode)

        self.aspect_var = labeled_combo(
            "Fit non-4:3 sources",
            ["pillarbox (bars)", "crop (fill)", "stretch (distort)"],
            "pillarbox (bars)", self._on_aspect)

        self._add_check(f, "Interlace (subtle comb on motion only)", "interlace")
        SliderRow(f, "Interlace strength", "interlace_strength", 0, 1, self)
        ttk.Label(f, text="Off by default — the reference look is progressive.\n"
                          "When on, only moving areas comb (no full-frame ghosting).",
                  style="Muted.TLabel", justify="left").pack(
            anchor="w", padx=10, pady=(8, 0))

    def _build_tab_osd(self, nb):
        f = self._tab(nb, "OSD")
        self._add_check(f, "Enable on-screen display", "osd_enabled")
        ttk.Separator(f).pack(fill="x", padx=10, pady=6)
        self._add_check(f, "REC / STBY indicator", "osd_show_rec")
        self._add_check(f, "Recording (● REC vs STBY)", "osd_recording")
        self._add_check(f, "Timecode counter", "osd_show_timecode")
        self._add_check(f, "Battery gauge", "osd_show_battery")
        SliderRow(f, "Battery level", "osd_battery_level", 0, 1, self)
        self._add_check(f, "Record-mode tag (SP/LP)", "osd_show_mode")
        self._add_check(f, "Date / time stamp", "osd_show_datestamp")

        r = ttk.Frame(f, style="Card.TFrame")
        r.pack(fill="x", padx=10, pady=(8, 0))
        ttk.Label(r, text="Date stamp text (blank = auto)").pack(anchor="w")
        self.date_var = tk.StringVar(value=self.settings.osd_date_text)
        e = ttk.Entry(r, textvariable=self.date_var)
        e.pack(fill="x", pady=(2, 0))
        e.bind("<KeyRelease>", self._on_date_text)

        r2 = ttk.Frame(f, style="Card.TFrame")
        r2.pack(fill="x", padx=10, pady=(8, 0))
        ttk.Label(r2, text="Stamp corner").pack(anchor="w")
        self.corner_var = tk.StringVar(value="bottom-right")
        cc = ttk.Combobox(r2, textvariable=self.corner_var, state="readonly",
                          values=["top-left", "top-right", "bottom-left", "bottom-right"])
        cc.pack(fill="x", pady=(2, 0))
        cc.bind("<<ComboboxSelected>>", self._on_corner)

    def _build_tab_audio(self, nb):
        f = self._tab(nb, "Audio")
        self._add_check(f, "Keep source audio", "process_audio")
        self._add_check(f, "Built-in mic sound (band-limit + hiss)", "camcorder_mic")
        ttk.Label(f, text="The built-in mic option makes the audio mono and\n"
                          "narrow-band, like a camcorder's onboard electret mic.",
                  style="Muted.TLabel", justify="left").pack(
            anchor="w", padx=10, pady=(12, 0))

    def _add_check(self, parent, label, field):
        var = tk.BooleanVar(value=getattr(self.settings, field))
        self._checks[field] = var
        cb = ttk.Checkbutton(parent, text=label, variable=var,
                             command=lambda: self._on_check(field, var))
        cb.pack(anchor="w", padx=10, pady=(6, 0))
        return var

    # ------------------------------------------------------------------ #
    #  Status bar / export                                               #
    # ------------------------------------------------------------------ #
    def _build_statusbar(self, root):
        pal = self.pal
        bar = ttk.Frame(root, style="Bg.TFrame")
        bar.pack(fill="x", side="bottom", padx=16, pady=(0, 12))

        self.export_btn = ttk.Button(bar, text="●  EXPORT VIDEO", style="Rec.TButton",
                                     command=self.export)
        self.export_btn.pack(side="left")
        self.export_btn.state(["disabled"])

        self.cancel_btn = ttk.Button(bar, text="Cancel", command=self._cancel_export)
        self.cancel_btn.pack(side="left", padx=(8, 16))
        self.cancel_btn.pack_forget()

        self.progress = ttk.Progressbar(bar, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 12))

        self.status_lbl = ttk.Label(bar, text="Ready", style="BgMuted.TLabel")
        self.status_lbl.pack(side="right")

    # ------------------------------------------------------------------ #
    #  Slider / preset plumbing                                          #
    # ------------------------------------------------------------------ #
    def register_slider(self, field, row):
        self._sliders[field] = row

    def mark_custom(self):
        # Editing a control detaches from the named preset.
        if not self.preset_var.get().startswith("Custom"):
            pass  # keep the name; the underlying settings are what matter

    def _sync_widgets_from_settings(self):
        for field, row in self._sliders.items():
            row.set_value(getattr(self.settings, field))
        for field, var in self._checks.items():
            var.set(getattr(self.settings, field))
        # format combos
        self.date_var.set(self.settings.osd_date_text)

    def _on_preset(self, _e=None):
        self.settings = get_preset(self.preset_var.get())
        self._sync_widgets_from_settings()
        self.schedule_preview()
        self._set_status(f"Loaded preset: {self.preset_var.get()}")

    def _reset_preset(self):
        self._on_preset()

    def _on_check(self, field, var):
        setattr(self.settings, field, bool(var.get()))
        self.schedule_preview()

    def _on_size(self, text):
        mapping = {
            "720x480 (NTSC DVD)": (720, 480), "720x576 (PAL DVD)": (720, 576),
            "640x480 (VGA)": (640, 480), "352x480 (LP disc)": (352, 480),
        }
        self.settings.out_width, self.settings.out_height = mapping[text]
        self.schedule_preview()

    def _on_codec(self, text):
        self.settings.codec = "mpeg2" if text.startswith("MPEG-2") else "h264"

    def _on_mode(self, text):
        self.settings.record_mode = text.split()[0]
        self.schedule_preview()

    def _on_aspect(self, text):
        self.settings.aspect_mode = text.split()[0]
        self.schedule_preview()

    def _on_date_text(self, _e=None):
        self.settings.osd_date_text = self.date_var.get()
        self.schedule_preview()

    def _on_corner(self, _e=None):
        m = {"top-left": "tl", "top-right": "tr",
             "bottom-left": "bl", "bottom-right": "br"}
        self.settings.osd_datestamp_corner = m[self.corner_var.get()]
        self.schedule_preview()

    # ------------------------------------------------------------------ #
    #  Source loading + preview                                          #
    # ------------------------------------------------------------------ #
    def open_video(self):
        if self.ffmpeg_path is None:
            messagebox.showerror("ffmpeg missing", "ffmpeg is required to load video.")
            return
        path = filedialog.askopenfilename(
            title="Open video", initialdir=self._last_dir,
            filetypes=[("Video files", "*.mp4 *.mov *.avi *.mkv *.m4v *.webm *.wmv *.mpg *.mpeg *.3gp"),
                       ("All files", "*.*")])
        if not path:
            return
        self._last_dir = os.path.dirname(path)
        self._load_video(path)

    def _load_video(self, path):
        try:
            self.info = ffmpeg_io.probe(path, self.ffmpeg_path)
        except Exception as e:
            messagebox.showerror("Could not open", f"Failed to read video:\n{e}")
            return
        self.input_path = path
        self._source_cache.clear()
        dur = self.info.duration
        name = os.path.basename(path)
        self.file_lbl.config(
            text=f"{name}\n{self.info.width}×{self.info.height}  ·  "
                 f"{self.info.fps:.2f} fps  ·  {dur:.1f}s"
                 f"{'  ·  audio' if self.info.has_audio else '  ·  no audio'}")
        self.scrub.state(["!disabled"])
        self.export_btn.state(["!disabled"])
        self.scrub_var.set(0.15)   # a little way in, usually more interesting
        self.pos_lbl.config(text=self._fmt_time(self._preview_timestamp()))
        self._load_preview_source(force=True)
        self._set_status(f"Loaded {name}")

    def _preview_timestamp(self):
        if not self.info:
            return 0.0
        dur = self.info.duration or 1.0
        return max(0.0, min(dur - 0.05, self.scrub_var.get() * dur))

    def _on_scrub(self, _v):
        if not self.info:
            return
        ts = self._preview_timestamp()
        self.pos_lbl.config(text=self._fmt_time(ts))
        if self._preview_after:
            self.root.after_cancel(self._preview_after)
        self._preview_after = self.root.after(140, self._load_preview_source)

    def _fmt_time(self, ts):
        m = int(ts // 60)
        s = ts % 60
        return f"{m}:{s:05.2f}"

    def _load_preview_source(self, force=False):
        """Decode the source frame at the current scrub position (threaded)."""
        if not self.info or not self.input_path:
            return
        ts = self._preview_timestamp()
        gen = self._bump_gen()
        self._set_status("Decoding frame…")

        def work():
            try:
                frame = ffmpeg_io.read_single_frame(
                    self.input_path, self.ffmpeg_path,
                    self.info.width, self.info.height, ts)
            except Exception as e:
                self._msg_q.put(("error", str(e)))
                return
            self._msg_q.put(("source", gen, ts, frame))

        threading.Thread(target=work, daemon=True).start()

    def schedule_preview(self):
        """Debounced re-render of the preview from the cached source frame."""
        if self._cur_source is None:
            return
        if self._preview_after:
            self.root.after_cancel(self._preview_after)
        self._preview_after = self.root.after(90, self._render_preview)

    def _render_preview(self):
        if self._cur_source is None:
            return
        gen = self._bump_gen()
        settings = self.settings.copy()
        source = self._cur_source
        fps = self.info.fps if self.info else 30.0
        ts = self._preview_timestamp()
        frame_index = int(ts * fps)

        def work():
            if self._show_before:
                from .effects import fit_frame, to_float, to_uint8
                out = to_uint8(fit_frame(to_float(source), settings))
            else:
                out = render_preview_frame(source, settings,
                                           frame_index=frame_index, fps=fps)
            self._msg_q.put(("preview", gen, out))

        threading.Thread(target=work, daemon=True).start()

    def _bump_gen(self):
        self._preview_gen += 1
        return self._preview_gen

    def _set_before(self, on):
        on = bool(on)
        if on == self._show_before:
            return
        self._show_before = on
        if hasattr(self, "before_var"):
            self.before_var.set(on)
        self.schedule_preview()

    # ------------------------------------------------------------------ #
    #  Queue pump (worker -> UI thread)                                  #
    # ------------------------------------------------------------------ #
    def _poll_queue(self):
        try:
            while True:
                msg = self._msg_q.get_nowait()
                kind = msg[0]
                if kind == "source":
                    _, gen, ts, frame = msg
                    if gen <= self._preview_gen and frame is not None:
                        self._cur_source = frame
                        self._render_preview()
                elif kind == "preview":
                    _, gen, out = msg
                    if gen >= self._preview_gen - 1:
                        self._display_frame(out)
                        self._set_status("Ready")
                elif kind == "error":
                    self._set_status("Error: " + msg[1])
                elif kind == "progress":
                    done, total = msg[1], msg[2]
                    if total > 0:
                        self.progress["value"] = min(100, done / total * 100)
                    self._set_status(f"Exporting… frame {done}/{total or '?'}")
                elif kind == "export_done":
                    self._on_export_done(msg[1])
                elif kind == "export_error":
                    self._on_export_error(msg[1])
        except queue.Empty:
            pass
        self.root.after(40, self._poll_queue)

    def _display_frame(self, rgb: np.ndarray):
        cw = self.canvas.winfo_width() or PREVIEW_W
        ch = self.canvas.winfo_height() or PREVIEW_H
        img = Image.fromarray(rgb)
        iw, ih = img.size
        scale = min(cw / iw, ch / ih)
        disp = img.resize((max(1, int(iw * scale)), max(1, int(ih * scale))),
                          Image.NEAREST if scale > 1 else Image.BILINEAR)
        self._tk_img = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self.canvas.create_image(cw // 2, ch // 2, image=self._tk_img)
        if self._show_before:
            self.canvas.create_text(14, 14, anchor="nw", fill="#ffffff",
                                    font=FONT_UI_BOLD, text="ORIGINAL")

    # ------------------------------------------------------------------ #
    #  Export                                                            #
    # ------------------------------------------------------------------ #
    def export(self):
        if self._exporting or not self.input_path:
            return
        ext = ".mpg" if self.settings.codec == "mpeg2" else ".mp4"
        default = os.path.basename(suggested_output_path(self.input_path, self.settings))
        out = filedialog.asksaveasfilename(
            title="Export Handycam video", initialdir=self._last_dir,
            initialfile=default, defaultextension=ext,
            filetypes=[("Video", f"*{ext}"), ("All files", "*.*")])
        if not out:
            return
        self._last_dir = os.path.dirname(out)
        self._start_export(out)

    def _start_export(self, out_path):
        self._exporting = True
        self._cancel_flag = False
        self.export_btn.state(["disabled"])
        self.cancel_btn.pack(side="left", padx=(8, 16))
        self.progress["value"] = 0
        settings = self.settings.copy()
        inp = self.input_path

        def work():
            try:
                result = process_video(
                    inp, out_path, settings, ffmpeg_path=self.ffmpeg_path,
                    progress=lambda d, t: self._msg_q.put(("progress", d, t)),
                    cancel=lambda: self._cancel_flag)
                self._msg_q.put(("export_done", result))
            except Exception as e:
                self._msg_q.put(("export_error", str(e)))

        threading.Thread(target=work, daemon=True).start()
        self._set_status("Exporting…")

    def _cancel_export(self):
        self._cancel_flag = True
        self._set_status("Cancelling…")

    def _finish_export_ui(self):
        self._exporting = False
        self.export_btn.state(["!disabled"])
        self.cancel_btn.pack_forget()

    def _on_export_done(self, result):
        self._finish_export_ui()
        if not result:
            self.progress["value"] = 0
            self._set_status("Export cancelled")
            return
        self.progress["value"] = 100
        self._set_status(f"Saved: {os.path.basename(result)}")
        if messagebox.askyesno("Export complete",
                               f"Saved to:\n{result}\n\nOpen the containing folder?"):
            self._reveal(result)

    def _on_export_error(self, err):
        self._finish_export_ui()
        self.progress["value"] = 0
        self._set_status("Export failed")
        messagebox.showerror("Export failed", err)

    def _reveal(self, path):
        import subprocess, sys
        folder = os.path.dirname(os.path.abspath(path))
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            elif os.name == "nt":
                os.startfile(folder)  # type: ignore
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    #  Look save / load                                                  #
    # ------------------------------------------------------------------ #
    def save_look(self):
        path = filedialog.asksaveasfilename(
            title="Save look", defaultextension=".json",
            initialfile="my_handycam_look.json",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        with open(path, "w") as fh:
            fh.write(self.settings.to_json())
        self._set_status(f"Saved look: {os.path.basename(path)}")

    def load_look(self):
        path = filedialog.askopenfilename(
            title="Load look", filetypes=[("JSON", "*.json"), ("All", "*.*")])
        if not path:
            return
        try:
            with open(path) as fh:
                self.settings = HandycamSettings.from_json(fh.read())
        except Exception as e:
            messagebox.showerror("Load failed", str(e))
            return
        self._sync_widgets_from_settings()
        self.schedule_preview()
        self._set_status(f"Loaded look: {os.path.basename(path)}")

    # ------------------------------------------------------------------ #
    #  Misc                                                              #
    # ------------------------------------------------------------------ #
    def _set_status(self, text):
        self.status_lbl.config(text=text)

    def _about(self):
        messagebox.showinfo(
            "About Handycam Studio",
            "Handycam Studio\n"
            f"version {__version__}\n\n"
            "Turns any video into the look of a 2003 Sony DVD (Disc) "
            "Handycam: soft SD footage, CCD low-light chroma noise, "
            "in-camera sharpening halos, bloom, a magenta shadow cast, "
            "MPEG-2 disc compression and an optional on-screen display.\n\n"
            "A parody / homage — not affiliated with Sony.")


def main():
    root = tk.Tk()
    HandycamApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
