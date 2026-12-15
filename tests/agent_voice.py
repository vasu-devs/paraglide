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


def mounts(etc, folder, cuda, *, nested=False):
    """Add only the local model, WAVs and optional CUDA runtime to the test."""
    from wake_samples import AGENT
    args = []

    def bind(src, dest=None, mode="--ro-bind"):
        src = Path(src)
        args.extend([mode, str(src.resolve(strict=True)), str(dest or src)])

    if not nested:
        for name in ("bin", "assets"):
            bind(ROOT/name, "/app/"+name)
    for name in (".paraglide/agent", ".paraglide/wake"):
        bind(ROOT/name, "/app/"+name)
    for name in AGENT:
        path = folder/(name+".wav")
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"Missing test cue at {path}. Use tests/wake_samples.py --agent.")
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
    with ExitStack() as stack:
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
        speak("go")
        assert session.conversing and session.caption() == "Listening"
        speak("native")
        prior = check_review()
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
        assert worker.poll() is not None
        session.stop(force=True)
        assert model.poll() is not None
    assert all(child.poll() is not None for child in children)
    print("PASS  Recorder, speech worker, model and editors closed", flush=True)


if __name__ == "__main__":
    exercise()
