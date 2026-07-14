"""
Named looks for the Handycam converter.

Each preset is just a set of overrides applied on top of the
:class:`HandycamSettings` defaults.  "Disc SP (Daylight)" is tuned to match the
reference frames in ``img_refs/``; the others exaggerate or soften specific
traits of the camera.
"""

from __future__ import annotations

from typing import Dict

from .config import HandycamSettings


def _make(name: str, **overrides) -> HandycamSettings:
    s = HandycamSettings(preset_name=name)
    for k, v in overrides.items():
        setattr(s, k, v)
    return s


# Order here is the order shown in the UI dropdown.
_PRESET_LIST = [
    # The default, reference-matched look: soft, warm-ish, milky blacks,
    # moderate chroma noise, gentle bloom — as in the sample frames.
    _make(
        "Disc SP (Daylight)",
        record_mode="SP",
        resolution_loss=0.45, softness=0.40, sharpen=0.55,
        chroma_aberration=0.35, bloom=0.45, vignette=0.35,
        warmth=0.18, tint=0.06, saturation=0.92, contrast=0.90,
        black_lift=0.055, shadow_tint=0.55, highlight_tint=0.20,
        luma_noise=0.20, chroma_noise=0.45, lowlight_gain=0.70,
    ),

    # The money shot from the references: a dim room absolutely crawling with
    # colored CCD noise, heavy bloom on the few light sources, lifted blacks.
    _make(
        "Disc LP (Low Light)",
        record_mode="LP",
        resolution_loss=0.55, softness=0.55, sharpen=0.45,
        chroma_aberration=0.45, bloom=0.65, vignette=0.5,
        warmth=0.10, tint=0.12, saturation=0.85, contrast=0.82,
        brightness=0.05, black_lift=0.09, shadow_tint=0.75,
        luma_noise=0.35, chroma_noise=0.85, lowlight_gain=0.95,
    ),

    # HQ mode: cleaner, sharper, closer to how these cameras looked outdoors in
    # good light.  Still unmistakably SD and over-sharpened.
    _make(
        "Disc HQ (Clean)",
        record_mode="HQ",
        resolution_loss=0.30, softness=0.28, sharpen=0.65,
        chroma_aberration=0.22, bloom=0.30, vignette=0.22,
        warmth=0.12, tint=0.03, saturation=1.0, contrast=0.96,
        black_lift=0.03, shadow_tint=0.35, highlight_tint=0.15,
        luma_noise=0.12, chroma_noise=0.22, lowlight_gain=0.5,
    ),

    # NightShot: the green-tinted infrared mode.  Desaturated toward green,
    # very noisy, glowing highlights.
    _make(
        "NightShot (IR Green)",
        record_mode="LP",
        resolution_loss=0.5, softness=0.5, sharpen=0.4,
        chroma_aberration=0.3, bloom=0.7, vignette=0.6,
        warmth=-0.35, tint=-0.6, saturation=0.35, contrast=0.85,
        brightness=0.06, black_lift=0.08,
        shadow_tint=0.6, shadow_tint_color=(70, 150, 70),
        highlight_tint=0.4, highlight_tint_color=(150, 255, 150),
        luma_noise=0.4, chroma_noise=0.7, lowlight_gain=0.9,
    ),

    # A well-worn / aged disc: everything pushed — softer, more artifacts,
    # stronger vignette and shadow cast.
    _make(
        "Worn Disc",
        record_mode="LP",
        resolution_loss=0.65, softness=0.6, sharpen=0.5,
        chroma_aberration=0.6, bloom=0.55, vignette=0.55,
        warmth=0.25, tint=0.15, saturation=0.8, contrast=0.85,
        black_lift=0.08, shadow_tint=0.7, highlight_tint=0.25,
        luma_noise=0.3, chroma_noise=0.6, lowlight_gain=0.85,
    ),

    # A near-neutral base for people who want to dial their own look from
    # scratch.  Effects are present but subtle.
    _make(
        "Custom (Neutral base)",
        record_mode="SP",
        resolution_loss=0.2, softness=0.2, sharpen=0.3,
        chroma_aberration=0.15, bloom=0.2, vignette=0.15,
        warmth=0.05, tint=0.0, saturation=0.98, contrast=0.98,
        black_lift=0.02, shadow_tint=0.25, highlight_tint=0.1,
        luma_noise=0.1, chroma_noise=0.15, lowlight_gain=0.4,
    ),
]

PRESETS: Dict[str, HandycamSettings] = {p.preset_name: p for p in _PRESET_LIST}

# The out-of-the-box look.
DEFAULT_PRESET = "Disc SP (Daylight)"


def preset_names() -> list:
    return list(PRESETS.keys())


def get_preset(name: str) -> HandycamSettings:
    """Return a *copy* of the named preset (defaults to the reference look)."""
    src = PRESETS.get(name, PRESETS[DEFAULT_PRESET])
    return src.copy()
