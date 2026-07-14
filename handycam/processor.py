"""
Top-level orchestration: turn an input video into Handycam footage.

Two public entry points:
    * :func:`process_video`        — full render with progress + cancellation.
    * :func:`render_preview_frame` — one processed frame for the GUI/CLI preview.
"""

from __future__ import annotations

import datetime as _dt
import os
from typing import Callable, Optional

import numpy as np

from . import effects, ffmpeg_io, osd
from .config import HandycamSettings


ProgressFn = Callable[[int, int], None]      # (done, total)
CancelFn = Callable[[], bool]                # returns True to abort


def _codec_extension(codec: str) -> str:
    return ".mpg" if codec == "mpeg2" else ".mp4"


def suggested_output_path(input_path: str, settings: HandycamSettings) -> str:
    base, _ = os.path.splitext(input_path)
    return f"{base}_handycam{_codec_extension(settings.codec)}"


def process_video(input_path: str, output_path: str, settings: HandycamSettings,
                  ffmpeg_path: Optional[str] = None,
                  progress: Optional[ProgressFn] = None,
                  cancel: Optional[CancelFn] = None,
                  base_time: Optional[_dt.datetime] = None) -> str:
    """Render ``input_path`` to ``output_path`` with the Handycam look.

    Returns the output path on success. Raises on failure. If ``cancel`` starts
    returning True mid-render the partial file is removed and the function
    returns ``""``.
    """
    ffmpeg_path = ffmpeg_io.find_ffmpeg(ffmpeg_path)
    info = ffmpeg_io.probe(input_path, ffmpeg_path)

    out_w, out_h = settings.out_size
    fps = settings.target_fps if settings.target_fps and settings.target_fps > 0 \
        else (info.fps or 30.0)
    total = info.n_frames or 0
    base_time = base_time or _dt.datetime.now()

    want_audio = settings.process_audio and info.has_audio
    writer = ffmpeg_io.FrameWriter(
        output_path, ffmpeg_path, out_w, out_h, fps,
        codec=settings.codec, bitrate=settings.bitrate,
        source_for_audio=input_path if want_audio else None,
        interlace=settings.interlace,
        camcorder_mic=settings.camcorder_mic,
    )

    prev_out: Optional[np.ndarray] = None
    done = 0
    aborted = False
    try:
        for src in ffmpeg_io.frame_reader(input_path, ffmpeg_path,
                                          info.width, info.height):
            if cancel and cancel():
                aborted = True
                break
            frame = effects.process_frame(
                src, settings, frame_index=done, prev_graded_u8=prev_out,
            )
            frame = osd.draw_osd(frame, settings, frame_index=done,
                                 fps=fps, base_time=base_time)
            writer.write(frame)
            prev_out = frame
            done += 1
            if progress:
                progress(done, total)
    finally:
        writer.close()

    if aborted:
        try:
            os.remove(output_path)
        except OSError:
            pass
        return ""

    if progress:
        progress(done, done)   # snap to 100% (total was only an estimate)
    return output_path


def render_preview_frame(source_u8: np.ndarray, settings: HandycamSettings,
                         frame_index: int = 0, fps: float = 30.0,
                         base_time: Optional[_dt.datetime] = None) -> np.ndarray:
    """Process a single already-decoded RGB frame (no video I/O).

    Used by the GUI for live previews and by the CLI ``--preview`` flag. Because
    a preview is a still, interlace weaving is skipped (there's no motion to
    comb) but every other effect and the OSD are applied.
    """
    frame = effects.process_frame(source_u8, settings, frame_index=frame_index,
                                  prev_graded_u8=None)
    frame = osd.draw_osd(frame, settings, frame_index=frame_index,
                         fps=fps, base_time=base_time or _dt.datetime.now())
    return frame
