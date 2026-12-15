"""One ephemeral WebKit page under Broadway. CSP forbids networking and submission."""
import os
from pathlib import Path
import sys
import time

assert os.environ.get("GDK_BACKEND") == "broadway"
assert not os.getenv("WAYLAND_DISPLAY") and not os.getenv("DISPLAY")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.ui import GLib

from web_fixture import offline_window


def wait_for(fn, timeout=9):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        for _ in range(50):
            if not GLib.MainContext.default().iteration(False):
                break
        if fn():
            return
        time.sleep(.01)
    raise AssertionError((s.status, s.notice, s.review, s.scene.state))


def run(text, review="", deny=False):
    s.submit(text)
    wait_for(lambda: not s.worker or s.review)
    if review:
        assert review in s.review, (s.review, s.notice)
        s.respond(not deny)
        wait_for(lambda: not s.worker)
    assert not s.review, s.review
    if not deny:
        assert not s.notice, s.notice


def page(script):
    result = []
    def updated(view, response, *_):
        result.append(view.evaluate_javascript_finish(response).to_string())
    s.web.view.evaluate_javascript(script, -1, None, None, None, updated, None)
    wait_for(lambda: bool(result))
    return result[0]


config = parse_args(["--web", "https://draft.example.test/", "--hands-free"])
win = offline_window(config)
s = win.session
try:
    wait_for(lambda: not s.web.view.is_loading() and s.web.view.get_title() == "Mail test")
    assert s.web.context.is_ephemeral()
    run("Circle Message body")
    assert s.scene.state.marks[0].text == "Message body"
    run("Set the recipient to alex@example.test", "alex@example.test")
    run('Set Subject to "A & B"', "A & B")
    run('Type "Hi, ✈." in Body', "Hi, ✈.")
    run('Append " See you in Paris." to Body', "See you in Paris.")
    run("Read Subject")
    assert s.scene.state.text == "A & B"
    run("Send it", "Send", deny=True)
    run("Read Status")
    assert s.scene.state.text == "Draft"
    run("Send it", "Send")
    run("Read Status")
    expected = "alex@example.test | A & B | Hi, ✈. See you in Paris."
    assert s.scene.state.text == expected, s.scene.state.text
    print("PASS  In-browser field edits, read-back, cancel, approved local button and DOM receipt", flush=True)
    s.submit("Left", source="lips")
    wait_for(lambda: s.review or not s.worker)
    assert s.review, "Hands-free mode cannot approve a silent direction"
    s.respond(False)
    wait_for(lambda: not s.worker)
    run("Read Status")
    assert s.scene.state.text == expected
    print("PASS  Declined silent direction never reached the WebKit keyboard receiver", flush=True)
    s.submit("Left, down, left, up, right.", source="speech")
    wait_for(lambda: not s.worker or s.review)
    assert not s.notice and not s.review, (s.notice, s.review)
    run("Read Status")
    assert s.scene.state.text == expected + " ArrowLeft ArrowDown ArrowLeft ArrowUp ArrowRight", s.scene.state.text
    print("PASS  Spoken directions arrived in order inside the WebKit page", flush=True)
    # A different bridge must not be able to approve a modified draft.
    s.submit("Send it")
    wait_for(lambda: s.review)
    assert page("document.querySelector('#to').value='other@example.test'") == "other@example.test"
    s.respond(True)
    wait_for(lambda: not s.worker)
    assert "form changed" in s.notice, s.notice
    run("Read Status")
    assert s.scene.state.text.startswith(expected)
    print("PASS  Changing a web recipient invalidates the earlier approval", flush=True)
    s.submit("Read Password")
    wait_for(lambda: not s.worker)
    assert "Can't" in s.notice and "never-copy" not in repr(s.scene.state)
    s.submit("Open Calculator")
    wait_for(lambda: not s.worker)
    assert "restricted" in s.notice
    print("PASS  Password exclusion and web-only target restriction", flush=True)

    # The page's own script world reads the actual result of rich-text edits.
    assert page("""
        const draft = document.createElement("div");
        draft.id = "message";
        draft.setAttribute("aria-label", "Message body");
        draft.contentEditable = "true";
        draft.style.minHeight = "80px";
        document.getElementById("message").replaceWith(draft);
        draft.innerHTML = "Orbit and orbit, no orbiter.<br>A+B above the Earth.";
        draft.innerText;
    """) == "Orbit and orbit, no orbiter.\nA+B above the Earth."
    initial = page("draft.innerHTML")
    run("Underline Orbit in the email", "Underline", deny=True)
    assert page("draft.innerHTML") == initial
    s.submit("And then can you underline every instance of Orbit in the email?", source="speech")
    wait_for(lambda: s.review or not s.worker)
    assert "Underline" in s.review and "Orbit" in s.review, (s.review, s.notice)
    s.respond(True)
    wait_for(lambda: not s.worker)
    assert not s.notice, s.notice
    assert page("Array.from(draft.querySelectorAll('u'), n => n.innerText).join(',')") == "Orbit,orbit"
    run('Bold "A+B" in Message', "Bold")
    assert page("draft.querySelector('strong').innerText") == "A+B"
    run("Sign it, Jo and Sam.", "Jo and Sam")
    assert page("draft.lastChild.textContent") == "Jo and Sam"
    run("Make each paragraph its own font", "Vary the font")
    run("Give each paragraph a different size", "Vary the size")
    assert page("new Set([...draft.querySelectorAll('span')].map(n => n.style.fontFamily).filter(Boolean)).size") == "3"
    assert page("new Set([...draft.querySelectorAll('span')].map(n => n.style.fontSize).filter(Boolean)).size") == "3"
    assert page("draft.querySelectorAll('u').length") == "2"
    assert page("draft.innerText") == "Orbit and orbit, no orbiter.\nA+B above the Earth.\n\nJo and Sam"
    print("PASS  WebKit preserved the body through emphasis, signature and three distinct paragraph styles",
          flush=True)
    before = page("draft.innerText")
    s.submit("Send it")
    wait_for(lambda: s.review or not s.worker)
    assert "Send" in s.review
    page("draft.querySelector('u').style.color = 'red'")
    assert page("draft.innerText") == before
    s.respond(True)
    wait_for(lambda: not s.worker)
    assert "form changed" in s.notice, s.notice
    page("draft.insertAdjacentHTML('beforeend', '<a href=\"#\">Link</a>')")
    s.submit("Underline Orbit in Message")
    wait_for(lambda: s.review or not s.worker)
    assert not s.review and "Can't format" in s.notice, s.notice
    assert page("draft.querySelector('a').innerText") == "Link"
    print("PASS  Formatting-only changes invalidate Send and a complex draft stays untouched", flush=True)
finally:
    s.stop()
