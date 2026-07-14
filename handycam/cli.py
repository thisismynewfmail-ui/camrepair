"""
Command-line interface for the Handycam converter.

Examples
--------
    # Simplest: convert with the default (reference-matched) look
    python -m handycam input.mp4

    # Pick a preset and an output path
    python -m handycam clip.mov -o old.mp4 --preset "Disc LP (Low Light)"

    # Authentic DVD-Handycam MPEG-2 with the date stamp burned in
    python -m handycam clip.mov --codec mpeg2 --osd --date "AUG 12 2003"

    # Save a single processed still to compare looks
    python -m handycam clip.mov --preview still.png --preview-time 4.0

    # List the built-in presets
    python -m handycam --list-presets
"""

from __future__ import annotations

import argparse
import sys
import time

from . import __version__
from .config import HandycamSettings
from .presets import DEFAULT_PRESET, get_preset, preset_names


def _add_effect_overrides(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("effect overrides (optional; override the preset)")
    # each maps 1:1 onto a HandycamSettings field
    g.add_argument("--softness", type=float, metavar="0..1")
    g.add_argument("--sharpen", type=float, metavar="0..1")
    g.add_argument("--resolution-loss", dest="resolution_loss", type=float, metavar="0..1")
    g.add_argument("--chroma-aberration", dest="chroma_aberration", type=float, metavar="0..1")
    g.add_argument("--bloom", type=float, metavar="0..1")
    g.add_argument("--vignette", type=float, metavar="0..1")
    g.add_argument("--warmth", type=float, metavar="-1..1")
    g.add_argument("--tint", type=float, metavar="-1..1")
    g.add_argument("--saturation", type=float, metavar="0..2")
    g.add_argument("--contrast", type=float, metavar="0..2")
    g.add_argument("--luma-noise", dest="luma_noise", type=float, metavar="0..1")
    g.add_argument("--chroma-noise", dest="chroma_noise", type=float, metavar="0..1")
    g.add_argument("--lowlight-gain", dest="lowlight_gain", type=float, metavar="0..1")
    g.add_argument("--noise-stability", dest="noise_stability", type=float,
                   metavar="0..1", help="higher = less frame-to-frame flicker")
    g.add_argument("--interlace-strength", dest="interlace_strength", type=float,
                   metavar="0..1")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="handycam",
        description="Give any video the look of a 2003 Sony DVD Handycam.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("input", nargs="?", help="input video file")
    p.add_argument("-o", "--output", help="output path (default: <input>_handycam.<ext>)")
    p.add_argument("--preset", default=DEFAULT_PRESET,
                   help=f"named look (default: {DEFAULT_PRESET!r})")
    p.add_argument("--list-presets", action="store_true", help="list presets and exit")
    p.add_argument("--version", action="version", version=f"handycam {__version__}")

    fmt = p.add_argument_group("format")
    fmt.add_argument("--codec", choices=["h264", "mpeg2"],
                     help="h264 .mp4 (default) or authentic mpeg2 .mpg")
    fmt.add_argument("--mode", choices=["HQ", "SP", "LP"], dest="record_mode",
                     help="disc recording mode / quality (bitrate)")
    fmt.add_argument("--size", metavar="WxH", help="output size, e.g. 720x480")
    fmt.add_argument("--aspect", choices=["pillarbox", "crop", "stretch"],
                     dest="aspect_mode", help="how to fit non-4:3 sources")
    fmt.add_argument("--interlace", action="store_true",
                     help="enable subtle motion-adaptive field combing (off by default)")
    fmt.add_argument("--no-interlace", action="store_true",
                     help=argparse.SUPPRESS)  # back-compat no-op (already default)
    fmt.add_argument("--no-audio", action="store_true", help="drop the audio track")
    fmt.add_argument("--camcorder-mic", action="store_true",
                     help="band-limit the audio like a built-in mic")

    osd = p.add_argument_group("on-screen display")
    osd.add_argument("--osd", action="store_true", help="enable the OSD overlay")
    osd.add_argument("--date", dest="osd_date_text",
                     help="custom date stamp text (implies --osd)")
    osd.add_argument("--time", dest="osd_time_text",
                     help="custom time stamp text (implies --osd)")
    osd.add_argument("--standby", action="store_true",
                     help="show STBY instead of a blinking REC dot")

    _add_effect_overrides(p)

    prev = p.add_argument_group("preview (single still, no encode)")
    prev.add_argument("--preview", metavar="PNG",
                      help="write one processed still here instead of a video")
    prev.add_argument("--preview-time", type=float, default=1.0, metavar="SEC",
                      help="timestamp to grab the preview from (default 1.0)")

    p.add_argument("--config", help="load settings from a JSON file (preset overrides it)")
    p.add_argument("--save-config", help="write the resolved settings to JSON and continue")
    return p


def _apply_args_to_settings(args, s: HandycamSettings) -> HandycamSettings:
    # size
    if args.size:
        try:
            w, h = args.size.lower().split("x")
            s.out_width, s.out_height = int(w), int(h)
        except ValueError:
            raise SystemExit(f"--size must look like 720x480, got {args.size!r}")
    if args.codec: s.codec = args.codec
    if args.record_mode: s.record_mode = args.record_mode
    if args.aspect_mode: s.aspect_mode = args.aspect_mode
    if args.interlace: s.interlace = True
    if args.no_interlace: s.interlace = False
    if args.no_audio: s.process_audio = False
    if args.camcorder_mic: s.camcorder_mic = True

    # OSD
    if args.osd or args.osd_date_text or args.osd_time_text or args.standby:
        s.osd_enabled = True
    if args.osd_date_text: s.osd_date_text = args.osd_date_text
    if args.osd_time_text: s.osd_time_text = args.osd_time_text
    if args.standby: s.osd_recording = False

    # generic per-effect overrides
    for field in ("softness", "sharpen", "resolution_loss", "chroma_aberration",
                  "bloom", "vignette", "warmth", "tint", "saturation", "contrast",
                  "luma_noise", "chroma_noise", "lowlight_gain",
                  "noise_stability", "interlace_strength"):
        val = getattr(args, field, None)
        if val is not None:
            setattr(s, field, val)
    return s


def _progress_bar(done: int, total: int, width: int = 34) -> None:
    if total <= 0:
        sys.stdout.write(f"\r  processed {done} frames")
    else:
        frac = min(1.0, done / total)
        filled = int(frac * width)
        bar = "#" * filled + "-" * (width - filled)
        sys.stdout.write(f"\r  [{bar}] {done}/{total} ({frac*100:4.0f}%)")
    sys.stdout.flush()


def main(argv=None) -> int:
    # Imports that pull in ffmpeg/cv2 are done lazily so --list-presets/--help
    # stay fast and dependency-light.
    args = build_parser().parse_args(argv)

    if args.list_presets:
        print("Available presets:")
        for name in preset_names():
            marker = "  * " if name == DEFAULT_PRESET else "    "
            print(f"{marker}{name}")
        print(f"\n(* = default)")
        return 0

    if not args.input:
        build_parser().print_help()
        return 1

    # Resolve settings: config file (if any) -> preset -> per-arg overrides.
    if args.config:
        with open(args.config) as fh:
            s = HandycamSettings.from_json(fh.read())
        if args.preset != DEFAULT_PRESET:
            s = get_preset(args.preset)
    else:
        s = get_preset(args.preset)
    s = _apply_args_to_settings(args, s)

    if args.save_config:
        with open(args.save_config, "w") as fh:
            fh.write(s.to_json())
        print(f"Saved settings to {args.save_config}")

    from . import ffmpeg_io
    from .processor import process_video, render_preview_frame, suggested_output_path

    try:
        ffmpeg_path = ffmpeg_io.find_ffmpeg()
    except ffmpeg_io.FFmpegNotFound as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    # ---- preview mode: one still, no encode --------------------------- #
    if args.preview:
        from PIL import Image
        info = ffmpeg_io.probe(args.input, ffmpeg_path)
        src = ffmpeg_io.read_single_frame(args.input, ffmpeg_path,
                                          info.width, info.height, args.preview_time)
        if src is None:
            print("error: could not read a frame from the input", file=sys.stderr)
            return 3
        out = render_preview_frame(src, s, frame_index=int(args.preview_time * (info.fps or 30)),
                                   fps=info.fps or 30.0)
        Image.fromarray(out).save(args.preview)
        print(f"Wrote preview still: {args.preview}")
        return 0

    # ---- full render --------------------------------------------------- #
    output = args.output or suggested_output_path(args.input, s)
    print(f"Handycam  |  preset: {args.preset}  |  {s.record_mode}/{s.codec}  "
          f"-> {s.out_width}x{s.out_height}")
    print(f"  in : {args.input}")
    print(f"  out: {output}")
    t0 = time.time()
    result = process_video(args.input, output, s, ffmpeg_path=ffmpeg_path,
                           progress=_progress_bar)
    print()
    if not result:
        print("Cancelled.")
        return 4
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s  ->  {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
