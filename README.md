# Handycam Studio

Turn any modern video into footage that looks like it was shot on an early‑2000s
**Sony DVD "Disc" Handycam** (the DCR‑DVD series that recorded MPEG‑2 to little
8 cm discs). Soft standard‑definition picture, CCD low‑light chroma noise,
in‑camera over‑sharpening halos, highlight bloom, a magenta shadow cast,
disc‑compression blocking and an optional on‑screen display (the blinking
`● REC`, timecode, battery gauge and date stamp).

The default look is tuned to match real capture frames from these cameras.

<p align="center"><em>Desktop app (live preview) &nbsp;•&nbsp; command‑line tool &nbsp;•&nbsp; six built‑in looks</em></p>

---

## What it does

The converter runs each frame through a pipeline that mimics the camera's real
signal path, then encodes the result at a period‑appropriate bitrate:

| Stage | Effect | Why it looks like a Handycam |
|-------|--------|------------------------------|
| Geometry | Resample to 720×480 (NTSC DVD), 4:3 pillarbox | SD disc format |
| Lens | Chromatic aberration, resolution loss, gaussian softness | Cheap consumer zoom lens |
| Color | Warm white balance, lifted "milky" blacks, magenta shadow tint, reduced dynamic range | CCD color science + tape/disc grade |
| Detail | Unsharp‑mask **halos** | Sony's aggressive in‑camera edge enhancement |
| Bloom | Highlights glow and bleed | Small sensor blooming |
| Noise | Luma grain + **chroma speckle that ramps up in the shadows**, split into fixed‑pattern + temporal so it doesn't strobe | The signature low‑light "gain‑up" CCD noise |
| Vignette | Corner darkening | Lens falloff |
| Interlace *(optional, off)* | Motion‑adaptive field combing — only moving areas comb | Interlaced 480i recording |
| Encode | MPEG‑2 (or H.264) at HQ/SP/LP bitrates | DVD‑disc compression blocking |
| OSD | `● REC`, timecode, battery, `SP`/`LP` tag, date stamp | The viewfinder character generator |

## Install

```bash
pip install -r requirements.txt      # numpy, opencv, Pillow, imageio-ffmpeg
# For the GUI you also need Tkinter (bundled with most Python installs):
#   Debian/Ubuntu:  sudo apt install python3-tk
```

No separate ffmpeg install is required — `imageio-ffmpeg` ships a bundled binary.
A system `ffmpeg` on your `PATH` is used automatically if present.

You can also install it as a package (adds `handycam` and `handycam-studio` commands):

```bash
pip install .
```

## Use it — desktop app

```bash
python handycam_app.py
```

* **Open a video**, then drag any slider — the viewfinder preview updates live.
* Scrub to any point in the clip; hold **B** (or tick *Show original*) to A/B
  against the untouched source.
* Pick a **preset**, fine‑tune with the **Lens / Color / Noise / Format / OSD /
  Audio** tabs, then **Export**. Save/​load your own looks as JSON from the
  *File* menu.

## Use it — command line

```bash
# Simplest — default reference look, writes input_handycam.mp4
python -m handycam input.mp4

# Pick a look and an output path
python -m handycam clip.mov -o old.mp4 --preset "Disc LP (Low Light)"

# Authentic DVD‑Handycam MPEG‑2 with a burned‑in date stamp
python -m handycam clip.mov --codec mpeg2 --osd --date "AUG 12 2003"

# Long‑play disc mode, extra vignette, built‑in‑mic audio
python -m handycam clip.mov --mode LP --vignette 0.6 --camcorder-mic

# Save a single processed still to compare looks quickly
python -m handycam clip.mov --preview still.png --preview-time 4.0

# List presets / see all options
python -m handycam --list-presets
python -m handycam --help
```

Any effect can be overridden on the command line (`--softness`, `--sharpen`,
`--chroma-noise`, `--warmth`, …); run `--help` for the full list. Settings can be
saved/loaded with `--save-config look.json` / `--config look.json`.

## Presets

| Preset | Character |
|--------|-----------|
| **Disc SP (Daylight)** *(default)* | Reference‑matched: soft, warm, moderate noise |
| **Disc LP (Low Light)** | Dim room crawling with colored CCD noise, heavy bloom |
| **Disc HQ (Clean)** | Cleaner, sharper — good light, still unmistakably SD |
| **NightShot (IR Green)** | The green infrared night mode |
| **Worn Disc** | Everything pushed: softer, more artifacts, stronger cast |
| **Custom (Neutral base)** | Subtle starting point to build your own look |

## Project layout

```
handycam_app.py         # double‑click launcher for the desktop app
handycam/
  config.py             # HandycamSettings — every tunable parameter
  presets.py            # the six built‑in looks
  effects.py            # per‑frame effect engine (numpy / OpenCV)
  osd.py                # Sony‑style on‑screen display overlay
  ffmpeg_io.py          # ffmpeg discovery, probing, frame reader/writer
  processor.py          # ties it together (process_video / preview)
  cli.py                # command‑line interface
  gui.py                # Tkinter desktop app
  theme.py              # GUI theme
  assets/fonts/         # bundled DejaVu fonts for the OSD
tests/                  # pipeline smoke tests
```

## Notes

* Output is 720×480 by default; PAL (720×576), VGA and a low‑res LP mode are
  also selectable.
* MPEG‑2 output (`.mpg`) is the most authentic (real disc blocking); H.264
  `.mp4` is more compatible and still carries the look from the effects.
  Output is always a **progressive** stream so it plays back clean everywhere.
* **Interlacing is off by default** to match the clean reference frames. When
  enabled it's motion‑adaptive (only moving areas comb) — no full‑frame
  ghosting. If the shadow grain ever "boils" too much, raise **Temporal
  stability** on the Noise tab (`--noise-stability` on the CLI).
* This is a **parody / homage** for creative use. It is not affiliated with,
  endorsed by, or connected to Sony. "Handycam" is a trademark of its owner.
