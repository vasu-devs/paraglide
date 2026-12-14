"""Prove that the distributed launcher forwards commands and closes its own window."""
import os
import subprocess
import time
from pathlib import Path

assert os.environ.get("GDK_BACKEND") == "broadway"
program = str(Path(__file__).resolve().parents[1] / "bin/paraglide")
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
    for argv in (["--target", "Another app", "ask", "Clear"], ["control"], ["video"]):
        refused = subprocess.run([program, *argv], timeout=5)
        assert refused.returncode == 2
    secondary("ask", "Make it a railway clock")
    secondary("ask", "Export SVG")
    paths = list(folder.glob("ParaGlide-*.svg"))
    assert len(paths) == 1 and "<svg" in paths[0].read_text()
    assert paths[0].stat().st_mode & 0o777 == 0o600
    secondary("cancel")
    assert p.poll() is None
    secondary("toggle")
    assert p.wait(5) == 0
    assert not running()
    secondary("stop")
    assert not running()
    print("PASS  Single instance, forwarded instruction, private SVG file, cancellation, toggle and stop")
finally:
    if p.poll() is None:
        p.terminate()
        p.wait(4)

for action in ("control", "video"):
    p = subprocess.Popen([program, action])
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
        assert p.wait(5) == 0 and not running()
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait(4)
print("PASS  Application and video menu actions, remote cancellation of each picker")
