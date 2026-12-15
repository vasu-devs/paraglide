"""A real GTK edit with generated input, frame checks and PCM readback."""
import array
import hashlib
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

import cairo
from PIL import Image, ImageChops, ImageStat

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-test-")

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from paraglide.cli import parse_args
from paraglide.film import probe
from paraglide import media
from paraglide.ui import GLib, Overlay

folder = Path.home()
source = folder/"original.mp4"
output = folder/"exports"
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else folder/"frames"
dest.mkdir(exist_ok=True, parents=True)
ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-filter_threads", "1",
          "-filter_complex_threads", "1"]
subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=2",
                "-f", "lavfi", "-i", "color=c=0x2c5260:size=640x360:rate=24:duration=2",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a",
                "-c:v", "libx264", "-threads:v", "1", "-c:a", "aac", "-pix_fmt", "yuv420p", str(source)],
               check=True, timeout=25)
original = hashlib.sha256(source.read_bytes()).digest()
cfg = parse_args(["--video", str(source), "--export-dir", str(output)])
win = Overlay(None, cfg)
s = win.session
viewer = s.video
exceptions = []
threading.excepthook = lambda exc: exceptions.append(str(exc.exc_value))


def pump(delay=.03):
    deadline = time.monotonic()+delay
    while time.monotonic() < deadline:
        for _ in range(20):
            if not GLib.MainContext.default().iteration(False):
                break
        time.sleep(.004)


def wait(predicate, timeout=10):
    deadline = time.monotonic()+timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError((s.status, s.notice, s.review, viewer.playing))
        pump()
    pump(.04)


def task(text):
    s.editor = True
    win.refresh()
    win.entry.set_text(text)
    win.entry.emit("activate")
    wait(lambda: viewer.job is None)
    assert not s.worker, "A video command must never operate the desktop"


def capture(name):
    pump(.12)
    w, h = win.window.get_allocated_width(), win.window.get_allocated_height()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    win.window.draw(cairo.Context(surface))
    surface.write_to_png(str(dest/(name+".png")))


def frame(path, at):
    raw = subprocess.check_output([*ffmpeg, "-ss", str(at), "-i", str(path), "-frames:v", "1",
                                   "-pix_fmt", "rgb24", "-threads:v", "1", "-f", "rawvideo", "pipe:1"])
    return Image.frombytes("RGB", (640, 360), raw)


def energy(path, at):
    raw = subprocess.check_output([*ffmpeg, "-ss", str(at), "-t", "0.5",
                                   "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                                   "-f", "s16le", "pipe:1"])
    values = array.array("h", raw)
    assert len(values) >= 7800
    return sum(v*v for v in values)/len(values)


try:
    wait(lambda: viewer.job is None)
    assert viewer.frame and viewer.frame.get_width() == 640, s.notice
    t = viewer.timeline
    pixels = bytes(viewer.frame.get_data())
    s.submit("play muted")
    wait(lambda: t.position > .18)
    s.submit("pause")
    assert not viewer.playing and not viewer.job
    assert pixels != bytes(viewer.frame.get_data())
    # Consume the real stereo output locally, without an audio device.
    raw = folder/"speaker.pcm"
    sink = [sys.executable, "-c", "import pathlib, sys; pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())", str(raw)]
    task("Seek to 3 seconds")
    with patch.object(media, "audio_player", return_value=sink):
        task("play")
    assert raw.stat().st_size >= 188_000, (raw.stat().st_size, s.notice)
    task("Seek to 0")
    task("Next scene")
    assert abs(t.position-2) < .065, (viewer.scenes, t.position, s.notice)
    task("seek to 1 second")
    win.open_lips()
    assert win.silent.active and viewer.job is None and not viewer.playing
    assert "entry" not in win.zones and "lip_close" in win.zones
    win.widgets["lip_close"].emit("clicked")
    assert not win.silent.active and win.widgets["entry"].get_visible()
    s.submit("Cut here", source="lips")
    wait(lambda: viewer.job is None)
    assert "00:01.000" in s.review and t.edit.cut is None
    win.widgets["deny"].emit("clicked")
    assert t.edit.cut is None
    print("PASS  The silent panel opens over video and a declined silent cut leaves the timeline intact", flush=True)
    s.submit("Cut there.", source="speech")
    wait(lambda: viewer.job is None)
    assert "00:01.000" in s.review and t.edit.cut is None, (t.position, s.review, s.notice)
    s.submit("yes", source="speech")
    assert s.review and t.edit.cut is None
    win.widgets["deny"].emit("clicked")
    assert t.edit.cut is None
    s.submit("Put the playhead at 1 second. Cut there.", source="speech")
    wait(lambda: viewer.job is None)
    assert "00:01.000" in s.review, s.notice
    win.widgets["allow"].emit("clicked")
    wait(lambda: viewer.job is None)
    assert t.edit.cut == 1
    stamp = time.monotonic()
    viewer.cut_followup = (stamp-5, stamp)
    s._speech_cutoff = stamp
    assert not viewer.is_cut_followup("Export as Surprise", stamp-.5)
    viewer.cut_followup = (stamp-5, stamp)
    assert not viewer.is_cut_followup("keep after", stamp-6)
    viewer.cut_followup = (stamp-5, stamp)
    assert viewer.is_cut_followup("keep after", stamp-.5)
    assert not viewer.is_cut_followup("keep after", stamp-.5)
    s.submit("Take what we just cut, and move it to a new sequence.", source="speech")
    assert "after" in s.review and "00:01.000" in s.review
    win.widgets["allow"].emit("clicked")
    wait(lambda: viewer.job is None)
    assert t.edit.start == 1 and t.edit.length == 3
    print("PASS  Muted playback, scene change at 2 s, spoken cut approved at 1 s, kept range 1–4 s", flush=True)

    task("Zoom in a little bit.")
    task("Do ten more")
    task("Set the saturation to 130")
    assert t.edit.saturation == 130 and t.edit.zoom == 120
    before = bytes(viewer.frame.get_data())
    task("Put the exposure at one")
    assert t.edit.exposure == 1 and before != bytes(viewer.frame.get_data())
    task("Go back")
    assert t.edit.exposure == 0 and before == bytes(viewer.frame.get_data())
    task("Raise audio by two")
    assert t.edit.gain == 2
    capture("video")
    task("export this and title it First cut")
    assert "First cut.mp4" in s.review and "00:01.000" in s.review and "00:04.000" in s.review
    file = output/"First cut.mp4"
    win.widgets["deny"].emit("clicked")
    assert not file.exists()
    task("export as First cut")
    win.widgets["allow"].emit("clicked")
    wait(lambda: viewer.job is None)
    assert file.exists() and viewer.last_file == file, s.notice
    assert file.stat().st_mode & 0o777 == 0o600
    result = probe(file)
    assert (result.width, result.height, result.audio) == (640, 360, True)
    assert abs(result.duration-3) < .05
    gain = 10*math.log10(energy(file, .35)/energy(source, 1.35))
    assert 1.5 < gain < 2.5, gain
    first, end = frame(file, 0), frame(file, 2.3)
    changed = sum(ImageStat.Stat(ImageChops.difference(first, frame(source, 1))).mean)/3
    assert changed > 20 and max(ImageStat.Stat(end).stddev) < 3, changed
    print(f"PASS  Rendered {result.duration:.3f} s, verified frames, undo and measured {gain:+.2f} dB", flush=True)

    digest = hashlib.sha256(file.read_bytes()).digest()
    task("export as First cut")
    assert "exists" in s.notice and not s.review
    assert hashlib.sha256(file.read_bytes()).digest() == digest
    task("export as Cancelled")
    win.widgets["allow"].emit("clicked")
    job = viewer.job
    s.interrupt()
    wait(lambda: not job.thread.is_alive())
    assert not list(output.glob(".paraglide-*")) and not (output/"Cancelled.mp4").exists()
    assert hashlib.sha256(source.read_bytes()).digest() == original
    task("open that clip")
    assert viewer.timeline.source.path == file and viewer.timeline.edit.start == 0
    task("Set saturation to 110")
    s.stop()
    assert s.review and not s.closed
    win.widgets["deny"].emit("clicked")
    assert not s.closed
    task("export as New")
    file.touch()
    win.widgets["allow"].emit("clicked")
    assert "changed" in s.notice and not (output/"New.mp4").exists()
    assert not exceptions, exceptions
    print("PASS  No overwrite, cancelled export, unchanged source, reopen, close prompt and stale input", flush=True)
finally:
    s.stop(force=True)
