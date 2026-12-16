"""Real GTK render and session checks, on a private, disconnected display."""
import json
import os
import pathlib
import subprocess
import sys
import time

import cairo

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide import paint
from paraglide.cli import parse_args
from paraglide.ui import GLib, Overlay

assert os.getenv("GDK_BACKEND") == "broadway" and not os.getenv("DISPLAY")
assert not os.getenv("WAYLAND_DISPLAY")
dest = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path.home()/"frames"
dest.mkdir(exist_ok=True, parents=True)
config = parse_args(["--target", "Draft editor", "--export-dir", str(dest)])
win = Overlay(None, config)
s = win.session


def drain(delay=.15):
    finish = time.monotonic()+delay
    while time.monotonic() < finish:
        for _ in range(50):
            if not GLib.MainContext.default().iteration(False):
                break
        time.sleep(.005)


def entered(text):
    s.editor = True
    win.refresh()
    win.entry.set_text(text)
    win.entry.emit("activate")
    drain(.1)


def wait(predicate, timeout=7):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        drain(.03)
        if predicate():
            return
    raise AssertionError((s.caption(), s.notice, s.review, s.scene.state))


def capture(name):
    drain(.12)
    w, h = win.window.get_size()
    if name in {"ask", "hear", "red", "review"}:
        h = 285
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    win.window.draw(cr)
    surf.write_to_png(str(dest / f"{name}.png"))
    print("GTK frame", name, w, h, s.caption(), flush=True)


def check_wrapped_reply():
    text = ("Only the private desktop. I found 20 clickable controls and 1 editable field. "
            "Vision is on for one active window. Say “Show controls” to see available targets.")
    for width in (400, 560, 608, 720):
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 800, 230)
        cr = cairo.Context(surface)
        paint.bubble(cr, text, 400, 10, width, "#FFFFFF", "#10242B")
        surface.flush()
        pixels = memoryview(surface.get_data()).cast("I")
        xs = [i % 800 for i, pixel in enumerate(pixels) if pixel & 0xffffff == 0xffffff]
        assert xs and abs(min(xs)+max(xs)-800) <= 10, (width, min(xs), max(xs))
    print("PASS  Wrapped reply stayed centred at four widths", flush=True)


check_wrapped_reply()
fixture = subprocess.Popen([sys.executable, str(ROOT / "tests/window.py")], stdout=subprocess.PIPE)
try:
    assert fixture.stdout.readline().strip() == b"mapped"
    drain(.55)
    assert win.entry.is_visible()
    assert not win.region.contains_point(win.w//2, win.h//2)
    assert win.region.contains_point(win.w//2 + 40, 86)
    capture("ask")
    entered("Can you see my screen?")
    wait(lambda: not s.worker)
    assert "protected fields" in s.scene.state.text and not s.review
    entered("Can you hear me?")
    assert not win.entry.is_visible() and s.scene.state.text.startswith("Yes")
    capture("hear")
    entered("Write that in red")
    entered("Make it way bigger")
    assert s.scene.state.ink == "#FF5263" and s.scene.state.scale > 2.
    capture("red")
    entered("Get rid of that")
    assert not s.scene.state.text
    entered("Draw a clock")
    entered("Show me ideas for a Swiss railway clock")
    assert s.scene.state.suggestions
    entered("Apply those")
    wait(lambda: s.scene.state.progress == 3)
    assert s.scene.state.clock == "railway"
    capture("railway")
    entered("Export SVG")
    assert max(dest.glob("ParaGlide-*.svg")).stat().st_mode & 0o777 == 0o600
    entered("Draw a diagram of ParaGlide with Voice, Text and Screen")
    entered("Add Whisper and Silence detection under Voice")
    capture("diagram")
    assert len(s.scene.state.diagram) == 6
    entered("Start a live diagram of Studio")
    s.submit("The three components are Sound, Picture and Lighting.", source="speech")
    s.submit("Sound includes the Microphone and the Mixer.", source="speech")
    s.submit("Press Send.", source="speech")
    assert s.worker is None and not s.review and s.caption() == "Live map"
    assert s.scene.state.diagram[-2:] == (("Microphone", 1), ("Mixer", 1))
    capture("live-map")
    original_tree = s.scene.state.diagram
    entered("Rename branch Sound to Audio")
    assert s.scene.state.diagram[1] == ("Audio", 0)
    entered("Move branch Mixer under Picture")
    assert s.scene.state.diagram[-1] == ("Mixer", 2)
    entered("Remove branch Picture")
    assert len(s.scene.state.diagram) == 4 and s.scene.state.mapping
    for _ in range(3):
        entered("Undo")
    assert s.scene.state.diagram == original_tree
    print("PASS  Renamed and moved a branch, removed a subtree and undid each change", flush=True)
    entered("Finish the diagram")
    assert not s.scene.state.mapping and len(s.scene.state.diagram) == 6
    entered("Export Excalidraw")
    board = max(dest.glob("ParaGlide-*.excalidraw"))
    assert board.stat().st_mode & 0o777 == 0o600
    data = json.loads(board.read_bytes())
    assert not data["files"] and len(data["elements"]) == 17
    assert [n["originalText"] for n in data["elements"] if n["type"] == "text"] == [
        name for name, _ in s.scene.state.diagram]
    assert "Press Send" not in board.read_text()
    print("PASS  Owner-only Excalidraw file with six editable labels and five connectors", flush=True)
    print("PASS  Live map grew from spoken sentences and ignored app actions", flush=True)
    entered("Clear")
    entered("Set the subject to Flight plan")
    wait(lambda: s.worker is None)
    assert not s.notice, s.notice
    assert "Updated" in s.scene.state.text
    entered("Read Subject")
    wait(lambda: s.worker is None)
    assert s.scene.state.text == "Flight plan", (s.notice, s.scene.state)
    entered("Circle Send")
    wait(lambda: s.worker is None)
    assert s.scene.state.marks[0].text == "Send"
    capture("circle")
    entered("Press Send")
    wait(lambda: s.review)
    assert "Send" in s.review
    capture("review")
    s.submit("Yes, send it", source="speech")
    assert s.review
    win.widgets["deny"].emit("clicked")
    assert s.worker is None
    entered("Press Send")
    wait(lambda: s.review)
    win.widgets["allow"].emit("clicked")
    wait(lambda: s.worker is None)
    drain(.25)
    entered("Read Status")
    wait(lambda: s.worker is None)
    assert s.scene.state.text == "Local test 1", (s.notice, s.scene.state)
    entered("Watch Status")
    wait(lambda: s.worker is not None)
    worker = s.worker
    entered("Say New request")
    s.task_event(worker, {"event": "say", "text": "late"})
    drain(.3)
    assert s.scene.state.text == "New request"
    assert worker.process.poll() is not None
    stamp = time.monotonic()
    s.voice = object()
    s.submit("Say Typed instruction")
    s.voice_event(s.voice, {"event":"transcript", "text":"Say stale microphone input", "recorded_at":stamp})
    s.voice = None
    assert s.scene.state.text == "Typed instruction"
    s.escape()
    assert not s.closed and win._keyboard
    drain(.75)
    assert not win._keyboard
    s.escape()
    s.escape()
    assert s.closed
    print("PASS  GTK command entry, correction, SVG, diagram, app edits, review, interrupts, double Esc", flush=True)
finally:
    if not s.closed:
        s.stop()
    fixture.terminate()
    fixture.wait(5)
