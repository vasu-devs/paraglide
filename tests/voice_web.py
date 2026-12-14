"""Check the formatting excerpt on a network-disabled, pre-filled WebKit draft."""
import os
from pathlib import Path
import sys
import time

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.intent import spoken
from paraglide.session import Worker, voice_argv
from paraglide.ui import GLib
from web_fixture import offline_window

wav, model, venv, pause, device = sys.argv[1:]
os.environ["PARAGLIDE_VOICE_ENV"] = venv
config = parse_args(["--web", "https://draft.example.test/", "--speech-model", model,
                     "--listen", "--pause", pause, "--vocabulary", "Skydive", "--device", device])
win = offline_window(config)
s = win.session
approvals, errors = [], []
exit_code = None
deadline = time.monotonic()+60


def pump():
    if time.monotonic() > deadline:
        raise AssertionError((s.notice, s.review, approvals))
    for _ in range(40):
        if not GLib.MainContext.default().iteration(False):
            break
    time.sleep(.006)


def page(expression):
    result = []
    def read(view, js, *_):
        result.append(view.evaluate_javascript_finish(js).to_string())
    s.web.view.evaluate_javascript(expression, -1, None, None, None, read, None)
    while not result:
        pump()
    return result[0]


def voice(worker, event):
    global exit_code
    if event["event"] == "exit":
        exit_code = event["code"]
        return
    if event["event"] in ("skipped", "error"):
        errors.append(event)
    if event["event"] == "transcript":
        print("Heard", [(cmd.op, cmd.arg) for cmd in spoken(event["text"])],
              "during review", bool(s.review), "onset before interrupt", event["recorded_at"] <= s._speech_cutoff,
              "overlap", round(max(0, s._speech_cutoff-event["recorded_at"]), 3), flush=True)
    s.voice_event(worker, event)


try:
    while s.web.view.is_loading() or s.web.view.get_title() != "Mail test":
        pump()
    before = page("""
        const draft = document.createElement("div");
        draft.setAttribute("aria-label", "Message body");
        draft.contentEditable = "true";
        document.querySelector("#message").replaceWith(draft);
        draft.innerHTML = "Skydive demo<br>Next week<br>See you at Skydive.";
        draft.innerText
    """)
    expected = ["Underline every occurrence of “Skydive”", "Use large Comic Sans", "Vary font and size by paragraph"]
    s.voice = Worker(voice_argv(config)+["--wav", wav, "--realtime"], voice, voice=True)
    while exit_code is None or s.worker:
        pump()
        if s.review:
            # The harness can only approve these three formats on this exact draft.
            assert not win.review_blocked and len(approvals) < len(expected)
            prefix = expected[len(approvals)]
            assert s.review.split("\n")[0] == prefix+' in “Message body”?', s.review
            assert page("draft.innerText") == before
            approvals.append(prefix)
            print("Reviewed", prefix, flush=True)
            win.widgets["allow"].emit("clicked")
    assert approvals == expected and exit_code == 0 and not errors, (approvals, errors, s.notice)
    assert page("draft.innerText") == before
    assert page("draft.querySelectorAll('u').length") == "2"
    assert page("draft.querySelector('span').style.fontFamily.includes('Comic Sans')") == "true"
    for prop in ("fontFamily", "fontSize"):
        assert page("new Set([...draft.querySelectorAll('span span')].map(n => getComputedStyle(n)."
                    +prop+")).size") == "3"
    assert page("document.getElementById('result').innerText") == "Draft"
    print("PASS  Three voice reviews, two underlines, large family request and three rendered paragraph styles")
finally:
    s.stop(force=True)
