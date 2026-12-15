"""Bounded, cancellable FFmpeg work for local preview, scene cuts and export."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, suppress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .film import probe
from .intent import Problem


class Cancelled(Exception):
    pass


class Work:
    """One job at a time. Terminate only processes created by this job."""
    def __init__(self, owner, function, *args):
        self.owner = owner
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.processes = []
        self.frame_pending = threading.Event()
        self.thread = threading.Thread(target=self.run, args=(function, args), daemon=True)

    def start(self):
        self.thread.start()

    def run(self, function, args):
        try:
            function(self, *args)
            self.send("finished")
        except Cancelled:
            return
        except Problem as exc:
            self.send("error", str(exc))
        except (OSError, subprocess.SubprocessError) as exc:
            self.send("error", f"Video operation stopped. {exc}")
        except Exception:
            self.send("error", "Couldn't finish this edit. Check the source video.")

    def send(self, event, *args):
        from gi.repository import GLib
        if self.stopped.is_set():
            return
        if event == "image":
            if self.frame_pending.is_set():
                return
            self.frame_pending.set()
        def deliver():
            if event == "image":
                self.frame_pending.clear()
            return self.owner.receive(self, event, *args)
        GLib.idle_add(deliver)

    @contextmanager
    def process(self, args, **options):
        with self.lock:
            if self.stopped.is_set():
                raise Cancelled
            env = options.pop("env", None)
            # Use two BLAS threads only for an explicitly configured worker.
            # Ignore a larger or inherited setting from the desktop.
            blas = "2" if env and env.get("OPENBLAS_NUM_THREADS") == "2" else "1"
            p = subprocess.Popen(args, start_new_session=True, stderr=subprocess.DEVNULL,
                                 env={**(os.environ if env is None else env),
                                      "OMP_NUM_THREADS":"2", "OPENBLAS_NUM_THREADS":blas},
                                 **options)
            self.processes.append(p)
        try:
            yield p
        finally:
            if p.stdout:
                p.stdout.close()
            if p.stdin and not p.stdin.closed:
                with suppress(BrokenPipeError):
                    p.stdin.close()
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(.5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            with self.lock:
                self.processes.remove(p)

    def cancel(self):
        self.stopped.set()
        with self.lock:
            for p in self.processes:
                if p.poll() is None:
                    p.terminate()
        self.thread.join(.45)
        if self.thread.is_alive():
            with self.lock:
                for p in self.processes:
                    if p.poll() is None:
                        p.kill()
            self.thread.join(.5)


def audio_player():
    if shutil.which("pw-play"):
        return ["pw-play", "--raw", "--format=s16", "--rate=48000", "--channels=2", "-"]
    if shutil.which("aplay"):
        return ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", "48000", "-c", "2", "-"]
    raise Problem("For audio, install pw-play or aplay. You can also say “Play muted”.")


def preview(job, source, edit, position, play, audio):
    """Raw video frames go to Cairo. Only explicit playback may start audio."""
    scale = min(1., 1024/source.width, 576/source.height)
    w, h = max(2, round(source.width*scale/2)*2), max(2, round(source.height*scale/2)*2)
    fps = min(source.fps, 15.)
    filters = edit.filters(source)
    if play:
        filters.append(f"fps={fps:.7f}")
    filters += [f"scale={w}:{h}:flags=bicubic", "format=bgr0"]
    args = edit.input_args(source, position)
    args += ["-map", "0:V:0", "-vf", ",".join(filters), "-an", "-threads:v", "1"]
    if not play:
        args += ["-frames:v", "1"]
    args.extend(["-f", "rawvideo", "pipe:1"])
    with ExitStack() as stack:
        fds = ()
        speaker = None
        if play and audio and source.audio:
            speaker = stack.enter_context(job.process(audio_player(), stdin=subprocess.PIPE,
                                                      stdout=subprocess.DEVNULL))
            fds = (speaker.stdin.fileno(),)
            args.extend(["-map", "0:a:0", "-vn", "-af", f"volume={edit.gain:g}dB",
                         "-ar", "48000", "-ac", "2", "-f", "s16le", f"pipe:{fds[0]}"])
        proc = stack.enter_context(job.process(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                               pass_fds=fds))
        if speaker:
            speaker.stdin.close()
        start = None
        index = 0
        while True:
            frame = proc.stdout.read(w*h*4)
            if len(frame) < w*h*4:
                break
            if start is None:
                start = time.monotonic()
            if job.stopped.wait(max(0, start+index/fps-time.monotonic())):
                raise Cancelled
            job.send("image", w, h, frame, position+index/fps)
            index += 1
        if proc.wait(3) or not index:
            raise Problem("Couldn't play this part of the video. Try another position or “Play muted”.")
        if speaker and speaker.wait(3):
            raise Problem("Audio output stopped. Try “Play muted”.")
        source.verify()


def detect(job, source, edit):
    """Find visual discontinuities, retaining only timestamps in memory."""
    # Cap work and output on long inputs. Select a shorter range for detail.
    if edit.length > 1800:
        raise Problem("Trim to 30 minutes or less before scanning for scene changes.")
    chain = "scale=224:-2,select='gt(scene,0.25)',metadata=mode=print:file=-"
    args = edit.input_args(source)+["-map", "0:V:0", "-vf", chain, "-an", "-f", "null", "-"]
    scenes = []
    with job.process(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
        for line in proc.stdout:
            if job.stopped.is_set():
                raise Cancelled
            m = re.search(rb"pts_time:([0-9.]+)", line)
            if m:
                at = edit.start + float(m[1])
                if edit.start < at < edit.end and (not scenes or at - scenes[-1] > .15):
                    scenes.append(at)
                if len(scenes) > 400:
                    raise Problem("Too many scene changes. Scan a shorter range.")
        if proc.wait(3):
            raise Problem("Couldn't scan this clip for cuts.")
    source.verify()
    job.send("scenes", tuple(scenes))


def search(job, source, edit, query, cache):
    """The disposable CPU worker sees the selected video and no desktop."""
    from .clip_model import MODEL
    from .scene_index import MAX_FRAMES, MAX_LENGTH
    from .session import speech_python
    source.verify()
    if edit.length > MAX_LENGTH:
        raise Problem("Trim to 30 minutes or less before looking for a shot.")
    if not MODEL.is_dir():
        raise Problem("Run bin/setup-scene-search to enable offline scene search.")
    data = dict(path=str(source.path), fingerprint=source.fingerprint, start=edit.start,
                end=edit.end, query=query, cache=cache)
    cmd = [speech_python(), "-I", str(Path(__file__).with_name("scene_index.py"))]
    result = None
    with job.process(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}) as worker:
        worker.stdin.write(json.dumps(data, separators=(",", ":")).encode()+b"\n")
        worker.stdin.close()
        for line in worker.stdout:
            if job.stopped.is_set():
                raise Cancelled
            message = json.loads(line)
            if message["event"] == "progress":
                job.send("searching", message["percent"])
            elif message["event"] == "result":
                result = message
            elif message["event"] == "error":
                raise Problem(message["text"])
        if worker.wait(timeout=3) or not result:
            raise Problem("Search stopped. Try a shorter selection.")
    source.verify()
    hits = result["matches"]
    if not (1 <= len(hits) <= 5 and len(hits) <= result["count"] <= MAX_FRAMES
            and all(edit.start <= t < edit.end for t in hits)):
        raise Problem("No usable frame in that selection.")
    job.send("found", hits, result["count"], result["cache"] or cache)


def export(job, source, edit, dest):
    """Commit an owner-only file by a no-overwrite hard link, after probing it."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if os.path.lexists(dest):
        raise Problem("This name already exists. Choose a new export name.")
    fd, path = tempfile.mkstemp(dir=dest.parent, prefix=".paraglide-", suffix=".mp4")
    os.close(fd)
    try:
        with job.process(edit.export_args(source, path, dest.name), stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE) as proc:
            for line in proc.stdout:
                if job.stopped.is_set():
                    raise Cancelled
                if line.startswith(b"out_time_us="):
                    value = line.partition(b"=")[2].strip()
                    if value.isdigit():
                        job.send("progress", min(99, int(int(value)/10000/edit.length)))
            if proc.wait(4):
                raise Problem("FFmpeg couldn't render this video. Check disk space and H.264/AAC support.")
        output = probe(path)
        if (abs(output.duration-edit.length) > max(.15, 2/source.fps)
                or output.audio != source.audio or output.width != source.width//2*2
                or output.height != source.height//2*2):
            raise Problem("The render didn't match the requested range or tracks. No file was published.")
        source.verify()
        with job.lock:
            if job.stopped.is_set():
                raise Cancelled
            try:
                os.link(path, dest)
            except FileExistsError:
                raise Problem("That export name was taken during rendering. Choose another.") from None
            except OSError:
                raise Problem("Choose an export directory on a filesystem that supports hard links.") from None
        job.send("saved", dest)
    finally:
        # The only file removed here is the scratch file created above.
        Path(path).unlink(missing_ok=True)
