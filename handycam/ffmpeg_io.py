"""
Video I/O built on ffmpeg.

We shell out to ffmpeg for decoding and encoding because it is the only
reliable way to (a) read essentially any input format, (b) preserve/degrade the
audio track, and (c) emit an authentic low-bitrate MPEG-2 stream like the real
DVD Handycam wrote to disc.

The ffmpeg binary is located in this order:
    1. an explicit path the caller passes in,
    2. the ``imageio-ffmpeg`` bundled binary (so end users need no system
       ffmpeg install),
    3. ``ffmpeg`` on the system PATH.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Iterator, Optional

import numpy as np


class FFmpegNotFound(RuntimeError):
    pass


def _bundled_ffmpeg() -> Optional[str]:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_ffmpeg(explicit: Optional[str] = None) -> str:
    for candidate in (explicit, _bundled_ffmpeg(), shutil.which("ffmpeg"), "ffmpeg"):
        if candidate and (os.path.isfile(candidate) or shutil.which(candidate)):
            return candidate
    raise FFmpegNotFound(
        "No ffmpeg binary found. Install the 'imageio-ffmpeg' package "
        "(pip install imageio-ffmpeg) or a system ffmpeg."
    )


def find_ffprobe(ffmpeg_path: str) -> Optional[str]:
    """ffprobe usually lives next to ffmpeg or on PATH (bundled ffmpeg has none)."""
    guess = os.path.join(os.path.dirname(ffmpeg_path), "ffprobe")
    for candidate in (guess, guess + ".exe", shutil.which("ffprobe")):
        if candidate and (os.path.isfile(candidate) or shutil.which(candidate)):
            return candidate
    return None


@dataclass
class VideoInfo:
    width: int
    height: int
    fps: float
    duration: float          # seconds (0 if unknown)
    n_frames: int            # estimated (0 if unknown)
    has_audio: bool

    @property
    def aspect(self) -> float:
        return self.width / self.height if self.height else 0.0


def probe(path: str, ffmpeg_path: Optional[str] = None) -> VideoInfo:
    """Return basic stream info, using ffprobe if available, else ffmpeg."""
    ffmpeg_path = find_ffmpeg(ffmpeg_path)
    ffprobe = find_ffprobe(ffmpeg_path)
    if ffprobe:
        return _probe_ffprobe(path, ffprobe)
    return _probe_ffmpeg(path, ffmpeg_path)


def _probe_ffprobe(path: str, ffprobe: str) -> VideoInfo:
    cmd = [
        ffprobe, "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", path,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    vstream = next((s for s in data.get("streams", [])
                    if s.get("codec_type") == "video"), None)
    if vstream is None:
        raise ValueError(f"No video stream found in {path!r}")
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))

    width = int(vstream["width"])
    height = int(vstream["height"])

    # avg_frame_rate looks like "30000/1001"
    fps = _parse_rational(vstream.get("avg_frame_rate")) or \
        _parse_rational(vstream.get("r_frame_rate")) or 30.0

    duration = 0.0
    for src in (vstream.get("duration"), data.get("format", {}).get("duration")):
        try:
            duration = float(src)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue

    n_frames = 0
    nb = vstream.get("nb_frames")
    if nb and str(nb).isdigit():
        n_frames = int(nb)
    elif duration and fps:
        n_frames = int(round(duration * fps))

    return VideoInfo(width, height, fps, duration, n_frames, has_audio)


def _parse_rational(text: Optional[str]) -> Optional[float]:
    if not text or text in ("0/0", "N/A"):
        return None
    try:
        if "/" in text:
            num, den = text.split("/")
            den = float(den)
            return float(num) / den if den else None
        return float(text)
    except (ValueError, ZeroDivisionError):
        return None


def _probe_ffmpeg(path: str, ffmpeg_path: str) -> VideoInfo:
    """Fallback probe parsing ffmpeg's stderr banner."""
    import re
    proc = subprocess.run([ffmpeg_path, "-i", path],
                          capture_output=True, text=True)
    text = proc.stderr
    m = re.search(r"(\d{2,5})x(\d{2,5})", text)
    width, height = (int(m.group(1)), int(m.group(2))) if m else (640, 480)
    fpsm = re.search(r"([\d.]+) fps", text)
    fps = float(fpsm.group(1)) if fpsm else 30.0
    durm = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", text)
    duration = 0.0
    if durm:
        hh, mm, ss = durm.groups()
        duration = int(hh) * 3600 + int(mm) * 60 + float(ss)
    has_audio = "Audio:" in text
    n_frames = int(round(duration * fps)) if duration else 0
    return VideoInfo(width, height, fps, duration, n_frames, has_audio)


def frame_reader(path: str, ffmpeg_path: str, width: int, height: int,
                 start: float = 0.0, count: Optional[int] = None) -> Iterator[np.ndarray]:
    """Yield decoded RGB frames as ``(height, width, 3)`` uint8 arrays.

    Frames are scaled by ffmpeg to (width, height) on decode so the Python side
    always sees a known, fixed size.
    """
    cmd = [ffmpeg_path, "-loglevel", "error"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path]
    if count is not None:
        cmd += ["-frames:v", str(count)]
    cmd += [
        "-vf", f"scale={width}:{height}:flags=bicubic",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ]
    frame_bytes = width * height * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=frame_bytes * 4)
    try:
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            yield np.frombuffer(raw, np.uint8).reshape(height, width, 3)
    finally:
        if proc.stdout:
            proc.stdout.close()
        proc.wait()


def read_single_frame(path: str, ffmpeg_path: str, width: int, height: int,
                      timestamp: float) -> Optional[np.ndarray]:
    """Grab exactly one frame at ``timestamp`` seconds (for the GUI preview)."""
    for frame in frame_reader(path, ffmpeg_path, width, height,
                              start=max(0.0, timestamp), count=1):
        return frame
    # Fall back to the very first frame if the seek landed past the end.
    for frame in frame_reader(path, ffmpeg_path, width, height, count=1):
        return frame
    return None


def build_encode_command(out_path: str, ffmpeg_path: str, width: int, height: int,
                         fps: float, codec: str, bitrate: int,
                         source_for_audio: Optional[str] = None,
                         camcorder_mic: bool = False) -> list:
    """Build the ffmpeg command line for encoding processed frames.

    Kept separate from :class:`FrameWriter` so the resulting arguments can be
    inspected/tested without spawning a process.

    The output is always a *progressive* stream — we deliberately never pass
    interlaced encoder flags. The optional field-combing "look" is baked into
    the pixels; asking the encoder for an interlaced stream on top of that made
    players show combing and flicker on playback.
    """
    cmd = [ffmpeg_path, "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{width}x{height}", "-r", f"{fps:.5f}", "-i", "-"]

    audio_args = ["-an"]
    if source_for_audio:
        cmd += ["-i", source_for_audio]
        if camcorder_mic:
            # Built-in mono electret mic: band-limit, compress (AGC), lift level.
            audio_args = [
                "-filter_complex",
                "[1:a]highpass=f=180,lowpass=f=7000,"
                "acompressor=threshold=-18dB:ratio=4:attack=20:release=250,"
                "volume=1.2[a]",
                "-map", "0:v", "-map", "[a]",
                "-c:a", "aac", "-b:a", "96k", "-ac", "1",
            ]
        else:
            audio_args = ["-map", "0:v", "-map", "1:a?",
                          "-c:a", "aac", "-b:a", "128k"]

    if codec == "mpeg2":
        vargs = ["-c:v", "mpeg2video",
                 "-b:v", str(bitrate), "-maxrate", str(int(bitrate * 1.2)),
                 "-bufsize", str(bitrate),
                 "-pix_fmt", "yuv420p"]
        if source_for_audio and not camcorder_mic:
            audio_args = ["-map", "0:v", "-map", "1:a?",
                          "-c:a", "mp2", "-b:a", "224k"]
        elif source_for_audio and camcorder_mic:
            audio_args[audio_args.index("aac")] = "mp2"
    else:  # h264
        # Map the disc bitrate onto a comparable CRF band so LP looks worse.
        crf = {9_000_000: 20, 6_000_000: 24, 3_000_000: 30}.get(bitrate, 24)
        vargs = ["-c:v", "libx264", "-preset", "medium",
                 "-crf", str(crf), "-pix_fmt", "yuv420p"]

    return cmd + vargs + audio_args + [out_path]


class FrameWriter:
    """Encode a stream of RGB frames, muxing audio from the source file.

    Two ffmpeg codec paths are supported:
      * ``h264`` -> .mp4 (compatible, still carries the Handycam look)
      * ``mpeg2`` -> .mpg (authentic DVD-Handycam MPEG-2 at disc bitrates)
    """

    def __init__(self, out_path: str, ffmpeg_path: str, width: int, height: int,
                 fps: float, codec: str, bitrate: int,
                 source_for_audio: Optional[str] = None,
                 interlace: bool = False,
                 camcorder_mic: bool = False):
        self.width = width
        self.height = height
        self.frame_bytes = width * height * 3

        self.cmd = build_encode_command(
            out_path, ffmpeg_path, width, height, fps, codec, bitrate,
            source_for_audio=source_for_audio, camcorder_mic=camcorder_mic)
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE,
                                     stderr=subprocess.PIPE)

    def write(self, frame_u8: np.ndarray) -> None:
        self.proc.stdin.write(frame_u8.astype(np.uint8).tobytes())

    def close(self) -> None:
        # communicate() flushes and closes stdin for us, then waits — don't
        # close stdin beforehand or the flush inside it fails.
        try:
            _, err = self.proc.communicate()
        except ValueError:
            err = b""
        if self.proc.returncode not in (0, None):
            raise RuntimeError(
                "ffmpeg encoding failed:\n" +
                (err.decode("utf-8", "replace") if err else "")
            )
