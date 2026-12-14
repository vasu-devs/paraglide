"""Run with /usr/bin/python3 tests/headless.py. No input simulation."""
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide.desktop import Desktop
from paraglide.intent import Command, Problem, sequence
from paraglide.task import Task

assert os.getenv("GDK_BACKEND") == "broadway" and not os.getenv("DISPLAY")
assert not os.getenv("WAYLAND_DISPLAY")
d = Desktop()
p = subprocess.Popen([sys.executable, str(ROOT / "tests/window.py")], stdout=subprocess.PIPE)
try:
    assert p.stdout.readline().strip() == b"mapped"
    for _ in range(40):
        if any(t.title == "Draft editor" for t, _, _ in d.windows()):
            break
        time.sleep(.08)
    opts = dict(target="Draft editor", screen=[0,0,1024,768])
    events, reviews = [], []
    task = Task(d, opts, lambda event, **data: events.append((event, data)), reviews.append)

    def step(text):
        task.run(sequence(text))

    def item(name):
        return d.observe("Draft editor").resolve(Command("read", name))

    snap = d.observe("Draft editor")
    print("Observed", [(n.id,n.name,n.ops) for n in snap.controls], flush=True)
    assert snap.protected and "never-copy-this" not in str(snap.controls)
    step("show controls")
    assert len(events[-1][1]["marks"]) >= 9
    step("point to Subject")
    assert events[-1][1]["marks"][0]["kind"] == "point"
    step('Set the recipient to "alex@example.test" then set the subject to "Quick update"')
    step('Type "Hello, Alex." in Message')
    step('Append " ✈ 世界" to Message')
    assert item("Subject").value == "Quick update"
    assert item("Recipient").value == "alex@example.test"
    assert item("Message").value == "Hello, Alex. ✈ 世界"
    print("PASS  Field targeting, UTF-8 append, annotations and private field exclusion", flush=True)
    step("click Priority")
    time.sleep(.25)
    assert item("Priority").state == "checked"
    step("set Zoom to 72")
    assert item("Zoom").value == "72"
    for key in ["Left", "Down", "Right", "Up"]:
        step(key)
        time.sleep(.28)
        assert item("Status").value == key
    print("PASS  Toggle, slider and directional controls", flush=True)
    for bad in ("set Tag to hello", "set Password to hello", "click Sen", "click #18"):
        try:
            step(bad)
        except Problem:
            continue
        raise AssertionError("Should have declined "+bad)

    def reject(msg):
        assert "Send" in msg
        raise Problem("Skipped")

    task.approve = reject
    try:
        step("Press Send")
    except Problem as exc:
        assert str(exc) == "Skipped"
    else:
        raise AssertionError("Review was bypassed")
    assert item("Status").value == "Up"
    task.approve = reviews.append
    step("Press Send")
    time.sleep(.3)
    assert "Send" in reviews[-1] and item("Status").value == "Local test 1"
    print("PASS  Ambiguity, locked fields, stale ids, review, denial and explicit approval", flush=True)

    def race(_):
        d.perform(Command("fill", "Subject", "Other edit"), item("Subject"))

    task.approve = race
    try:
        step("Set Subject to Replaced")
    except Problem as exc:
        assert "changed" in str(exc)
    else:
        raise AssertionError("Stale review was used")
    assert item("Subject").value == "Other edit"
    print("PASS  Concurrent edit invalidates permission", flush=True)
    def change_recipient(_):
        d.perform(Command("fill", "Recipient", "other@example.test"), item("Recipient"))

    task.approve = change_recipient
    try:
        step("Press Send")
    except Problem as exc:
        assert "form changed" in str(exc)
    else:
        raise AssertionError("Approved an altered draft")
    time.sleep(.2)
    assert item("Status").value == "Local test 1"
    print("PASS  A recipient change cancels a pending Send", flush=True)
finally:
    p.terminate()
    p.wait(5)
