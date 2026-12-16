"""A virtual microphone, the Control viewer and a real browser on an offline desktop."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
home = Path.home()
if (sys.flags.optimize or ROOT != Path("/app") or not home.name.startswith("paraglide-test-")
        or os.getenv("WLR_BACKENDS") != "headless" or str(home) != os.getenv("XDG_RUNTIME_DIR")
        or Path(os.environ.get("SWAYSOCK", "")).parent != home or os.getenv("DISPLAY")
        or any(Path(p).exists() for p in ("/run/user", "/dev/input", "/dev/snd"))
        or list(Path("/dev").glob("video*"))):
    raise SystemExit("Use tests/pipewire.py --browser with isolated playback.")
sys.path[:0] = [str(ROOT), str(ROOT/"tests")]
os.environ.update(PIPEWIRE_RUNTIME_DIR=str(home), PIPEWIRE_REMOTE="pipewire-0",
                  PARAGLIDE_VOICE_ENV="/voice", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
from headless import service
from pipewire import loopback
from paraglide.cli import parse_args
from paraglide.ui import GLib, Overlay

browser = shutil.which("brave") or shutil.which("chromium")
if not browser:
    raise SystemExit("Use an installed Brave or Chromium browser.")

page = home/"itinerary.html"
page.write_text("""<!doctype html><title>Lake travel</title>
<style>body{margin:60px;font:20px sans-serif}input,button{font-size:20px;padding:6px}</style>
<h1>Travel desk</h1><p>January departures</p>
<button onclick="document.getElementById('place').textContent='The train is going to Lisbon.'">Show itinerary</button>
<p id="place">No details yet</p>
<label>Destination <input id="to" oninput="document.getElementById('result').textContent='Current destination is '+this.value"></label>
<p id="result">Empty</p>
<button onclick="document.getElementById('extra').hidden=false">More fields</button>
<label id="extra" hidden>Origin <input onfocus="document.getElementById('to').focus()"></label>""")
session = None
heard = []


def wait(check, timeout=15):
    deadline = time.monotonic()+timeout
    while not check():
        for _ in range(45):
            if not GLib.MainContext.default().iteration(False):
                break
        if time.monotonic() >= deadline:
            raise AssertionError((check.__code__.co_firstlineno, getattr(session, "notice", ""),
                                  getattr(session, "status", ""), getattr(session, "review", ""), heard))
        time.sleep(.012)


def settle(seconds):
    until = time.monotonic()+seconds
    wait(lambda: time.monotonic() >= until)


def capture(name):
    if Path("/frames").is_dir():
        settle(.24)
        subprocess.run(["grim", "/frames/"+name+".png"], check=True, timeout=5)


def speak(cue):
    heard.clear()
    with service(["pw-play", "--target=paraglide.sink", f"/cues/{cue}.wav"], os.environ) as player:
        wait(lambda: player.poll() is not None)
        assert player.returncode == 0
    wait(lambda: heard, 30)
    assert len(heard) == 1 and heard[0]["event"] == "transcript", heard
    print("Speech", heard[0]["text"], flush=True)


def content():
    """Read the result in a separate client, outside the planning process."""
    output = subprocess.check_output([sys.executable, "-IB", "-c", """
import sys, json
sys.path.insert(0, '/app')
from paraglide.desktop import Desktop
snap = Desktop(private=True).observe()
field, = [item for item in snap.controls if item.role == 'entry' and item.name == 'Destination']
print(json.dumps([field.value, field.private_paste, [item.value for item in snap.controls if item.role == 'static']]))
"""], env=desk.env, timeout=12)
    return json.loads(output)


def check_review(phrase):
    wait(lambda: session.review or not session.worker, 95)
    print("Review", session.review, session.notice, flush=True)
    assert phrase in session.review and not window.review_blocked and "allow" in window.zones


def voice(worker, event):
    if event["event"] in {"transcript", "error", "skipped", "unclear"}:
        heard.append(event)
    original(worker, event)


with ExitStack() as stack:
    recording = stack.enter_context(loopback(wait))
    device = "cuda" if "--cuda" in sys.argv else "cpu"
    config = parse_args(["control", "--agent", "--vision", "--size", "1180x740",
                         "--speech-model", "/weights", "--device", device, "--", browser,
                         "--no-first-run", "--no-default-browser-check", "--disable-gpu",
                         "--disable-background-networking", "--disable-component-update",
                         "--disable-sync", page.as_uri()])
    window = Overlay(None, config)
    session, desk = window.session, window.session.desk
    stack.callback(session.stop, True)
    model = session.model_host.process
    print(config.model, "uid", os.getuid(), "pid", model.pid, "port", session.model_host.port,
          "guest", [p.pid for p in desk.processes], time.strftime("%FT%T"), flush=True)
    assert not session.voice and not recording()
    assert desk.env["HOME"] != str(home) and desk.env["DBUS_SESSION_BUS_ADDRESS"] != os.getenv("DBUS_SESSION_BUS_ADDRESS")
    original = session.voice_event
    session.voice_event = voice
    window.widgets["canopy"].clicked()
    worker = session.voice.process
    wait(lambda: session.listening and desk.had_client, 55)
    wait(recording)
    settle(.6)
    before, eligible, labels = content()
    assert not before and eligible and "No details yet" in labels
    assert "Lisbon" not in str(labels)
    speak("access")
    wait(lambda: not session.worker)
    answer = session.scene.state.text
    print("Access", answer, flush=True)
    assert "private desktop" in answer and "clickable" in answer and "1 editable field" in answer
    capture("access")
    speak("travel")
    check_review("Activate “Show itinerary”")
    capture("click")
    current = session.review
    speak("positive")
    before, _, labels = content()
    assert current == session.review and not before and "No details yet" in labels
    print("PASS  Speech could not approve a click", flush=True)
    window.widgets["allow"].clicked()
    check_review("Paste into empty “Destination”")
    assert session.review.endswith("\nLisbon")
    before, eligible, labels = content()
    assert not before and eligible and "The train is going to Lisbon." in labels
    capture("paste")
    window.widgets["allow"].clicked()
    wait(lambda: session.review or not session.worker, 70)
    print("Result", session.notice, flush=True)
    assert not session.review and "Verified Destination" in session.notice
    capture("result")
    value, eligible, labels = content()
    assert value == "Lisbon" and not eligible and "Current destination is Lisbon" in labels
    print("PASS  One voice goal, two approved steps, field and page both returned Lisbon", flush=True)
    session.disable_voice(wait=True)
    wait(lambda: not recording())
    assert worker.poll() is not None
    session.submit('Set Destination to "Madrid"')
    wait(lambda: session.review or not session.worker)
    assert not session.review and "empty" in session.notice and content()[0] == "Lisbon"
    print("PASS  A second request could not overwrite the populated input", flush=True)
    session.submit("Click More fields")
    check_review("More fields")
    window.widgets["allow"].clicked()
    wait(lambda: not session.worker)
    session.submit('Set Origin to "Madrid"')
    check_review("Paste into empty “Origin”")
    window.widgets["allow"].clicked()
    wait(lambda: not session.worker)
    assert "Nothing was pasted" in session.notice, session.notice
    assert content()[0] == "Lisbon" and desk.clipboard != "Madrid"
    print("PASS  The page redirected focus. The approved text never reached the clipboard.", flush=True)
assert model.poll() is not None and all(p.poll() is not None for p in desk.processes)
print("PASS  Closed the browser, private display, model and virtual microphone", flush=True)
