"""Real PipeWire recorder, GTK, AT-SPI and wake model in a hardware-free namespace."""
from pathlib import Path
from types import SimpleNamespace
import os
import select
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
home = Path.home()
editor = sys.argv[1:] == ["--editor"]
if (sys.flags.optimize or ROOT != Path("/app") or not home.name.startswith("paraglide-test-")
        or str(home) != os.getenv("XDG_RUNTIME_DIR") or os.getenv("DISPLAY")
        or any(Path(p).exists() for p in ("/dev/snd", "/dev/input", "/run/user"))
        or list(Path("/dev").glob("video*"))):
    raise SystemExit("Use tests/pipewire.py --wake CUES for isolated playback.")
if editor:
    assert os.environ["GDK_BACKEND"] == "wayland" and os.environ["WLR_BACKENDS"] == "headless"
    assert Path(os.environ["SWAYSOCK"]).parent == home
else:
    assert os.environ["GDK_BACKEND"] == "broadway" and not os.getenv("WAYLAND_DISPLAY")

os.environ.update(PIPEWIRE_RUNTIME_DIR=str(home), PIPEWIRE_REMOTE="pipewire-0",
                  PARAGLIDE_VOICE_ENV="/voice", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
sys.path.insert(0, str(ROOT))
import cairo
from headless import service
from pipewire import loopback
from paraglide.cli import parse_args
from paraglide.desktop import Desktop
from paraglide.intent import Command, spoken
from paraglide.session import voice_argv
from paraglide.ui import Gdk, GLib, Overlay


def wait(check, timeout=10):
    end = time.monotonic()+timeout
    while not check():
        for _ in range(40):
            if not GLib.MainContext.default().iteration(False):
                break
        if time.monotonic() > end:
            raise AssertionError((check.__code__.co_firstlineno, session.caption(), session.notice,
                                  session.review, events[-8:]))
        time.sleep(.012)


def drain(seconds=.3):
    end = time.monotonic()+seconds
    wait(lambda: time.monotonic() > end, seconds+1)


def play(name, timeout=10):
    print("Cue", name, flush=True)
    with service(["pw-play", "--target=paraglide.sink", f"/cues/{name}.wav"], os.environ) as player:
        wait(lambda: player.poll() is not None, timeout)
        assert player.returncode == 0


def capture(name, width=200, height=120):
    if Path("/frames").is_dir():
        drain(.14)
        canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(canvas)
        cr.translate((width-win.w)//2, 0)
        win.window.draw(cr)
        canvas.write_to_png(f"/frames/{name}.png")


def observe(worker, event):
    if event["event"] != "level":
        events.append(event)
        if event["event"] in ("error", "exit", "skipped"):
            errors.append(event)
        if event["event"] == "transcript":
            turns.append(event["text"])
            print("Recognized", turns[-1], flush=True)
    handler(worker, event)


def subject():
    return desktop.observe("Draft editor").resolve(Command("read", "Subject")).value


def check_editor(recording):
    def approve():
        assert session.review and not win.review_blocked
        win.widgets["allow"].emit("clicked")
        wait(lambda: not session.worker)
        drain()
        assert not session.notice and not session.review, session.notice

    def picture(name):
        if Path("/frames").is_dir():
            drain()
            subprocess.run(["grim", "-s", "1", f"/frames/{name}.png"], timeout=6, check=True)

    guest = session.desk
    try:
        assert guest.env["DISPLAY"].startswith(":") and "WAYLAND_DISPLAY" not in guest.env
        wait(lambda: guest.had_client and guest.surface and guest.properties("_NET_ACTIVE_WINDOW")[0])
        assert not recording()
        session.enable_voice()
        wait(lambda: session.listening and recording(), 20)
        play("paste")
        drain(1.5)
        assert not turns and not session.review and not document.read_text()
        play("short")
        wait(lambda: session.awake)
        play("paste")
        wait(lambda: session.review)
        proposed, = spoken(turns[-1])
        assert proposed.op == "append" and not proposed.target
        assert proposed.text.casefold().rstrip(".") == "hello from london"
        before = session.review
        assert proposed.text in before
        picture("voice-paste")
        play("approve")
        wait(lambda: len(turns) == 2)
        assert session.review == before and not document.read_text()
        approve()
        print("PASS  Private Mousepad paste required a wake and explicit approval", flush=True)

        play("turn")
        wait(lambda: session.awake)
        play("save")
        wait(lambda: session.review)
        assert session.review.startswith("Press Control+s in ") and not document.read_text()
        picture("voice-save")
        approve()
        wait(lambda: document.read_text().rstrip("\n") == proposed.text)
        assert document.read_text() in (proposed.text, proposed.text+"\n")
        picture("voice-saved")
        play("stop")
        wait(lambda: not session.voice and not recording())
        assert not errors and guest.is_running() and not session.closed
        print("PASS  Reviewed a spoken shortcut, read the exact file back and muted with Mousepad open", flush=True)
    finally:
        session.stop(force=True)
        assert all(child.poll() is not None for child in guest.processes)
        assert not recording()


if editor:
    document = home/"sample.txt"
    document.write_text("")
    config = parse_args(["control", "--size", "1024x640", "--standby", "--speech-model", "/weights",
                         "--", "mousepad", "--disable-server", str(document)])
else:
    config = parse_args(["wake", "--speech-model", "/weights", "--target", "Draft editor",
                         "--vocabulary", "Amber"])
win = Overlay(None, config)
session = win.session
handler = session.voice_event
session.voice_event = observe
events, errors, turns = [], [], []
if editor:
    with loopback(wait) as recording:
        check_editor(recording)
    sys.exit(0)

desktop = Desktop()
with loopback(wait) as recording, service([sys.executable, "tests/window.py"], os.environ,
                                         stdout=subprocess.PIPE) as app:
    try:
        assert app.stdout.readline().strip() == b"mapped"
        assert not recording()
        # This test has no host audio sockets or devices. The sole source in
        # the fresh graph is the loopback created by tests/pipewire.py.
        def virtual_mute(value):
            subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", str(value)],
                           timeout=4, check=True)

        virtual_mute(1)
        session.enable_voice()
        wait(lambda: session.input_muted or errors, timeout=24)
        assert not recording() and not errors and session.caption() == "Mic muted"
        capture("linux-muted", 560, 238)
        virtual_mute(0)
        wait(lambda: session.listening or errors, timeout=24)
        assert not errors and recording() and not session.editor
        worker = session.voice.process
        virtual_mute(1)
        wait(lambda: session.input_muted and not recording())
        virtual_mute(0)
        wait(lambda: session.listening and recording())
        print("PASS  System mute prevented recording, closed an active stream, then resumed only after unmute", flush=True)
        assert session.enable_wake() and session.voice.process is worker
        assert session.caption() == "“Hey Glide”"
        capture("waiting")
        def used_cpu():
            fields = Path(f"/proc/{worker.pid}/stat").read_text().rsplit(")", 1)[1].split()
            return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

        wall, cpu = time.monotonic(), used_cpu()
        drain(4)
        cpu_percent = 100*(used_cpu()-cpu)/(time.monotonic()-wall)
        rss = int(Path(f"/proc/{worker.pid}/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")
        print(f"Standby worker on silence, {cpu_percent:.1f}% of a core, {rss/(2**20):.0f} MiB resident", flush=True)
        assert not turns and not session.awake and recording()
        for name in ("ordinary", "similar", "quoted"):
            play(name)
            drain(.6)
        drain(2)
        assert not turns and not session.scene.state.clock and not session.awake
        assert not any(e["event"] in {"start", "awake"} for e in events), events
        print("PASS  No action for an ordinary command, similar words or a quoted trigger", flush=True)

        play("short")
        wait(lambda: session.awake)
        assert session.caption() == "Listening"
        capture("awake")
        play("question")
        wait(lambda: session.scene.state.text.startswith("Yes") and not session.awake)
        assert len(turns) == 1 and session.source == "speech"
        capture("reply", 480, 215)
        capture("answer", 280, 195)
        play("clock")
        wait(lambda: session.scene.state.clock and not session.awake)
        print("Decode times in ms", [event["elapsed_ms"] for event in events if "elapsed_ms" in event], flush=True)
        play("clear")
        drain(2.5)
        assert len(turns) == 2 and session.scene.state.clock == "school"
        print("PASS  One breath, wake then command, return to standby and ignore an extra command", flush=True)

        play("turn")
        wait(lambda: session.awake)
        wait(lambda: not session.awake, 11)
        play("clear")
        drain(2.5)
        assert len(turns) == 2 and session.scene.state.clock == "school"
        play("short")
        wait(lambda: session.awake)
        session.interrupt()
        drain(.3)
        play("clear")
        drain(2.5)
        assert len(turns) == 2 and session.scene.state.clock == "school"
        print("PASS  Timeout and manual cancellation disarmed the next turn", flush=True)

        play("fill")
        wait(lambda: session.review)
        review = session.review
        approved, = spoken(turns[-1])
        assert (approved.op, approved.target.casefold()) == ("fill", "subject")
        # Literal dictation keeps Whisper's final punctuation. Compare the
        # exact proposed payload, including that punctuation, on readback.
        assert approved.text.casefold() in {"amber", "amber."} and approved.text in review and not subject()
        play("approve")
        wait(lambda: len(turns) == 4)
        assert session.review == review and not subject()
        win.widgets["allow"].emit("clicked")
        wait(lambda: not session.worker)
        assert subject() == approved.text, subject()
        print("PASS  Spoken yes could not approve the separate GTK edit. Explicit approval changed the field", flush=True)

        clip = Path("/phrase.mp4")
        if clip.is_file():
            win.entry.set_text("Set the subject to ")
            win.entry.set_position(-1)
        play("lips")
        wait(lambda: win.silent.active)
        wait(lambda: not recording())
        assert not win.silent.job and not session.voice and worker.poll() is not None
        if clip.is_file():
            panel = win.silent
            assert panel.state == "idle"
            panel.start(path=clip)
            wait(lambda: panel.state in {"review", "error"}, 75)
            assert panel.state == "review" and not panel.job, panel.error
            reading = panel.text()
            assert reading and not recording() and not session.voice
            win.widgets["lip_insert"].emit("clicked")
            assert win.lip_draft and win.entry.get_text() == "Set the subject to "+reading
            assert not session.review and not session.worker and subject() == approved.text
            win.entry.set_text("")
            print(f"PASS  Real silent decoder inserted an unsent {len(reading.split())}-word draft after voice wake",
                  flush=True)
        else:
            win.silent.close()
        assert not recording() and not session.voice
        print("PASS  Voice switched to silent input with both recorder and camera off", flush=True)

        for cue in ("mute", "stop"):
            if cue == "mute":
                state = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                assert win.on_key(None, SimpleNamespace(state=state, keyval=Gdk.KEY_M))
            else:
                assert session.enable_wake()
            wait(lambda: session.listening or errors, timeout=24)
            worker = session.voice.process
            assert recording()
            play(cue)
            wait(lambda: not session.voice)
            wait(lambda: not recording())
            assert worker.poll() is not None and not session.listening and not session.awake
        assert not errors, errors
        capture("muted", 540, 275)
        print("PASS  Both spoken mute commands stopped the process and removed the PipeWire stream", flush=True)
        if Path("/cues/human-name.wav").is_file():
            # Two separate, unmodified human recordings. Only the first
            # instruction in the second clip is authorised by the wake.
            before = len(turns)
            session.submit("Clear the screen")
            wait(lambda: not session.scene.state.text and not session.scene.state.clock)
            assert session.enable_wake("Smart Mirror")
            wait(lambda: session.listening, timeout=18)
            play("human-name")
            wait(lambda: session.awake)
            play("human-commands", timeout=23)
            drain(3)
            assert len(turns) == before+1 and not errors and not session.awake
            assert session.scene.state.text == "Yes, I can hear you."
            capture("human", 480, 215)
            session.mute()
            wait(lambda: not recording())
            print("PASS  A human wake unlocked the first reference instruction and no later turns", flush=True)
        # An abrupt UI exit closes the worker's control pipe. Check both
        # recording and muted-wait exits without killing the worker group.
        for muted in (0, 1):
            virtual_mute(muted)
            with service(voice_argv(session.config), os.environ,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
                wait(lambda: select.select([child.stdout], [], [], 0)[0], timeout=20)
                expected = b"input-muted" if muted else b"listening"
                assert expected in child.stdout.readline()
                assert recording() != bool(muted)
                child.stdin.close()
                wait(lambda: child.poll() is not None and not recording())
                assert child.returncode == 0
        print("PASS  Closing the parent pipe stopped capture and the muted wait", flush=True)
    finally:
        session.stop(force=True)
