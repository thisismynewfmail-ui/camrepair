"""
Sony Disc Handycam (2003) video look — parody effects engine.

This package turns an ordinary input video into something that looks like it
was shot on an early-2000s Sony DVD Handycam (DCR-DVD series): soft SD footage,
CCD low-light chroma noise, in-camera over-sharpening halos, bloom, a magenta
shadow cast, MPEG-2 disc-compression artifacts, and an optional on-screen
display (REC dot, timecode, battery, date stamp).

Public entry points:
    from handycam import HandycamSettings, PRESETS
    from handycam.processor import process_video, render_preview_frame
"""

from .config import HandycamSettings
from .presets import PRESETS, get_preset, preset_names

__all__ = [
    "HandycamSettings",
    "PRESETS",
    "get_preset",
    "preset_names",
    "__version__",
]

__version__ = "1.0.0"
