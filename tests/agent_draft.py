"""Check GNOME Text Editor's changing draft title and a real tab switch on Sway."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import time

from headless import service

home = Path.home()
if (sys.flags.optimize or not home.name.startswith("paraglide-test-")
        or os.getenv("XDG_RUNTIME_DIR") != str(home) or os.getenv("DISPLAY")
        or os.getenv("GDK_BACKEND") != "wayland" or os.getenv("WLR_BACKENDS") != "headless"
        or Path(os.getenv("SWAYSOCK", "")).parent != home):
    raise SystemExit("Use tests/headless.py --wayland for this test.")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.desktop import Desktop
from paraglide.ui import GLib, Overlay

desktop = Desktop()


def wait(check, seconds=85):
    until = time.monotonic() + seconds
    while not check():
        for _ in range(45):
            if not GLib.MainContext.default().iteration(False):
                break
        if time.monotonic() > until:
            raise AssertionError(f"Timed out at line {check.__code__.co_firstlineno}")
        time.sleep(.014)


def document():
    target, = [t for t, _, _ in desktop.windows() if t.app == "gnome-text-editor"]
    assert target.pid == editor.pid
    body, = [c for c in desktop.observe(target).controls if "fill" in c.ops]
    return target, body


def review(request):
    session.submit(request)
    wait(lambda: session.review or not session.worker)
    print("Review", repr(session.review), session.notice, flush=True)
    assert session.review.startswith("Set 1 field in ") and "\n\nDocument\n" in session.review
    assert not window.review_blocked and "allow" in window.zones
    return session.review.split("\n\nDocument\n", 1)[1]


def accept():
    window.widgets["allow"].clicked()
    wait(lambda: not session.worker)
    print("Received", session.notice or session.scene.state.text, flush=True)


with ExitStack() as stack:
    assert not desktop.windows()
    editor = stack.enter_context(service(["gnome-text-editor"], os.environ))
    print("Editor", editor.pid, os.getuid(), time.ctime(), flush=True)
    wait(lambda: len(desktop.windows()) == 1, 12)
    window = Overlay(None, parse_args(["agent", "--target", "Text Editor"]))
    session = window.session
    stack.callback(session.stop, True)
    model = session.model_host.process
    print("Model", model.pid, session.model_host.port, os.getuid(), time.ctime(), flush=True)
    assert not session.voice and not session.lips
    title, empty = document()
    assert not empty.value
    first = review("Write a one-sentence welcome message for the design team in Text Editor.")
    assert "welcome" in first.lower() and "design" in first.lower() and not document()[1].value
    accept()
    renamed, body = document()
    assert renamed.title != title.title and body.path == empty.path
    assert body.value == first and "Verified" in session.scene.state.text and not session.notice
    print("PASS  Verified the approved sentence despite the new title of the unsaved draft")

    second = review("Actually, make it more casual and mention Friday.")
    assert second != first and "friday" in second.lower()
    accept()
    revised, same_body = document()
    assert same_body.path == body.path and same_body.value == second
    assert "Verified" in session.scene.state.text and not session.notice
    print("PASS  An approved revision reached the original unsaved draft")
    third = review("Actually, ask everyone to bring a sketch.")
    assert third != second and "sketch" in third.lower()
    other = home/"Separate.txt"
    other.write_text(second + "\n")
    subprocess.run(["gnome-text-editor", str(other)], timeout=10, check=True)
    wait(lambda: "Separate.txt" in document()[0].title, 10)
    tab, same_text = document()
    assert tab.path == revised.path and same_text.path != body.path and same_text.value == second
    accept()
    assert "changed" in session.notice and document()[1].value == second
    assert other.read_text() == second + "\n"
    print("PASS  A different tab in the same window blocked the edit even with identical text")
assert editor.poll() is not None and model.poll() is not None
