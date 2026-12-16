"""Reproduce a delayed Xvfb startup without attaching to a desktop or sending input."""
import os
from pathlib import Path
import sys
import time

assert os.environ.get("GDK_BACKEND") == "broadway" and Path.home().name.startswith("paraglide-test-")
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.desk import DesktopSession
from paraglide.helpers import helper


class SlowDisplay(DesktopSession):
    def spawn(self, argv, **kwargs):
        if argv[0] == helper("Xvfb"):
            # exec preserves both the inherited displayfd and the child PID,
            # keeping the exact server identity check intact.
            argv = [sys.executable, "-I", "-c",
                    "import os,sys,time; time.sleep(6.5); os.execv(sys.argv[1],sys.argv[1:])", *argv]
        if argv[0] == "/usr/bin/true":
            assert self.properties("_NET_SUPPORTING_WM_CHECK")
            assert self.atoms["_NET_CLIENT_LIST"] in self.root.list_properties()
        return super().spawn(argv, **kwargs)


start = time.monotonic()
desktop = SlowDisplay(["/usr/bin/true"], (800, 600))
try:
    desktop.check_server()
    assert time.monotonic() - start >= 6.5
    assert not desktop.buttons and not desktop.keys
    print("PASS  Delayed Xvfb display ready with verified peer after",
          round(time.monotonic()-start, 2), "seconds", flush=True)
finally:
    desktop.close()
    assert all(p.poll() is not None for p in desktop.processes)
    assert not Path(desktop.folder.name).exists()
