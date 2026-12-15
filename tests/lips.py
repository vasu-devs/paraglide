"""Exercise actual GTK controls without opening any host input device.

Without test media the model response is a known fixture. With --clip use the
installed decoder on a local test file, then feed those exact pixels via
a separate, file-backed substitute for the V4L2 input. With --aligned bypass
the camera and detector to check the reviewed text of one known mouth sequence.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cairo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"tests")]
from paraglide.cli import parse_args
from paraglide.intent import Command, sequence
from paraglide.ui import Overlay, Gdk, Gtk, GLib
from paraglide import lip_model as model, lip_stream as reader
from visual_speech import words

if sys.flags.optimize:
    raise SystemExit("Run with assertions enabled.")
assert not os.getenv("DISPLAY") and Path.home().name.startswith("paraglide-test-")
if os.getenv("GDK_BACKEND") == "wayland":
    assert ROOT == Path("/app") and os.getenv("XDG_RUNTIME_DIR") == "/run/pg"
    assert Path("/run/paraglide-test").is_dir() and not Path("/run/user").exists()
    assert not list(Path("/dev").glob("video*")) and not Path("/dev/input").exists()
else:
    assert os.getenv("GDK_BACKEND") == "broadway" and not os.getenv("WAYLAND_DISPLAY")
parser = argparse.ArgumentParser()
inputs = parser.add_mutually_exclusive_group()
inputs.add_argument("--clip", type=Path)
inputs.add_argument("--aligned", type=Path, help="Known aligned .npz sample with a matching .txt reference")
parser.add_argument("--frames", type=Path)
parser.add_argument("--agent", action="store_true", help="Use a real lip reading as part of a local drafting goal.")
parser.add_argument("--expected", type=Path, help="Compare against an earlier CLI --json reading.")
args = parser.parse_args()
if args.agent and not args.clip:
    parser.error("--agent needs a local --clip")
if args.frames:
    args.frames.mkdir(exist_ok=True, parents=True)
sample = args.clip or args.aligned
if sample:
    assert model.installed() and sample.is_file()
    sample = sample.resolve()
    if args.clip:
        args.clip = sample
    else:
        assert sample.suffix == ".npz" and sample.with_suffix(".txt").is_file()
win = Overlay(None, parse_args(["--target", "Draft editor", "--hands-free"] + (["--agent"] if args.agent else [])))
s, panel = win.session, win.silent
errors = []


def exception(cls, exc, tb):
    errors.append(cls.__name__)
    sys.__excepthook__(cls, exc, tb)


sys.excepthook = exception


def drain(t=.1):
    end = time.monotonic()+t
    while time.monotonic() < end:
        for _ in range(24):
            if not GLib.MainContext.default().iteration(False):
                break
        assert not errors, errors
        time.sleep(.005)


def wait(test, timeout=6):
    end = time.monotonic()+timeout
    while not test():
        if time.monotonic() > end:
            raise AssertionError((panel.state, panel.error, s.notice, s.review))
        drain(.03)


def capture(name, height=490):
    if not args.frames:
        return
    drain(.2)
    assert not panel.frame, "Do not save camera frames"
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 560, height)
    cr = cairo.Context(surface)
    cr.translate((560-win.w)//2, 0)
    win.window.draw(cr)
    surface.write_to_png(str(args.frames/(name+".png")))


def press(key):
    button = win.widgets[key]
    assert button.get_visible() and button.get_sensitive() and key in win.zones, key
    button.emit("clicked")
    drain(.035)


def fixture(job, path, device, turn):
    assert path and not device and not turn
    job.send("decoding", 81)
    job.send("result", ["the flight plan", "the night plan", "a flight plan"])


def aligned(job, path, device, turn):
    """Replace only acquisition. Use the actual numerical worker environment."""
    assert path and not device and not turn
    script = ("import json,sys; sys.path[:0]=sys.argv[1:3]; "
              "from visual_speech import read_aligned; print(json.dumps(read_aligned(sys.argv[3])))")
    with job.process([model.python(), "-I", "-c", script, ROOT, ROOT/"tests", path],
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                     env=reader.environment(str(Path.home()))) as worker:
        output = worker.communicate(timeout=60)[0]
        assert not worker.returncode
    job.send("result", json.loads(output))


def choose(path):
    press("lip_clip")
    picker = panel.picker
    assert picker.get_local_only() and not picker.get_focus_on_map()
    picker.set_filename(str(path))
    wait(lambda: picker.get_filename() == str(path))
    picker.response(Gtk.ResponseType.OK)
    wait(lambda: panel.picker is None)
    wait(lambda: panel.state in {"review", "error"}, 75)
    assert panel.state == "review", panel.error


def check_editor():
    drain(.45)
    capture("bar", 198)
    with patch.object(model, "installed", return_value=False):
        press("lips")
        assert panel.active and panel.state == "missing" and not panel.job and not s.voice
        assert "lip_camera" not in win.zones
        capture("install", 362)
        press("lip_close")
    prefix = "Draft a short message about " if args.agent else "Set the subject to "
    win.entry.set_text(prefix+"placeholder")
    win.entry.select_region(len(prefix), -1)
    with contextlib.ExitStack() as stack:
        if not sample:
            stack.enter_context(patch.object(model, "installed", return_value=True))
            stack.enter_context(patch.object(reader, "stream", fixture))
        elif args.aligned:
            stack.enter_context(patch.object(reader, "stream", aligned))
        press("lips")
        assert panel.state == "idle" and not panel.job and not s.voice and not s.worker
        assert win.region.contains_point(win.w//2, 200)
        capture("silent", 362)
        press("lip_clip")
        panel.picker.response(Gtk.ResponseType.CANCEL)
        drain()
        assert panel.picker is None and not panel.job
        path = sample or Path.home()/"fixture.mp4"
        if not sample:
            path.write_bytes(b"For the chooser only")
        if args.aligned:
            # These are mouth arrays, outside the app's supported video formats.
            panel.start(path=path)
            wait(lambda: panel.state in {"review", "error"}, 70)
            assert panel.state == "review", panel.error
            assert words(panel.text()) == words(path.with_suffix(".txt").read_text()), "First guess differed"
        else:
            choose(path)
        value = panel.text()
        assert value and panel.alternatives and not s.worker and not s.review
        assert win.entry.get_text() == prefix+"placeholder"
        if args.expected:
            assert [value, *panel.alternatives] == json.loads(args.expected.read_text())["readings"]
        if not sample:
            capture("review", 466)
        alt = panel.alternatives[0]
        press("lip_first")
        assert panel.text() == alt
        press("lip_first")
        assert panel.text() == value
        panel.buffer.set_text("   ")
        assert not win.widgets["lip_insert"].get_sensitive()
        edited = value if sample else "Revised flight plan"
        panel.buffer.set_text(edited)
        press("lip_insert")
    assert not panel.active and not panel.job and not panel.frame
    assert not panel.alternatives and not panel.text() and not s.voice
    assert win.entry.get_text() == prefix+edited, win.entry.get_text()
    assert win.lip_draft and not s.worker and not s.review
    if args.agent:
        win.entry.emit("activate")
        wait(lambda: s.review or not s.worker, 90)
        assert s.source == "lips" and s.goal and s.goal["silent"] and not s.voice and not win.lip_draft
        assert s.goal["request"] == prefix+edited
        assert s.review.startswith("Set 1 field in Draft editor?\n\nMessage\n"), s.notice
        draft = s.review.split("\n\nMessage\n")[1]
        assert draft and draft == s.goal["draft"]
        press("allow")
        wait(lambda: not s.worker)
        assert not s.notice and "Verified" in s.scene.state.text
        s.submit("Read Message")
        wait(lambda: not s.worker)
        assert s.scene.state.text == " ".join(draft.split()) and not s.voice and not panel.job
        print("PASS  Real silent input supplied", len(edited.split()), "words to the agent with a typed prefix.")
        print("PASS  Review, explicit approval and readback matched. No camera or microphone.")
        return
    if not sample:
        capture("insert", 272)
    assert sequence(win.entry.get_text()) == [Command("fill", "subject", edited)]
    win.entry.emit("activate")
    wait(lambda: s.review)
    assert edited in s.review and s.source == "lips" and not win.lip_draft, s.review
    press("allow")
    wait(lambda: not s.worker)
    assert not s.notice, s.notice
    s.submit("Read Subject")
    wait(lambda: not s.worker)
    assert s.scene.state.text == edited, (s.scene.state.text, s.notice)
    print("PASS  Reviewed alternatives, inserted draft, approved and read back a GTK field", flush=True)
    source = "aligned mouth sequence, exact first reading" if args.aligned else (
        "installed visual speech decoder on a clip" if args.clip else "injected transcript")
    print("Source:", source, flush=True)


def check_cancel():
    with patch.object(model, "installed", return_value=True):
        s.editor = True
        win.refresh()
        old = s.voice = Mock()
        press("lips")
        old.close.assert_called_once_with(wait=True)
        s.voice_event(old, {"event": "transcript", "text": "Press Send"})
        assert not s.voice and not panel.job
        assert win.on_key(None, SimpleNamespace(keyval=Gdk.KEY_Escape, state=0))
        assert not panel.active and win.entry.get_visible()
        assert win.on_key(None, SimpleNamespace(keyval=Gdk.KEY_l, state=Gdk.ModifierType.CONTROL_MASK))
        assert panel.active
        s.interrupt()
        drain()
        assert not panel.active and not panel.job and not s.voice
    print("PASS  Keyboard entry and cancellation leave the camera and microphone closed", flush=True)


def check_directions():
    # Use a scripted reading to isolate the parser, review and app delivery.
    with patch.object(s.config, "wake", "paraglide"):
        s.submit("okay left down up please", source="lips")
        for direction in ("Left", "Down", "Up"):
            wait(lambda: s.review or not s.worker)
            assert direction in s.review, (s.review, s.notice)
            s.submit("yes", source="lips")
            assert direction in s.review
            assert not select.select([app.stdout], [], [], 0)[0]
            if direction == "Up":
                press("deny")
            else:
                press("allow")
                wait(lambda: select.select([app.stdout], [], [], 0)[0])
                assert app.stdout.readline().strip() == b"direction "+direction.lower().encode()
        wait(lambda: not s.worker)
        assert not select.select([app.stdout], [], [], 0)[0]
        s.submit("Read Status")
        wait(lambda: not s.worker)
        assert s.scene.state.text == "Down", s.scene.state
    s.editor = True
    win.refresh()
    print("PASS  Silent directions use the speech grammar. Only two approved steps reached the second app.", flush=True)


def check_progress():
    decode = threading.Event()

    def delayed(job, path, device, turn):
        job.send("scanned", 51, 120)
        if decode.wait(4):
            job.send("decoding", 120)
            job.stopped.wait(8)
            job.send("result", ["stale draft"])

    with patch.object(model, "installed", return_value=True), patch.object(reader, "stream", delayed):
        press("lips")
        panel.start(path=Path.home()/"progress.mp4")
        job = panel.job
        wait(lambda: panel.state == "loading" and panel.count == 51)
        assert panel.total == 120 and not panel.frame
        capture("scanning", 362)
        decode.set()
        wait(lambda: panel.state == "reading" and panel.elapsed >= 1)
        assert panel.count == 120 and not panel.frame
        capture("reading", 362)
        press("lip_again")
        assert panel.state == "idle" and not job.thread.is_alive()
        assert not panel.text() and not panel.job and not win.entry.get_text()
        press("lip_close")
        print("PASS  Clip progress, elapsed time and cancellation before a late result", flush=True)


def check_failures():
    """Fault injection through the real panel, worker pipes and cancellation."""
    long_clip = Path.home()/"over limit.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1", "-f", "lavfi",
                    "-i", "color=s=32x32:r=25:d=17", "-an", "-c:v", "libx264", "-threads:v", "1",
                    str(long_clip)], check=True, timeout=10)
    with patch.object(model, "installed", return_value=True):
        win.entry.set_text("untouched")
        press("lips")
        with patch.object(model, "python", side_effect=AssertionError("Must check duration first")):
            panel.start(path=long_clip)
            wait(lambda: panel.state == "error")
            assert "16 seconds" in panel.error and not panel.job
        worker = Path.home()/"unresponsive.py"
        worker.write_text('import time\nprint(\'{"ready": true}\', flush=True)\ntime.sleep(30)\n')
        for length, problem in ((17, "middle of a frame"), (model.WIDTH*model.HEIGHT*4, "stopped accepting"),
                                (0, "preview expired")):
            # Replace the complete FFmpeg command. A Python pipe fixture
            # cannot accept FFmpeg's per-input audio and subtitle flags.
            # The other child announces readiness but never reads its pipe.
            code = f"import sys; sys.stdout.buffer.write(bytes({length}))" if length else "import time; time.sleep(30)"
            source = [sys.executable, "-I", "-c", code]
            with (patch.object(reader, "WORKER", worker),
                  patch.object(reader, "PREVIEW_SECONDS", reader.PREVIEW_SECONDS if length else .25),
                  patch.object(model, "python", return_value=Path(sys.executable)),
                  patch.object(reader.shutil, "which", return_value=sys.executable),
                  patch.object(reader, "video_args", return_value=source)):
                panel.camera()
                job = panel.job
                wait(lambda: panel.state == "error", 9)
                assert problem in panel.error, panel.error
                assert not panel.job and not job.processes and not job.thread.is_alive()
                assert not panel.frame and not panel.timer and not s.voice and not s.worker
        press("lip_close")
        assert win.entry.get_text() == "untouched" and not win.lip_draft
        win.entry.set_text("")
    print("PASS  Long clip, partial video, stalled reader and silent camera preserved the draft and reaped all children",
          flush=True)


def check_camera():
    """Run the real pipe, detector, preview and decoder without a V4L2 device."""
    def substitute(device, seconds, *, framerate):
        assert device == panel.cameras[0] and seconds == reader.CAMERA_SECONDS and framerate == 25
        return ["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1", "-threads", "1",
                "-stream_loop", "-1", "-re", "-i", str(args.clip), "-t", str(seconds)]

    def open_preview():
        press("lips")
        assert panel.job is None and panel.frame is None and s.voice is None
        press("lip_camera")
        wait(lambda: panel.state in ("preview", "error"), 25)
        assert panel.state == "preview" and panel.turn and panel.frame and not panel.turn.record.is_set(), panel.error
        wait(lambda: panel.face == "ok")
        assert panel.count == 0
        return panel.job, tuple(panel.job.processes)

    def stopped(job, children):
        assert len(children) == 2 and all(p.poll() is not None for p in children)
        assert not job.processes and not job.thread.is_alive()
        assert not panel.job and not panel.frame and not panel.turn and not panel.timer
        assert not s.voice and not s.worker

    with patch.object(reader, "camera_input", substitute):
        job, children = open_preview()
        press("lip_record")
        wait(lambda: panel.count >= 60)
        press("lip_finish")
        wait(lambda: panel.state in ("reading", "review", "error"), 5)
        assert children[1].poll() is not None and not panel.frame, "capture must stop before inference"
        wait(lambda: panel.state in ("review", "error"), 55)
        assert panel.state == "review" and panel.text() and not win.entry.get_text(), panel.error
        stopped(job, children)
        press("lip_close")
        print("PASS  File-backed preview, start, early finish, capture closed before decode and draft review", flush=True)

        job, children = open_preview()
        press("lip_record")
        wait(lambda: panel.count > 2)
        s.interrupt()
        stopped(job, children)
        assert not panel.active

        job, children = open_preview()
        win.window.hide()
        drain()
        stopped(job, children)
        assert not panel.active
        win.window.show()
        drain()
        job, children = open_preview()
        GLib.source_remove(panel.timer)
        panel.expire()
        stopped(job, children)
        assert panel.state == "error"
        press("lip_close")
        print("PASS  Cancel during recording, hide during preview and timeout all release both children", flush=True)


app = subprocess.Popen([sys.executable, str(ROOT/"tests/window.py")], stdout=subprocess.PIPE)
try:
    assert app.stdout.readline().strip() == b"mapped"
    # Even a regression that tries to access a recorder or V4L2 device
    # should fail this test without touching one.
    with patch.object(reader, "camera_input", side_effect=AssertionError("Unexpected real camera")), \
            patch("paraglide.session.voice_argv", side_effect=AssertionError("Unexpected microphone")):
        check_editor()
        check_directions()
        check_cancel()
        check_progress()
        check_failures()
        if args.clip:
            check_camera()
        assert not errors, errors
finally:
    s.stop(force=True)
    app.terminate()
    app.wait(4)
