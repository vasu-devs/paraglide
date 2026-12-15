"""Run two real Hyprland checks inside private namespaces on Arch Linux.

The nested compositor only sees an empty test seat, a render node, a private
Wayland server and its test app. Never use the host's Wayland or session bus.
See CONTRIBUTING.md for prerequisites and optional NVIDIA render access.
"""
from contextlib import ExitStack
import argparse
import json
import os
from pathlib import Path
import re
import resource
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PY = "/usr/bin/python3"
RUNTIME = Path("/run/pg")


def device(path, pattern, major, minors):
    if (not re.fullmatch(pattern, str(path)) or path.is_symlink()
            or not path.is_char_device()):
        raise SystemExit(f"Expected a GPU rendering device at {path}.")
    number = path.stat().st_rdev
    if os.major(number) != major or os.minor(number) not in minors:
        raise SystemExit(f"Unexpected GPU device number at {path}.")
    return ["--dev-bind", str(path), str(path)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-node", required=True, type=Path, help="A /dev/dri/renderD… device")
    parser.add_argument("--nvidia", type=Path, help="Optional NVIDIA rendering device such as /dev/nvidia0")
    parser.add_argument("--frames", type=Path, help="New folder for synthetic test screenshots")
    parser.add_argument("--reference", type=Path, help="Also test the spoken directions on the second display")
    parser.add_argument("--silent-clip", type=Path, help="Exercise the installed lip reader on a local test clip")
    args = parser.parse_args()
    if os.geteuid() == 0 or sys.flags.optimize:
        parser.error("Run tests as an ordinary user with assertions enabled.")
    devices = device(args.render_node, r"/dev/dri/renderD\d+", 226, range(128, 192))
    if args.nvidia:
        devices += device(args.nvidia, r"/dev/nvidia\d+", 195, range(32))
        devices += device(Path("/dev/nvidiactl"), r"/dev/nvidiactl", 195, [255])

    with tempfile.TemporaryDirectory(prefix="paraglide-wl-") as work:
        host = Path(work)/"host"
        flags = subprocess.check_output(["pkg-config", "--cflags", "--libs",
                                         "wlroots-0.20", "wayland-server"], text=True)
        subprocess.run(["cc", "-std=c17", "-D_POSIX_C_SOURCE=200809L", "-Wall", "-O1",
                        ROOT/"tests/wayland_host.c", "-o", host, *shlex.split(flags)], check=True)
        etc = Path(work)/"etc"
        (etc/"fonts").mkdir(parents=True)
        (etc/"machine-id").write_text(secrets.token_hex(16)+"\n")
        (etc/"passwd").write_text("root:x:0:0::/tmp:/bin/false\n"
                                  f"tester:x:{os.getuid()}:{os.getgid()}::/tmp:/bin/false\n")
        (etc/"group").write_text(f"tester:x:{os.getgid()}:\n")
        cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
               "--cap-drop", "ALL", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
               "--tmpfs", "/run", "--dir", "/run/paraglide-test", "--tmpfs", "/home",
               "--ro-bind", "/usr", "/usr", "--ro-bind", str(etc), "/etc",
               "--ro-bind", "/etc/fonts", "/etc/fonts", "--ro-bind", "/sys", "/sys",
               "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
               "--symlink", "usr/lib64", "/lib64", "--dir", "/dev/dri", *devices,
               "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LC_ALL", "C.UTF-8",
               "--ro-bind", str(host), "/host", "--dir", "/app", "--chdir", "/app"]
        for name in ("bin", "assets", "paraglide", "tests"):
            cmd += ["--ro-bind", str(ROOT/name), "/app/"+name]
        if args.silent_clip:
            sys.path.insert(0, str(ROOT))
            from paraglide import lip_model
            if not args.silent_clip.is_file() or not lip_model.installed() or not lip_model.verify():
                parser.error("Supply a local file and run bin/setup-lips first.")
            cmd += ["--dir", "/app/.paraglide", "--ro-bind", str(lip_model.RUNTIME.resolve()),
                    "/app/.paraglide/lips", "--ro-bind", str(args.silent_clip.resolve()), "/phrase.mp4"]
            python = lip_model.python()
            # uv links the venv to a standalone interpreter. Only mount
            # that interpreter tree, never its parent directory or HOME.
            if python.is_symlink() and not str(python.resolve()).startswith("/usr/"):
                link = python.readlink()
                if not link.is_absolute() or not link.parents[1].name.startswith("cpython-3.12"):
                    parser.error("This test needs a uv-managed CPython 3.12 interpreter or a system Python.")
                cmd += ["--ro-bind", str(python.resolve().parents[1]), str(link.parents[1])]
        if args.frames:
            args.frames.mkdir(mode=0o700)
        audio = []
        if args.reference:
            if not args.reference.is_file():
                parser.error("Supply a local copy of the recording.")
            sys.path.insert(0, str(ROOT/"tests"))
            from pipewire import audio_mounts
            from replay import SAMPLES, voice_files
            _, start, duration, _ = next(row for row in SAMPLES if row[0] == "directions")
            wav = Path(work)/"directions.wav"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-ss", str(start),
                            "-t", str(duration), "-protocol_whitelist", "file,pipe", "-i",
                            str(args.reference.resolve()), "-vn", "-ar", "16000", "-ac", "1",
                            "-c:a", "pcm_s16le", str(wav)], check=True)
            audio = audio_mounts(wav, *voice_files("base.en"))
        for scale in ("1", "1.25"):
            output = []
            if args.frames:
                dest = args.frames/scale
                dest.mkdir(mode=0o700)
                output = ["--bind", str(dest.resolve()), "/frames"]
            if scale == "1.25":
                output += audio
            subprocess.run([*cmd, *output, "--", PY, "-I", "tests/hyprland.py",
                            "--nested", scale, str(args.render_node)], check=True,
                           stdin=subprocess.DEVNULL, timeout=270 if args.silent_clip else 120)


def wait_for(test, process):
    deadline = time.monotonic()+15
    while not (result := test()):
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"No private socket from {process.args[0]} (exit {process.poll()}).")
        time.sleep(.05)
    return result


def nested(scale, render_node):
    if (ROOT != Path("/app") or not Path("/run/paraglide-test").is_dir()
            or any(Path(p).exists() for p in ("/dev/input", "/dev/snd", "/run/user"))
            or list(Path("/dev/dri").glob("card*")) or scale not in {"1", "1.25"}
            or any(os.getenv(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS",
                                               "HYPRLAND_INSTANCE_SIGNATURE", "XDG_RUNTIME_DIR"))):
        raise SystemExit("Refusing to run outside the test namespace.")
    sys.path.insert(0, str(ROOT/"tests"))
    from headless import service
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # Keep IPC paths short enough for sockaddr_un even with a long instance signature.
    RUNTIME.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(prefix="paraglide-test-") as home, ExitStack() as stack:
        env = dict(HOME=home, XDG_RUNTIME_DIR=str(RUNTIME), XDG_CONFIG_HOME=home,
                   XDG_CACHE_HOME=home, XDG_DATA_HOME=home, PATH="/usr/bin:/bin",
                   LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1", LP_NUM_THREADS="2",
                   NO_AT_BRIDGE="0", GSK_RENDERER="cairo", GDK_BACKEND="wayland",
                   GSETTINGS_BACKEND="memory", GTK_USE_PORTAL="0", GIO_USE_VFS="local",
                   GIO_USE_PORTALS="0", XDG_SESSION_TYPE="wayland")

        def start(argv, extra=None, **params):
            proc = stack.enter_context(service(argv, {**env, **(extra or {})}, **params))
            print(time.strftime("%FT%T"), argv[0], "namespace pid", proc.pid, flush=True)
            return proc

        def sockets():
            return {p.name for p in RUNTIME.glob("wayland-*") if p.is_socket()}

        bus = start(["dbus-daemon", "--session", "--nofork", "--print-address=1"],
                    stdout=subprocess.PIPE, text=True)
        env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
        assert env["DBUS_SESSION_BUS_ADDRESS"].startswith("unix:")
        host = start(["/host"], dict(WLR_RENDERER="gles2", WLR_RENDER_DRM_DEVICE=render_node))
        outside = wait_for(sockets, host)
        parent, = outside
        config = Path(home)/"hyprland.lua"
        config.write_text('hl.monitor({output="", mode="1280x800@60", position="auto", scale='+scale+'})\n'
                          'hl.config({general={gaps_in=0, gaps_out=32, border_size=0},\n'
                          '  decoration={rounding=0, shadow={enabled=false}, blur={enabled=false}},\n'
                          '  animations={enabled=false}, xwayland={enabled=false},\n'
                          '  misc={disable_hyprland_logo=true, disable_splash_rendering=true}})\n')
        env["XDG_CURRENT_DESKTOP"] = "Hyprland"
        compositor = start(["start-hyprland", "--", "--config", str(config)],
                           dict(WAYLAND_DISPLAY=parent, HYPRLAND_NO_SD_VARS="1",
                                HYPRLAND_NO_SD_NOTIFY="1", HYPRLAND_NO_SD_TARGET="1"))
        inner, = wait_for(lambda: sockets()-outside, compositor)
        ipc, = wait_for(lambda: list(RUNTIME.glob("hypr/*/.socket.sock")), compositor)
        assert ipc.is_socket()
        env.update(WAYLAND_DISPLAY=inner, HYPRLAND_INSTANCE_SIGNATURE=ipc.parent.name)
        monitors = json.loads(subprocess.check_output(["hyprctl", "-j", "monitors"], env=env, timeout=5))
        assert len(monitors) == 1 and monitors[0]["scale"] == float(scale), monitors
        print("Testing Hyprland", monitors[0]["name"], "scale", scale, flush=True)
        if shutil.which("meld", path=env["PATH"]):
            subprocess.run([PY, "-I", "tests/meld.py", "--nested", scale],
                           env=env, check=True, timeout=30)
        if Path("/input.wav").is_file():
            env.update(PIPEWIRE_RUNTIME_DIR=home, PIPEWIRE_REMOTE="pipewire-0",
                       PARAGLIDE_VOICE_ENV="/voice", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
        subprocess.run([PY, "-I", "tests/wayland.py", "--nested"], env=env, check=True, timeout=70)
        if scale == "1.25" and Path("/phrase.mp4").is_file():
            subprocess.run([PY, "-I", "tests/lips.py", "--clip", "/phrase.mp4"], env=env, check=True, timeout=150)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--nested"]:
        nested(*sys.argv[2:])
    else:
        main()
