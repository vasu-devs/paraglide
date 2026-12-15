"""Use native chooser APIs on an empty, disconnected GTK display."""
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

assert os.getenv("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-test-")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.chooser import application_argv, choose, create, GLib, Gtk
from paraglide.cli import main, parse_args
from paraglide.intent import Problem
from picker import Gio, choose_test_app

folder = Path.home()/"applications"
folder.mkdir(exist_ok=True)
launcher = folder/"test-editor.desktop"
launcher.write_text('[Desktop Entry]\nType=Application\nName=Test Editor\n'
                    'Exec=/usr/bin/true --new-window "Two words" %U\nMimeType=text/plain;\n')
standalone = folder/"test-standalone.desktop"
standalone.write_text("[Desktop Entry]\nType=Application\nName=Test Standalone\nExec=/usr/bin/true --empty\n")
info = Gio.DesktopAppInfo.new_from_filename(str(launcher))
assert application_argv(info) == ["/usr/bin/true", "--new-window", "Two words"]

for idx, command in enumerate(("sh -c example", "true --file=%u", "env FOO=bar editor",
                               "true\nTerminal=true")):
    path = folder/f"rejected-{idx}.desktop"
    path.write_text(f"[Desktop Entry]\nType=Application\nName=Wrapper\nExec={command}\n")
    try:
        application_argv(Gio.DesktopAppInfo.new_from_filename(str(path)))
        raise AssertionError("Must not translate an indirect launcher into private input")
    except Problem:
        pass

app = create("control")
assert not app.get_focus_on_map()
GLib.timeout_add(300, lambda: app.response(Gtk.ResponseType.CANCEL))
assert not choose(app, parse_args(["control"]))
print("PASS  Application chooser, direct desktop entries, rejection of wrappers and cancellation", flush=True)
for target, expected in ((standalone, ["/usr/bin/true", "--empty"]),
                         (launcher, ["/usr/bin/true", "--new-window", "Two words"])):
    config = parse_args(["control"])
    choose_test_app(config, target)
    assert config.control == expected
print("PASS  Picker selected both a standalone app and a file-aware editor", flush=True)
movie = Path.home()/"sample video.mp4"
movie.write_bytes(b"chooser test only")
config = parse_args(["video"])
dialog = create("video")
assert dialog.get_local_only() and not dialog.get_focus_on_map()
dialog.set_filename(str(movie))
start = time.monotonic()


def respond():
    if dialog.get_filename() == str(movie):
        dialog.response(Gtk.ResponseType.OK)
        return False
    if time.monotonic()-start > 5:
        dialog.response(Gtk.ResponseType.CANCEL)
        return False
    return True


GLib.timeout_add(100, respond)
assert choose(dialog, config) and config.video == str(movie) and config.pause == 1472
print("PASS  Native GTK video chooser returned only the chosen local path", flush=True)

# During a modal chooser GTK continues to dispatch commands to this process.
# Mute must revoke a queued startup even though there's no recorder yet.
pending = parse_args(["video", "--standby"])
assert pending.listen
dialog = create("video")
program = Path(__file__).resolve().parents[1]/"bin/paraglide"
muters = []
deadline = time.monotonic()+8


def mute_picker():
    if time.monotonic() > deadline:
        dialog.response(Gtk.ResponseType.CANCEL)
        return False
    if not dialog.get_mapped():
        return True
    if not muters:
        muters.append(subprocess.Popen([program, "mute"]))
    if muters[0].poll() is None:
        return True
    dialog.response(Gtk.ResponseType.CANCEL)
    return False


try:
    GLib.timeout_add(80, mute_picker)
    with (patch("paraglide.cli.parse_args", return_value=pending),
          patch("paraglide.chooser.create", return_value=dialog)):
        assert main(["video", "--standby"]) == 0
    assert len(muters) == 1 and muters[0].returncode == 0 and not pending.listen
finally:
    for proc in muters:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(4)
print("PASS  Mute cancelled a pending microphone start inside the native picker", flush=True)
