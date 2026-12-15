"""Run the agent in a real, disconnected WebKit window with local form fields."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide.cli import parse_args
from paraglide.ui import GLib
from web_fixture import offline_window

home = Path.home()
if (sys.flags.optimize or not home.name.startswith("paraglide-test-") or str(home) != os.getenv("XDG_RUNTIME_DIR")
        or os.getenv("GDK_BACKEND") != "broadway" or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
    raise SystemExit("Use tests/headless.py on an isolated display.")


def wait(check, timeout=90):
    end = time.monotonic()+timeout
    while not check():
        for _ in range(40):
            if not GLib.MainContext.default().iteration(False):
                break
        assert time.monotonic() < end, (check.__code__.co_firstlineno, session.status, session.notice)
        time.sleep(.012)


def page(script):
    results = []

    def receive(view, response, *_):
        results.append(view.evaluate_javascript_finish(response).to_string())

    session.web.view.evaluate_javascript(script, -1, None, None, None, receive, None)
    wait(lambda: results, 5)
    return results[0]


def read():
    return json.loads(page("""JSON.stringify(['to', 'subject', 'message', 'result'].map(id => {
        const item = document.getElementById(id);
        return id === 'result' ? item.textContent : item.value;
    }))"""))


def submit(request):
    print("Request", request, flush=True)
    session.submit(request)
    wait(lambda: session.review or not session.worker)
    print("Received", session.review or session.notice or session.scene.state.text, flush=True)
    assert "never-copy" not in str(session.goal) and "never-copy" not in session.review


def allow():
    assert session.review and "allow" in window.zones and not window.review_blocked
    window.widgets["allow"].clicked()
    wait(lambda: not session.worker or session.review)


window = offline_window(parse_args(["agent", "--web", "https://draft.example.test/"]))
session = window.session
try:
    process = session.model_host.process
    print("Model", os.getuid(), process.pid, time.strftime("%FT%T"), session.model_host.port, flush=True)
    wait(lambda: not session.web.view.is_loading() and session.web.view.get_title() == "Mail test")
    assert session.web.context.is_ephemeral() and not session.voice
    initial = ["", "", "", "Draft"]
    assert read() == initial
    request = ("Draft a subject and a short message for an email inviting Sam to a design review "
               "on Wednesday at noon in Oslo.")
    preview = "Set 2 fields in draft.example.test · ParaGlide Web?"
    submit(request)
    assert read() == initial
    assert session.review.startswith(preview), (session.notice, session.review)
    assert "\n\nSubject\n" in session.review and "\n\nMessage body\n" in session.review
    assert all(token in session.review for token in ("Wednesday", "Oslo"))
    page("document.getElementById('to').value = 'different@example.test'")
    allow()
    assert not session.review and "changed" in session.notice, session.notice
    assert read() == ["different@example.test", "", "", "Draft"]
    print("PASS  Recipient changed underneath a grouped edit. Nothing applied.")
    page("document.getElementById('to').value = ''")
    submit(request)
    assert session.review.startswith(preview) and "Oslo" in session.review
    first, body = session.review.split("\n\nMessage body\n")
    subject = first.split("\n\nSubject\n")[1]
    assert subject and body and read() == initial
    assert "Sam" in body and "Wednesday" in body and "Oslo" in body and "[Your Name]" not in body
    allow()
    assert read() == ["", subject, body, "Draft"] and "Verified" in session.scene.state.text, session.notice
    print("PASS  Two verified fields matched the approved message, no submission")
    submit("Save it as a note.")
    assert session.review.startswith("Save this as a new text note?")
    assert not list(Path(session.config.export_dir).glob("*.txt"))
    session.respond(False)
    assert read() == ["", subject, body, "Draft"]
    assert not list(Path(session.config.export_dir).glob("*.txt"))
    print("PASS  Declining a web-derived note left no file.")
finally:
    session.stop(force=True)
assert process.poll() is not None
