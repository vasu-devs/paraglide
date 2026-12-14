"""Paced replay through the real voice, GTK, task worker and AT-SPI paths."""
import os
import pathlib
import statistics
import subprocess
import sys
import time

from replay import SAMPLES, actions
from paraglide.cli import parse_args
from paraglide.session import Worker, voice_argv
from paraglide.ui import GLib, Overlay

assert os.environ.get("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
name, wav, model, pause, venv, backend, folder, device = sys.argv[1:]
os.environ["PARAGLIDE_VOICE_ENV"] = venv
expected = next(row[3] for row in SAMPLES if row[0] == name)
assert pathlib.Path(wav).is_file() and pathlib.Path(model).is_dir()
target = ["--web", "https://draft.example.test/"] if backend == "web" else ["--target", "Draft editor"]
cfg = parse_args(["--speech-model", model, *target,
                  "--pause", pause, "--hands-free", "--listen", "--device", device])
if backend == "web":
    from web_fixture import offline_window
    window = offline_window(cfg)
else:
    window = Overlay(None, cfg)
session = window.session
fixture = None
lines, dropped, errors, stages = [], [], [], []
exit_code = None


def capture(filename, height=None):
    import cairo
    dest = pathlib.Path(folder)
    dest.mkdir(exist_ok=True, parents=True)
    w, h = window.window.get_size()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, height or h)
    window.window.draw(cairo.Context(surface))
    surface.write_to_png(str(dest/(filename + ".png")))
    return False


def voice(worker, event):
    global exit_code
    kind = event["event"]
    if kind == "exit":
        exit_code = event["code"]
        return
    if kind == "skipped":
        dropped.append(kind)
    if kind == "error":
        errors.append(event["text"])
    session.voice_event(worker, event)
    if kind == "transcript":
        lines.append(event)
        state = session.scene.state
        stages.append((state.text, state.ink, state.scale))
        if folder and name == "opening" and state.text:
            frame = "bigger" if state.scale > 2 else "colour" if state.ink == "#FF5263" else "reply"
            GLib.timeout_add(70, capture, frame, 280)


def pump():
    for _ in range(50):
        if not GLib.MainContext.default().iteration(False):
            break
    time.sleep(.004)


try:
    if backend == "gtk":
        fixture = subprocess.Popen([sys.executable, str(pathlib.Path(__file__).with_name("window.py"))],
                                   stdout=subprocess.PIPE, text=True)
        assert fixture.stdout.readline().strip() == "mapped"
    session.voice = Worker(voice_argv(cfg) + ["--wav", wav, "--realtime"], voice, voice=True)
    deadline = time.monotonic() + 95
    while exit_code is None or session.worker or session.pending:
        if time.monotonic() > deadline or session.review or errors:
            raise RuntimeError((session.caption(), session.notice, errors))
        pump()
    assert exit_code == 0
    until = time.monotonic() + (1.5 if name == "clock" else .35)
    while time.monotonic() < until:
        pump()
    if backend == "web":
        session.submit("Read Status")
        while session.worker and time.monotonic() < deadline:
            pump()
        assert not session.notice and not session.worker
    final = session.scene.state
    if folder and name == "clock":
        capture("clock")
finally:
    session.stop()
    if fixture:
        fixture.terminate()
        stdout, _ = fixture.communicate(timeout=4)

actual = actions(lines)
print(name, "recognized", actual, "dropped", len(dropped), flush=True)
if lines:
    print("Median decoder time", statistics.median(x["elapsed_ms"] for x in lines), "ms", flush=True)
if backend == "web":
    print("WebKit receipt", final.text, flush=True)
    assert final.text == "Draft " + " ".join("Arrow"+move.title() for move in expected)
elif name == "directions":
    moves = [s.split()[1] for s in stdout.splitlines() if s.startswith("direction ")]
    print("GTK button activations", moves, flush=True)
    assert moves == expected
elif name == "clock":
    assert final.clock == "railway" and final.suggestions and final.progress == 3
    print("Clock converted with three checked steps", flush=True)
else:
    assert any(text.startswith("Yes") and ink == "#FFFFFF" for text, ink, _ in stages)
    assert any(text.startswith("Yes") and ink == "#FF5263" for text, ink, _ in stages)
    assert any(text.startswith("Yes") and size > 2. for text, _, size in stages)
    assert not stages[-1][0]
assert not dropped and actual == expected
print("PASS  Paced audio through the live GTK session", name)
