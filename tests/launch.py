"""Prove that the distributed launcher forwards commands and closes its own window."""
import os
import subprocess
import sys
import time
from pathlib import Path
from gi.repository.Gio import ApplicationCommandLine

assert os.environ.get("GDK_BACKEND") == "broadway"
assert Path.home().name.startswith("paraglide-test-")
assert Path(os.environ["XDG_DATA_HOME"]) == Path.home()
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
program = str(root / "bin/paraglide")
folder = Path.home() / "art"
p = subprocess.Popen([program, "--export-dir", str(folder), "ask", "Draw a clock"])
try:
    def secondary(*args):
        subprocess.run([program, *args], check=True, timeout=5)

    def running():
        text = subprocess.check_output(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                    "--object-path", "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.NameHasOwner",
                    "io.github.vasu_devs.ParaGlide"], text=True)
        return "true" in text

    for i in range(50):
        if running():
            break
        assert p.poll() is None
        time.sleep(.05)
    assert running()
    secondary("mute")
    secondary("mute")
    assert p.poll() is None and running()
    for argv in (["--target", "Another app", "ask", "Clear"], ["control"], ["video"], ["talk"]):
        refused = subprocess.run([program, *argv], timeout=5)
        assert refused.returncode == 2
    if hasattr(ApplicationCommandLine, "print_literal"):
        assert "microphone is off" in subprocess.check_output([program, "voice-status"], text=True, timeout=5)
    secondary("ask", "Make it a railway clock")
    secondary("ask", "Export SVG")
    paths = list(folder.glob("ParaGlide-*.svg"))
    assert len(paths) == 1 and "<svg" in paths[0].read_text()
    assert paths[0].stat().st_mode & 0o777 == 0o600
    secondary("lips")
    assert p.poll() is None and running()
    secondary("cancel")
    assert p.poll() is None
    secondary("toggle")
    assert p.wait(5) == 0
    assert not running()
    secondary("stop")
    secondary("mute")
    assert subprocess.run([program, "talk"], timeout=5).returncode == 2
    secondary("voice-status")
    assert not running()
    print("PASS  Single instance, forwarded instruction, private SVG file, cancellation, toggle and stop")
finally:
    if p.poll() is None:
        p.terminate()
        p.wait(4)

from paraglide.chooser import GLib, application_argv
from picker import Gio

control_id = "io.github.vasu_devs.ParaGlide.Control.desktop"
subprocess.run([root/"bin/install-desktop", "--vision", "--voice-wake"], check=True)
main_id = "io.github.vasu_devs.ParaGlide.desktop"
main = Gio.DesktopAppInfo.new(main_id)
assert main and "Lips" in Gio.DesktopAppInfo.list_actions(main)
assert Gio.DesktopAppInfo.get_action_name(main, "Lips") == "Read lips"
launcher = GLib.KeyFile()
launcher.load_from_file(str(Path.home()/"applications"/main_id), GLib.KeyFileFlags.NONE)
_, silent = GLib.shell_parse_argv(launcher.get_string("Desktop Action Lips", "Exec"))
assert silent == [program, "lips"]
for name in ("Wake", "Mute"):
    assert name in Gio.DesktopAppInfo.list_actions(main)
    _, command = GLib.shell_parse_argv(launcher.get_string("Desktop Action "+name, "Exec"))
    assert command == [program, name.lower()]
wake = Gio.DesktopAppInfo.new("io.github.vasu_devs.ParaGlide.Wake.desktop")
assert wake and wake.get_name() == "ParaGlide Wake"
assert application_argv(wake) == [program, "wake"]
assert Gio.DesktopAppInfo.get_action_name(wake, "Mute") == "Mute microphone"
print("PASS  Installed Wake and Mute actions, searchable launcher and idempotent mute")
entry = Gio.DesktopAppInfo.new(control_id)
assert entry and entry.get_name() == "ParaGlide Control"
control = application_argv(entry)
assert control == [program, "control", "--local", "--vision"]
subprocess.run([root/"bin/install-desktop", "--vision", "--cuda-voice"], check=True)
fast = application_argv(Gio.DesktopAppInfo.new(control_id))
assert fast == [*control, "--device", "cuda", "--speech-model", "large-v3-turbo"]
for command in (silent, [program, "control"], [program, "video"], [program, "referee"], control, fast):
    p = subprocess.Popen(command)
    try:
        for _ in range(60):
            if running():
                break
            assert p.poll() is None
            time.sleep(.05)
        assert running()
        time.sleep(.4)
        assert p.poll() is None
        secondary("cancel")
        if command == silent:
            assert running() and p.poll() is None
            secondary("stop")
            print("PASS  Installed Read lips action launched, cancelled its turn and closed on request")
        assert p.wait(5) == 0 and not running()
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait(4)
print("PASS  Application, video, referee and installed local-vision pickers cancelled before launch")
