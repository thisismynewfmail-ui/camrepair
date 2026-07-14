"""
Per-frame effect engine.

Every function here takes and returns an ``(H, W, 3)`` float32 RGB image in the
range ``[0, 1]`` (except the geometry helper which changes the size).  They are
composed by :func:`process_frame`, which is what the video processor and the
GUI preview both call.

The ordering of the pipeline is deliberate and roughly follows a real camera's
signal path: lens (aberration, softness) -> sensor/color (grade) -> in-camera
detail enhancement -> bloom -> sensor noise/gain -> vignette -> field combing.
"""

from __future__ import annotations

import cv2
import numpy as np

from .config import HandycamSettings

# --------------------------------------------------------------------------- #
#  Small helpers                                                              #
# --------------------------------------------------------------------------- #

def _clip01(x: np.ndarray) -> np.ndarray:
    return np.clip(x, 0.0, 1.0)


def to_float(img_u8: np.ndarray) -> np.ndarray:
    """uint8 RGB -> float32 RGB in [0,1]."""
    return img_u8.astype(np.float32) / 255.0


def to_uint8(img_f: np.ndarray) -> np.ndarray:
    """float32 RGB in [0,1] -> uint8 RGB."""
    return (_clip01(img_f) * 255.0 + 0.5).astype(np.uint8)


def luminance(img: np.ndarray) -> np.ndarray:
    """Rec.601-ish luma, shape (H, W)."""
    return (0.299 * img[..., 0] + 0.587 * img[..., 1] + 0.114 * img[..., 2])


# --------------------------------------------------------------------------- #
#  Geometry: fit the source into the tape frame                              #
# --------------------------------------------------------------------------- #

def fit_frame(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """Resample an arbitrary frame into the target tape geometry.

    Handles pillarbox / crop / stretch and the optional 4:3 constraint.  The
    returned frame is always exactly ``(out_height, out_width, 3)``.
    """
    out_w, out_h = s.out_size
    src_h, src_w = img.shape[:2]

    # The picture area we actually fill (4:3 inside the frame if forced).
    if s.force_43:
        target_ar = 4.0 / 3.0
    else:
        target_ar = out_w / out_h

    frame_ar = out_w / out_h
    src_ar = src_w / src_h

    canvas = np.zeros((out_h, out_w, 3), dtype=img.dtype)

    if s.aspect_mode == "stretch":
        return cv2.resize(img, (out_w, out_h), interpolation=cv2.INTER_AREA)

    if s.aspect_mode == "crop":
        # Scale so the source covers the whole frame, then center-crop.
        scale = max(out_w / src_w, out_h / src_h)
        rw, rh = int(round(src_w * scale)), int(round(src_h * scale))
        resized = cv2.resize(img, (rw, rh), interpolation=cv2.INTER_AREA)
        x0 = (rw - out_w) // 2
        y0 = (rh - out_h) // 2
        return resized[y0:y0 + out_h, x0:x0 + out_w]

    # Default: pillarbox/letterbox — fit the whole source inside the picture
    # area, keeping aspect, centered, on a black canvas.
    pic_w, pic_h = out_w, out_h
    if s.force_43 and abs(frame_ar - target_ar) > 1e-3:
        # Constrain the drawable region to 4:3 within the frame.
        if frame_ar > target_ar:
            pic_w = int(round(out_h * target_ar))
        else:
            pic_h = int(round(out_w / target_ar))

    scale = min(pic_w / src_w, pic_h / src_h)
    rw, rh = max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))
    resized = cv2.resize(img, (rw, rh), interpolation=cv2.INTER_AREA)
    x0 = (out_w - rw) // 2
    y0 = (out_h - rh) // 2
    canvas[y0:y0 + rh, x0:x0 + rw] = resized
    return canvas


# --------------------------------------------------------------------------- #
#  Lens: resolution loss + softness                                          #
# --------------------------------------------------------------------------- #

def apply_resolution_loss(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """Throw away real detail by downscaling then scaling back up.

    This mimics the limited true resolution of the CCD + tape/disc chain: even
    at '720x480' the footage was never that sharp.
    """
    amt = float(s.resolution_loss)
    if amt <= 0.01:
        return img
    h, w = img.shape[:2]
    # Scale factor between ~1.0 (no loss) and ~0.4 (very soft).
    f = 1.0 - 0.62 * amt
    dw, dh = max(2, int(w * f)), max(2, int(h * f))
    small = cv2.resize(img, (dw, dh), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


def apply_softness(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """Gentle gaussian defocus from the cheap zoom lens."""
    amt = float(s.softness)
    if amt <= 0.01:
        return img
    sigma = 0.4 + 2.2 * amt
    return cv2.GaussianBlur(img, (0, 0), sigmaX=sigma, sigmaY=sigma)


# --------------------------------------------------------------------------- #
#  Lens: chromatic aberration                                                #
# --------------------------------------------------------------------------- #

def apply_chromatic_aberration(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """Radially split the R and B channels, strongest toward the corners."""
    amt = float(s.chroma_aberration)
    if amt <= 0.01:
        return img
    h, w = img.shape[:2]
    # Per-channel scale factors — red slightly enlarged, blue shrunk.
    max_shift = 0.004 + 0.012 * amt
    out = img.copy()
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    xs = np.arange(w, dtype=np.float32)
    ys = np.arange(h, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys)
    dx = gx - cx
    dy = gy - cy
    for ch, sign in ((0, +1.0), (2, -1.0)):  # R out, B in
        scale = 1.0 + sign * max_shift
        map_x = (cx + dx * scale).astype(np.float32)
        map_y = (cy + dy * scale).astype(np.float32)
        out[..., ch] = cv2.remap(
            img[..., ch], map_x, map_y,
            interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT,
        )
    return out


# --------------------------------------------------------------------------- #
#  Color grade                                                               #
# --------------------------------------------------------------------------- #

def apply_color_grade(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """White balance, exposure, contrast, gamma, saturation, split-tone.

    This is where the footage picks up its warm mids, milky lifted blacks and
    magenta/violet shadow cast.
    """
    x = img

    # --- white balance (warmth) + green/magenta tint --------------------- #
    warm = float(s.warmth)
    tint = float(s.tint)
    wb = np.array([
        1.0 + 0.28 * warm,                    # R
        1.0 + 0.10 * tint - 0.02 * warm,      # G (magenta tint lowers green)
        1.0 - 0.28 * warm + 0.12 * tint,      # B
    ], dtype=np.float32)
    # A magenta tint means *more* R/B and *less* G:
    wb[1] = 1.0 - 0.12 * tint
    x = x * wb

    # --- exposure / brightness ------------------------------------------ #
    x = x + float(s.brightness)

    # --- gamma ----------------------------------------------------------- #
    g = float(s.gamma)
    if abs(g - 1.0) > 1e-3:
        x = np.power(_clip01(x), g)

    # --- contrast (pivot around mid-grey) ------------------------------- #
    c = float(s.contrast)
    if abs(c - 1.0) > 1e-3:
        x = (x - 0.5) * c + 0.5

    # --- black lift (hazy floor) ---------------------------------------- #
    lift = float(s.black_lift)
    if lift > 1e-3:
        x = x * (1.0 - lift) + lift

    x = _clip01(x)

    # --- saturation ------------------------------------------------------ #
    sat = float(s.saturation)
    if abs(sat - 1.0) > 1e-3:
        luma = luminance(x)[..., None]
        x = _clip01(luma + (x - luma) * sat)

    # --- split-tone: color the shadows and (subtly) the highlights ------- #
    luma = luminance(x)
    if float(s.shadow_tint) > 1e-3:
        stc = np.array(s.shadow_tint_color, dtype=np.float32) / 255.0
        # weight peaks in the darkest areas, falls off toward mid-grey.
        w_sh = np.clip(1.0 - luma / 0.5, 0.0, 1.0) ** 1.5
        w_sh = (w_sh * float(s.shadow_tint) * 0.35)[..., None]
        # Multiply the shadows by the tint color so darks pick up the cast
        # without washing out — closer to how a colored black level behaves.
        tinted = x * (stc * 2.0)
        x = x * (1.0 - w_sh) + tinted * w_sh

    if float(s.highlight_tint) > 1e-3:
        htc = np.array(s.highlight_tint_color, dtype=np.float32) / 255.0
        w_hi = np.clip((luma - 0.6) / 0.4, 0.0, 1.0) ** 1.2
        w_hi = (w_hi * float(s.highlight_tint) * 0.4)[..., None]
        x = x * (1.0 - w_hi) + htc * w_hi

    return _clip01(x)


# --------------------------------------------------------------------------- #
#  In-camera detail enhancement (over-sharpening halos)                      #
# --------------------------------------------------------------------------- #

def apply_edge_enhancement(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """Sony's aggressive in-camera sharpening: unsharp mask with visible halos.

    A hallmark of consumer camcorders — hard edges get bright/dark ringing.
    """
    amt = float(s.sharpen)
    if amt <= 0.01:
        return img
    blur = cv2.GaussianBlur(img, (0, 0), sigmaX=1.1, sigmaY=1.1)
    high = img - blur
    out = img + high * (0.6 + 2.4 * amt)
    return _clip01(out)


# --------------------------------------------------------------------------- #
#  Bloom / highlight bleed                                                    #
# --------------------------------------------------------------------------- #

def apply_bloom(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    """Bright regions glow and bleed into their surroundings (screen blend)."""
    amt = float(s.bloom)
    if amt <= 0.01:
        return img
    luma = luminance(img)
    thresh = 0.62
    mask = np.clip((luma - thresh) / (1.0 - thresh), 0.0, 1.0)[..., None]
    highlights = img * mask
    h, w = img.shape[:2]
    sigma = max(2.0, 0.012 * (h + w) * (0.5 + amt))
    glow = cv2.GaussianBlur(highlights, (0, 0), sigmaX=sigma, sigmaY=sigma)
    glow = glow * (0.8 + 1.6 * amt)
    # Screen blend: 1 - (1-a)(1-b)
    out = 1.0 - (1.0 - img) * (1.0 - _clip01(glow))
    return _clip01(out)


# --------------------------------------------------------------------------- #
#  Sensor noise: luma grain + shadow-amplified chroma speckle                #
# --------------------------------------------------------------------------- #

def apply_noise(img: np.ndarray, s: HandycamSettings, frame_index: int = 0) -> np.ndarray:
    """Add CCD noise that ramps up hard in the shadows (the low-light gain look).

    ``frame_index`` animates the noise so it shimmers over time like real
    footage rather than being a static overlay.
    """
    luma_n = float(s.luma_noise)
    chroma_n = float(s.chroma_noise)
    if luma_n <= 0.01 and chroma_n <= 0.01:
        return img

    h, w = img.shape[:2]
    base_seed = int(s.noise_seed) & 0x7FFFFFFF
    # Two generators: one FIXED across all frames (fixed-pattern noise) and one
    # that changes every frame (temporal shot noise). Blending them keeps the
    # grain texture while limiting how much it flickers frame-to-frame.
    rng_fixed = np.random.default_rng(base_seed)
    rng_temp = np.random.default_rng((base_seed + frame_index * 2654435761) % (2**32))

    stab = float(np.clip(s.noise_stability, 0.0, 1.0))
    # Normalize so the per-frame spatial amount stays constant regardless of the
    # fixed/temporal mix (otherwise raising stability would also dim the grain).
    norm = float(np.sqrt(stab * stab + (1.0 - stab) ** 2)) or 1.0

    def _mixed(shape):
        nf = rng_fixed.standard_normal(shape).astype(np.float32)
        nt = rng_temp.standard_normal(shape).astype(np.float32)
        return (stab * nf + (1.0 - stab) * nt) / norm

    luma = luminance(img)
    # Gain map: dark pixels get much more noise; bright pixels stay clean.
    gain = 1.0 + float(s.lowlight_gain) * (np.clip(1.0 - luma / 0.6, 0.0, 1.0) ** 1.3) * 4.0
    gain = gain[..., None]

    out = img

    if luma_n > 0.01:
        n = _mixed((h, w, 1)) * (0.045 * luma_n) * gain
        out = out + n

    if chroma_n > 0.01:
        # Colored speckle: independent per-channel noise, slightly clumped so it
        # reads as blotches rather than fine grain (like real chroma noise).
        cn = _mixed((h, w, 3))
        # low-pass a touch to clump it
        cn = cv2.GaussianBlur(cn, (0, 0), sigmaX=0.7, sigmaY=0.7)
        cn = cn * (0.09 * chroma_n) * gain
        out = out + cn

    return _clip01(out)


# --------------------------------------------------------------------------- #
#  Vignette                                                                   #
# --------------------------------------------------------------------------- #

def _vignette_mask(h: int, w: int, amt: float) -> np.ndarray:
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    r = np.sqrt(xs ** 2 + ys ** 2) / np.sqrt(2.0)
    mask = 1.0 - amt * np.clip(r - 0.35, 0.0, 1.0) ** 2.0 * 1.6
    return np.clip(mask, 0.0, 1.0)[..., None]


def apply_vignette(img: np.ndarray, s: HandycamSettings) -> np.ndarray:
    amt = float(s.vignette)
    if amt <= 0.01:
        return img
    h, w = img.shape[:2]
    return _clip01(img * _vignette_mask(h, w, amt))


# --------------------------------------------------------------------------- #
#  Interlacing (field combing on motion)                                     #
# --------------------------------------------------------------------------- #

def apply_interlace(img: np.ndarray, prev: np.ndarray | None,
                    s: HandycamSettings) -> np.ndarray:
    """Motion-adaptive field combing.

    A naive weave (replace every odd line with the previous frame) combs the
    *entire* picture whenever the camera moves, which reads as heavy ghosting /
    "stacked frames".  Instead we only blend the previous field into the odd
    lines *where the image is actually moving*, and only partially — so static
    scenes stay clean (like the reference stills) while motion picks up subtle,
    realistic comb teeth on horizontal edges.
    """
    if not s.interlace or prev is None:
        return img
    strength = float(np.clip(s.interlace_strength, 0.0, 1.0))
    if strength <= 0.01:
        return img

    # Per-pixel motion between the two moments (0 static .. 1 lots of motion).
    motion = np.abs(img - prev).mean(axis=2)
    motion = np.clip((motion - 0.02) / 0.18, 0.0, 1.0)[..., None]

    out = img.copy()
    odd = slice(1, None, 2)
    w = motion[odd] * strength
    out[odd] = img[odd] * (1.0 - w) + prev[odd] * w
    return out


# --------------------------------------------------------------------------- #
#  Full pipeline                                                             #
# --------------------------------------------------------------------------- #

def process_frame(img_u8: np.ndarray, s: HandycamSettings,
                  frame_index: int = 0,
                  prev_graded_u8: np.ndarray | None = None) -> np.ndarray:
    """Run the whole per-frame pipeline.

    Parameters
    ----------
    img_u8 : uint8 RGB source frame (any size).
    s : settings.
    frame_index : used to animate noise and the OSD timecode.
    prev_graded_u8 : the previous *output* frame (uint8, already at tape size),
        used for interlace field weaving.  Pass ``None`` for stills/preview.

    Returns
    -------
    uint8 RGB frame at ``(out_height, out_width)``.  The OSD is drawn separately
    by the caller so it stays crisp (it is a character generator overlay, not
    part of the optical chain).
    """
    x = to_float(img_u8)
    x = fit_frame(x, s)
    x = apply_chromatic_aberration(x, s)
    x = apply_resolution_loss(x, s)
    x = apply_softness(x, s)
    x = apply_color_grade(x, s)
    x = apply_edge_enhancement(x, s)
    x = apply_bloom(x, s)
    x = apply_noise(x, s, frame_index=frame_index)
    x = apply_vignette(x, s)
    out = to_uint8(x)

    if s.interlace and prev_graded_u8 is not None:
        prev = to_float(prev_graded_u8)
        out = to_uint8(apply_interlace(to_float(out), prev, s))

    return out
