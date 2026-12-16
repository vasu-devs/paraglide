"""Exercise the real recorder and mute path, without access to audio hardware.

Run via tests/replay.py --pipewire or tests/pipewire.py --switch or --wake.
This uses a private mount, device,
process, network and runtime namespace with only a virtual mono loopback.
"""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PY = "/usr/bin/python3"


def audio_mounts(wav, model, venv):
    argv = ["--ro-bind", str(venv), "/voice"]
    if wav is not None:
        argv += ["--ro-bind", str(wav), "/input.wav"]
    interpreter = venv/"bin/python"
    # uv often creates the virtualenv from an interpreter under the home directory.
    if interpreter.is_symlink() and not interpreter.resolve().is_relative_to("/usr"):
        base = (interpreter.parent/os.readlink(interpreter)).parent.parent
        if not (base/"bin").is_dir() or not (base/"lib").is_dir() or base == Path("/"):
            raise SystemExit("Use a voice environment with a dedicated interpreter prefix.")
        argv += ["--ro-bind", str(base.resolve()), str(base)]
    # Model cache snapshots typically contain symlinks to ../../blobs.
    for name in ("model.bin", "vocabulary.txt", "vocabulary.json", "tokenizer.json",
                 "preprocessor_config.json", "config.json"):
        path = Path(model, name)
        if path.is_file():
            argv += ["--ro-bind", str(path.resolve()), "/weights/"+name]
    return argv


def wake_mounts(folder):
    from wake_samples import EXTRA, PROMPTS
    runtime = ROOT/".paraglide/wake"
    if not (runtime/"deps").is_dir():
        raise SystemExit("Run bin/setup-wake first.")
    argv = ["--ro-bind", str(runtime.resolve()), "/app/.paraglide/wake"]
    for name in PROMPTS | EXTRA:
        path = folder/(name+".wav")
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"Generate the missing test cue with tests/wake_samples.py ({path}).")
        argv += ["--ro-bind", str(path.resolve()), "/cues/"+path.name]
    return argv


def silent_mounts(clip, existing=()):
    """Bind a chosen recording and the verified offline lip reader, never a camera."""
    sys.path.insert(0, str(ROOT))
    from paraglide import lip_model
    if not clip.is_file() or not lip_model.installed() or not lip_model.verify():
        raise SystemExit("Supply a local file and run bin/setup-lips first.")
    argv = ["--ro-bind", str(lip_model.RUNTIME.resolve()), "/app/.paraglide/lips",
            "--ro-bind", str(clip.resolve()), "/phrase.mp4"]
    python = lip_model.python()
    # uv links the venv to a standalone interpreter. Only mount
    # that interpreter tree, never its parent directory or HOME.
    if python.is_symlink() and not str(python.resolve()).startswith("/usr/"):
        link = python.readlink()
        if not link.is_absolute() or not link.parents[1].name.startswith("cpython-3.12"):
            raise SystemExit("This test needs a uv-managed CPython 3.12 interpreter or a system Python.")
        if str(link.parents[1]) not in existing:
            argv += ["--ro-bind", str(python.resolve().parents[1]), str(link.parents[1])]
    return argv


def private_display():
    # Xvfb uses Mesa on this disposable display, even on hybrid GPU systems.
    args = ["--perms", "01777", "--dir", "/tmp/.X11-unix", "--dir", "/var/lib/xkb"]
    vendors = Path("/usr/share/glvnd/egl_vendor.d")
    mesa = vendors/"50_mesa.json"
    if mesa.is_file():
        args += ["--tmpfs", str(vendors), "--ro-bind", str(mesa), str(mesa)]
    local = ROOT/".paraglide/control"
    if local.is_dir():
        args += ["--ro-bind", str(local.resolve()), "/app/.paraglide/control"]
    return args


def isolated(wav, model, venv, *, wake=None, frames=None, human=None, silent_clip=None, editor=False,
             agent=None, cuda=False, browser=False, launch=False):
    if not shutil.which("bwrap"):
        raise SystemExit("This check needs bubblewrap with user namespaces enabled.")
    with tempfile.TemporaryDirectory(prefix="paraglide-audio-") as folder:
        etc = Path(folder)
        (etc/"fonts").mkdir()
        (etc/"machine-id").write_text(secrets.token_hex(16)+"\n")
        (etc/"passwd").write_text("root:x:0:0::/tmp:/bin/false\n"
                                  f"tester:x:{os.getuid()}:{os.getgid()}::/tmp:/bin/false\n")
        (etc/"group").write_text(f"tester:x:{os.getgid()}:\n")
        argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
                "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LC_ALL", "C.UTF-8",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run",
                "--ro-bind", "/usr", "/usr", "--ro-bind", str(etc), "/etc",
                "--ro-bind", "/etc/fonts", "/etc/fonts", "--symlink", "usr/bin", "/bin",
                "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                "--ro-bind", str(ROOT/"paraglide"), "/app/paraglide",
                "--ro-bind", str(ROOT/"tests"), "/app/tests",
                "--chdir", "/app"]
        argv += audio_mounts(wav, model, venv)
        if agent:
            from agent_voice import mounts
            argv += mounts(etc, agent, cuda, browser=browser, launch=launch)
            if browser:
                argv += private_display()
                # Do not start a keyring, a portal or other desktop services
                # for this throwaway browser. Keep its normal sandbox intact.
                services = "/usr/share/dbus-1/services"
                bridge = services + "/org.a11y.Bus.service"
                argv += ["--dir", "/dev/shm", "--tmpfs", services, "--ro-bind", bridge, bridge]
                if Path("/opt/brave-bin").is_dir():
                    argv += ["--ro-bind", "/opt/brave-bin", "/opt/brave-bin"]
            if frames:
                frames.mkdir(mode=0o700)
                argv += ["--bind", str(frames.resolve()), "/frames"]
            test = "tests/agent_browser.py" if browser else "tests/agent_voice.py"
            argv += [PY, "tests/headless.py", "--wayland", PY, test]
            if launch:
                argv += ["--launch"]
            if cuda:
                argv += ["--cuda"]
            subprocess.run(argv, check=True, timeout=395)
            return
        if wake:
            argv += wake_mounts(wake)
            if silent_clip:
                # MediaPipe's allocator needs the CPU count at startup.
                cpu = "/sys/devices/system/cpu"
                argv += ["--ro-bind", cpu, cpu]
                argv += silent_mounts(silent_clip, argv)
            if human:
                for path, label in zip(human, ("human-name", "human-commands")):
                    if not path.is_file() or path.is_symlink():
                        raise SystemExit(f"Missing local test WAV file at {path}")
                    argv += ["--ro-bind", str(path.resolve()), f"/cues/{label}.wav"]
            if frames:
                frames.mkdir(mode=0o700)
                argv += ["--bind", str(frames.resolve()), "/frames"]
            argv += ["--ro-bind", str(ROOT/"bin"), "/app/bin"]
            if editor:
                argv += private_display()
                argv += [PY, "tests/headless.py", "--wayland", PY, "tests/wake_live.py", "--editor"]
            else:
                argv += [PY, "tests/headless.py", PY, "tests/wake_live.py"]
            subprocess.run(argv, check=True, timeout=230 if silent_clip else 155)
            return
        argv += [PY, "tests/headless.py", PY, "tests/pipewire.py", "--child"]
        if wav is None:
            argv.append("--switch")
        subprocess.run(argv, check=True, timeout=70)


LOOPBACK = """
context.properties = {
    default.clock.rate = 16000
    default.clock.quantum = 512
    module.portal = false
    module.x11.bell = false
    module.jackdbus-detect = false
}
context.modules = [
    { name = libpipewire-module-loopback
      args = {
        audio.position = [ MONO ]
        capture.props = { node.name = paraglide.sink media.class = "Audio/Sink" }
        playback.props = { node.name = paraglide.source media.class = "Audio/Source" }
      }
    }
]
"""


@contextmanager
def loopback(wait):
    from headless import service
    home = Path.home()
    if (ROOT != Path("/app") or not home.name.startswith("paraglide-test-")
            or str(home) != os.getenv("PIPEWIRE_RUNTIME_DIR")
            or any(Path(p).exists() for p in ("/run/user", "/dev/snd", "/dev/input"))):
        raise SystemExit("Audio checks need a private runtime and no physical devices.")
    config = home/"pipewire/pipewire.conf.d"
    config.mkdir(parents=True, exist_ok=True)
    (config/"90-test.conf").write_text(LOOPBACK)

    def nodes():
        graph = subprocess.check_output(["pw-dump"], timeout=4)
        return [item["info"]["props"] for item in json.loads(graph)
                if item["type"] == "PipeWire:Interface:Node"]

    def microphones():
        return [n["node.name"] for n in nodes() if n.get("media.class") == "Audio/Source"]

    def recording():
        return any(n.get("media.class") == "Stream/Input/Audio" for n in nodes())

    with ExitStack() as stack:
        pipewire = stack.enter_context(service(["pipewire"], os.environ))
        wait(lambda: (home/"pipewire-0").is_socket())
        manager = stack.enter_context(service(["wireplumber", "--profile", "policy"], os.environ))
        wait(lambda: microphones() == ["paraglide.source"])
        assert all(n.get("node.name") == "paraglide.sink" for n in nodes()
                   if n.get("media.class") == "Audio/Sink")
        assert manager.poll() is None
        print("PASS  Private PipeWire graph contains only the virtual source and sink", flush=True)
        yield recording
    assert pipewire.poll() is not None and manager.poll() is not None


def child(switch=False):
    home = Path.home()
    if not (ROOT == Path("/app") and home.name.startswith("paraglide-test-") and
            os.getenv("GDK_BACKEND") == "broadway" and str(home) == os.getenv("XDG_RUNTIME_DIR") and
            not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY") and
            not any(Path(p).exists() for p in ("/dev/snd", "/dev/input", "/run/user"))):
        raise SystemExit("Only run inside the isolated device namespace.")
    from headless import service
    from replay import actions
    from paraglide.cli import parse_args
    from paraglide.ui import GLib, Overlay

    os.environ.update(PIPEWIRE_RUNTIME_DIR=str(home), PIPEWIRE_REMOTE="pipewire-0",
                      PARAGLIDE_VOICE_ENV="/voice", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")

    def wait(check, timeout=8):
        end = time.monotonic()+timeout
        while not check():
            for _ in range(40):
                if not GLib.MainContext.default().iteration(False):
                    break
            assert time.monotonic() < end, check
            time.sleep(.012)

    with loopback(wait) as recording:
        window = Overlay(None, parse_args(["listen", "--speech-model", "/weights"]))
        session = window.session
        events, stages, levels, errors, heard = [], [], [], [], []
        handle = session.voice_event

        def observe(worker, event):
            handle(worker, event)
            if event["event"] == "level":
                levels.append(event["amount"])
            if event["event"] in ("error", "skipped", "exit"):
                errors.append(event)
            if event["event"] == "transcript":
                events.append(event)
                state = session.scene.state
                stages.append((state.text, state.ink, state.scale))
                heard[:] = actions(events)
                print("Observed", heard, flush=True)

        session.voice_event = observe
        try:
            session.enable_voice()
            wait(lambda: errors or (session.listening and levels), 20)
            assert not errors and recording(), errors
            if switch:
                assert not list(Path("/dev").glob("video*"))
                worker = session.voice.process
                window.open_lips()
                wait(lambda: not recording())
                assert worker.poll() is not None and not session.listening and not session.voice
                assert window.silent.active and not window.silent.job
                window.silent.close()
                assert not session.voice and not recording()
                print("PASS  Read lips closed the live recorder and speech worker. Closing it kept voice off.")
                levels.clear()
                session.enable_voice()
                wait(lambda: errors or (session.listening and levels), 20)
                assert not errors and recording(), errors
                assert not window.silent.active and session.voice.process is not worker
                session.disable_voice(wait=True)
                wait(lambda: not recording())
                print("PASS  Explicit unmute restored live voice and mute released it again.")
                return
            with service(["pw-play", "--target=paraglide.sink", "/input.wav"], os.environ) as player:
                # The clip starts with commentary. Count observed commands,
                # not transcripts, and let the final utterance finish decoding.
                wait(lambda: errors or (player.poll() is not None and len(heard) >= 4), 30)
                assert not errors and player.poll() == 0, errors
            assert actions(events) == ["hear", "style", "size", "clear"]
            assert any(text.startswith("Yes") and ink == "#FFFFFF" for text, ink, _ in stages)
            assert any(text.startswith("Yes") and ink == "#FF5263" for text, ink, _ in stages)
            assert any(text.startswith("Yes") and size > 2 for text, _, size in stages)
            assert not stages[-1][0] and max(levels) > .1
            print("PASS  pw-play → pw-record → speech detection → Whisper → four GTK actions", flush=True)
            worker = session.voice.process
            session.disable_voice(wait=True)
            wait(lambda: not recording())
            assert worker.poll() is not None and not session.listening and session.level == 0
            print("PASS  Mute removed the recording stream and stopped the speech worker", flush=True)
        finally:
            session.stop(force=True)


if __name__ == "__main__":
    if sys.argv[1:2] in (["--agent"], ["--browser"], ["--launch"]):
        from argparse import ArgumentParser
        from replay import voice_files
        cli = ArgumentParser(description="Test a desktop task using a virtual microphone.")
        mode = cli.add_mutually_exclusive_group(required=True)
        mode.add_argument("--agent", type=Path, help="Folder from tests/wake_samples.py --agent")
        mode.add_argument("--browser", type=Path, help="Folder from tests/wake_samples.py --browser")
        mode.add_argument("--launch", type=Path, help="Folder from tests/wake_samples.py --launch")
        cli.add_argument("frames", type=Path, nargs="?", help="New folder for synthetic screenshots")
        cli.add_argument("--cuda", action="store_true", help="Expose the NVIDIA GPU and use large-v3-turbo")
        args = cli.parse_args()
        isolated(None, *voice_files("large-v3-turbo" if args.cuda else "base.en"),
                 agent=args.agent or args.browser or args.launch, frames=args.frames, cuda=args.cuda,
                 browser=bool(args.browser), launch=bool(args.launch))
    elif sys.argv[1:2] == ["--wake"]:
        from argparse import ArgumentParser
        from replay import voice_files
        cli = ArgumentParser(description=__doc__)
        cli.add_argument("--wake", type=Path, required=True, help="Folder from tests/wake_samples.py")
        cli.add_argument("frames", type=Path, nargs="?", help="New folder for GTK snapshots")
        cli.add_argument("--human", type=Path, nargs=2, metavar=("NAME", "COMMANDS"),
                         help="Optional Smart Mirror and opening WAVs. See CONTRIBUTING.md.")
        cli.add_argument("--silent-clip", type=Path, help="Also test decoding after a spoken switch to lip reading.")
        cli.add_argument("--editor", action="store_true", help="Exercise a separate Mousepad save under headless Sway.")
        args = cli.parse_args()
        if args.editor and (args.human or args.silent_clip):
            cli.error("--editor is a separate test. Omit --human and --silent-clip.")
        isolated(None, *voice_files("base.en"), wake=args.wake, frames=args.frames,
                 human=args.human, silent_clip=args.silent_clip, editor=args.editor)
    elif sys.argv[1:] == ["--switch"]:
        from replay import voice_files
        isolated(None, *voice_files("base.en"))
    elif sys.argv[1:] in (["--child"], ["--child", "--switch"]):
        child("--switch" in sys.argv)
    else:
        sys.exit("Use --switch, --wake CUES [FRAMES], --agent CUES [FRAMES] [--cuda] or tests/replay.py VIDEO --pipewire")
