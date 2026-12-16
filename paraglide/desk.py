"""A separate X server for app inputs that don't have accessibility actions.

The only input connection is authenticated to an Xvfb child we started.
It never defaults to the current DISPLAY. The host GTK window only mirrors
the child's pixels. This isolates input, not filesystem or network access.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import time
from contextlib import suppress

from gi.repository import GLib

from .actions import prepare
from .controls import short
from .helpers import environment, helper
from .intent import Command, Problem
from .scene import Mark


def write_authority(path, number=""):
    # An empty display number lets Xvfb choose a free socket via -displayfd.
    auth = (socket.gethostname().encode(), number.encode(), b"MIT-MAGIC-COOKIE-1", secrets.token_bytes(16))
    with path.open("xb") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(struct.pack(">H", 256))  # FamilyLocal
        for part in auth:
            file.write(struct.pack(">H", len(part)))
            file.write(part)


def line_from(fd, description, timeout=6):
    """Read a complete startup receipt, with a single deadline across partial writes."""
    deadline = time.monotonic()+timeout
    data = bytearray()
    while len(data) < 4096:
        remaining = deadline-time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise Problem(f"Timed out waiting for {description}.")
        part = os.read(fd, 4096-len(data))
        if not part:
            raise Problem(f"{description} couldn't start.")
        data.extend(part)
        if b"\n" in data:
            line, _, extra = data.partition(b"\n")
            if not line or extra:
                break
            return line.decode()
    raise Problem(f"Unexpected startup response from {description}.")


def subprocess_env(home, temp, authority):
    # In particular, do not inherit a host compositor socket, browser profile,
    # accessibility address, DBus connection, SSH agent, tokens or X display.
    return {
        "HOME": str(home), "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "USER": os.environ.get("USER", ""), "LANG": os.getenv("LANG", "C.UTF-8"),
        "LC_ALL": "C.UTF-8", "XDG_RUNTIME_DIR": str(temp), "TMPDIR": str(temp),
        "XDG_CONFIG_HOME": str(home/".config"), "XDG_CACHE_HOME": str(home/".cache"),
        "XDG_DATA_HOME": str(home/".local/share"), "XDG_STATE_HOME": str(home/".local/state"),
        "XDG_SESSION_TYPE": "x11", "XAUTHORITY": str(authority), "GDK_BACKEND": "x11",
        "QT_QPA_PLATFORM": "xcb", "NO_AT_BRIDGE": "0", "GTK_USE_PORTAL": "0",
        "GTK_A11Y": "atspi",
        "GIO_USE_VFS": "local", "GIO_USE_PORTALS": "0", "LIBGL_ALWAYS_SOFTWARE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def private_app(argv, env):
    """Enable both sides of Chromium's accessibility bridge in this guest only."""
    if Path(argv[0]).name not in {
        "brave", "brave-browser", "brave-browser-stable", "chromium", "chromium-browser",
        "google-chrome", "google-chrome-stable",
    }:
        return argv, env
    switches = {arg.partition("=")[0] for arg in argv[1:]}
    if "--disable-renderer-accessibility" in switches:
        return argv, env
    if "--force-renderer-accessibility" not in switches:
        argv = [argv[0], "--force-renderer-accessibility=complete", *argv[1:]]
    return argv, dict(env, ACCESSIBILITY_ENABLED="1")


class DesktopSession:
    def __init__(self, argv, size):
        for name in ("Xvfb", "dbus-daemon", "openbox"):
            if not helper(name):
                raise Problem(f"Control mode needs {name}. See the installation guide.")
        if not shutil.which(argv[0]):
            raise Problem(f"Can't find the application {argv[0]}.")
        try:
            from Xlib import X, display
            from Xlib.ext import xtest
        except ImportError:
            raise Problem("Install python-xlib for the private desktop.") from None
        self.X, self.xtest = X, xtest
        self.width, self.height = size
        self.processes = []
        self.display = self.app = None
        self.closed = False
        self.keys, self.buttons = set(), set()
        self.pointer = None
        self.preview = None
        self.clipboard = None
        self.surface = None
        self.last_frame = 0.
        self.last_clients = time.monotonic()
        self.had_client = False
        self.folder = tempfile.TemporaryDirectory(prefix="paraglide-display-")
        temp = Path(self.folder.name)
        home = Path(os.getenv("XDG_DATA_HOME") or Path.home()/".local/share")/"paraglide/desktops"/temp.name
        self.home = home
        try:
            home.mkdir(parents=True, mode=0o700, exist_ok=False)
            authority = temp/"authority"
            write_authority(authority)
            self.env = subprocess_env(home, temp, authority)
            r, w = os.pipe()
            try:
                self.server = self.spawn([helper("Xvfb"), "-displayfd", str(w), "-screen", "0",
                                          f"{self.width}x{self.height}x24", "-nolisten", "tcp",
                                          "-noreset", "-auth", str(authority)], pass_fds=(w,))
                os.close(w)
                w = None
                # Cold hosted runners can take more than six seconds. Never
                # assume a display number or use the caller's display.
                number = line_from(r, "the private X server", timeout=20)
            finally:
                os.close(r)
                if w is not None:
                    os.close(w)
            if not number.isdigit() or len(number) > 5:
                raise Problem("Unexpected private display number.")
            self.env["DISPLAY"] = ":" + number
            # python-xlib reads XAUTHORITY from the environment at connect
            # time. Do this once during startup, before any worker exists.
            previous = os.environ.get("XAUTHORITY")
            try:
                os.environ["XAUTHORITY"] = str(authority)
                self.display = display.Display(self.env["DISPLAY"])
            finally:
                if previous is None:
                    del os.environ["XAUTHORITY"]
                else:
                    os.environ["XAUTHORITY"] = previous
            self.check_server()
            if not self.display.has_extension("XTEST"):
                raise Problem("The private X server has no XTEST extension.")
            self.root = self.display.screen().root
            self.owner = self.root.create_window(0, 0, 1, 1, 0, X.CopyFromParent, X.InputOnly, X.CopyFromParent)
            self.atoms = {s: self.display.intern_atom(s) for s in (
                "_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST", "_NET_WM_NAME", "_NET_WM_PID",
                "_NET_SUPPORTING_WM_CHECK", "CLIPBOARD", "UTF8_STRING", "TARGETS", "TEXT", "STRING")}
            bus = self.spawn(["dbus-daemon", "--session", "--nofork", "--print-address=1"],
                             stdout=subprocess.PIPE)
            address = line_from(bus.stdout.fileno(), "the private session bus")
            if not address.startswith("unix:"):
                raise Problem("Expected a local D-Bus address.")
            self.env["DBUS_SESSION_BUS_ADDRESS"] = address
            for folder in ("/usr/lib", "/usr/libexec", "/usr/lib/at-spi2-core"):
                registry = Path(folder, "at-spi2-registryd")
                if registry.is_file():
                    self.spawn([str(registry)])
                    break
            self.manager = self.spawn([helper("openbox"), "--sm-disable"],
                                      env=environment("openbox", self.env))
            for _ in range(100):
                if self.manager.poll() is not None:
                    raise Problem("The private window manager stopped at startup.")
                # Openbox advertises itself before it handles MapRequest.
                # A fast guest can otherwise stay alive with an unmapped
                # window. Wait for the initial (empty) list of clients.
                if (self.properties("_NET_SUPPORTING_WM_CHECK") and
                        self.root.get_full_property(self.atoms["_NET_CLIENT_LIST"], X.AnyPropertyType) is not None):
                    break
                time.sleep(.04)
            else:
                raise Problem("The private window manager didn't start.")
            app, app_env = private_app(argv, self.env)
            self.app = self.spawn(app, env=app_env)
            self.last_clients = time.monotonic()
            print(f"ParaGlide private app home · {home}", flush=True)
        except BaseException as exc:
            self.close()
            if isinstance(exc, (Problem, SystemExit, KeyboardInterrupt)):
                raise
            raise Problem(f"Couldn't start the private desktop ({exc}).") from None

    def spawn(self, argv, env=None, **kwargs):
        process = subprocess.Popen(argv, env=self.env if env is None else env, stdin=subprocess.DEVNULL,
                                   start_new_session=True, **kwargs)
        self.processes.append(process)
        return process

    def check_server(self):
        """Require a live Unix socket with the exact child PID and UID."""
        sock = self.display.display.socket
        if self.server.poll() is not None or sock.family != socket.AF_UNIX:
            raise Problem("The private display disconnected.")
        try:
            pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        except OSError:
            raise Problem("Can't verify the private display's identity.") from None
        if pid != self.server.pid or uid != os.getuid():
            raise Problem("Refusing input outside the private display.")

    def properties(self, atom):
        data = self.root.get_full_property(self.atoms[atom], self.X.AnyPropertyType)
        return list(data.value) if data else []

    def is_running(self):
        if self.closed or self.server.poll() is not None or self.manager.poll() is not None:
            return False
        if self.properties("_NET_CLIENT_LIST"):
            self.last_clients = time.monotonic()
            self.had_client = True
        return self.app.poll() is None or time.monotonic()-self.last_clients < (1.2 if self.had_client else 4.)

    def identity(self, action):
        self.check_server()
        ids = self.properties("_NET_ACTIVE_WINDOW")
        if not ids or not ids[0]:
            raise Problem("Wait for an active window on the private desktop.")
        win = self.display.create_resource_object("window", ids[0])
        geom = win.get_geometry()
        xy = self.root.translate_coords(win, 0, 0)
        name = win.get_full_property(self.atoms["_NET_WM_NAME"], self.X.AnyPropertyType)
        title = name.value.decode("utf8", "replace") if name else str(win.get_wm_name() or "Private app")
        proc = win.get_full_property(self.atoms["_NET_WM_PID"], self.X.AnyPropertyType)
        pid = int(proc.value[0]) if proc and len(proc.value) else None
        focus = self.display.get_input_focus().focus
        focus_id = getattr(focus, "id", focus)
        key = (ids[0], pid, focus_id, title, xy.x, xy.y, geom.width, geom.height)
        if action["op"] in {"click", "right click", "double click", "middle click", "drag"}:
            coords = action["points"]
            for x, y in zip(coords[::2], coords[1::2]):
                x = min(self.width-13, max(0, x-6))
                y = min(self.height-13, max(0, y-6))
                patch = self.root.get_image(x, y, 13, 13, self.X.ZPixmap, 0xFFFFFFFF)
                key += (hashlib.blake2s(patch.data).digest(),)
        return key, short(title, 100)

    def keycode(self, name):
        from Xlib import XK
        code = self.display.keysym_to_keycode(XK.string_to_keysym(name))
        if not code:
            raise Problem(f"Key {name} is missing from the private keymap.")
        return code

    def key(self, code, down):
        if not code or not 8 <= code <= 255:
            return
        self.check_server()
        self.xtest.fake_input(self.display, self.X.KeyPress if down else self.X.KeyRelease, code)
        (self.keys.add if down else self.keys.discard)(code)
        self.display.flush()

    def move(self, x, y):
        self.check_server()
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise Problem("That point is outside the private desktop.")
        self.pointer = (x, y)
        self.xtest.fake_input(self.display, self.X.MotionNotify, x=x, y=y, root=self.root.id)
        self.display.flush()

    def button(self, number, down):
        if number not in range(1, 8):
            return
        self.check_server()
        self.xtest.fake_input(self.display, self.X.ButtonPress if down else self.X.ButtonRelease, number)
        (self.buttons.add if down else self.buttons.discard)(number)
        self.display.flush()

    def release(self):
        for code in list(self.keys):
            self.key(code, False)
        for number in list(self.buttons):
            self.button(number, False)

    def selection(self):
        """Serve paste requests only on the guest clipboard."""
        from Xlib import Xatom, protocol
        a = self.atoms
        for _ in range(30):
            if not self.display.pending_events():
                break
            e = self.display.next_event()
            if e.type == self.X.SelectionClear:
                self.clipboard = None
                continue
            if e.type != self.X.SelectionRequest:
                continue
            prop = e.property or e.target
            if e.selection != a["CLIPBOARD"] or self.clipboard is None:
                prop = self.X.NONE
            elif e.target == a["TARGETS"]:
                values = [a[name] for name in ("TARGETS", "UTF8_STRING", "TEXT", "STRING")]
                e.requestor.change_property(prop, Xatom.ATOM, 32, values)
            elif e.target in (a["STRING"], a["TEXT"], a["UTF8_STRING"]):
                raw = self.clipboard.encode("latin1", "replace") if e.target == a["STRING"] else self.clipboard.encode()
                e.requestor.change_property(prop, e.target, 8, raw)
            else:
                prop = self.X.NONE
            e.requestor.send_event(protocol.event.SelectionNotify(
                time=e.time, requestor=e.requestor, selection=e.selection, target=e.target, property=prop))
            self.display.flush()

    def events(self, action):
        """Yield delays to GLib, keeping cancellation live during drags."""
        op = action["op"]
        if op in {"key", "paste"}:
            if op == "paste":
                self.clipboard = action["text"]
                self.owner.set_selection_owner(self.atoms["CLIPBOARD"], self.X.CurrentTime)
                self.display.sync()
                if self.display.get_selection_owner(self.atoms["CLIPBOARD"]) != self.owner:
                    raise Problem("The private clipboard is busy.")
                names = ["Control_L", "v"]
            else:
                names = action["keys"]
            codes = [self.keycode(k) for k in names]
            for code in codes:
                self.key(code, True)
            yield 24
            for code in reversed(codes):
                self.key(code, False)
            yield 170 if op == "paste" else 24
        elif op == "wheel":
            number = 5 if action["direction"] == "down" else 4
            for _ in range(3):
                self.button(number, True)
                self.button(number, False)
                yield 32
        else:
            x, y, *end = action["points"]
            self.move(x, y)
            yield 24
            if op == "move":
                return
            number = {"middle click": 2, "right click": 3}.get(op, 1)
            for _ in range(2 if op == "double click" else 1):
                self.button(number, True)
                yield 25
                if op == "drag":
                    for i in range(1, 25):
                        self.move(round(x+(end[0]-x)*i/24), round(y+(end[1]-y)*i/24))
                        yield 12
                self.button(number, False)
                yield 46
        self.display.sync()

    def request(self, worker, req, session):
        def answer(**fields):
            if not worker.closed:
                with suppress(Problem):
                    worker.send(json.dumps(fields))
        try:
            if req["operation"] == "preview":
                cmd = Command(**req["command"])
                action = prepare(cmd, self.width, self.height)
                key, title = self.identity(action)
                if req.get("expected") and req["expected"] != [key[1], *key[3:8]]:
                    raise Problem("The window changed during recognition. Try again.")
                token = secrets.token_hex(16)
                self.preview = (worker, token, action, key)
                if pts := action.get("points"):
                    x, y = pts[0]/self.width, pts[1]/self.height
                    if action["op"] == "drag":
                        session.aim = Mark("arrow", (x, y, pts[2]/self.width-x, pts[3]/self.height-y))
                    else:
                        session.aim = Mark("circle", (x-.014, y-.022, .028, .044))
                    session.refresh()
                answer(token=token, window=title)
                return
            pending, self.preview = self.preview, None
            if req["operation"] != "apply" or not pending or pending[:2] != (worker, req["token"]):
                raise Problem("That input is no longer current.")
            action, key = pending[2:]
            if self.identity(action)[0] != key:
                raise Problem("The active window or target pixels changed. Check the private desktop.")
            inputs = self.events(action)
            worker.cancellable = self
            def advance():
                if worker.closed or self.closed:
                    return False
                try:
                    GLib.timeout_add(next(inputs), advance)
                except StopIteration:
                    worker.cancellable = None
                    session.aim = None
                    answer(text="Sent input to the private desktop.")
                except Exception:
                    self.cancel()
                    answer(error="Interrupted input. Check the private desktop.")
                return False
            advance()
        except Problem as exc:
            answer(error=str(exc))
        except Exception:
            answer(error="The private window changed. Please check it.")

    def cancel(self):
        self.preview = None
        with suppress(Exception):
            self.release()

    def frame(self):
        import cairo
        data = self.root.get_image(0, 0, self.width, self.height, self.X.ZPixmap, 0xFFFFFFFF).data
        self.surface = cairo.ImageSurface.create_for_data(bytearray(data), cairo.FORMAT_RGB24,
                                                         self.width, self.height)
        self.last_frame = time.monotonic()

    def paint(self, cr, width, height):
        if not self.surface:
            return
        cr.save()
        cr.scale(width/self.width, height/self.height)
        cr.set_source_surface(self.surface)
        cr.paint()
        if self.pointer:
            x, y = self.pointer
            cr.set_source_rgba(.01, .12, .16, .84)
            cr.arc(x, y, 7, 0, 6.2832)
            cr.fill_preserve()
            cr.set_source_rgb(.77, .90, .92)
            cr.set_line_width(2)
            cr.stroke()
        cr.restore()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancel()
        if self.display:
            with suppress(Exception):
                self.display.close()
        # Let apps finish their own shutdown before removing their bus and X server.
        for p in reversed(self.processes):
            if p.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(.65)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGKILL)
                p.wait(2)
        self.folder.cleanup()
