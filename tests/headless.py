#!/usr/bin/env python3
"""Run the GTK checks on a private Broadway server or headless Wayland.

No X11, Wayland, host bus, home, microphone or HTTP listener is inherited.
There is deliberately no web client or input simulator.
"""
import contextlib
import pathlib
import subprocess
import sys
import tempfile
import time


@contextlib.contextmanager
def service(argv, env, **kwargs):
    p = subprocess.Popen(argv, env=env, **kwargs)
    try:
        yield p
    finally:
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def main(argv):
    wayland = argv[:1] == ["--wayland"]
    if wayland:
        argv = argv[1:] or [sys.executable, "tests/wayland.py"]
    with tempfile.TemporaryDirectory(prefix="paraglide-test-") as folder:
        env = {
            "HOME": folder, "XDG_RUNTIME_DIR": folder, "XDG_CONFIG_HOME": folder,
            "XDG_DATA_HOME": folder, "XDG_CACHE_HOME": folder,
            "PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8",
            "GSETTINGS_BACKEND": "memory", "GSK_RENDERER": "cairo",
            "NO_AT_BRIDGE": "0", "GIO_USE_VFS": "local",
            "GIO_USE_PORTALS": "0", "GTK_USE_PORTAL": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        with contextlib.ExitStack() as stack:
            def start(*args, **opts):
                return stack.enter_context(service(args, env, **opts))

            dbus = start("dbus-daemon", "--session", "--nofork", "--print-address=1",
                         stdout=subprocess.PIPE, text=True)
            env["DBUS_SESSION_BUS_ADDRESS"] = dbus.stdout.readline().strip()
            if not env["DBUS_SESSION_BUS_ADDRESS"].startswith("unix:"):
                raise RuntimeError("Couldn't start a private D-Bus session")
            if wayland:
                env.update(GDK_BACKEND="wayland", WLR_BACKENDS="headless",
                           WLR_HEADLESS_OUTPUTS="1", WLR_LIBINPUT_NO_DEVICES="1",
                           WLR_RENDERER="pixman", XDG_SESSION_TYPE="wayland")
                config = pathlib.Path(folder, "sway.conf")
                config.write_text("xwayland disable\noutput * resolution 1280x800\n"
                                  "output * bg #dce8ea solid_color\n")
                compositor = start("sway", "-c", str(config))
                runtime = pathlib.Path(folder)
                for _ in range(100):
                    sockets = [p for p in runtime.glob("wayland-*") if p.is_socket()]
                    ipc = list(runtime.glob("sway-ipc.*.sock"))
                    if sockets and ipc:
                        env.update(WAYLAND_DISPLAY=sockets[0].name, SWAYSOCK=str(ipc[0]))
                        break
                    if compositor.poll() is not None:
                        raise RuntimeError("Headless Sway exited before creating a display")
                    time.sleep(.05)
                else:
                    raise RuntimeError("No isolated Wayland socket")
            else:
                env.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=":77")
                start("broadwayd", "-u", folder + "/gtk3.sock", ":77")
            for base in ("/usr/lib", "/usr/libexec", "/usr/lib/at-spi2-core"):
                if pathlib.Path(base, "at-spi2-registryd").exists():
                    start(base + "/at-spi2-registryd")
                    break
            time.sleep(.35)
            # The optional real CPU vision test may take several minutes
            # on a two-core machine. A combined audio and video test also
            # needs time to run the optional visual speech decoder.
            cpu_vision = len(argv) > 2 and pathlib.Path(argv[1]).name == "vision.py" and "--local-cpu" in argv
            wake_clip = len(argv) > 1 and pathlib.Path(argv[1]).name == "wake_live.py" and pathlib.Path("/phrase.mp4").is_file()
            agent = ("--agent" in argv or any(pathlib.Path(arg).name in ("agent_live.py", "agent_voice.py")
                                              for arg in argv[1:]))
            timeout = 380 if agent else 360 if cpu_vision else 225 if wake_clip else 150
            return subprocess.run(argv, env=env, timeout=timeout).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or [sys.executable, "tests/integration.py"]))
