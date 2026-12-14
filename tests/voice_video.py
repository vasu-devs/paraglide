"""Timed end-to-end speech edit. No source frames are saved or exported."""
import os
import pathlib
import sys
import time

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert pathlib.Path.home().name.startswith("paraglide-test-")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.film import identity
from paraglide.film import edit_command
from paraglide.session import Worker, voice_argv
from paraglide.ui import GLib, Overlay

source, wav, model, venv, pause, device = sys.argv[1:]
os.environ["PARAGLIDE_VOICE_ENV"] = venv
original = identity(pathlib.Path(source))
cfg = parse_args(["--listen", "--video", source, "--speech-model", model, "--pause", pause, "--device", device])
window = Overlay(None, cfg)
s = window.session
viewer = s.video
assert not viewer.last_file
steps, errors = [], []
returncode = None


def voice(worker, event):
    global returncode
    if event["event"] == "exit":
        returncode = event["code"]
        return
    if event["event"] in {"skipped", "unclear", "error"}:
        errors.append(event["event"])
    if event["event"] == "transcript":
        print("Voice step", edit_command(event["text"], viewer.timeline),
              "pending", bool(s.review), "recorded before interruption", event["recorded_at"] <= s._speech_cutoff, flush=True)
    s.voice_event(worker, event)


try:
    s.voice = Worker(voice_argv(cfg)+["--wav", wav, "--realtime"], voice, voice=True)
    deadline = time.monotonic()+55
    while returncode is None or viewer.job or viewer.pending:
        if time.monotonic() > deadline:
            raise AssertionError((s.caption(), errors, steps))
        for _ in range(50):
            if not GLib.MainContext.default().iteration(False):
                break
        if viewer.pending:
            # Approve only these two in-memory operations on this exact cut.
            assert len(steps) < 2
            assert viewer.pending == [("cut", 950.), ("after", None)][len(steps)], viewer.pending
            assert "15:50.000" in s.review and not window.review_blocked
            if not viewer.job:
                assert viewer.frame
                steps.append(viewer.pending)
                window.widgets["allow"].emit("clicked")
        time.sleep(.005)
    assert not errors and returncode == 0, (returncode, errors)
    print("Editing reviews", steps, "dropped", len(errors), flush=True)
    assert steps == [("cut", 950.), ("after", None)]
    assert viewer.timeline.edit.start == 950. and viewer.timeline.edit.cut is None
    assert viewer.timeline.edit.end == viewer.timeline.source.duration
    assert viewer.last_file is None and original == identity(pathlib.Path(source))
    print("PASS  Voice to playhead, 15:50 review, kept the second part in memory, source intact")
finally:
    s.stop(force=True)
