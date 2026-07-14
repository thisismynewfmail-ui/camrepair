"""
On-screen display (character generator) overlay.

Draws the familiar Sony Handycam viewfinder graphics on top of a finished
frame: a blinking red ``● REC`` (or ``STBY``), an ``H:MM:SS`` counter, a
battery gauge, the record-mode tag and a date/time stamp.

The overlay is intentionally applied *after* the optical/sensor effects — on a
real camcorder these are generated electronically and burned in cleanly, so
they don't pick up lens blur or noise.

Nothing here is required for the reference look (those frames have no OSD); it
is an optional, off-by-default feature.
"""

from __future__ import annotations

import datetime as _dt
import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import HandycamSettings

_FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")
_MONO = os.path.join(_FONT_DIR, "DejaVuSansMono-Bold.ttf")
_SANS = os.path.join(_FONT_DIR, "DejaVuSans-Bold.ttf")


@lru_cache(maxsize=64)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        # Extremely defensive fallback if the bundled font is missing.
        return ImageFont.load_default(size=size)


def _text_with_shadow(draw, xy, text, font, fill, anchor="la",
                      shadow=(0, 0, 0), offset=2):
    """Camcorder OSD text always has a hard drop shadow for legibility."""
    x, y = xy
    draw.text((x + offset, y + offset), text, font=font, fill=shadow, anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def _format_timecode(total_seconds: float) -> str:
    total_seconds = max(0.0, total_seconds)
    h = int(total_seconds // 3600)
    m = int((total_seconds % 3600) // 60)
    sec = int(total_seconds % 60)
    return f"{h}:{m:02d}:{sec:02d}"


def _auto_datestamp(now: _dt.datetime) -> tuple:
    """Sony-style stamp: 'JUL 14 2026' and '10:30:45 PM'."""
    date_str = now.strftime("%b %d %Y").upper()
    time_str = now.strftime("%I:%M:%S %p").lstrip("0")
    return date_str, time_str


def draw_battery(draw, x, y, level, scale, color):
    """A little battery pictogram with a fill bar."""
    w = int(34 * scale)
    h = int(16 * scale)
    tip_w = max(2, int(3 * scale))
    tip_h = int(8 * scale)
    outline = color
    # body
    draw.rectangle([x, y, x + w, y + h], outline=outline, width=max(1, int(scale)))
    # tip
    draw.rectangle(
        [x + w, y + (h - tip_h) // 2, x + w + tip_w, y + (h + tip_h) // 2],
        fill=outline,
    )
    # fill
    pad = max(2, int(3 * scale))
    fill_w = int((w - 2 * pad) * max(0.0, min(1.0, level)))
    if fill_w > 0:
        fill_col = outline if level > 0.25 else (255, 90, 60)
        draw.rectangle([x + pad, y + pad, x + pad + fill_w, y + h - pad], fill=fill_col)


def draw_osd(frame_u8: np.ndarray, s: HandycamSettings,
             frame_index: int = 0, fps: float = 30.0,
             base_time: _dt.datetime | None = None) -> np.ndarray:
    """Return a copy of ``frame_u8`` with the OSD graphics burned in."""
    if not s.osd_enabled:
        return frame_u8

    img = Image.fromarray(frame_u8, mode="RGB")
    draw = ImageDraw.Draw(img)
    w, h = img.size
    scale = h / 480.0  # graphics are authored for a 480-line frame

    color = tuple(int(c) for c in s.osd_color)
    big = _font(_SANS, int(26 * scale))
    small = _font(_MONO, int(22 * scale))
    stamp = _font(_MONO, int(24 * scale))

    margin = int(24 * scale)
    seconds = frame_index / max(1e-6, fps)

    # ---- top-left: REC / STBY indicator -------------------------------- #
    if s.osd_show_rec:
        blink_on = (int(seconds * 2) % 2) == 0  # ~2 Hz blink
        y = margin
        dot_r = int(9 * scale)
        cx = margin + dot_r
        cy = y + int(13 * scale)
        if s.osd_recording:
            if blink_on:
                draw.ellipse(
                    [cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r],
                    fill=(230, 30, 30),
                )
            _text_with_shadow(draw, (cx + dot_r + int(8 * scale), y), "REC",
                              big, color, anchor="la", offset=int(2 * scale))
        else:
            _text_with_shadow(draw, (margin, y), "STBY",
                              big, color, anchor="la", offset=int(2 * scale))

    # ---- top-right: battery + record-mode tag -------------------------- #
    right_x = w - margin
    ty = margin
    if s.osd_show_mode:
        _text_with_shadow(draw, (right_x, ty), s.record_mode, big, color,
                          anchor="ra", offset=int(2 * scale))
        ty += int(34 * scale)
    if s.osd_show_battery:
        bw = int(34 * scale) + int(3 * scale)
        draw_battery(draw, right_x - bw, ty, s.osd_battery_level, scale, color)

    # ---- top-center: timecode counter ---------------------------------- #
    if s.osd_show_timecode:
        tc = _format_timecode(s.osd_timecode_start + seconds)
        _text_with_shadow(draw, (w // 2, margin), tc, small, color,
                          anchor="ma", offset=int(2 * scale))

    # ---- date / time stamp -------------------------------------------- #
    if s.osd_show_datestamp:
        base_time = base_time or _dt.datetime.now()
        stamp_time = base_time + _dt.timedelta(seconds=seconds)
        if s.osd_date_text:
            date_str = s.osd_date_text
        else:
            date_str, auto_time = _auto_datestamp(stamp_time)
        if s.osd_time_text:
            time_str = s.osd_time_text
        elif not s.osd_date_text:
            time_str = auto_time
        else:
            _, time_str = _auto_datestamp(stamp_time)

        corner = s.osd_datestamp_corner
        pad = int(20 * scale)
        line_h = int(28 * scale)
        if corner in ("br", "bl"):
            y_time = h - pad - line_h
            y_date = y_time - line_h
        else:
            y_date = pad
            y_time = y_date + line_h
        if corner in ("br", "tr"):
            x = w - pad
            anchor = "ra"
        else:
            x = pad
            anchor = "la"
        _text_with_shadow(draw, (x, y_date), date_str, stamp, color,
                          anchor=anchor, offset=int(2 * scale))
        _text_with_shadow(draw, (x, y_time), time_str, stamp, color,
                          anchor=anchor, offset=int(2 * scale))

    return np.asarray(img)
