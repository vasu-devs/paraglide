"""Exercise conversation, revision and execution on an isolated Wayland desktop.

Run from tests/pipewire.py --agent. The microphone receives only test WAVs.
"""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def mounts(etc, folder, cuda, *, nested=False, browser=False, launch=False):
    """Add only the local model, WAVs and optional CUDA runtime to the test."""
    from wake_samples import AGENT, BROWSER, LAUNCH
    args = []

    def bind(src, dest=None, mode="--ro-bind"):
        src = Path(src)
        args.extend([mode, str(src.resolve(strict=True)), str(dest or src)])

    if not nested:
        for name in ("bin", "assets"):
            bind(ROOT/name, "/app/"+name)
    for name in ((".paraglide/vision",) if browser else (".paraglide/agent", ".paraglide/wake")):
        bind(ROOT/name, "/app/"+name)
    group = "browser" if browser else "launch" if launch else "agent"
    for name in (BROWSER if browser else LAUNCH if launch else AGENT):
        path = folder/(name+".wav")
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"Missing test cue at {path}. Use tests/wake_samples.py --{group}.")
        bind(path, "/cues/"+path.name)
    for path in ("/sys/devices/system/cpu", "/sys/devices/system/node"):
        if not nested and Path(path).exists():
            bind(path)
    if cuda:
        # No host graphics sockets, input, video or physical audio devices.
        (etc/"ld.so.cache").write_bytes(Path("/etc/ld.so.cache").read_bytes())
        bind(ROOT/".paraglide/cuda", "/app/.paraglide/cuda")
        for name in ("nvidia0", "nvidiactl", "nvidia-uvm", "nvidia-uvm-tools", "nvidia-modeset"):
            if nested and name in ("nvidia0", "nvidiactl"):
                continue  # The Hyprland test already supplied the requested GPU.
            dev = Path("/dev", name)
            if dev.is_char_device() and not dev.is_symlink():
                bind(dev, mode="--dev-bind")
        for directory in ("/proc/driver/nvidia", "/sys/module/nvidia", "/sys/module/nvidia_uvm",
                          "/sys/bus/pci", "/sys/dev/char", "/sys/class/drm", "/sys/devices/virtual/nvidia",
                          "/opt/cuda"):
            if Path(directory).exists() and not (nested and directory.startswith("/sys/")):
                bind(directory)
        for gpu in (() if nested else Path("/proc/driver/nvidia/gpus").iterdir()):
            device = Path("/sys/bus/pci/devices", gpu.name).resolve(strict=True)
            if not device.is_relative_to("/sys/devices"):
                raise SystemExit("Unrecognised GPU device path.")
            bind(device)
    return args


def launch_task(window, desktop, speak, wait, capture):
    """Begin with no windows, then check real app identities and text via a separate AT-SPI client."""
    session = window.session

    def apps(name):
        return [t for t, _, _ in desktop.windows() if t.app == name]

    def documents():
        return {t.path: next(c.value for c in desktop.observe(t).controls if "fill" in c.ops)
                for t in apps("gnome-text-editor")}

    def review(part):
        wait(lambda: session.review or not session.worker, 90)
        print("Review", session.review, session.notice, flush=True)
        assert part in session.review and not window.review_blocked and "allow" in window.zones
        return session.review

    def allow():
        window.widgets["allow"].clicked()

    def start():
        if not session.conversing:
            speak("go")
            wait(lambda: session.conversing)

    assert not desktop.windows()
    session.submit("Which apps can you open?")
    wait(lambda: not session.worker)
    assert "Text Editor" in session.scene.state.text and "Calculator" in session.scene.state.text
    session.submit("Open Calculator and No Such App")
    wait(lambda: not session.worker or session.review)
    assert not session.review and "No Such App" in session.notice and not session.scene.state.text
    session.submit("Open Calculator and Text Editor")
    review("org.gnome.Calculator.desktop")
    session.respond(False)
    assert not session.worker and not desktop.windows()
    print("PASS  Real menu discovery, missing second launcher and rejected first launch", flush=True)
    start()
    speak("capabilities")
    assert not session.worker and "open apps" in session.scene.state.text
    print("PASS  An accurate capability answer required no model or active window", flush=True)
    speak("open")
    first = review("org.gnome.Calculator.desktop")
    assert "1 of 2" in first
    speak("positive")
    assert first == session.review and not desktop.windows()
    allow()
    assert "2 of 2" in review("org.gnome.TextEditor.desktop")
    # The compositor can map a window before a second accessibility
    # client receives the registration signal.
    print("First launch", session.scene.state.text, flush=True)
    wait(lambda: len(apps("gnome-calculator")) == 1, 8)
    assert len(apps("gnome-calculator")) == 1 and not apps("gnome-text-editor")
    allow()
    value = review("\n\nDocument\n").split("\n\nDocument\n", 1)[1]
    assert value.casefold().rstrip(".!") == "hello from london"
    assert list(documents().values()) == [""]
    allow()
    wait(lambda: not session.worker)
    original = documents()
    assert list(original.values()) == [value] and "Verified" in session.scene.state.text
    capture("opened")
    print("PASS  One voice request opened Calculator and Text Editor and typed the approved text", flush=True)
    start()
    speak("newdraft")
    review("org.gnome.TextEditor.desktop")
    allow()
    draft = review("\n\nDocument\n").split("\n\nDocument\n", 1)[1]
    assert "welcome" in draft.casefold() and "design" in draft.casefold()
    assert len(documents()) == 2
    allow()
    wait(lambda: not session.worker)
    after = documents()
    assert original.items() <= after.items() and draft in after.values() and "Verified" in session.scene.state.text
    print("PASS  The voice agent wrote a generated welcome into a new window and kept the first intact", flush=True)
    wait(lambda: not session.conversing)
    speak("two")
    for i in (1, 2):
        assert f"{i} of 2" in review("org.gnome.Calculator.desktop")
        allow()
    wait(lambda: not session.worker)
    wait(lambda: len(apps("gnome-calculator")) == 3, 8)
    assert len(apps("gnome-calculator")) == 3 and documents() == after
    print("PASS  Two more Calculator windows appeared and both documents were unchanged", flush=True)


def exercise():
    home = Path.home()
    nested = ("--nested" in sys.argv and Path("/run/paraglide-test").is_dir()
              and os.getenv("XDG_RUNTIME_DIR") == "/run/pg" and os.getenv("HYPRLAND_INSTANCE_SIGNATURE"))
    headless = (os.getenv("WLR_BACKENDS") == "headless" and str(home) == os.getenv("XDG_RUNTIME_DIR")
                and Path(os.environ["SWAYSOCK"]).parent == home)
    if (sys.flags.optimize or ROOT != Path("/app") or not (nested or headless)
            or not home.name.startswith("paraglide-test-") or os.getenv("DISPLAY")
            or any(Path(p).exists() for p in ("/dev/snd", "/dev/input", "/run/user"))
            or list(Path("/dev").glob("video*")) or os.getenv("GDK_BACKEND") != "wayland"):
        raise SystemExit("Use tests/pipewire.py --agent with isolated playback.")
    sys.path[:0] = [str(ROOT), str(ROOT/"tests")]
    os.environ.update(PIPEWIRE_RUNTIME_DIR=str(home), PIPEWIRE_REMOTE="pipewire-0",
                      PARAGLIDE_VOICE_ENV="/voice", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    from headless import service
    from pipewire import loopback
    from paraglide.cli import parse_args
    from paraglide.desktop import Desktop
    from paraglide.ui import GLib, Overlay

    heard = []
    session = None
    desktop = Desktop()

    def wait(check, timeout=15):
        deadline = time.monotonic()+timeout
        while not check():
            for _ in range(45):
                if not GLib.MainContext.default().iteration(False):
                    break
            if time.monotonic() > deadline:
                raise AssertionError((check.__code__.co_firstlineno, getattr(session, "status", ""),
                                      getattr(session, "notice", ""), getattr(session, "review", ""), heard[-2:]))
            time.sleep(.014)

    def drain(duration):
        end = time.monotonic()+duration
        wait(lambda: time.monotonic() >= end)

    def capture(name):
        if Path("/frames").is_dir():
            drain(.3)
            subprocess.run(["grim", "/frames/"+name+".png"], check=True, timeout=5)

    def voice(worker, event):
        if event["event"] in {"conversation", "transcript", "unclear", "error", "skipped", "exit"}:
            heard.append(event)
            print("Speech", event, flush=True)
        voice_event(worker, event)

    def speak(name):
        print("Playing", name, flush=True)
        heard.clear()
        with service(["pw-play", "--target=paraglide.sink", "/cues/"+name+".wav"], os.environ) as player:
            wait(lambda: player.poll() is not None)
            assert player.returncode == 0
        wait(lambda: heard, 30)
        assert len(heard) == 1 and heard[0]["event"] in {"transcript", "conversation"}, heard

    def check_review():
        wait(lambda: session.review or not session.worker, 90)
        review = session.review
        print("Review", review, session.notice, flush=True)
        assert not window.review_blocked and "allow" in window.zones
        assert review.startswith("Set 1 field in Reminder.txt") and "\n\nDocument\n" in review
        assert "Bristol" in review and "Thursday" in review and "Monday" not in review and "Friday" not in review
        assert document("text-editor") == ""
        return review

    def document(app):
        target, = [t for t, _, _ in desktop.windows() if app in t.app]
        return next(n.value for n in desktop.observe(target).controls if "fill" in n.ops)

    def owner(process, name, port=None):
        print(name, "uid", os.getuid(), "pid", process.pid, time.strftime("%FT%T"), "port", port, flush=True)

    notes, target = home/"Launch notes.txt", home/"Reminder.txt"
    original = ("The Vega launch is on Thursday in Bristol.\nAna will book the room on Monday.\n"
                "Mo is preparing slides for Friday.\n")
    notes.write_text(original)
    target.write_text("")
    children = []
    launch = "--launch" in sys.argv
    with ExitStack() as stack:
        if launch:
            # The private session bus starts before the headless compositor.
            # Supply its display to D-Bus activated apps like GNOME Text Editor.
            assert headless or nested
            subprocess.run(["dbus-update-activation-environment", "WAYLAND_DISPLAY", "GDK_BACKEND",
                            "GSK_RENDERER", "XDG_RUNTIME_DIR", "NO_AT_BRIDGE"], check=True, timeout=5)
        else:
            for argv in (["mousepad", "--disable-server", str(notes)], ["gnome-text-editor", "--standalone", str(target)]):
                process = stack.enter_context(service(argv, os.environ))
                children.append(process)
                owner(process, argv[0])
                drain(.6)
            wait(lambda: len(desktop.windows()) >= 2)
            assert document("mousepad") == original and document("text-editor") == ""
        recording = stack.enter_context(loopback(wait))
        device = "cuda" if "--cuda" in sys.argv else "cpu"
        window = Overlay(None, parse_args(["wake", "--agent", "--speech-model", "/weights", "--device", device]))
        session = window.session
        stack.callback(session.stop, True)
        model = session.model_host.process
        owner(model, session.config.model, session.model_host.port)
        voice_event = session.voice_event
        session.voice_event = voice
        assert not recording()
        session.enable_voice()
        worker = session.voice.process
        owner(worker, "Speech")
        wait(lambda: session.listening or heard, 45)
        assert session.listening and not heard
        wait(recording)
        drain(.65)
        capture("before")
        if launch:
            launch_task(window, desktop, speak, wait, capture)
            speak("mute")
            wait(lambda: not recording())
            session.stop(force=True)
            assert worker.poll() is not None and model.poll() is not None
            print("PASS  Recorder, speech worker and model closed", flush=True)
            return
        assert "talk" in window.zones and "compose" in window.zones
        x, y, w, h = window.zones["talk"]
        assert window.region.contains_point(x+w//2, y+h//2) and not session.keyboard
        window.widgets["talk"].clicked()
        wait(lambda: session.conversing)
        assert session.caption() == "Listening" and session.voice.process is worker
        assert "talk" not in window.zones and not session.keyboard
        speak("miccheck")
        assert not session.worker and session.conversing
        assert "I heard you" in session.scene.state.text and "30 seconds" in session.scene.state.text
        capture("miccheck")
        speak("sleep")
        wait(lambda: not session.conversing)
        assert session.caption() == "“Hey Glide”" and recording()
        assert "talk" in window.zones
        print("PASS  Manual conversation answered a mic check locally and returned to standby.", flush=True)
        speak("retry")
        assert session.conversing and session.caption() == "Listening"
        assert not session.worker and not session.review
        print("PASS  A repeated wake request opened just one conversation.", flush=True)
        speak("native")
        prior = check_review()
        assert "talk" not in window.zones and not session.talk()
        capture("review")
        speak("positive")
        assert prior == session.review and not document("text-editor")
        speak("nativechange")
        revised = check_review()
        assert prior != revised and "Vega" not in revised
        capture("revision")
        window.widgets["allow"].clicked()
        wait(lambda: not session.worker)
        assert document("mousepad") == original and notes.read_text() == original
        assert document("text-editor") == revised.split("\n\nDocument\n")[1]
        assert not session.notice and "Verified" in session.scene.state.text
        wait(lambda: not session.conversing)
        capture("after")
        print("PASS  Voice conversation, revision, rejection of yes and verified cross-app edit.", flush=True)
        folder = Path(session.config.export_dir)
        speak("go")
        speak("note")
        wait(lambda: session._offered or not session.worker, 75)
        assert session._offered, session.notice
        speak("cancel")
        wait(lambda: not session.worker)
        assert not list(folder.glob("*.txt")) and not session.goal
        print("PASS  A spoken retraction prevented a pending save.", flush=True)
        wait(lambda: not session.conversing)
        speak("autonomous")
        wait(lambda: not session.worker, 75)
        path, = folder.glob("*.txt")
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.read_text() == session.goal["draft"]+"\n" and len(path.read_text().splitlines()) == 5
        print("PASS  One spoken request produced a verified private note.", path.read_text(), flush=True)
        capture("saved")
        speak("go")
        speak("checklist")
        wait(lambda: session.review or not session.worker, 90)
        assert session.goal and not session.review, (session.notice, session.review)
        assert [t["app"].split(".")[-1] for t in session.goal["windows"]] == ["mousepad"]
        other, = set(folder.glob("*.txt")) - {path}
        text = other.read_text()
        print("Action list", text, flush=True)
        tasks = [line for line in text.splitlines() if line.startswith("[ ] ")]
        assert len(tasks) == 2 and text == session.goal["draft"]+"\n"
        assert tasks == ["[ ] "+line for line in original.splitlines()[1:]], tasks
        assert document("mousepad") == original and document("text-editor") == revised.split("\n\nDocument\n")[1]
        print("PASS  One spoken goal read a real editor and saved both assignments with owners and deadlines.")
        capture("tasks")
        speak("sleep")
        wait(lambda: not session.conversing)
        assert recording()
        speak("go")
        assert session.conversing
        start = time.monotonic()
        wait(lambda: not session.conversing, 35)
        assert time.monotonic()-start > 27 and recording() and not session.awake
        print("PASS  Idle timeout in seconds", round(time.monotonic()-start, 2), flush=True)
        speak("mute")
        wait(lambda: not recording())
        assert not session.talk()
        assert worker.poll() is not None
        session.stop(force=True)
        assert model.poll() is not None
    assert all(child.poll() is not None for child in children)
    print("PASS  Recorder, speech worker, model and editors closed", flush=True)


if __name__ == "__main__":
    exercise()
