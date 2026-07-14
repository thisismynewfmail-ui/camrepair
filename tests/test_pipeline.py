"""
Smoke tests for the Handycam pipeline.

These don't assert on the *look* (that's subjective) — they verify the pipeline
runs, keeps frame geometry correct, is deterministic, actually changes the
image, and that settings round‑trip through JSON. Run with:

    python -m pytest tests/            # if pytest is installed
    python tests/test_pipeline.py      # plain-python fallback runner
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from handycam import HandycamSettings, presets
from handycam.config import RECORD_MODE_BITRATES
from handycam.effects import process_frame, fit_frame, to_float, to_uint8
from handycam.processor import render_preview_frame
from handycam import osd


def _sample_frame(h=360, w=640):
    rng = np.random.default_rng(0)
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = (40, 60, 90)
    img[h // 2:, : w // 2] = (12, 14, 18)        # dark quadrant
    img[: h // 3, 2 * w // 3:] = (250, 250, 245)  # bright quadrant
    img[h // 3:2 * h // 3, w // 3:2 * w // 3] = (200, 160, 140)  # skin patch
    return img


def test_output_geometry():
    s = presets.get_preset("Disc SP (Daylight)")
    out = process_frame(_sample_frame(), s)
    assert out.shape == (s.out_height, s.out_width, 3)
    assert out.dtype == np.uint8


def test_all_presets_run():
    frame = _sample_frame()
    for name in presets.preset_names():
        s = presets.get_preset(name)
        out = render_preview_frame(frame, s, frame_index=3)
        assert out.shape == (s.out_height, s.out_width, 3)


def test_effects_actually_change_image():
    s = presets.get_preset("Disc LP (Low Light)")
    frame = _sample_frame()
    fitted = to_uint8(fit_frame(to_float(frame), s))
    out = process_frame(frame, s, frame_index=1)
    assert out.shape == fitted.shape
    # The processed frame must differ meaningfully from a plain resize.
    assert np.mean(np.abs(out.astype(int) - fitted.astype(int))) > 3.0


def test_noise_is_deterministic():
    s = presets.get_preset("Disc LP (Low Light)")
    frame = _sample_frame()
    a = process_frame(frame, s, frame_index=7)
    b = process_frame(frame, s, frame_index=7)
    assert np.array_equal(a, b), "same frame index must give identical noise"
    c = process_frame(frame, s, frame_index=8)
    assert not np.array_equal(a, c), "different frame index must animate noise"


def test_shadows_get_more_noise_than_highlights():
    # "stretch" so the flat field fills the whole frame — otherwise pillarbox
    # bars would (correctly) fill with high-gain shadow noise and skew the stats.
    s = HandycamSettings(luma_noise=0.0, chroma_noise=1.0, lowlight_gain=1.0,
                         softness=0.0, resolution_loss=0.0, bloom=0.0,
                         vignette=0.0, sharpen=0.0, chroma_aberration=0.0,
                         shadow_tint=0.0, highlight_tint=0.0, contrast=1.0,
                         aspect_mode="stretch")
    # flat dark vs flat bright fields
    dark = np.full((200, 200, 3), 20, np.uint8)
    bright = np.full((200, 200, 3), 230, np.uint8)
    dn = process_frame(dark, s, frame_index=1).astype(float)
    bn = process_frame(bright, s, frame_index=1).astype(float)
    dark_var = dn.reshape(-1, 3).std(axis=0).mean()
    bright_var = bn.reshape(-1, 3).std(axis=0).mean()
    assert dark_var > bright_var * 1.5, (dark_var, bright_var)


def test_settings_json_roundtrip():
    s = presets.get_preset("NightShot (IR Green)")
    s.osd_enabled = True
    s.osd_date_text = "AUG 12 2003"
    s2 = HandycamSettings.from_json(s.to_json())
    assert s2.shadow_tint_color == s.shadow_tint_color  # tuple restored
    assert isinstance(s2.shadow_tint_color, tuple)
    assert s2.osd_date_text == "AUG 12 2003"
    assert s2.record_mode == s.record_mode
    assert s2.bitrate == RECORD_MODE_BITRATES[s.record_mode]


def test_osd_draws_and_preserves_shape():
    s = presets.get_preset("Disc SP (Daylight)")
    s.osd_enabled = True
    base = _sample_frame(480, 720)
    with_osd = osd.draw_osd(base.copy(), s, frame_index=15, fps=30.0)
    assert with_osd.shape == base.shape
    assert not np.array_equal(with_osd, base)  # something was drawn


def test_aspect_modes():
    frame = _sample_frame(720, 1280)  # 16:9 source
    for mode in ("pillarbox", "crop", "stretch"):
        s = presets.get_preset("Disc SP (Daylight)")
        s.aspect_mode = mode
        out = process_frame(frame, s)
        assert out.shape == (s.out_height, s.out_width, 3)


def test_interlace_off_by_default():
    # The reference frames are clean/progressive — the default must not comb.
    s = presets.get_preset("Disc SP (Daylight)")
    assert s.interlace is False


def test_interlace_is_motion_adaptive():
    """Static regions must NOT comb; only moving regions pick up field weave."""
    from handycam.effects import apply_interlace
    rng = np.random.default_rng(0)
    img = rng.random((80, 80, 3)).astype(np.float32)
    prev = img.copy()
    prev[:, 40:, :] = rng.random((80, 40, 3)).astype(np.float32)  # motion on right
    s = HandycamSettings(interlace=True, interlace_strength=0.8)
    out = apply_interlace(img, prev, s)
    static_change = np.abs(out[:, :40] - img[:, :40]).mean()
    motion_change = np.abs(out[:, 40:] - img[:, 40:]).mean()
    assert static_change < 1e-4, "static area must stay clean (no ghosting)"
    assert motion_change > static_change * 10, "moving area should comb"


def test_noise_stability_reduces_flicker():
    """Higher noise_stability => less frame-to-frame change (less flicker)."""
    frame = _sample_frame()

    def temporal_change(stability):
        s = presets.get_preset("Disc LP (Low Light)")
        s.noise_stability = stability
        a = process_frame(frame, s, frame_index=10).astype(int)
        b = process_frame(frame, s, frame_index=11).astype(int)
        return np.mean(np.abs(a - b))

    boiling = temporal_change(0.0)
    stable = temporal_change(0.9)
    assert stable < boiling * 0.5, (boiling, stable)


def test_output_is_progressive():
    """The encoder must not request an interlaced stream (causes playback flicker)."""
    from handycam.ffmpeg_io import build_encode_command
    for codec in ("h264", "mpeg2"):
        cmd = build_encode_command("out.mp4", "ffmpeg", 720, 480, 29.97, codec,
                                   6_000_000, source_for_audio="in.mp4")
        joined = " ".join(cmd)
        assert "ilme" not in joined and "ildct" not in joined
        assert "-tff" not in cmd and "-bff" not in cmd


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for fn in fns:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failures += 1
            print(f"  FAIL  {fn.__name__}: {e}")
    print(f"\n{len(fns) - failures}/{len(fns)} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if _run_all() else 0)
