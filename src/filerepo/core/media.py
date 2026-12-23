"""What counts as an image or video, and taking pictures with FFmpeg, which the user installs separately."""

import logging
import shutil
import subprocess
from pathlib import Path

from filerepo.core import settings

_log = logging.getLogger(__name__)

VIDEOS = frozenset(
    "3gp asf avi divx f4v flv m2ts m4v mkv mov mp4 mpeg mpg mts mxf ogv rm rmvb ts vob webm wmv".split()
)
IMAGES = frozenset(
    "avif bmp dds exr gif heic heif ico jfif jp2 jpeg jpg jxl png psd svg tga tif tiff webp".split()
)

_FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
_TIMEOUT = 30


def find_ffmpeg() -> str | None:
    """The program chosen in the settings, or the one in PATH."""
    chosen = settings.get("ffmpeg", "")
    if chosen:
        return chosen if Path(chosen).is_file() else None
    return shutil.which("ffmpeg")


def video_frame(program: str, path: str, size: int) -> bytes:
    """A frame as BMP, not larger than size in both directions. Empty if there is none."""
    def take(skip: list[str], filters: str) -> bytes:
        # "V" leaves out cover pictures
        return _run(program, [*skip, "-i", path, "-map", "0:V:0", "-vf", filters])

    fit = _fit(size)
    return (
        # Decoding only key frames is several times faster. This takes the first one after that time
        take(["-skip_frame", "nokey", "-ss", "10"], fit)
        # Shorter videos. The start may be black, so avoid it if possible
        or take(["-ss", "3"], fit)
        or take([], f"thumbnail=50,{fit}")
    )


def picture(program: str, path: str, size: int) -> bytes:
    """Like video_frame, for pictures in formats that Qt cannot read."""
    return _run(program, ["-i", path, "-vf", _fit(size)])


def _fit(size: int) -> str:
    # The second step is for videos with pixels that are not square. It comes last to have less to do
    return f"scale={size}:{size}:force_original_aspect_ratio=decrease,scale=iw*sar:ih"


def _run(program: str, args: list[str]) -> bytes:
    command = [
        program, "-v", "error", "-nostdin", "-threads", "1", *args,
        "-frames:v", "1", "-an", "-sn", "-dn", "-f", "image2pipe", "-c:v", "bmp", "-",
    ]
    try:
        return subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=_TIMEOUT, creationflags=_FLAGS,
        ).stdout
    except subprocess.TimeoutExpired:
        _log.warning("FFmpeg took too long: %s", args[args.index("-i") + 1])
        return b""
