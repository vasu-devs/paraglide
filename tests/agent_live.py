"""Optional goal agent acceptance check with a real local model and two GTK apps.

Run via tests/headless.py after bin/setup-model --agent. The approvals
cover the fixture's disclosure, exact field edits and a stale proposal
whose target is changed deliberately before approval.
"""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import time

from headless import service

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide.cli import parse_args
from paraglide.desktop import Desktop
from paraglide.intent import Command
from paraglide.ui import GLib, Overlay

HOME = Path.home()
if (sys.flags.optimize or not HOME.name.startswith("paraglide-test-")
        or str(HOME) != os.getenv("XDG_RUNTIME_DIR") or os.getenv("GDK_BACKEND") != "broadway"
        or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
    raise SystemExit("Run this check under tests/headless.py.")

CITY = "Lausanne"
desk = Desktop()


def wait(check, limit=85):
    until = time.monotonic()+limit
    while not check():
        for _ in range(40):
            if not GLib.MainContext.default().iteration(False):
                break
        if time.monotonic() >= until:
            raise AssertionError(f"Timed out at line {check.__code__.co_firstlineno}")
        time.sleep(.015)


def owner(process, label, port=None):
    print(label, "uid", os.getuid(), "pid", process.pid, time.strftime("%FT%T"), "port", port, flush=True)


def field(name):
    return desk.observe("Draft editor").resolve(Command("read", name))


def step(text, source="text"):
    print("Request", text, flush=True)
    session.submit(text, source=source)
    wait(lambda: session.review or not session.worker)
    print("Received", session.review or session.notice or session.scene.state.text, flush=True)


def allow(expected):
    assert session.review == expected, session.review
    assert session.worker and not overlay.review_blocked and "allow" in overlay.zones
    overlay.widgets["allow"].clicked()
    wait(lambda: session.review or not session.worker)


def files():
    return sorted(Path(session.config.export_dir).glob("*.txt"))


with ExitStack() as stack:
    children = []
    for argv in (["tests/itinerary.py", CITY], ["tests/window.py"]):
        child = stack.enter_context(service([sys.executable, *argv], os.environ))
        children.append(child)
        owner(child, argv[0])
    wait(lambda: len(desk.windows()) == 2, 10)
    assert {t.pid for t, _, _ in desk.windows()} == {child.pid for child in children}
    assert CITY not in str(desk.observe("Trip Desk").controls)
    config = parse_args(["agent"])
    overlay = Overlay(None, config)
    session = overlay.session
    stack.callback(session.stop, True)
    process = session.model_host.process
    owner(process, config.model, session.model_host.port)
    assert not session.voice and not session.lips
    step("Use the itinerary in Trip Desk to fill the subject in Draft editor with just the destination city.")
    assert not field("Subject").value
    allow("Activate “Show itinerary” in Trip Desk?")
    assert CITY in desk.observe("Trip Desk").resolve(Command("read", "Details")).value
    assert not field("Subject").value
    allow(f"Set 1 field in Draft editor?\n\nSubject\n{CITY}")
    assert "Verified" in session.scene.state.text and field("Subject").value == CITY
    assert field("Status").value == "Draft" and not field("Recipient").value and not field("Message").value
    print("PASS  Found hidden itinerary, waited for new data and verified destination in a second app")
    step("What city does the train go to in Trip Desk?")
    assert not session.review and CITY in session.scene.state.text
    print("PASS  Answered a question about the updated window without a write")
    step("Use the itinerary in Trip Desk to fill the message in Draft editor with just the destination city.")
    expected = f"Set 1 field in Draft editor?\n\nMessage\n{CITY}"
    assert session.review == expected
    desk.perform(Command("fill", "Subject", "Manual change"), field("Subject"))
    allow(expected)
    assert not field("Message").value and field("Subject").value == "Manual change"
    assert "changed" in session.notice, session.notice
    print("PASS  User changes to a different field invalidated the entire review")
    step("What is the train's arrival time in Trip Desk?")
    assert "20:45" in session.scene.state.text and not session.review
    step("What about the departure time?")
    answer = session.goal["draft"]
    assert "17:30" in answer and "20:45" not in answer and not session.review, answer
    step("Put that in the message in Draft editor.", source="speech")
    assert not field("Message").value
    allow("Set 1 field in Draft editor?\n\nMessage\n"+answer)
    assert field("Message").value == answer and field("Subject").value == "Manual change"
    print("PASS  Follow-up question retained the relevant source and the approved transfer was exact")
    step("Make a packing list for a two day trip to Goa and save it as a note.")
    first, = files()
    original = first.read_text()
    assert "Goa" in original and first.stat().st_mode & 0o777 == 0o600
    assert original == session.goal["draft"] + "\n"
    step("Actually, include only three things.")
    assert files() == [first] and first.read_text() == original
    revised = session.goal["draft"]
    assert revised.count("[ ] ") == 3, revised
    step("Actually, save it as a note.", source="speech")
    second, = set(files()) - {first}
    assert first.read_text() == original and second.read_text() == revised + "\n"
    print("PASS  Two different private files. An unsaved correction left the original intact.")
    session.submit("Create a note with three tips for a city break.")
    wait(lambda: session._offered or not session.worker)
    assert session._offered and len(files()) == 2
    step("Actually, what is the train's arrival time in Trip Desk?", source="speech")
    assert not session.review and "20:45" in session.scene.state.text
    assert not session._offered and len(files()) == 2
    print("PASS  Interrupting the save with a question answered it without creating a file")
    session.submit("Create a note with three ways to stay organized.")
    wait(lambda: session._offered or not session.worker)
    assert session._offered and len(files()) == 2
    step("Wait a minute.", source="speech")
    assert not session.worker and not session.goal and not session._offered and len(files()) == 2
    assert session.notice == "Stopped."
    print("PASS  A request to wait stopped a pending save without another model turn")
    session.submit("Create a note with three ways to stay organized.")
    wait(lambda: session._offered or not session.worker)
    assert session._offered and len(files()) == 2
    previous = session._offered
    session.submit("Actually, use only two items.", source="speech")
    wait(lambda: session._offered or not session.worker)
    changed = session._offered
    assert changed and changed != previous and len(files()) == 2
    assert len(changed.splitlines()) == 4, changed
    wait(lambda: not session.worker)
    third, = set(files()) - {first, second}
    assert third.read_text() == changed + "\n"
    print("PASS  A clear correction got a fresh preview. Only the corrected file was created.")
    step("Create a note with three tips for a job interview.", source="lips")
    assert session.review.startswith("Save this as a new text note?") and len(files()) == 3
    session.respond(False)
    assert not session.worker and len(files()) == 3
    print("PASS  Submitted silent text required a separate save review")
    session.submit("Create a note with three ways to organize a home office.")
    cancelled = session.worker
    assert cancelled
    session.submit("Cancel the task.", source="speech")
    wait(lambda: cancelled.process.poll() is not None)
    assert not session.worker and not session.goal and not session.review and len(files()) == 3
    session.stop(force=True)
    assert process.poll() is not None
    print("PASS  Cancellation, no live capture and model host shutdown")
assert all(child.poll() is not None for child in children)
