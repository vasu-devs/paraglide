"""A single optional WebKit window and a pipe to the existing task worker.

There is no debugging socket, browser extension or access to other profiles.
Only the parent GTK process touches WebKit. The worker sees the same bounded
controls and uses the same confirmation flow as an ordinary desktop app.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import select
import sys
from urllib.parse import urlsplit

from .controls import PRIVATE, Control, Rect, Snapshot, Target, norm
from .intent import Problem

WORLD = "io.github.vasu_devs.ParaGlide.web"
SCRIPT = Path(__file__).with_name("page.js").read_text()
MAX_REPLY = 800_000


def origin(address):
    try:
        url = urlsplit(address)
        if (url.scheme != "https" or not url.hostname or url.port == 0 or url.username is not None
                or url.password is not None or "\\" in address or any(ord(c) < 33 for c in address)):
            raise ValueError
        return url.hostname.lower().encode("idna").decode(), url.port or 443
    except (ValueError, UnicodeError):
        raise Problem("Use a full HTTPS address without credentials for --web.") from None


class WebWindow:
    def __init__(self, app, address, close):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, WebKit2 as WebKit
        self.origin = origin(address)
        self.address = address
        self.title = self.origin[0] + " · ParaGlide Web"
        self.window = Gtk.ApplicationWindow(application=app) if app else Gtk.Window()
        self.window.set_title(self.title)
        self.window.set_default_size(1060, 720)
        self.window.set_focus_on_map(False)
        self.window.connect("delete-event", lambda *_: (close(), True)[1])
        self.context = WebKit.WebContext.new_ephemeral()
        self.context.connect("download-started", lambda _c, d: d.cancel())
        self.view = WebKit.WebView.new_with_context(self.context)
        # Register the isolated world for the lifetime of this document.
        # Recreating it per call would also recreate every element identity.
        controller = self.view.get_user_content_manager()
        controller.add_script(WebKit.UserScript.new_for_world(
            "globalThis.__paraglideQuery = " + SCRIPT, WebKit.UserContentInjectedFrames.TOP_FRAME,
            WebKit.UserScriptInjectionTime.START, WORLD, None, None))
        self.window.add(self.view)
        self.view.get_settings().set_enable_media_stream(False)
        self.view.get_settings().set_enable_fullscreen(False)
        self.view.get_settings().set_javascript_can_open_windows_automatically(False)
        self.view.connect("permission-request", self.deny)
        self.view.connect("decide-policy", self.policy)
        self.busy = False
        self.closed = False

    @staticmethod
    def deny(_, permission):
        permission.deny()
        return True

    def policy(self, view, decision, kind):
        from gi.repository import WebKit2 as WebKit
        if kind == WebKit.PolicyDecisionType.RESPONSE:
            return False
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            try:
                if origin(uri) == self.origin:
                    return False
            except Problem:
                pass
        decision.ignore()
        return True

    def open(self):
        self.window.show_all()
        self.view.load_uri(self.address)

    def close(self):
        if not self.closed:
            self.closed = True
            self.view.stop_loading()
            self.window.destroy()

    def position(self):
        offset = self.view.translate_coordinates(self.window, 0, 0)
        if not offset:
            return None
        if os.getenv("WAYLAND_DISPLAY"):
            from .desktop import hypr_window
            wm = hypr_window()
            if wm.get("pid") != os.getpid() or wm.get("title") != self.title or "at" not in wm:
                return None
            x, y = wm["at"]
        else:
            _, x, y = self.window.get_window().get_origin()
        return [x+offset[0], y+offset[1]]

    def request(self, worker, request):
        from gi.repository import Gio
        def answer(data):
            if self.closed or worker.closed:
                return
            try:
                worker.send(json.dumps(data))
            except Problem:
                pass

        if self.busy or self.view.is_loading():
            return answer({"error": "Wait for the web page to finish loading."})
        try:
            if origin(self.view.get_uri() or "") != self.origin:
                raise Problem("This page is outside the chosen web origin.")
        except Problem as exc:
            return answer({"error": str(exc)})
        if request.get("op") not in {"observe", "click", "fill", "append", "format", "key", "scroll"}:
            return answer({"error": "Unsupported web operation."})
        self.busy = True
        cancel = Gio.Cancellable()
        worker.cancellable = cancel

        def finished(view, result, *_):
            self.busy = False
            worker.cancellable = None
            if self.closed or worker.closed:
                return
            try:
                js = view.evaluate_javascript_finish(result)
                raw = js.to_json(0)
                if not raw or len(raw) > MAX_REPLY:
                    raise ValueError
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError
                if request["op"] == "observe":
                    data.update(origin=self.position(), title=self.title)
                answer(data)
            except Exception:
                answer({"error": "The page could not confirm that step. Check it before retrying."})

        # JSON encoding is the only substitution. All executable logic,
        # selectors and event types are fixed in the packaged script.
        script = "globalThis.__paraglideQuery(" + json.dumps(request, ensure_ascii=True) + ")"
        self.view.evaluate_javascript(script, -1, WORLD, None, cancel, finished, None)


class WebDesktop:
    """Worker-side adapter. A response arrives only over the parent's stdin."""
    def __init__(self, send):
        self.send = send
        self.snapshot = None

    def query(self, **params):
        self.send("web", request=params)
        if not select.select([sys.stdin], [], [], 7)[0]:
            raise Problem("The web page stopped responding. Check it before retrying.")
        try:
            response = json.loads(sys.stdin.readline())
        except ValueError:
            raise Problem("The private web session ended.") from None
        if response.get("error"):
            raise Problem(response["error"])
        return response

    def observe(self, selected=None):
        data = self.query(op="observe")
        target = Target(os.getppid(), data["page"], "ParaGlide Web", data["title"])
        if isinstance(selected, Target) and selected != target:
            raise Problem("The page changed. Use “use active window” to choose the new page.")
        if isinstance(selected, str) and norm(selected) not in {
            "active", "active window", "current window", "web", norm(target.title), norm(target.app)
        }:
            raise Problem("This session controls only its own web window.")
        origin_xy = data["origin"]
        bounds = Rect(*origin_xy, data["width"], data["height"]) if origin_xy else None
        snap = Snapshot(target, [], bounds, data["protected"], data["partial"])
        for row in data["controls"]:
            if PRIVATE.search(row["name"]):
                snap.protected = True
                continue
            x, y, w, h = row["box"]
            r = Rect(bounds.x+x, bounds.y+y, w, h) if bounds and w > 0 and h > 0 else None
            snap.controls.append(Control(len(snap.controls)+1, row["key"], row["name"], row["role"],
                                         tuple(row["ops"]), r, row["value"], row["focused"], row["state"],
                                         revision=row["revision"]))
        for name in ("left", "up", "right", "down"):
            snap.controls.append(Control(len(snap.controls)+1, name, name, "page key", ("key",)))
        snap.controls.append(Control(len(snap.controls)+1, "scroll", "Page", "scroll bar", ("scroll",)))
        self.snapshot = snap
        return snap

    def windows(self):
        return [(self.observe().target, None, True)]

    def perform(self, cmd, control):
        args = dict(op=cmd.op, page=self.snapshot.target.path, key=control.path,
                    name=control.name, role=control.role, state=control.state, before=control.value,
                    text=cmd.text, arg=cmd.arg, revision=control.revision)
        if cmd.op == "click":
            args["fields"] = [[item.path, item.value, item.state, item.revision] for item in self.snapshot.controls
                              if item.role in {"entry", "check box"}]
        result = self.query(**args)
        if result.get("ok") is not True:
            raise Problem("The web page did not confirm that operation.")
        if cmd.op == "key":
            return f"Sent {control.name} to the page."
        if cmd.op == "scroll":
            return "Scrolled." if result.get("moved") else "Page didn't scroll."
        if cmd.op == "click":
            return f"Activated {control.label}."
        return f"Updated {control.label}."
