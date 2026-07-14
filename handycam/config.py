"""
Configuration model for the Handycam look.

Every knob the effect engine and encoder respond to lives on
:class:`HandycamSettings`.  The dataclass is JSON-serializable so presets can be
saved/loaded and passed between the CLI and the GUI unchanged.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from typing import Tuple


# --------------------------------------------------------------------------- #
#  Recording-mode -> bitrate table (mirrors the real DVD Handycam disc modes)  #
# --------------------------------------------------------------------------- #
# The 2003 DCR-DVD Handycams recorded MPEG-2 to 8 cm discs in three modes.
# Lower bitrate == more visible blocking / mosquito noise, which is a big part
# of the "disc Handycam" character.  Values are in bits/second.
RECORD_MODE_BITRATES = {
    "HQ": 9_000_000,   # High Quality  (~9 Mbps)
    "SP": 6_000_000,   # Standard Play (~6 Mbps)
    "LP": 3_000_000,   # Long Play     (~3 Mbps, most artifacts)
}


@dataclass
class HandycamSettings:
    """All tunable parameters for the Handycam conversion.

    Values are deliberately normalized (mostly 0..1 or intuitive units) so the
    same object drives both the GUI sliders and the CLI flags.
    """

    # ---- Preset bookkeeping ------------------------------------------------ #
    preset_name: str = "Custom"

    # ---- Format / tape geometry ------------------------------------------- #
    # Target frame size the footage is resampled to.  720x480 == NTSC DVD.
    out_width: int = 720
    out_height: int = 480
    # How non-4:3 sources are fit into the frame.
    #   "pillarbox" : keep aspect, add black bars (authentic)
    #   "crop"      : fill the frame, crop overflow
    #   "stretch"   : distort to fill (the classic "everyone looks wide" look)
    aspect_mode: str = "pillarbox"
    force_43: bool = True          # constrain the picture area to 4:3
    # Interlacing is OFF by default: the reference frames are clean/progressive,
    # and full-frame field weaving causes heavy comb ghosting on motion. When
    # enabled it is now motion-adaptive and gentle (see interlace_strength).
    interlace: bool = False        # simulate interlaced field combing on motion
    interlace_strength: float = 0.5  # 0..1, only affects moving areas
    # Container/codec of the export.
    #   "mpeg2" : authentic DVD-Handycam .mpg (MPEG-2)
    #   "h264"  : modern .mp4 (still gets the look from the effects)
    codec: str = "h264"
    record_mode: str = "SP"        # HQ / SP / LP  -> bitrate (see table above)
    target_fps: float = 0.0        # 0 == keep source fps

    # ---- Lens / detail ----------------------------------------------------- #
    resolution_loss: float = 0.45  # downscale->upscale softening (0..1)
    softness: float = 0.40         # gaussian lens blur (0..1)
    sharpen: float = 0.55          # in-camera edge-enhancement halos (0..1)
    chroma_aberration: float = 0.35  # radial R/B channel split (0..1)
    bloom: float = 0.45            # highlight glow/bleed (0..1)
    vignette: float = 0.35         # corner darkening (0..1)

    # ---- Color grade ------------------------------------------------------- #
    warmth: float = 0.18           # white balance, -1 cool .. +1 warm
    tint: float = 0.06             # -1 green .. +1 magenta
    saturation: float = 0.92       # 0 grey .. 1 unchanged .. 2 vivid
    contrast: float = 0.90         # 1 == unchanged
    brightness: float = 0.02       # additive exposure, -1..1
    gamma: float = 1.02            # >1 darkens mids slightly
    black_lift: float = 0.055      # raise the floor (hazy milky blacks)
    shadow_tint: float = 0.55      # amount of colored cast in shadows (0..1)
    shadow_tint_color: Tuple[int, int, int] = (150, 90, 170)   # magenta/violet
    highlight_tint: float = 0.20   # warm cast pushed into highlights (0..1)
    highlight_tint_color: Tuple[int, int, int] = (255, 226, 190)  # warm white

    # ---- Sensor noise (the signature low-light CCD look) ------------------- #
    luma_noise: float = 0.20       # monochrome grain (0..1)
    chroma_noise: float = 0.45     # colored speckle, strongest in shadow (0..1)
    lowlight_gain: float = 0.70    # how hard noise ramps up in dark areas (0..1)
    # Fraction of the grain that is fixed-pattern (identical every frame) vs
    # temporal (regenerated each frame). Real CCDs have both; a higher value
    # keeps the grainy texture while greatly reducing frame-to-frame flicker.
    noise_stability: float = 0.6   # 0 = boils every frame, 1 = frozen grain
    noise_seed: int = 1729         # deterministic base seed; animated per frame

    # ---- On-screen display (character generator) --------------------------- #
    osd_enabled: bool = False
    osd_show_rec: bool = True          # blinking red ● REC / STBY
    osd_recording: bool = True         # True == REC, False == STBY
    osd_show_timecode: bool = True     # H:MM:SS counter
    osd_timecode_start: float = 0.0    # seconds at frame 0
    osd_show_battery: bool = True
    osd_battery_level: float = 0.8     # 0..1
    osd_show_mode: bool = True         # show "SP"/"LP"/"HQ" tag
    osd_show_datestamp: bool = True
    osd_date_text: str = ""            # "" == auto (today, Sony format)
    osd_time_text: str = ""            # "" == auto/derived
    osd_datestamp_corner: str = "br"   # tl / tr / bl / br
    osd_color: Tuple[int, int, int] = (255, 255, 255)

    # ---- Audio ------------------------------------------------------------- #
    process_audio: bool = True         # keep source audio in the export
    camcorder_mic: bool = False        # band-limit + hiss "built-in mic" sound

    # ----------------------------------------------------------------------- #
    #  Derived helpers                                                        #
    # ----------------------------------------------------------------------- #
    @property
    def bitrate(self) -> int:
        return RECORD_MODE_BITRATES.get(self.record_mode, RECORD_MODE_BITRATES["SP"])

    @property
    def out_size(self) -> Tuple[int, int]:
        return (int(self.out_width), int(self.out_height))

    # ----------------------------------------------------------------------- #
    #  (De)serialization                                                      #
    # ----------------------------------------------------------------------- #
    def to_dict(self) -> dict:
        d = asdict(self)
        # tuples -> lists survive JSON round-trips; normalize on load.
        return d

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def _valid_keys(cls):
        return {f.name for f in fields(cls)}

    @classmethod
    def from_dict(cls, data: dict) -> "HandycamSettings":
        valid = cls._valid_keys()
        clean = {}
        for k, v in data.items():
            if k not in valid:
                continue
            # JSON turns tuples into lists; restore tuples for color fields.
            if k.endswith("_color") and isinstance(v, list):
                v = tuple(int(x) for x in v)
            clean[k] = v
        return cls(**clean)

    @classmethod
    def from_json(cls, text: str) -> "HandycamSettings":
        return cls.from_dict(json.loads(text))

    def copy(self) -> "HandycamSettings":
        return HandycamSettings.from_dict(self.to_dict())
