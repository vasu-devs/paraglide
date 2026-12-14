"""Real app input on a new Xvfb, viewed through a headless Wayland compositor."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

assert os.environ.get("WLR_BACKENDS") == "headless"
assert os.environ.get("GDK_BACKEND") == "wayland" and not os.getenv("DISPLAY")
assert Path(os.environ["SWAYSOCK"]).parent == Path.home() == Path(os.environ["XDG_RUNTIME_DIR"])
assert Path.home().name.startswith("paraglide-test-")

from PIL import Image
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from paraglide.cli import parse_args
from paraglide.ui import Gdk, GLib, Overlay

log = Path.home()/"events.jsonl"
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def drain(delay=.1):
    until = time.monotonic()+delay
    while time.monotonic() < until:
        for _ in range(20):
            if not GLib.MainContext.default().iteration(False):
                break
        time.sleep(.004)


def records():
    if not log.exists():
        return []
    return [json.loads(x) for x in log.read_text().splitlines() if x]


def wait(fn, timeout=7):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        drain(.025)
        if fn():
            return
        if session.closed:
            break
    raise AssertionError((session.notice, session.review, session.status, records()[-10:]))


def capture(name):
    drain(.18)
    data = subprocess.check_output(["grim", "-t", "ppm", "-"], timeout=4)
    frame = Image.open(io.BytesIO(data)).convert("RGB")
    if dest:
        dest.mkdir(parents=True, exist_ok=True)
        frame.save(dest/(name+".png"))
    return frame


def review(text):
    session.editor = True
    win.refresh()
    win.entry.set_text(text)
    win.entry.emit("activate")
    wait(lambda: session.review)
    assert not win.review_blocked and win.widgets["allow"].is_visible(), session.review


def approved(text):
    review(text)
    win.widgets["allow"].emit("clicked")
    wait(lambda: not session.worker)
    assert not session.notice, (text, session.notice)


@contextmanager
def desktop(*argv):
    global win, session, guest
    win = Overlay(None, parse_args(["control", "--size", "1024x640", "--", *argv]))
    session, guest = win.session, win.session.desk
    try:
        assert not os.getenv("DISPLAY") and os.getenv("WAYLAND_DISPLAY")
        assert guest.env["DISPLAY"].startswith(":") and "WAYLAND_DISPLAY" not in guest.env
        assert guest.env["DBUS_SESSION_BUS_ADDRESS"] != os.environ["DBUS_SESSION_BUS_ADDRESS"]
        assert guest.env["HOME"] != os.environ["HOME"] and Path(guest.env["HOME"]).is_dir()
        assert guest.env["XDG_RUNTIME_DIR"] != os.environ["XDG_RUNTIME_DIR"]
        assert Path(guest.env["XAUTHORITY"]).stat().st_mode & 0o777 == 0o600
        guest.check_server()
        wait(lambda: guest.had_client and guest.surface and guest.properties("_NET_ACTIVE_WINDOW")[0])
        drain(.6)
        yield
    finally:
        session.stop(force=True)
        drain()
        assert all(p.poll() is not None for p in guest.processes)
        assert not Path(guest.folder.name).exists()
        print("PASS  Private server, bus, window manager and app exited", flush=True)


with desktop(sys.executable, str(root/"tests/controlled_app.py"), str(log)):
    wait(lambda: ["mapped", 1024, 640] in records())
    assert guest.identity({"op":"key"})[1] == "Drawing board"
    assert session.screen == [0, 0, 1024, 640]
    neutral = capture("private")
    assert sum(r > 220 and g > 230 and b > 226 for r, g, b in neutral.getdata()) > 400_000
    session.submit("show grid")
    grid = capture("private-grid")
    assert neutral.tobytes() != grid.tobytes()
    session.submit("hide grid")
    review("click at 22 55")
    assert "Drawing board" in session.review and session.aim
    win.widgets["deny"].emit("clicked")
    drain()
    assert not any(row[0] == "press" for row in records())
    assert guest.preview is None and session.worker is None
    approved("click at twenty-two percent, fifty-five percent")
    wait(lambda: ["press", 1, 225, 351] in records())
    approved("right-click at 520 380 pixels")
    wait(lambda: ["release", 3, 520, 380] in records())
    approved("middle click at 23 67")
    wait(lambda: any(row[:2] == ["release", 2] for row in records()))
    approved("double click at 34 55")
    wait(lambda: ["double", 1] in records())
    print("PASS  Actual GTK button events, denied input and double-click", flush=True)

    review("drag from 152 260 to 852 474 pixels")
    assert session.aim.kind == "arrow"
    capture("private-review")
    win.widgets["allow"].emit("clicked")
    wait(lambda: not session.worker)
    wait(lambda: ["release", 1, 852, 474] in records())
    assert ["press", 1, 152, 260] in records()
    assert len([row for row in records() if row[0] == "motion"]) >= 3
    drawn = capture("private-drawn")
    assert sum(r < 35 and 105 < g < 152 and 159 < b < 213
               for r, g, b in drawn.getdata()) > 2500
    session.submit("scroll down")
    wait(lambda: not session.worker)
    wait(lambda: any(row[0] == "wheel" for row in records()))
    print("PASS  Rendered line on an unlabelled canvas and received wheel input", flush=True)

    review("drag from 12 53 to 75 80")
    win.widgets["allow"].emit("clicked")
    wait(lambda: bool(guest.buttons))
    session.interrupt()
    drain(.45)
    assert not guest.buttons and not guest.keys and session.worker is None
    assert not guest.root.query_pointer().mask & guest.X.Button1Mask

    approved("click at 160 74 px")
    approved('Type "São Paulo · 東京"')
    wait(lambda: ["text", "São Paulo · 東京"] in records())
    approved("press Ctrl+S")
    wait(lambda: ["save"] in records())
    session.submit("left then right then up then down")
    wait(lambda: not session.worker)
    assert [row[1] for row in records() if row[0] == "key"] == ["Left", "Right", "Up", "Down"]
    print("PASS  Cancellable drag, released inputs, Unicode clipboard, shortcuts and ordered arrows", flush=True)

    session.submit("read Subject")
    wait(lambda: not session.worker)
    assert session.scene.state.text == "São Paulo · 東京", (session.notice, session.scene.state)
    session.submit("clear")
    print("PASS  Accessibility can independently read back the edited field on the guest bus", flush=True)

    session.submit('Find text "Drawing board"')
    wait(lambda: not session.worker, 12)
    assert session.scene.state.marks and not session.notice, session.notice
    bx, by, bw, bh = session.scene.state.marks[0].box
    assert .395 < bx < .44 and .07 < by < .12 and .15 < bw < .27 and .02 < bh < .06
    capture("private-label")
    approved("click text Drawing board")
    assert any(row[:2] == ["press", 1] and 420 < row[2] < 650 and 55 < row[3] < 90 for row in records())
    presses = [row for row in records() if row[0] == "press"]
    review("click text Drawing board")
    log.with_suffix(".rename").touch()
    wait(lambda: ["renamed"] in records())
    drain(.18)
    win.widgets["allow"].emit("clicked")
    wait(lambda: not session.worker)
    assert "changed" in session.notice and [row for row in records() if row[0] == "press"] == presses
    session.submit("Clear")
    print("PASS  OCR located and clicked painted text, then rejected a changed label", flush=True)

    # Feed GTK events only to the viewer widget. Check end-to-end delivery
    # at the guest window, including release on loss of viewer focus.
    for kind, signal in [(Gdk.EventType.BUTTON_PRESS, "button-press-event"),
                         (Gdk.EventType.BUTTON_RELEASE, "button-release-event")]:
        event = Gdk.Event.new(kind)
        event.x, event.y = win.w*.75, win.viewer.header+(win.h-win.viewer.header)*.75
        event.button = 1
        win.canvas.emit(signal, event)
    wait(lambda: ["release", 1, 768, 480] in records())
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.keyval = Gdk.KEY_Down
    win.window.emit("key-press-event", event)
    wait(lambda: records().count(["key", "Down"]) == 2)
    win.viewer.leave()
    assert not guest.keys and not guest.buttons
    print("PASS  Manual takeover, mapped viewer coordinates and key release", flush=True)

    review("press Ctrl+S")
    log.with_suffix(".change").touch()
    wait(lambda: ["changed"] in records() and guest.identity({"op":"key"})[1] == "Replaced document")
    win.widgets["allow"].emit("clicked")
    wait(lambda: not session.worker)
    assert "changed" in session.notice and records().count(["save"]) == 1, session.notice
    session.stop()
    assert session.closing_desk and not session.closed
    win.widgets["deny"].emit("clicked")
    drain()
    assert not session.closed and guest.is_running()
    session.stop()
    win.widgets["allow"].emit("clicked")
    assert session.closed and guest.closed
    print("PASS  Stale approval rejected, close cancelled, then confirmed", flush=True)

document = Path.home()/"example.txt"
document.write_text("")
with desktop("mousepad", "--disable-server", str(document)):
    sample = "A quick flight from Zürich to 東京."
    approved('Type "'+sample+'"')
    approved("press Ctrl+S")
    wait(lambda: document.read_text().rstrip("\n") == sample)
    assert document.read_text() in (sample, sample+"\n")
    capture("mousepad")
    print("PASS  Mousepad saved the exact approved Unicode line on disk", flush=True)
