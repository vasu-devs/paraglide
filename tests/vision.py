"""Test a local vision model on an unlabelled GTK window. Reject every proposal."""
import math
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

W, H = 800, 520
BLUE, YELLOW, GREEN = (153, 137), (622, 385), (584, 132)


def guest(signal):
    assert os.environ.get("GDK_BACKEND") == "x11" and not os.environ.get("WAYLAND_DISPLAY")
    assert Path.home().name.startswith("paraglide-display-") and Path.home().parent.name == "desktops"
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    assert signal.parent.name.startswith("paraglide-test-") and signal.name == "variant"
    variant = "base"

    def paint(_widget, cr):
        cr.set_source_rgb(.97, .97, .98)
        cr.paint()
        cr.set_source_rgb(.05, .33, .95)
        cr.rectangle(BLUE[0]-42, BLUE[1]-42, 84, 84)
        if variant == "duplicate":
            cr.rectangle(361, 95, 84, 84)
        cr.fill()
        cr.set_source_rgb(.94, .17, .14)
        cr.move_to(203, 303)
        cr.line_to(257, 367)
        cr.line_to(203, 431)
        cr.line_to(149, 367)
        cr.close_path()
        cr.fill()
        cr.set_source_rgb(.02, .62, .21)
        cr.move_to(GREEN[0], GREEN[1]-56)
        cr.line_to(GREEN[0]+57, GREEN[1]+47)
        cr.line_to(GREEN[0]-57, GREEN[1]+47)
        cr.close_path()
        cr.fill()
        cr.set_source_rgb(1, .81, 0)
        cr.arc(*((410, 255) if variant == "moved" else YELLOW), 46, 0, math.tau)
        cr.fill()
        return True

    window = Gtk.Window(title="Untitled")
    window.set_decorated(False)
    window.set_default_size(W, H)
    window.fullscreen()
    canvas = Gtk.DrawingArea()
    canvas.set_size_request(W, H)
    canvas.connect("draw", paint)
    window.add(canvas)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()

    def update():
        nonlocal variant
        state = signal.read_text()
        if state != variant:
            variant = state
            canvas.queue_draw()
        return True

    GLib.timeout_add(80, update)
    Gtk.main()


def menu_config(entry, guest_argv):
    """Read a real Control shortcut, select only our fixture on the private display."""
    from paraglide.chooser import application_argv, GLib
    from paraglide.cli import parse_args
    from picker import Gio, choose_test_app

    command = application_argv(Gio.DesktopAppInfo.new_from_filename(str(entry)))
    normal = [str(ROOT/"bin/paraglide"), "control", "--local", "--vision"]
    if command not in (normal, [*normal, "--device", "cuda", "--speech-model", "large-v3-turbo"]):
        raise AssertionError("Supply the Control shortcut installed by this checkout.")
    config = parse_args(command[1:])
    assert not config.listen and not config.hands_free
    assert Path(os.environ["XDG_DATA_HOME"]) == Path.home()
    apps = Path.home()/"applications"
    apps.mkdir(exist_ok=True)
    target = apps/"paraglide-target-test.desktop"
    args = " ".join(GLib.shell_quote(a.replace("%", "%%")) for a in guest_argv)
    target.write_text("[Desktop Entry]\nType=Application\nName=Shapes\n"
                      f"Exec={args}\nMimeType=text/plain;\n")
    choose_test_app(config, target)
    if config.control != guest_argv:
        raise AssertionError("The picker didn't return our isolated shapes fixture")
    print("PASS  Installed shortcut and native app picker returned the shapes fixture", config.size, flush=True)
    return config


def run(options, cases, audio=None, entry=None, speech=None):
    assert os.environ.get("GDK_BACKEND") == "broadway"
    assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
    assert Path.home().name.startswith("paraglide-test-")
    from paraglide.cli import parse_args
    from paraglide.ui import GLib, Overlay
    signal = Path.home()/"variant"
    signal.write_text("base")
    guest_argv = [sys.executable, "-I", str(Path(__file__).resolve()), "--guest", str(signal)]
    config = menu_config(entry, guest_argv) if entry else parse_args(
        ["control", "--size", f"{W}x{H}", "--vision", *options, "--", *guest_argv])
    if speech:
        device, model, snapshot = speech
        if entry:
            assert (config.device, config.speech_model) == (device, model)
        # HOME is disconnected. Substitute the same model's checked cache path.
        config.device, config.speech_model = device, snapshot
    win = Overlay(None, config)
    cpu = "--model-device" in options and "cpu" in options
    limit_at = time.monotonic()+(330 if cpu else 125)
    s = win.session
    desk = s.desk
    desk.env["PARAGLIDE_DEBUG"] = "1"  # synthetic window only
    if s.model_host:
        proc = s.model_host.process
        address = s.model_host.port
        store = Path(s.model_host.temp.name)
        print("Model host", proc.pid, time.strftime("%FT%T"), address, flush=True)
    blocked = []

    def reject(*_a, **_kw):
        blocked.append(True)
        raise AssertionError("A vision test attempted to send input.")

    def wait(check, limit=12):
        end = min(limit_at, time.monotonic()+limit)
        while not check():
            assert time.monotonic() < end and not s.closed, (s.caption(), s.notice, s.review)
            for _ in range(24):
                if not GLib.MainContext.default().iteration(False):
                    break
            time.sleep(.01)

    desk.xtest.fake_input = desk.events = reject
    try:
        wait(lambda: desk.had_client and desk.surface and desk.properties("_NET_ACTIVE_WINDOW")[0])
        desk.check_server()
        t0 = time.monotonic()
        wait(lambda: time.monotonic()-t0 > .5)
        if audio:
            from voice_vision import start
            speak = start(s, wait, audio)
            width, height = config.size
            for case, expected in (
                    ("grid", {"op": "click", "points": [round(width*.30), height//2]}),
                    ("shortcut", {"op": "key", "keys": ["Control_L", "Shift_L", "s"]})):
                speak(case)
                wait(lambda: s.review or s.worker is None)
                actual = desk.preview[2] if desk.preview else None
                assert s.review and actual == expected, (s.review, s.notice, actual)
                s.respond(False)
                wait(lambda: not s.review and not s.worker)
                assert not desk.preview and not blocked
                print("PASS  Heard and declined", case, actual, flush=True)
        for case in cases:
            text = {"tap": "Click the yellow circle",
                    "moved": "Click the yellow circle",
                    "duplicate": "Click the blue square",
                    "drag": "Drag the blue square onto the yellow circle",
                    "locate": "Point to the green triangle",
                    "absent": "Click the purple hexagon"}[case]
            variant = case if case in ("moved", "duplicate") else "base"
            if signal.read_text() != variant:
                signal.write_text(variant)
                changed = time.monotonic()
                wait(lambda: time.monotonic()-changed > .45)
            start = time.monotonic()
            if audio:
                speak(case)
                assert s.source == "speech" and s.voice.process.poll() is None
            else:
                s.submit(text)
            wait(lambda: s.review or s.worker is None, 315 if cpu else 98)
            action = desk.preview[2] if desk.preview else None
            print(f"{case}  {time.monotonic()-start:.1f} s", s.review or s.notice, action,
                  [m.box for m in s.scene.state.marks], flush=True)
            assert not blocked
            if case in ("absent", "duplicate"):
                assert not s.review and not action and "one clear match" in s.notice, s.notice
                assert not s.scene.state.marks
            elif case == "locate":
                assert not s.review and not action and s.scene.state.marks, s.notice
                x, y, w, h = s.scene.state.marks[0].box
                width, height = config.size
                actual = (width*x, height*y, width*w, height*h)
                expected = (GREEN[0]-57, GREEN[1]-56, 114, 103)
                assert max(abs(a-b) for a, b in zip(actual, expected)) <= 1, actual
            else:
                assert s.review and "vision model" in s.review and action, s.notice
                assert action["op"] == ("drag" if case == "drag" else "click")
                coords = action["points"]
                error = math.dist(coords[-2:], (410, 255) if case == "moved" else YELLOW)
                print(f"Yellow circle target error {error:.1f} px", flush=True)
                assert error <= 1, coords
                if case == "drag":
                    assert len(coords) == 4
                    error = math.dist(coords[:2], BLUE)
                    print(f"Blue square target error {error:.1f} px", flush=True)
                    assert error <= 1, coords
                if audio:
                    # An actual voice interruption must clear the proposed
                    # gesture and stop its waiting task without any input.
                    speak("stop" if case == "tap" else "negative")
                    assert s.notice == "Stopped.", (s.review, s.notice)
                else:
                    s.respond(False)
                wait(lambda: not s.review and not s.worker)
                assert not desk.preview
            print("PASS ", case, flush=True)
        if audio:
            decoder = s.voice.process
            s.disable_voice(wait=True)
            assert decoder.poll() is not None and not s.voice
            print("PASS  Muted the offline speech stream", flush=True)
    finally:
        s.stop(force=True)
        assert not blocked
        if s.model_host:
            assert proc.poll() is not None and not store.exists()
            print("PASS  Stopped the session model and removed its temporary directory", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--guest"]:
        guest(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--local-spoken"]:
        device, model, snapshot, venv, audio, entry = sys.argv[2:]
        os.environ["PARAGLIDE_VOICE_ENV"] = venv
        run(["--local"], ["tap", "drag", "absent"], Path(audio), Path(entry) if entry else None,
            (device, model, snapshot))
    elif sys.argv[1:2] == ["--local"]:
        run(["--local"], sys.argv[2:] or ["tap"])
    elif sys.argv[1:2] == ["--from-menu"]:
        run([], sys.argv[3:] or ["tap"], entry=Path(sys.argv[2]))
    elif sys.argv[1:2] == ["--local-cpu"]:
        run(["--local", "--model-device", "cpu"], sys.argv[2:] or ["tap"])
    else:
        run(["--model", sys.argv[1], "--port", sys.argv[2]], sys.argv[3:] or ["tap"])
