"""One bounded, local, video-only input turn. Never submits a command."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import threading
import time

from . import lip_model
from .film import Edit, probe
from .hand_stream import camera_input
from .intent import Problem
from .lip_model import FPS, HEIGHT, MAX_FRAMES, MAX_SECONDS, MIN_FRAMES, WIDTH
from .media import Cancelled

WORKER = Path(__file__).with_name("lip_worker.py")
PREVIEW_SECONDS = 25
CAMERA_SECONDS = PREVIEW_SECONDS+MAX_SECONDS+1
GUIDANCE = {
    "ok": "Face in view",
    "multiple": "Only one person should be in view",
    "small": "Move a little closer",
    "turn": "Look straight at the camera",
    "edge": "Centre your mouth in the frame",
    "missing": "Bring your face into view",
}


class Turn:
    """Recording and early finish are separate from camera permission."""
    def __init__(self):
        self.record = threading.Event()
        self.finish = threading.Event()


def environment(temp):
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": temp, "TMPDIR": temp, "LC_ALL": "C.UTF-8",
            "XDG_CACHE_HOME": temp, "XDG_CONFIG_HOME": temp, "MPLCONFIGDIR": temp,
            "ORT_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"}


def check():
    """Exercise the local models with a black frame sequence, without a device."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return False, "install FFmpeg including ffprobe"
    try:
        with tempfile.TemporaryDirectory(prefix="paraglide-check-lips-") as temp:
            p = subprocess.run([lip_model.python(), "-I", WORKER, "--check"], env=environment(temp),
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=70)
        event = json.loads(p.stdout)
        if not p.returncode and event == {"available": True}:
            return True, "offline models loaded and blank frames checked"
    except subprocess.TimeoutExpired:
        return False, "the model check took longer than 70 seconds"
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return False, "run bin/setup-lips and check its model files"


def read_event(proc, timeout):
    # Exactly one JSON line per request. A partial reply must not turn
    # the timeout into an unbounded readline().
    deadline = time.monotonic()+timeout
    data = bytearray()
    while len(data) < 16384:
        left = deadline-time.monotonic()
        if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
            break
        block = os.read(proc.stdout.fileno(), 16384-len(data))
        if not block:
            break
        data.extend(block)
        if not data.endswith(b"\n"):
            continue
        event = json.loads(data)
        if isinstance(event, dict):
            if "error" in event:
                raise Problem(str(event["error"])[:240])
            return event
        break
    raise Problem("The lip reader stopped responding. Run paraglide doctor --check-lips.")


def send_packet(job, stream, tag, pixels=b"", timeout=4):
    # A stalled detector may stop reading long before a whole frame fits
    # into its pipe. Writes are nonblocking and respect cancellation.
    deadline = time.monotonic()+timeout
    for section in (tag, pixels):
        view = memoryview(section)
        while view:
            if job.stopped.is_set():
                raise Cancelled
            if time.monotonic() >= deadline:
                raise Problem("The lip reader stopped accepting video. Try again.")
            try:
                view = view[os.write(stream.fileno(), view):]
            except BlockingIOError:
                select.select([], [stream], [], .1)


def read_frame(job, stream, deadline, finish=None, cutoff=None):
    size = WIDTH*HEIGHT*4
    data = bytearray()
    while len(data) < size:
        if job.stopped.is_set():
            raise Cancelled
        if finish is not None and finish.is_set():
            return None
        now = time.monotonic()
        if cutoff is not None and now >= cutoff:
            return None
        if now >= deadline:
            raise Problem("No more video frames arrived. Check the source and try again.")
        remaining = min(deadline, cutoff) - now if cutoff is not None else deadline - now
        if not select.select([stream], [], [], min(.2, remaining))[0]:
            continue
        block = os.read(stream.fileno(), size-len(data))
        if not block:
            if data:
                raise Problem("The video ended in the middle of a frame.")
            return None
        data.extend(block)
    return data


def video_args(source, device, edit=None):
    if source:
        edit = edit or Edit(0, source.duration)
        duration = edit.end-edit.start
        if duration > MAX_SECONDS+.001:
            raise Problem(f"Choose a single phrase up to {MAX_SECONDS} seconds long.")
        if duration*FPS < MIN_FRAMES-.5 or source.fps < 15:
            raise Problem("Use a clip at least half a second long at 15 fps or higher. Aim for 25 fps.")
        args = edit.input_args(source)
    else:
        args = camera_input(device, CAMERA_SECONDS, framerate=FPS)
    args[1:1] = ["-an", "-sn", "-dn"]
    filters = (f"fps={FPS},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
               f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,format=bgra")
    return [*args, "-map", "0:V:0", "-vf", filters, "-an", "-sn", "-dn", "-threads:v", "1",
            "-frames:v", str(MAX_FRAMES+1 if source else CAMERA_SECONDS*FPS), "-f", "rawvideo", "pipe:1"]


def frames(job, proc, source, args, turn, env):
    count = 0
    started = None
    opened = time.monotonic()
    last_image = 0.
    with job.process(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0, env=env) as capture:
        while True:
            now = time.monotonic()
            cutoff = None
            recording = bool(source or turn.record.is_set())
            if not source:
                if turn.finish.is_set() or count >= MAX_FRAMES:
                    break
                if started is None and now-opened >= PREVIEW_SECONDS:
                    raise Problem("Camera preview expired. Open it again when you're ready.")
                if recording and started is None:
                    started = now
                cutoff = opened+PREVIEW_SECONDS if started is None else started+MAX_SECONDS
            raw = read_frame(job, capture.stdout, now+(8 if source else 6),
                             turn.finish if turn else None, cutoff)
            if not source and (turn.finish.is_set() or time.monotonic() >= cutoff):
                if started is None:
                    raise Problem("Camera preview expired. Open it again when you're ready.")
                break
            if raw is None:
                if source:
                    if capture.wait(3):
                        raise Problem("Could not decode this local video.")
                    break
                raise Problem("The camera stream ended. Check the device and its permissions.")
            if recording:
                count += 1
                if count > MAX_FRAMES:
                    raise Problem("Try one shorter phrase.")
            send_packet(job, proc.stdin, b"F" if recording else b"P", raw)
            face = read_event(proc, 4).get("face")
            if face not in GUIDANCE:
                raise Problem("The face detector gave an invalid result.")
            now = time.monotonic()
            if source and job.owner and count % 10 == 1:
                job.send("scanned", count, round(source.duration*FPS))
            elif not source and now-last_image >= .07:
                job.send("image", raw, face, count)
                last_image = now
    if count < MIN_FRAMES:
        raise Problem("Mouth one phrase for at least half a second before finishing.")
    if source:
        source.verify()
        if count < source.duration*FPS*.90:
            raise Problem("The clip ended early. Try a complete phrase.")
    return count


def transcribe(job, *, path=None, device=None, turn=None):
    if (path is None) == (device is None) or (device is not None and not turn):
        raise Problem("Choose one local clip or approve a camera preview.")
    if not lip_model.installed():
        raise Problem("Install local lip reading with bin/setup-lips.")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise Problem("Install FFmpeg for silent video input.")
    try:
        source = probe(path) if path is not None else None
        args = video_args(source, device)
        args[0] = os.path.abspath(ffmpeg)
    except (OSError, RuntimeError, ValueError):
        raise Problem("Choose a readable local video or an available camera.") from None
    try:
        with ExitStack() as stack:
            temp = stack.enter_context(tempfile.TemporaryDirectory(prefix="paraglide-lips-"))
            env = environment(temp)
            reader = stack.enter_context(job.process(
                [lip_model.python(), "-I", WORKER], env=env, bufsize=0,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            os.set_blocking(reader.stdin.fileno(), False)
            if read_event(reader, 30) != {"ready": True}:
                raise Problem("The lip reader didn't start.")
            if turn and job.owner:
                job.send("camera")
            count = frames(job, reader, source, args, turn, env)
            # The camera has been closed and reaped before inference begins.
            if job.owner:
                job.send("decoding", count)
            send_packet(job, reader.stdin, b"D")
            reader.stdin.close()
            result = read_event(reader, 100).get("readings")
            if (reader.wait(6) or not isinstance(result, list) or not 1 <= len(result) <= 3 or
                    any(not isinstance(x, str) or not x.strip() or len(x) > 512 or not x.isprintable()
                        for x in result)):
                raise Problem("No clear reading. Try a shorter phrase.")
            return result
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Problem("The video or lip reader was interrupted. Check paraglide doctor --check-lips.") from None


def stream(job, path, device, turn):
    job.send("result", transcribe(job, path=path, device=device, turn=turn))
