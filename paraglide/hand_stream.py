"""Read local frames, pair the two play areas, deliver to the GTK thread."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import select
import shutil
import stat
import subprocess
import tempfile
import time

from . import hand_model
from .film import Edit
from .intent import Problem
from .media import Cancelled
from .rounds import NO_HAND, SIGNS, UNCLEAR

FPS = 6
CAMERA_SECONDS = 600


def geometry(source, court):
    if not source:
        if court:
            raise Problem("Choose a recording for a custom play area.")
        return 800, 450
    x, y, w, h = court or (0, 0, source.width, source.height)
    if (min(x, y) < 0 or x+w > source.width or y+h > source.height
            or w < 64 or h < 64):
        raise Problem("The play area must fit inside the video and measure at least 64 × 64.")
    scale = min(1, 1280/w, 800/h)
    w, h = 2*int(w*scale/2), 2*int(h*scale/2)
    if w < 64 or h < 32:
        raise Problem("Choose a less extreme aspect ratio for the two players.")
    return w, h


def camera_input(device, seconds=CAMERA_SECONDS, *, framerate=None):
    # The GUI calls this only after an explicit, time-limited approval.
    if not re.fullmatch(r"/dev/video[0-9]{1,3}", device):
        raise Problem("Choose a V4L2 device like /dev/video0.")
    try:
        info = os.lstat(device)
    except OSError:
        raise Problem("Camera unavailable. Check the selected device and access.") from None
    if not stat.S_ISCHR(info.st_mode) or os.major(info.st_rdev) != 81:
        raise Problem("Choose a V4L2 video device, without a symbolic link.")
    rate = ["-framerate", str(framerate)] if framerate is not None else []
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1",
            "-filter_threads", "1", "-f", "video4linux2", *rate, "-i", device, "-t", str(seconds)]


def get_line(proc, seconds):
    if not select.select([proc.stdout], [], [], seconds)[0]:
        raise Problem("Hand recognition timed out. The stream was stopped.")
    line = proc.stdout.readline(128)
    if not line.endswith(b"\n"):
        raise Problem("Couldn't start or continue recognition. Check bin/setup-gestures.")
    return line.strip()


def recognizer(job, stack, w, h):
    if not hand_model.python().is_file() or not hand_model.verify():
        raise Problem("Install local hand recognition with bin/setup-gestures.")
    temp = stack.enter_context(tempfile.TemporaryDirectory(prefix="paraglide-hands-"))
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": temp, "MPLCONFIGDIR": temp,
           "XDG_CACHE_HOME": temp, "LC_ALL": "C.UTF-8"}
    proc = stack.enter_context(job.process(
        [str(hand_model.python()), "-I", str(Path(__file__).with_name("hand_worker.py")), str(w), str(h)],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE))
    if get_line(proc, 25) != b"ready":
        raise Problem("The local hand recognizer did not start.")
    return proc


def stream(job, source, device, court, position, play):
    """A still preview reads only a recording. Camera input is never previewed."""
    if not source and (not play or not device):
        raise Problem("Choose a recording or approve a camera session.")
    if not shutil.which("ffmpeg"):
        raise Problem("Install FFmpeg for the scoreboard.")
    w, h = geometry(source, court)
    filters = []
    if court:
        x, y, cw, ch = court
        filters.append(f"crop={cw}:{ch}:{x}:{y}")
    if play:
        filters.append(f"fps={FPS}")
    if source:
        filters += [f"scale={w}:{h}:flags=bicubic"]
    else:
        filters += [f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                    f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "hflip"]
    filters.append("format=bgr0")
    with ExitStack() as stack:
        model = recognizer(job, stack, w, h) if play else None
        if job.stopped.is_set():
            raise Cancelled
        if source:
            args = Edit(0, source.duration).input_args(source, position)
        else:
            args = camera_input(device)
        args += ["-map", "0:V:0", "-vf", ",".join(filters), "-an", "-threads:v", "1"]
        if not play:
            args += ["-frames:v", "1"]
        args += ["-f", "rawvideo", "pipe:1"]
        proc = stack.enter_context(job.process(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE))
        start = time.monotonic()
        frames = 0
        while not job.stopped.is_set():
            raw = proc.stdout.read(w*h*4)
            if len(raw) < w*h*4:
                break
            received = time.monotonic()
            at = position + frames/FPS if source else received-start
            pair = None
            if model:
                model.stdin.write(raw)
                model.stdin.flush()
                try:
                    pair = json.loads(get_line(model, 5))
                except ValueError:
                    raise Problem("The gesture worker gave an unreadable result.") from None
                if (not isinstance(pair, list) or len(pair) != 2
                        or any(label not in (NO_HAND, UNCLEAR, *SIGNS) for label in pair)):
                    raise Problem("The gesture worker returned an invalid pose.")
                if source and job.stopped.wait(max(0, start+frames/FPS-time.monotonic())):
                    raise Cancelled
            job.send("image", w, h, raw, at, pair, received)
            frames += 1
        if proc.wait(3) or not frames:
            if source:
                raise Problem("No playable frames here. Try an earlier time.")
            raise Problem("No camera frames. Check device permission and whether another app is using it.")
