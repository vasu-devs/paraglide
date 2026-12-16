"""CLI and single-instance session management via the user's session bus."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import re

from . import __version__
from .helpers import helper


def parser():
    p = argparse.ArgumentParser(prog="paraglide", description="Voice, silent lip reading, text and screen annotations for Linux.")
    p.add_argument("--version", action="version", version=f"ParaGlide {__version__}")
    p.add_argument("action", nargs="?", choices=("start", "toggle", "listen", "wake", "talk", "voice-status",
                                                 "mute", "stop", "cancel", "ask", "doctor",
                                                 "agent", "control", "video", "referee", "lips", "read-lips"),
                   default="start", help="Use wake to listen for “Hey Glide”, talk for a conversation in active agent wake mode, "
                   "mute to close the mic, or lips for a silent draft.")
    p.add_argument("instruction", nargs="*", help="Text for ask, or a local video for read-lips.")
    p.add_argument("--json", action="store_true", help="With read-lips, print up to three alternative readings as JSON.")
    p.add_argument("--listen", action="store_true", help="Start with the microphone on.")
    p.add_argument("--standby", action="store_true", help="Wait for “Hey Glide” locally before each voice command.")
    p.add_argument("--phrase", metavar="WORDS", help="With wake or --standby, replace the default triggers, e.g. 'Hello Computer'.")
    p.add_argument("--target", help="Pin an accessible app or window by name.")
    p.add_argument("--web", metavar="HTTPS_URL", help="Work only in a separate, ephemeral WebKit window.")
    p.add_argument("--video", metavar="FILE", help="Preview, trim and export one local video with FFmpeg.")
    p.add_argument("--camera", metavar="/dev/videoN", help="Preselect a camera for lips or referee. Requires on-screen approval.")
    p.add_argument("--court", metavar="X,Y,W,H", help="With referee --video, crop the play area in pixels.")
    p.add_argument("--monitor", type=int, help="Monitor index, starting at zero.")
    p.add_argument("--compact", action="store_true", help="Use a standalone window instead of a transparent overlay.")
    p.add_argument("--size", default="1280x800", help="Private desktop dimensions, e.g. 1280x800.")
    p.add_argument("--export-dir", default=os.path.expanduser("~/Documents/ParaGlide"))
    p.add_argument("--model", default=os.getenv("PARAGLIDE_MODEL", ""),
                   help="Enable a locally installed Ollama model for open-ended requests.")
    p.add_argument("--local", action="store_true", help="Run an installed model for this session with cloud disabled.")
    p.add_argument("--agent", action="store_true",
                   help="Work towards spoken or typed goals using a local model. The mic stays off unless requested.")
    p.add_argument("--model-device", choices=("auto", "cpu"),
                   help="Local model only. Let Ollama choose a device or restrict it to the CPU.")
    p.add_argument("--port", type=int, help="Existing Ollama loopback port (default 11434).")
    p.add_argument("--vision", action="store_true",
                   help="Include active-window pixels in local model requests. Requires --model or --local.")
    p.add_argument("--speech-model", default=os.getenv("PARAGLIDE_SPEECH_MODEL", "base.en"))
    p.add_argument("--vocabulary", default="", metavar="WORDS",
                   help="Give Whisper spelling hints for names, e.g. 'Aster, Wayland'.")
    p.add_argument("--language", default="en", help="Whisper language code. Use an empty string for auto.")
    p.add_argument("--device", choices=("cpu", "cuda"), default="cpu",
                   help="Speech only. Use CPU (default) or an NVIDIA GPU with CUDA 12 libraries.")
    p.add_argument("--pause", type=int, metavar="MS", help="Silence before a new utterance, 160–2000.")
    p.add_argument("--beam", type=int, default=3, choices=range(1,9), help="Whisper decoding beam size.")
    p.add_argument("--threads", type=int, default=2, choices=range(1,9), help="CPU threads for the speech decoder.")
    p.add_argument("--wake", default="", metavar="PHRASE", help="Only accept voice instructions prefixed by PHRASE.")
    p.add_argument("--hands-free", action="store_true", help="Skip review of low-impact, directly spoken commands.")
    p.add_argument("--check-voice", action="store_true",
                   help="With doctor, decode generated silence offline without opening the microphone.")
    p.add_argument("--check-wake", action="store_true",
                   help="With doctor, check the keyword and speech models offline without opening a mic.")
    p.add_argument("--check-lips", action="store_true",
                   help="With doctor, check visual speech models offline without opening the camera.")
    return p


def parse_args(argv):
    p = parser()
    application = []
    if "--" in argv and "control" in argv[:argv.index("--")]:
        split = argv.index("--")
        argv, application = argv[:split], argv[split+1:]
        if not application:
            p.error("choose an application after -- or omit -- to use the picker")
    args = p.parse_args(argv)
    if args.action == "agent":
        args.agent = True
        args.action = "start"
    if args.agent:
        if not args.vocabulary:
            args.vocabulary = "Mousepad, LibreOffice, Firefox, Chrome, Thunderbird, Text Editor, Files, Terminal, Code."
        if args.action in {"video", "referee", "read-lips", "mute", "cancel", "stop"} or args.video:
            p.error("use --agent with an app, a draft or a new session")
        if args.port is None:
            args.local = True
        elif not args.model:
            p.error("--agent with a self-managed server needs both --model and --port")
    if args.check_wake and args.action != "doctor":
        p.error("--check-wake is for doctor")
    if args.action == "mute" and len(argv) != 1:
        p.error("use mute on its own to switch off the microphone")
    if args.action in {"talk", "voice-status"} and len(argv) != 1:
        p.error(f"use {args.action} on its own with an existing ParaGlide session")
    if args.action == "wake":
        args.standby = True
    if args.phrase is not None:
        if not (args.standby or args.check_wake):
            p.error("--phrase needs wake, --standby or doctor --check-wake")
        from .wake_model import validate
        try:
            validate(args.phrase)
        except ValueError as exc:
            p.error(str(exc))
    if args.standby:
        if args.action not in ("start", "wake", "control", "video", "referee", "ask"):
            p.error("use wake on its own or add --standby to a new session")
        if args.listen or args.wake or args.hands_free:
            p.error("voice wake uses its own detector and reviews. Omit --listen, --wake and --hands-free")
        args.listen = True
    match = args.action == "referee"
    movie = args.video or args.action == "video" or match
    if args.check_lips and args.action != "doctor":
        p.error("--check-lips is for doctor")
    if args.json and args.action != "read-lips":
        p.error("--json is for read-lips")
    if args.action in ("lips", "read-lips") and (args.listen or args.video):
        p.error("use silent input without --listen or --video")
    if args.action == "read-lips":
        if len(args.instruction) != 1 or args.web or args.target or args.local or args.vision:
            p.error("use read-lips FILE [--json] with one local video")
    if args.camera is not None:
        if not (match or args.action == "lips") or not re.fullmatch(r"/dev/video[0-9]{1,3}", args.camera) or args.video:
            p.error("choose a single /dev/videoN with referee or lips, without --video")
    if args.court is not None:
        if not match or args.camera or not re.fullmatch(r"[0-9]{1,5}(?:,[0-9]{1,5}){3}", args.court):
            p.error("use --court X,Y,W,H with a recorded referee source")
        args.court = tuple(map(int, args.court.split(",")))
        if min(args.court[2:]) < 64 or any(n%2 for n in args.court):
            p.error("choose even coordinates and dimensions of at least 64 pixels")
    if args.pause is None:
        # Leave room for a short pause between spoken coordinates.
        args.pause = 704 if args.agent else 448 if args.action == "control" else 288
        if movie and not match:
            args.pause = 1472
    args.control = application
    if movie and (args.web or args.target or args.vision or args.compact or args.action == "control"):
        p.error("use --video with one local file and no --web, --vision, --compact, --target or control")
    if args.action == "control":
        if args.web or args.compact or args.target:
            p.error("use paraglide control [options] -- APP [app arguments] with no --web, --compact or --target")
    elif application:
        p.error("use control before -- APP")
    if not re.fullmatch(r"\d{3,4}x\d{3,4}", args.size):
        p.error("use --size WIDTHxHEIGHT")
    args.size = tuple(int(v) for v in args.size.split("x"))
    if not (640 <= args.size[0] <= 2560 and 480 <= args.size[1] <= 1440):
        p.error("private desktop size must be between 640x480 and 2560x1440")
    if args.action == "ask" and not args.instruction:
        p.error("ask requires an instruction")
    if args.action not in ("ask", "read-lips") and args.instruction:
        p.error("put an instruction after ask or a video file after read-lips")
    if args.model_device and not args.local:
        p.error("--model-device applies to --local only")
    if args.local:
        if args.port is not None or movie:
            p.error("use --local for application control without a server port or video mode")
        from .local import AGENT_MODEL, AGENT_STORE, DEFAULT_MODEL, VISION_STORE, manifest_name, Problem
        if not args.model:
            text_agent = (args.agent and not args.vision
                          and ((AGENT_STORE/manifest_name(AGENT_MODEL)).is_file()
                               or not (VISION_STORE/manifest_name(DEFAULT_MODEL)).is_file()))
            args.model = AGENT_MODEL if text_agent else DEFAULT_MODEL
        try:
            manifest_name(args.model)
        except Problem as exc:
            p.error(str(exc))
    if args.port is None:
        args.port = 11434
    if not 160 <= args.pause <= 2000 or not 1 <= args.port <= 65535:
        p.error("check the pause duration and port")
    if len(args.vocabulary) > 240 or not args.vocabulary.isprintable():
        p.error("use up to 240 printable characters for vocabulary hints")
    if args.vision and not args.model:
        p.error("--vision requires --model or --local")
    if args.web:
        if args.target or args.vision:
            p.error("--web uses its own page. Omit --vision and --target.")
        from .web import origin, Problem
        try:
            origin(args.web)
        except Problem as exc:
            p.error(str(exc))
    if args.action == "listen":
        args.listen = True
    return args


def check_voice(config):
    from .session import voice_argv
    try:
        result = subprocess.run([*voice_argv(config), "--load-only"], timeout=90,
                                capture_output=True, text=True,
                                env={**os.environ, "OMP_NUM_THREADS":"2", "OPENBLAS_NUM_THREADS":"1"})
        event = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return False, "The speech check took longer than 90 seconds."
    except (ValueError, OSError):
        return False, "The voice worker failed to start. Check bin/setup-voice and the selected device."
    if isinstance(event, dict):
        if not result.returncode and event.get("event") == "available":
            return True, "decoded silence offline"
        if event.get("event") == "error" and event.get("text"):
            return False, event["text"]
    return False, "The decoder did not complete the speech check."


def report_lips(check_models):
    from . import lip_model
    if check_models:
        from .lip_stream import check
        available, message = check()
    else:
        available = True
        message = "installed · use --check-lips to verify" if lip_model.installed() else "optional · run bin/setup-lips"
    print(f"{'Lip reading':<19} {message}")
    return available


def doctor(config):
    print(f"ParaGlide {__version__} · {sys.executable}")
    good = True
    for name in ("gi", "cairo"):
        have = importlib.util.find_spec(name) is not None
        good &= have
        print(f"{name:<19} {'available' if have else 'missing'}")
    if not good:
        print("Use /usr/bin/python3 and the system GTK packages. See README.md.")
        if config.check_lips:
            # A standalone read-lips installation doesn't need GTK.
            report_lips(True)
        return 1
    import gi
    for name, version in (("Gtk","3.0"), ("Atspi","2.0"), ("PangoCairo","1.0"),
                          ("GtkLayerShell","0.1"), ("WebKit2", "4.1")):
        try:
            gi.require_version(name, version)
            info = "available"
        except ValueError:
            info = "missing"
            if name != "GtkLayerShell" and (name != "WebKit2" or config.web):
                good = False
        print(f"{name:<19} {info}")
    display = os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY") or os.getenv("BROADWAY_DISPLAY")
    print(f"{'Display':<19} {display or 'none in this shell'}")
    print(f"{'Session bus':<19} {'configured' if os.getenv('DBUS_SESSION_BUS_ADDRESS') else 'not set'}")
    print(f"{'Microphone':<19} {shutil.which('pw-record') or shutil.which('arecord') or 'recorder missing'}")
    from .session import speech_python
    print(f"{'Voice Python':<19} {speech_python()}")
    print(f"{'Local planner':<19} {config.model or 'off'}")
    if config.agent:
        print(f"{'Goal agent':<19} on · reviews app changes")
    if config.local:
        import tempfile
        from pathlib import Path
        from .local import prepare, Problem
        if not shutil.which("ollama"):
            print("Local model         missing Ollama executable")
            good = False
        try:
            with tempfile.TemporaryDirectory(prefix="paraglide-check-") as folder:
                prepare(config.model, Path(folder)/"models")
            print("Local model files   available")
        except (OSError, Problem) as exc:
            print(f"Local model files   {exc}")
            good = False
    print(f"{'Window capture':<19} {'opted in' if config.vision else 'off'}")
    missing = [x for x in ("Xvfb", "openbox", "dbus-daemon") if not helper(x)]
    if not importlib.util.find_spec("Xlib"):
        missing.append("python-xlib")
    print(f"{'Private control':<19} {'missing ' + ', '.join(missing) if missing else 'available'}")
    print(f"{'Text recognition':<19} {'available' if helper('tesseract') and importlib.util.find_spec('PIL') else 'needs Tesseract and Pillow'}")
    print(f"{'Video editing':<19} {'available' if shutil.which('ffmpeg') and shutil.which('ffprobe') else 'needs FFmpeg'}")
    from .clip_model import verify
    try:
        scene_ready = verify()
    except OSError:
        scene_ready = False
    print(f"{'Scene search':<19} {'verified weights' if scene_ready else 'optional · run bin/setup-scene-search'}")
    from . import hand_model
    try:
        gestures = hand_model.verify() and hand_model.python().is_file()
    except OSError:
        gestures = False
    print(f"{'Hand gestures':<19} {'verified weights' if gestures else 'optional · run bin/setup-gestures'}")
    good &= report_lips(config.check_lips)
    if not config.check_wake:
        from . import wake_model
        wake_status = "installed · use --check-wake to verify" if wake_model.installed() else "optional · run bin/setup-wake"
        print(f"{'Voice wake':<19} {wake_status}")
    if config.check_voice or config.check_wake:
        decoded, message = check_voice(config)
        label = "Wake and speech" if config.check_wake else "Speech decoder"
        print(f"{label:<19} {config.speech_model} ({config.device}) · {message}")
        good &= decoded
    if config.check_wake:
        from .speech import input_muted
        state = {True: "muted in Linux · unmute to use voice wake", False: "unmuted", None: "unknown"}
        print(f"{'Default input':<19} {state[input_muted()]} · no microphone opened")
    return 0 if good else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = parse_args(argv)
    if args.action == "doctor":
        return doctor(args)
    if args.action == "read-lips":
        from .intent import Problem
        from .lip_stream import transcribe
        from .media import Work
        try:
            readings = transcribe(Work(None, None), path=args.instruction[0])
        except Problem as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 130
        print(json.dumps({"readings": readings}) if args.json else readings[0])
        return 0
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, GLib, Gtk
        from .intent import Problem
        from .ui import Overlay
    except (ImportError, ValueError) as exc:
        print(f"Can't load the native interface ({exc}). See the Linux dependencies in README.md.", file=sys.stderr)
        return 1
    if not Gtk.init_check()[0]:
        print("Run ParaGlide from a Linux graphical session.", file=sys.stderr)
        return 1
    GLib.set_prgname("paraglide")
    GLib.set_application_name("ParaGlide")
    app = Gtk.Application(application_id="io.github.vasu_devs.ParaGlide",
                          flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
    active = None
    picker = None

    def handle(_app, request):
        nonlocal active, picker
        args_in = request.get_arguments()
        if len(args_in) != 4:
            return 2
        action = args_in[1]
        if action == "voice-status":
            state = active.session.mic_status() if active else "ParaGlide is not running."
            if hasattr(request, "print_literal"):
                request.print_literal(state+"\n")
            else:
                print(state, flush=True)
            return 0
        if action == "talk":
            if active and active.session.talk():
                return 0
            reason = active.session.talk_problem() if active else "Start ParaGlide Wake with paraglide wake --agent."
            message = (reason or "The speech worker did not accept the request. Check paraglide voice-status.")+"\n"
            if hasattr(request, "printerr_literal"):
                request.printerr_literal(message)
            else:
                sys.stderr.write(message)
            return 2
        if picker:
            if action == "mute":
                # The recorder would start as soon as the chooser returns.
                # A mute request must also cancel this pending start.
                args.listen = False
                return 0
            if action in ("stop", "cancel", "toggle"):
                picker.response(Gtk.ResponseType.CANCEL)
                return 0
            return 2
        if active:
            live = active.session.config
            same_agent = (live.agent and (args_in[3] == "agent" or
                          (args_in[3] == "agent-cuda" and live.device == "cuda"
                           and live.speech_model == "large-v3-turbo")))
            if args_in[3] and not same_agent and action not in ("stop", "cancel", "toggle"):
                message = "A session is running. Stop it before changing launch options.\n"
                if hasattr(request, "printerr_literal"):
                    request.printerr_literal(message)
                else:
                    sys.stderr.write(message)
                return 2
            session = active.session
            if action in ("stop", "toggle"):
                session.stop()
            elif action == "cancel":
                session.interrupt()
                session.note("Stopped.", 1.5)
            elif action == "ask":
                session.submit(args_in[2])
            elif action == "listen":
                active.toggle_voice()
            elif action == "wake":
                if not session.enable_wake(args_in[2]):
                    return 2
            elif action == "mute":
                session.mute()
            elif action == "lips":
                active.open_lips()
            else:
                session.editor = True
                active.refresh()
        elif action not in ("stop", "cancel", "mute"):
            try:
                pick_video = args.action in ("video", "referee") and not (args.video or args.camera)
                if (args.action == "control" and not args.control) or pick_video:
                    from .chooser import choose, create
                    picker = create(args.action)
                    try:
                        if not choose(picker, args):
                            return 0
                    finally:
                        picker = None
                active = Overlay(app, args)
            except (ValueError, RuntimeError, ImportError, Problem) as exc:
                print(exc, file=sys.stderr)
                return 1
            if args.listen:
                active.session.enable_voice()
            if action == "lips":
                active.open_lips()
            if action == "ask":
                active.session.submit(args_in[2])
        return 0

    def stop():
        if picker:
            picker.response(Gtk.ResponseType.CANCEL)
        if active and not active.session.closed:
            active.session.stop(force=True)
        app.quit()
        return False

    for signum in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signum, stop)
    app.connect("command-line", handle)
    # A saved wake shortcut must still work after muting a running session.
    # Forward just the validated name. Other launch settings stay immutable.
    options = {arg.split("=", 1)[0] for arg in argv if arg.startswith("--")}
    payload = " ".join(args.instruction)
    if args.action == "wake" and args.phrase:
        options.discard("--phrase")
        payload = args.phrase
    new_options = "options" if args.action in ("control", "video", "referee") or options else ""
    if args.agent and args.action != "control" and not options - {"--agent"}:
        new_options = "agent"
    if (args.agent and args.action != "control" and args.device == "cuda"
            and args.speech_model == "large-v3-turbo" and options == {"--agent", "--device", "--speech-model"}):
        new_options = "agent-cuda"
    return app.run(["paraglide", args.action, payload, new_options])
