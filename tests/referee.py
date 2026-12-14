"""Exercise the native scoreboard with no physical capture or desktop input."""
import argparse
from pathlib import Path
import os
import subprocess
import sys
import time
from unittest.mock import patch

import cairo

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-test-")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.rounds import Round
from paraglide.ui import GLib, Overlay
from paraglide import hand_stream

p = argparse.ArgumentParser()
p.add_argument("--reference", type=Path, help="Local 1280×720 recording of the presentation")
p.add_argument("--examples", type=Path, help="Optional two-player MediaPipe test reel")
p.add_argument("--snapshot", type=Path, help="Save just the generated test pattern and scoreboard")
p.add_argument("--correction", type=Path, nargs=2, metavar=("WAV", "MODEL"),
               help="Replay a recorded two-sign correction and a cached speech model on the second throw.")
options = p.parse_args()
errors = []
def exception(cls, exc, tb):
    errors.append(str(exc))
    sys.__excepthook__(cls, exc, tb)


sys.excepthook = exception


def pump(delay=.04):
    deadline = time.monotonic()+delay
    while time.monotonic() < deadline:
        for _ in range(20):
            if not GLib.MainContext.default().iteration(False):
                break
        assert not errors, errors
        time.sleep(.004)


def wait(check, timeout=8):
    until = time.monotonic()+timeout
    while not check():
        assert time.monotonic() < until, (s.status, s.notice, s.review, v.position, v.board.rounds)
        pump()
    pump()


def enter(text):
    s.editor = True
    win.refresh()
    win.entry.set_text(text)
    win.entry.emit("activate")
    pump()
    assert not s.worker


def click(name):
    assert win.widgets[name].get_visible(), (name, s.review, s.notice)
    win.widgets[name].emit("clicked")
    pump()


def stopped(job):
    wait(lambda: not job.thread.is_alive())
    assert not job.processes


def create(*argv):
    global win, s, v
    win = Overlay(None, parse_args(["referee", *argv]))
    s, v = win.session, win.viewer
    wait(lambda: not v.job)


test_clip = Path.home()/"two-sides.mp4"
ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-filter_threads", "1"]
subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc2=size=640x320:rate=12:duration=2",
                "-an", "-threads:v", "1", "-c:v", "libx264", str(test_clip)], check=True, timeout=15)

# A test failure must never fall back to a real device.
with patch.object(hand_stream, "camera_input", side_effect=AssertionError("No camera in tests")) as device:
    create("--video", str(test_clip))
    try:
        assert v.frame is not None and not v.playing
        enter("Name left Taylor")
        enter("Name right Kai")
        click("award_l")
        s.submit("Score right.", "speech")
        click("draw_game")
        assert v.board.names == ["Taylor", "Kai"] and v.board.totals == (1, 1)
        assert v.board.rounds[-1] == Round("draw")
        click("reverse")
        assert len(v.board.rounds) == 2
        s.submit("Record left rock and right paper.", "speech")
        assert v.board.rounds[-1] == Round("right", "rock", "paper", True)
        assert "Kai wins" in v.result() and "rock vs paper (manual)" in v.result()
        click("reverse")
        assert len(v.board.rounds) == 2
        s.submit("Reset scores", "speech")
        assert s.review and "Clear" in s.review
        s.submit("Yes", "speech")
        click("deny")
        assert v.board.totals == (1, 1)
        enter("Seek to 00:01")
        wait(lambda: not v.job)
        assert v.position == 1 and v.frame
        if options.snapshot:
            pump(.15)
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, win.window.get_allocated_width(),
                                         win.window.get_allocated_height())
            win.window.draw(cairo.Context(surface))
            surface.write_to_png(str(options.snapshot))
        enter("Reset scores")
        click("allow")
        assert not v.board.rounds and not s.review
        print("PASS  Name, seek, typed and spoken points, draw, undo, clearing declined then approved", flush=True)
    finally:
        s.stop(force=True)
    create("--camera", "/dev/video982")
    try:
        assert v.frame is None
        s.submit("Start scoring", "speech")
        assert s.review and "/dev/video982" in s.review
        s.submit("Yes.", "speech")
        assert s.review and not v.job
        click("deny")
        assert not s.review and not v.playing
        click("capture")
        v.pending = ("camera", time.monotonic()-1)
        click("allow")
        assert not v.playing and not v.frame and not s.review
        assert not device.called
        print("PASS  Camera stays closed on launch, spoken yes, denial and expired approval", flush=True)
        if options.reference or options.examples:
            device.side_effect = None
            device.return_value = [*ffmpeg, "-re", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=12"]
            click("capture")
            click("allow")
            job = v.job
            wait(lambda: bool(v.frame) and v.position > .3, timeout=35)
            assert v.playing and s.status == "Camera on" and device.call_count == 1
            v.hide_camera()
            stopped(job)
            assert not v.playing and not v.frame and not v.timer
            click("capture")
            assert s.review and device.call_count == 1
            click("deny")
            print("PASS  Generated live feed after review, hiding clears preview, closes both workers and re-arms consent", flush=True)
    finally:
        s.stop(force=True)
    device.side_effect = AssertionError("Recordings never open a camera")
    if options.examples:
        create("--video", str(options.examples))
        try:
            click("capture")
            job = v.job
            wait(lambda: not v.job, timeout=65)
            stopped(job)
            assert v.board.rounds == [
                Round("left", "rock", "scissors"), Round("right", "rock", "paper"),
                Round("left", "scissors", "paper"), Round("draw", "scissors", "scissors")], v.board.rounds
            assert v.board.totals == (2, 1)
            print("PASS  MediaPipe example reel, three wins and a draw, ignored a pose swap and a pointing finger", flush=True)
        finally:
            s.stop(force=True)
    if options.reference:
        create("--video", str(options.reference), "--court", "616,258,328,164")
        try:
            fp = v.source.fingerprint
            enter("Seek to 12:53")
            wait(lambda: not v.job)
            assert v.position == 773
            click("capture")
            job = v.job
            wait(lambda: v.position >= 789, timeout=75)
            click("capture")
            stopped(job)
            assert v.board.rounds == [Round("right", "paper", "scissors")], v.board.rounds
            assert v.board.totals == (0, 1)
            print("PASS  Recording 12:53–13:09 first throw scored, obscured second throw left unscored", flush=True)
            if options.correction:
                from paraglide.session import Worker, voice_argv
                wav, snapshot = options.correction
                assert wav.is_file() and snapshot.is_dir()
                s.config.speech_model = str(snapshot)
                received = []
                def audio(worker, event):
                    if event["event"] in ("error", "skipped", "transcript", "exit"):
                        received.append(event)
                    if event["event"] != "exit":
                        s.voice_event(worker, event)
                s.voice = Worker(voice_argv(s.config)+["--wav", str(wav), "--realtime"], audio, voice=True)
                wait(lambda: received and received[-1]["event"] == "exit", timeout=32)
                assert [e["event"] for e in received] == ["transcript", "exit"] and not received[-1]["code"]
                s.disable_voice(wait=True)
                assert v.board.rounds[-1] == Round("right", "scissors", "rock", True)
                assert "scissors vs rock (manual)" in v.result()
                print("PASS  Timed speech supplied both signs, scoreboard computed the winner", flush=True)
            else:
                enter("Score right")
                assert v.board.rounds[-1].left == ""
            assert v.board.totals == (0, 2)
            assert v.source.fingerprint == fp
            v.source.verify()
            print("PASS  Explicit manual correction, 0–2. Original recording unchanged.", flush=True)
        finally:
            s.stop(force=True)
assert not errors
