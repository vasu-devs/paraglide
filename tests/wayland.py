"""Inspect only the private compositor created by headless.py or hyprland.py."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image

root = Path(__file__).resolve().parents[1]
program = str(root / "bin/paraglide")
nested = sys.argv[1:] == ["--nested"]
if sys.flags.optimize:
    raise SystemExit("Run with assertions enabled.")
assert os.environ.get("GDK_BACKEND") == "wayland" and not os.getenv("DISPLAY")
assert Path.home().name.startswith("paraglide-test-")
if nested:
    assert root == Path("/app") and Path("/run/paraglide-test").is_dir()
    assert not Path("/dev/input").exists() and not Path("/run/user").exists()
    assert os.environ["XDG_RUNTIME_DIR"] == "/run/pg" and os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
else:
    assert os.environ.get("WLR_BACKENDS") == "headless"
    assert Path(os.environ["SWAYSOCK"]).parent == Path.home() == Path(os.environ["XDG_RUNTIME_DIR"])


def wait_for(fn, description, timeout=8):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(.1)
    raise AssertionError(description)


def screenshot(name=""):
    # Compare logical compositor coordinates with the accessibility rectangles.
    data = subprocess.check_output(["grim", "-s", "1", "-t", "ppm", "-"], timeout=4)
    frame = Image.open(io.BytesIO(data)).convert("RGB")
    if nested and name and Path("/frames").is_dir():
        frame.save("/frames/"+name+".png")
    return frame


def pixels(frame):
    return frame.get_flattened_data() if hasattr(frame, "get_flattened_data") else frame.getdata()


def red_pixels():
    frame = screenshot()
    w, _ = frame.size
    # Look below the canopy. This is the actual composited surface.
    return sum(r > 210 and g < 115 and b < 135
               for r, g, b in pixels(frame.crop((w//2-300, 110, w//2+300, 300))))


def nodes(node):
    yield node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        yield from nodes(child)


def hyprctl(key):
    return json.loads(subprocess.check_output(["hyprctl", "-j", key], timeout=3))


def leaf_windows():
    if nested:
        active = hyprctl("activewindow").get("pid")
        return [dict(n, focused=n["pid"] == active) for n in hyprctl("clients")]
    tree = subprocess.check_output(["swaymsg", "-r", "-t", "get_tree"], timeout=3)
    return [n for n in nodes(json.loads(tree)) if n.get("pid")]


def command(*args):
    subprocess.run([program, *args], check=True, timeout=5)


def running():
    return b"true" in subprocess.check_output(
        ["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
         "--object-path", "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.NameHasOwner",
         "io.github.vasu_devs.ParaGlide"], timeout=3)


def check_native_fields(screen):
    sys.path.insert(0, str(root))
    from paraglide.controls import Rect
    from paraglide.desktop import Desktop
    from paraglide.intent import Command, Problem
    from paraglide.planner import window_pixels

    desktop = Desktop(primary.pid)
    snap = desktop.observe()
    assert snap.target.pid == fixture.pid and snap.protected
    try:
        window_pixels(snap, Rect(0, 0, *screen))
    except Problem as exc:
        assert "private fields" in str(exc)
    else:
        raise AssertionError("Vision should decline a form with a private field.")
    print("PASS  Active Hyprland window identified and protected form refused", flush=True)

    def subject():
        return desktop.observe().resolve(Command("read", "Subject"))

    field = subject().rect
    assert field and snap.bounds.x > 0 and snap.bounds.y > 0
    x, y, width = field.x, field.y, field.w
    assert 85 < y < 125

    def outline():
        strip = screenshot().crop((x, y-9, x+width, y-1))
        return sum(r < 106 and g > 170 and b > 186 for r, g, b in pixels(strip)) > width*.6

    command("ask", "Highlight Subject")
    wait_for(outline, "Subject outline misaligned")
    mid = screen[0]//2
    label = screenshot("subject").crop((mid+64, y-57, mid+170, y-23))
    ink = sum(r < 35 and 20 < g < 60 and 25 < b < 70 for r, g, b in pixels(label))
    assert ink > 1100, "Status control covered the label"
    assert hyprctl("activewindow")["pid"] == fixture.pid
    print("PASS  Outline aligned with Subject and label clear of status control", field, flush=True)
    command("ask", 'Set Subject to "Hyprland field test"')
    wait_for(lambda: subject().value == "Hyprland field test", "Field readback failed")
    command("ask", 'Append " ✓" to Subject')
    wait_for(lambda: subject().value == "Hyprland field test ✓", "Append readback failed")
    assert hyprctl("activewindow")["pid"] == fixture.pid
    screenshot("edited")
    print("PASS  Changed a real GTK field and read back Unicode under Hyprland", flush=True)


def check_recording():
    sys.path.insert(0, str(root/"tests"))
    from headless import service
    from pipewire import loopback
    from replay import SAMPLES
    expected = next(row[3] for row in SAMPLES if row[0] == "directions")
    moves = []
    os.set_blocking(fixture.stdout.fileno(), False)

    def collect():
        for row in (fixture.stdout.read() or b"").decode().splitlines():
            if row.startswith("direction "):
                moves.append(row.split()[1])
                print("Received", moves, flush=True)
        return len(moves) >= len(expected)

    with loopback(lambda fn: wait_for(fn, "No virtual microphone")) as recording:
        command("listen")
        wait_for(recording, "Recorder did not open", timeout=15)
        with service(["pw-play", "--target=paraglide.sink", "/input.wav"], os.environ) as player:
            assert player.wait(timeout=20) == 0
        wait_for(collect, "Missing directions", timeout=12)
        command("listen")
        wait_for(lambda: not recording(), "Recorder did not stop")
        collect()
        assert moves == expected and hyprctl("activewindow")["pid"] == fixture.pid, moves
        screenshot("directions")
        print("PASS  PipeWire to offline speech to GTK buttons in order under Hyprland", flush=True)


primary = None
fixture = subprocess.Popen([sys.executable, str(root/"tests/window.py")], stdout=subprocess.PIPE)
try:
    assert fixture.stdout.readline().strip() == b"mapped"
    wait_for(lambda: any(n["pid"] == fixture.pid and n["focused"] for n in leaf_windows()),
             "The isolated GTK form must own focus before the test")
    initial = screenshot()
    audio = nested and Path("/input.wav").is_file()
    options = ["--speech-model", "/weights", "--hands-free"] if audio else []
    primary = subprocess.Popen([program, *options, "--target", "Draft editor", "ask", "Can you hear me?"])
    wait_for(running, "No ParaGlide session")
    command("ask", "Write that in red")
    small = wait_for(lambda: red_pixels() if red_pixels() > 100 else 0, "Missing red response")
    command("ask", "Make it way bigger")
    wait_for(lambda: red_pixels() > 2*small, "Response did not grow")
    if nested:
        assert "paraglide" in json.dumps(hyprctl("layers"))
        screenshot("speech")
    assert not any(n["pid"] == primary.pid for n in leaf_windows()), "Overlay used a regular window"
    assert any(n["pid"] == fixture.pid and n["focused"] for n in leaf_windows()), "Overlay took focus"
    print("PASS  Wayland layer shell, rendered reply, colour, size and window focus", flush=True)
    command("ask", "Get rid of that")
    wait_for(lambda: red_pixels() < 30, "Response still visible")
    w, h = initial.size
    def silent_panel():
        rect = (w//2-225, 140, w//2+225, 315)
        return sum(abs(r-16)+abs(g-36)+abs(b-43) < 20 for r, g, b in pixels(screenshot().crop(rect)))
    command("lips")
    wait_for(lambda: silent_panel() > 49000, "Missing silent input panel")
    if nested:
        screenshot("silent-input")
    assert any(n["pid"] == fixture.pid and n["focused"] for n in leaf_windows())
    command("cancel")
    wait_for(lambda: silent_panel() < 40000, "Silent input panel did not close")
    print("PASS  Silent input panel opened and cancelled without taking the GTK app's focus", flush=True)
    command("ask", "Draw a Swiss railway clock")
    area = (w//2-190, h//2-100, w//2+190, h//2+230)
    def face():
        return sum(r > 190 and g < 70 and b < 100 for r, g, b in pixels(screenshot().crop(area)))
    wait_for(lambda: face() > 150, "No seconds hand")
    frame = screenshot().crop(area).tobytes()
    wait_for(lambda: screenshot().crop(area).tobytes() != frame, "Clock did not tick", timeout=3)
    if nested:
        screenshot("clock")
        command("ask", "Clear")
        wait_for(lambda: face() < 50, "Clock still visible")
        check_native_fields(initial.size)
        if audio:
            check_recording()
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
