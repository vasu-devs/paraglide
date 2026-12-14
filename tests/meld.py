"""Optional read-only check against Meld, a separately maintained GTK app."""
import os
import pathlib
import subprocess
import sys
import time

assert os.environ.get("GDK_BACKEND") == "broadway"
assert not os.getenv("WAYLAND_DISPLAY") and not os.getenv("DISPLAY")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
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
    task = Task(d, {"screen": [0,0,1024,768], "target": "Meld"},
                lambda kind, **payload: events.append((kind, payload)))
    task.run(sequence("Point to Folder"))
    kind, payload = events[-1]
    assert kind == "marks" and payload["marks"][0]["kind"] == "point"
    assert payload["marks"][0]["box"] == button.rect.relative(task.screen)
    print("PASS  Located the real Folder toggle in Meld", button.rect)
finally:
    if proc.poll() is None:
        proc.terminate()
    proc.wait(4)
