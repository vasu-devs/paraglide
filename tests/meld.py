"""Optional read-only check against Meld, a separately maintained GTK app."""
import os
import pathlib
import subprocess
import sys
import time

root = pathlib.Path(__file__).resolve().parents[1]
nested = sys.argv[1:2] == ["--nested"]
if sys.flags.optimize:
    raise SystemExit("Run with assertions enabled.")
assert not os.getenv("DISPLAY")
assert pathlib.Path.home().name.startswith("paraglide-test-")
if nested:
    assert root == pathlib.Path("/app") and pathlib.Path("/run/paraglide-test").is_dir()
    assert not pathlib.Path("/dev/input").exists() and not pathlib.Path("/run/user").exists()
    assert os.environ["XDG_RUNTIME_DIR"] == "/run/pg" and os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    assert os.environ["GDK_BACKEND"] == "wayland" and sys.argv[2] in {"1", "1.25"}
    screen = [0, 0, round(1280/float(sys.argv[2])), round(800/float(sys.argv[2]))]
else:
    assert os.environ.get("GDK_BACKEND") == "broadway" and not os.getenv("WAYLAND_DISPLAY")
    screen = [0, 0, 1024, 768]
sys.path.insert(0, str(root))
from paraglide.desktop import Desktop
from paraglide.intent import Command, Problem, sequence
from paraglide.task import Task

d = Desktop()
proc = subprocess.Popen(["meld"])
try:
    deadline = time.monotonic() + 20
    while True:
        try:
            snap = d.observe("Meld")
            button = snap.resolve(Command("mark", "Folder"))
            if snap.target.pid != proc.pid:
                raise RuntimeError("Not the disposable Meld instance.")
            break
        except Problem:
            if proc.poll() is not None or time.monotonic() > deadline:
                raise
            time.sleep(.25)
    events = []
    task = Task(d, {"screen": screen, "target": "Meld"},
                lambda kind, **payload: events.append((kind, payload)))
    task.run(sequence("Point to Folder"))
    kind, payload = events[-1]
    assert kind == "marks" and payload["marks"][0]["kind"] == "point"
    assert payload["marks"][0]["box"] == button.rect.relative(task.screen)
    print("PASS  Located the real Folder toggle in Meld", button.rect)
    if nested:
        from paraglide.planner import window_pixels
        rect = snap.bounds
        assert rect and rect.x > 0 and rect.y > 0 and button.rect.intersect(rect) == button.rect
        frame = window_pixels(snap, task.screen)
        assert frame.size == (rect.w, rect.h), (frame.size, rect)
        x, y = button.rect.x-rect.x, button.rect.y-rect.y
        tile = frame.crop((x, y, x+button.rect.w, y+button.rect.h))
        lo, hi = tile.convert("L").getextrema()
        assert hi-lo > 60, "The labelled button area was empty"
        print("PASS  Hyprland vision captured the active Meld rectangle in memory", frame.size)
finally:
    if proc.poll() is None:
        proc.terminate()
    proc.wait(4)
