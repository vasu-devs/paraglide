"""Search an entire local copy of the presentation. No frames saved."""
import os
from pathlib import Path
import sys
import time

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.film import identity, timecode
from paraglide.ui import GLib, Overlay

src = Path(sys.argv[1]).resolve()
before = identity(src)
window = Overlay(None, parse_args(["--video", str(src)]))
s = window.session
viewer = s.video
t = viewer.timeline
initial = t.edit


def wait(check, seconds=12):
    end = time.monotonic()+seconds
    while not check():
        assert time.monotonic() < end and not s.review, (s.notice, s.caption())
        for _ in range(50):
            if not GLib.MainContext.default().iteration(False):
                break
        time.sleep(.01)


try:
    wait(lambda: viewer.frame and not viewer.job)
    assert 1789 <= t.source.duration <= 1791, "Use the complete, original broadcast timeline."
    checks = [
        ("Find the spot in the video where there's a man wearing sunglasses on a stage", 746, 753),
        ("Find a scene with a clock with a red second hand", 848, 1015),
        ("Find a shot of a desktop with a Gmail message", 527, 615),
        ("Find a frame showing a screenshot of a flowchart with colorful boxes", 620, 706),
        ("Find a scene with a video editing timeline", 1090, 1205),
    ]
    index = None
    mismatches = []
    for query, earliest, latest in checks:
        start = time.monotonic()
        s.submit(query)
        wait(lambda: not viewer.job, 120)
        assert viewer.matches and viewer.frame and viewer.scene_index, (s.notice, query)
        assert t.position == viewer.matches[0]
        print("Closest", query, timecode(t.position), "seconds", round(time.monotonic()-start, 2),
              "of", len(viewer.scene_index["times"]), "frames", flush=True)
        if not earliest <= t.position <= latest:
            mismatches.append((query, t.position, viewer.matches))
        if index is not None:
            assert viewer.scene_index is index
        index = viewer.scene_index
    s.submit("Next match")
    wait(lambda: not viewer.job)
    assert t.position == viewer.matches[1]
    s.submit("Previous match")
    wait(lambda: not viewer.job)
    assert t.position == viewer.matches[0]
    assert t.edit == initial and not viewer.unsaved
    s.submit("Clear matches")
    assert not viewer.matches and not viewer.scene_index
    s.submit("Find a shot of a garden")
    job = viewer.job
    wait(lambda: job.processes)
    children = list(job.processes)
    s.interrupt()
    wait(lambda: not job.thread.is_alive())
    assert not viewer.job and not viewer.matches and all(p.poll() is not None for p in children)
    assert identity(src) == before and not viewer.last_file
    print("PASS  In-memory search reuse, previous/next, clear, cancel and source identity", flush=True)
    assert not mismatches, mismatches
    print("PASS  Five independently specified time ranges, each hit by the top-ranked shot", flush=True)
finally:
    s.stop(force=True)
