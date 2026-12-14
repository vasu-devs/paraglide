"""Optional. Use an offline Ollama server and the GTK test window, never a real target."""
import os
import pathlib
import subprocess
import sys
import time
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide.desktop import Desktop
from paraglide.intent import Command, sequence
from paraglide.task import Task
from paraglide.local import ModelHost, DEFAULT_MODEL

assert os.environ.get("GDK_BACKEND") == "broadway"
local = sys.argv[1] == "--local"
host = None
d = Desktop()
child = subprocess.Popen([sys.executable, str(ROOT / "tests/window.py")], stdout=subprocess.PIPE)
events = []
approvals = []


def emit(event, **fields):
    if event not in ("numbers", "target"):
        print(event, fields, flush=True)
    events.append((event, fields))


def approve(message):
    print("Proposed:", message, flush=True)
    # This harness can only approve a specific value in its own disposable window.
    if message != 'Set “Subject” in Draft editor\nFlight plan' or approvals:
        raise AssertionError(f"Unexpected proposal: {message!r}")
    approvals.append(message)


try:
    assert child.stdout.readline().strip() == b"mapped"
    time.sleep(.4)
    if local:
        host = ModelHost(DEFAULT_MODEL, "cpu" if "--cpu" in sys.argv else "auto")
        print("Model host", host.process.pid, time.strftime("%FT%T"), host.port, flush=True)
    opts = dict(target="Draft editor", screen=[0,0,1024,768],
                model=DEFAULT_MODEL if local else "qwen2.5:3b-instruct", port=host.port if host else int(sys.argv[1]))
    task = Task(d, opts, emit, approve)
    assert task.observe().target.pid == child.pid
    task.run(sequence("Point out where the recipient's email address belongs."))
    assert events[-1][0] == "marks"
    assert events[-1][1]["marks"][0]["box"] == task.observe().resolve(Command("read","Recipient")).rect.relative(task.screen)
    print("PASS  Local model identified the recipient control", flush=True)
    instruction = "Change the subject line of this draft to the exact text Flight plan. Leave everything else untouched."
    task.opts["instruction"] = instruction
    task.run(sequence(instruction))
    assert approvals and task.observe().resolve(Command("read","Subject")).value == "Flight plan"
    assert not task.observe().resolve(Command("read","Recipient")).value
    assert not task.observe().resolve(Command("read","Message")).value
    assert task.observe().resolve(Command("read","Status")).value == "Draft"
    print("PASS  Local model, reviewed edit, read-back and stop", flush=True)
finally:
    if host:
        host.close()
    child.terminate()
    child.wait(5)
