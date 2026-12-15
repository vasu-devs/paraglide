"""Read-only smoke test for system or app-local private desktop helpers.

The outer GTK display has no connected client. This checks display identity,
frame capture, recognition, refusal and cleanup without delivering any input.
"""
from pathlib import Path
import os
import shutil
import sys
import time

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home() == Path(os.environ["XDG_RUNTIME_DIR"])
assert Path.home().name.startswith("paraglide-test-")

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from paraglide.cli import parse_args
from paraglide.ui import GLib, Overlay


def wait(check, session, timeout=12):
    end = time.monotonic()+timeout
    while not check():
        if session.closed or time.monotonic() >= end:
            raise AssertionError((session.notice, session.review, session.caption()))
        for _ in range(40):
            if not GLib.MainContext.default().iteration(False):
                break
        time.sleep(.01)


def compare_icons(s, d):
    """Compare proposals on an unmodified Meld window with independent AT-SPI bounds."""
    s.submit("Show controls")
    wait(lambda: not s.worker, s)
    buttons = {s.numbers[m.text][1].casefold(): m.box for m in s.scene.state.marks}
    s.submit("Clear")
    for label in ("file", "folder", "version control"):
        assert label in buttons, list(buttons)
        left, top, width, height = buttons[label]
        s.submit(f"Click the {label} icon")
        wait(lambda: s.review or not s.worker, s, 95)
        assert "vision model" in s.review and d.preview, (s.notice, s.review)
        action = d.preview[2]
        assert action["op"] == "click"
        x, y = action["points"]
        assert left <= x/d.width < left+width and top <= y/d.height < top+height, (label, buttons[label], x, y)
        s.respond(False)
        wait(lambda: not s.worker and not s.review, s)
        assert not d.preview
        print("PASS  Model proposal in Meld's", label, "button at", (x, y), flush=True)
    s.submit("Click the purple hexagon")
    wait(lambda: s.review or not s.worker, s, 95)
    assert not s.review and not d.preview and "one clear match" in s.notice, (s.notice, s.review)
    print("PASS  No proposal for a missing object in Meld", flush=True)


def check_readback(app, synthetic=False, label="meld", vision=False):
    options = ["--vision", "--local"] if vision else ["--size", "1024x640"]
    win = Overlay(None, parse_args(["control", *options, "--", *app]))
    s = win.session
    d = s.desk
    # Treat any attempt at input as a test failure, even within the private server.
    blocked = []
    def reject(*args, **kwargs):
        blocked.append(True)
        raise AssertionError("This smoke test must not send input.")
    d.events = d.xtest.fake_input = reject
    try:
        if vision:
            proc = s.model_host.process
            print("Model host", proc.pid, time.strftime("%FT%T"), s.model_host.port, flush=True)
        wait(lambda: d.had_client and d.surface and d.properties("_NET_ACTIVE_WINDOW")[0], s)
        d.check_server()
        assert d.env["DBUS_SESSION_BUS_ADDRESS"] != os.environ["DBUS_SESSION_BUS_ADDRESS"]
        assert d.env["HOME"] != os.environ["HOME"]
        assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
        if synthetic:
            wait(lambda: '"mapped"' in log.read_text() if log.is_file() else False, s)
            win.open_lips()
            assert win.silent.active and not win.viewer.enter() and not win.viewer.manual
            assert not d.buttons and not d.keys and not win.silent.job
            win.widgets["lip_close"].emit("clicked")
            s.submit("left", source="lips")
            wait(lambda: s.review or not s.worker, s)
            assert s.review and not d.keys
            s.respond(False)
            wait(lambda: not s.worker, s)
            assert not blocked and not d.preview and not d.keys
            print("PASS  Silent input blocked manual control and a declined key stayed out of the private app", flush=True)
            s.submit('Find text "Drawing board"')
            wait(lambda: s.worker is None, s)
            assert s.scene.state.marks, s.notice
            x, y, w, h = s.scene.state.marks[0].box
            assert .39 < x < .45 and .06 < y < .12 and w > .16 and h > .02
            s.submit("click text Drawing board")
            wait(lambda: s.review or s.worker is None, s)
            assert s.review and "Drawing board" in s.review, s.notice
            s.respond(False)
            assert not s.review and not d.preview and not d.keys and not d.buttons
            print("PASS  Real private X server, GTK pixels, text recognition, refused input", flush=True)
            s.submit("Show the controls.", source="speech")
            wait(lambda: s.worker is None, s)
            id_, = [key for key, (_, label, _) in s.numbers.items() if label == "Subject"]
            name = "zero one two three four five six seven eight nine".split()[int(id_)]
            s.submit(f"Circle number {name}.", source="speech")
            wait(lambda: s.worker is None, s)
            mark, = s.scene.state.marks
            assert (mark.kind, mark.text) == ("circle", "Subject"), mark
            # The same field at the same path is no longer in the same document.
            log.with_suffix(".change").touch()
            wait(lambda: '"changed"' in log.read_text(), s)
            s.submit(f"Set number {name} to blocked", source="speech")
            wait(lambda: s.review or s.worker is None, s)
            assert not s.numbers and not s.review and "numbers changed" in s.notice, (s.review, s.notice)
            assert "blocked" not in log.read_text()
            print("PASS  Spoken control number located Subject and expired on a document change", flush=True)
        else:
            wait(lambda: label in d.identity({"op":"key"})[1].casefold(), s)
            s.submit("List windows")
            wait(lambda: s.worker is None, s)
            assert label in s.scene.state.text.casefold(), (s.notice, s.scene.state.text)
            if vision:
                compare_icons(s, d)
            if app[0] == "gnome-text-editor":
                s.submit("Show controls")
                wait(lambda: s.worker is None, s)
                assert s.numbers, (s.notice, s.scene.state.text)
                marks = s.scene.state.marks
                assert len({m.box[0] for m in marks}) >= 3, marks
                key, _ = d.identity({"op":"key"})
                x, y, w, h = key[4:8]
                assert all(x <= round(m.box[0]*d.width) < x+w and y <= round(m.box[1]*d.height) < y+h
                           for m in marks), (x, y, w, h, marks)
                print("PASS  GTK 4 exposed", len(s.numbers), "actionable controls inside its frame", flush=True)
            print("PASS  Mapped and identified on the private accessibility bus", app[0], flush=True)
    finally:
        s.stop(force=True)
        assert not blocked and all(p.poll() is not None for p in d.processes)
        assert not Path(d.folder.name).exists()
        if vision:
            assert proc.poll() is not None


if sys.argv[1:] == ["--meld-vision"]:
    check_readback(["meld"], vision=True)
    sys.exit(0)

log = Path.home()/"events.jsonl"
check_readback([sys.executable, str(root/"tests/controlled_app.py"), str(log)], True)
if shutil.which("meld"):
    check_readback(["meld"])
if shutil.which("gnome-text-editor"):
    sample = Path.home()/"paraglide-sample.txt"
    sample.write_text("Hello, ParaGlide.")
    check_readback(["gnome-text-editor", "--standalone", str(sample)], label="paraglide-sample")
    assert sample.read_text() == "Hello, ParaGlide."
print("PASS  Private process shutdown and no input events", flush=True)
