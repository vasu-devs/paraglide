"""Read compositor pixels in the private Sway session created by headless.py."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image

assert os.environ.get("WLR_BACKENDS") == "headless"
assert os.environ.get("GDK_BACKEND") == "wayland" and not os.getenv("DISPLAY")
assert Path(os.environ["SWAYSOCK"]).parent == Path.home() == Path(os.environ["XDG_RUNTIME_DIR"])
assert Path.home().name.startswith("paraglide-test-")

root = Path(__file__).resolve().parents[1]
program = str(root / "bin/paraglide")


def wait_for(fn, description, timeout=8):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(.1)
    raise AssertionError(description)


def screenshot():
    data = subprocess.check_output(["grim", "-t", "ppm", "-"], timeout=4)
    return Image.open(io.BytesIO(data)).convert("RGB")


def red_pixels():
    frame = screenshot()
    w, _ = frame.size
    # Look below the canopy. This is the actual composited surface.
    return sum(r > 210 and g < 115 and b < 135
               for r, g, b in frame.crop((w//2-300, 110, w//2+300, 300)).getdata())


def nodes(node):
    yield node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        yield from nodes(child)


def leaf_windows():
    tree = subprocess.check_output(["swaymsg", "-r", "-t", "get_tree"], timeout=3)
    return [n for n in nodes(json.loads(tree)) if n.get("pid")]


def command(*args):
    subprocess.run([program, *args], check=True, timeout=5)


def running():
    return b"true" in subprocess.check_output(
        ["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
         "--object-path", "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.NameHasOwner",
         "io.github.vasu_devs.ParaGlide"], timeout=3)


primary = None
fixture = subprocess.Popen([sys.executable, str(root/"tests/window.py")], stdout=subprocess.PIPE)
try:
    assert fixture.stdout.readline().strip() == b"mapped"
    wait_for(lambda: any(n["pid"] == fixture.pid and n["focused"] for n in leaf_windows()),
             "The isolated GTK form must own focus before the test")
    initial = screenshot()
    primary = subprocess.Popen([program, "--target", "Draft editor", "ask", "Can you hear me?"])
    wait_for(running, "No ParaGlide session")
    command("ask", "Write that in red")
    small = wait_for(lambda: red_pixels() if red_pixels() > 100 else 0, "Missing red response")
    command("ask", "Make it way bigger")
    wait_for(lambda: red_pixels() > 2*small, "Response did not grow")
    assert not any(n["pid"] == primary.pid for n in leaf_windows()), "Overlay used a regular window"
    assert any(n["pid"] == fixture.pid and n["focused"] for n in leaf_windows()), "Overlay took focus"
    print("PASS  Wayland layer shell, rendered reply, colour, size and window focus", flush=True)
    command("ask", "Get rid of that")
    wait_for(lambda: red_pixels() < 30, "Response still visible")
    command("ask", "Draw a Swiss railway clock")
    w, h = initial.size
    area = (w//2-190, h//2-100, w//2+190, h//2+230)
    def face():
        return sum(r > 190 and g < 70 and b < 100 for r, g, b in screenshot().crop(area).getdata())
    wait_for(lambda: face() > 150, "No seconds hand")
    frame = screenshot().crop(area).tobytes()
    wait_for(lambda: screenshot().crop(area).tobytes() != frame, "Clock did not tick", timeout=3)
    command("stop")
    assert primary.wait(5) == 0
    wait_for(lambda: not running(), "Failed to stop the session")
    assert any(n["pid"] == fixture.pid and n["focused"] for n in leaf_windows())
    print("PASS  Visible clock, changing seconds hand, clear and shutdown on Wayland", flush=True)
finally:
    for proc in (primary, fixture):
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(5)
