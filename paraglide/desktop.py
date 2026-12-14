"""Linux accessibility bridge. No physical mouse, clipboard or global key events."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections import deque
from contextlib import suppress

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi as A, GLib

from .controls import PRIVATE, Control, Rect, Snapshot, Target, norm, short
from .intent import Command, Problem

S = A.StateType
BUDGET = 600
CONTROL_LIMIT = 160


def hypr_window():
    """Read the active window's geometry. A non-Hyprland session needs no IPC."""
    if not (os.getenv("WAYLAND_DISPLAY") and os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
            and shutil.which("hyprctl")):
        return {}
    try:
        result = subprocess.run(["hyprctl", "-j", "activewindow"], capture_output=True,
                                check=True, timeout=.6)
        data = json.loads(result.stdout)
        if isinstance(data, dict) and data.get("pid"):
            return data
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return {}


def x11_bounds(target):
    """Locate the active X client only when both its PID and title match."""
    if os.getenv("WAYLAND_DISPLAY") or not os.getenv("DISPLAY"):
        return None
    try:
        from Xlib import X, display
        connection = display.Display()
        try:
            def prop(win, name):
                return win.get_full_property(connection.intern_atom(name), X.AnyPropertyType).value
            root = connection.screen().root
            wid = prop(root, "_NET_ACTIVE_WINDOW")[0]
            win = connection.create_resource_object("window", wid)
            if (int(prop(win, "_NET_WM_PID")[0]) != target.pid
                    or prop(win, "_NET_WM_NAME").decode() != target.title):
                return None
            bounds = win.get_geometry()
            at = root.translate_coords(win, 0, 0)
            if prop(root, "_NET_ACTIVE_WINDOW")[0] == wid:
                return Rect(at.x, at.y, bounds.width, bounds.height)
        finally:
            connection.close()
    except Exception:
        # This is an optional read-only geometry source. An inaccessible or
        # changed window must never redirect control to a different client.
        return None
    return None


def _implements(node, interface):
    # get_interfaces() also works with the older AT-SPI shipped by many
    # distributions. It returns names such as "Text" and "EditableText".
    return interface in (node.get_interfaces() or ())


def _rect(node, coord=A.CoordType.SCREEN):
    if not _implements(node, "Component"):
        return None
    r = node.get_extents(coord)
    if r and r.width > 0 and r.height > 0 and max(abs(r.x), abs(r.y)) < 100_000:
        return Rect(r.x, r.y, r.width, r.height)
    return None


def _children(node, limit=200):
    for i in range(min(max(node.get_child_count(), 0), limit)):
        with suppress(GLib.Error):
            child = node.get_child_at_index(i)
            if child:
                yield child


def _states(node):
    return set(node.get_state_set().get_states())


def _text(node):
    if _implements(node, "Text"):
        count = node.get_character_count()
        if count > 0:
            return A.Text.get_text(node, 0, min(count, 4096)) or ""
    return ""


def _action(node):
    if _implements(node, "Action"):
        for i in range(min(12, node.get_n_actions())):
            name = node.get_action_name(i) or ""
            if norm(name) in {"click", "press", "activate", "toggle", "jump", "open", "check"}:
                return name, i
    return "", -1


def _name(node):
    name = node.get_name() or ""
    if not name:
        for rel in node.get_relation_set() or ():
            if rel.get_relation_type() == A.RelationType.LABELLED_BY and rel.get_n_targets():
                name = rel.get_target(0).get_name() or ""
                if name:
                    break
    return short(name, 256)


def _entry(node, role, states, rect, name, number):
    enabled = S.ENABLED in states or S.SENSITIVE in states
    interfaces = node.get_interfaces() or ()
    editable = S.EDITABLE in states and S.READ_ONLY not in states and "EditableText" in interfaces
    action, _ = _action(node)
    ops = []
    # The AT-SPI "activate" action on a text entry can submit the whole form.
    # It is not a focus operation. Address fields directly via EditableText.
    if enabled and action and S.EDITABLE not in states:
        ops.append("click")
    if enabled and editable:
        ops.extend(("fill", "append"))
    if enabled and "Value" in interfaces and role in {"slider", "spin button", "scroll bar"}:
        ops.append("set")
        if role == "scroll bar" and S.HORIZONTAL not in states:
            ops.append("scroll")
    if not ops and not name and "Text" not in interfaces:
        return None
    # A container's text can echo descendants that have their own
    # redaction rules. Prefer leaf text and the actual editable field.
    value = _text(node) if not node.get_child_count() or editable else ""
    if not name and not value and not ops:
        return None
    if "Value" in interfaces and role in {"slider", "spin button", "scroll bar", "progress bar"}:
        value = f"{node.get_current_value():g}"
    state = ""
    if S.CHECKED in states:
        state = "checked"
    elif S.CHECKABLE in states or role in {"check box", "radio button", "toggle button"}:
        state = "unchecked"
    elif S.SELECTED in states:
        state = "selected"
    if not enabled:
        state = "disabled"
    return Control(number, node.path, name, role, tuple(ops), rect, value,
                   S.FOCUSED in states, state, action, node)


class Desktop:
    def __init__(self, exclude_pid=None, private=False):
        self.exclude_pid = exclude_pid
        self.private = private
        self.first_window = True
        A.init()
        A.set_timeout(450, 1000)

    @staticmethod
    def sync():
        # Flush object-change notifications between observations. Bound the
        # drain so a continuously updating app cannot starve cancellation.
        context = GLib.MainContext.default()
        for _ in range(100):
            if not context.pending():
                break
            context.iteration(False)

    def windows(self):
        # GTK 4 can display a private client over a second before it registers
        # on AT-SPI. Only wait for the first window in an empty guest session.
        # Later observations (including review checks) must see any loss at once.
        deadline = time.monotonic() + (2.75 if self.private and self.first_window else 0)
        self.first_window = False
        while True:
            windows = self._windows()
            if windows or time.monotonic() >= deadline:
                return windows
            time.sleep(.05)

    def _windows(self):
        self.sync()
        desktop = A.get_desktop(0)
        if not desktop:
            raise Problem("The Linux accessibility bus isn't available.")
        windows = []
        for app in _children(desktop, 100):
            try:
                if not app.get_child_count():
                    continue
                pid = app.get_process_id()
                if pid in {os.getpid(), self.exclude_pid}:
                    continue
                for root in _children(app, 25):
                    st = _states(root)
                    if S.DEFUNCT in st or S.ICONIFIED in st or S.VISIBLE not in st:
                        continue
                    title = root.get_name() or ""
                    if title == "ParaGlide":
                        continue
                    windows.append((Target(pid, root.path, app.get_name() or "", title),
                                    root, S.ACTIVE in st))
            except GLib.Error:
                continue
        return windows

    def choose(self, selected: Target | str | None = None):
        windows = self.windows()
        current = hypr_window()
        active = [(t, r) for t, r, a in windows if a]
        if current:
            wm = [(t, r) for t, r, _ in windows if t.pid == current["pid"]]
            if len(wm) == 1:
                active = wm
            elif not wm:
                active = []
        if isinstance(selected, Target):
            hits = [(t, r) for t, r, _ in windows
                    if (t.pid, t.path, t.app) == (selected.pid, selected.path, selected.app)]
            if not hits:
                raise Problem("The chosen window is gone. Choose an app again.")
        elif selected and norm(selected) not in {"active", "active window", "current window"}:
            key = norm(selected)
            hits = [(t, r) for t, r, _ in windows if key in (norm(t.title), norm(t.app))]
            if not hits and len(key) > 2:
                hits = [(t, r) for t, r, _ in windows if key in norm(t.title) or key in norm(t.app)]
            if not hits:
                raise Problem(f"Can't see “{short(selected)}”. Try “list windows”.")
        else:
            hits = active
            if not current and not hits and len(windows) == 1:
                hits = [(windows[0][0], windows[0][1])]
        if not hits:
            raise Problem("No active accessible window. Say “list windows”, then “use” and its name.")
        if len(hits) != 1:
            raise Problem("More than one window matches. Use the full window title.")
        return hits[0][0], hits[0][1], current

    def observe(self, selected=None) -> Snapshot:
        target, root, current = self.choose(selected)
        root.clear_cache()
        bounds = _rect(root)
        hypr = (current.get("pid") == target.pid and current.get("title") == target.title
                and "at" in current and "size" in current)
        if hypr:
            bounds = Rect(*current["at"], *current["size"])
        gtk4 = False
        with suppress(GLib.Error, AttributeError):
            # AT-SPI exposes toolkit metadata on the application object.
            # GTK's top-level window can return None for both attributes.
            app = root.get_application()
            gtk4 = (app.get_toolkit_name().lower() == "gtk"
                    and app.get_toolkit_version().startswith("4."))
        if gtk4 and not hypr:
            # GTK 4 reports (0, 0) for screen-space coordinates. Mapping the
            # window-local rectangles requires a trustworthy client origin.
            bounds = x11_bounds(target)
        relative = hypr or gtk4
        origin = _rect(root, A.CoordType.WINDOW) if gtk4 and bounds else None
        result = Snapshot(target, [], bounds)
        if root.get_child_count() > BUDGET:
            result.truncated = True
        queue = deque(_children(root, BUDGET))
        visited = set()
        deadline = time.monotonic() + 3.5
        while queue and len(visited) < BUDGET and len(result.controls) < CONTROL_LIMIT:
            if time.monotonic() > deadline:
                result.truncated = True
                break
            node = queue.popleft()
            try:
                if node.path in visited:
                    continue
                visited.add(node.path)
                st = _states(node)
                if S.DEFUNCT in st:
                    continue
                role = node.get_role_name() or ""
                if node.get_role() in {A.Role.PASSWORD_TEXT, A.Role.TERMINAL}:
                    result.protected = True
                    continue
                name = _name(node)
                if PRIVATE.search(name):
                    result.protected = True
                    continue
                count = node.get_child_count()
                remaining = BUDGET - len(visited) - len(queue)
                if count > remaining:
                    result.truncated = True
                if count and remaining > 0:
                    queue.extend(_children(node, remaining))
                # Browser toolkits bridge processes through invisible
                # wrappers. Traverse them, but expose only visible controls.
                if S.VISIBLE not in st or (S.SHOWING not in st and S.FOCUSED not in st):
                    continue
                if relative:
                    r = _rect(node, A.CoordType.WINDOW)
                    if not bounds:
                        r = None
                    elif r:
                        r = Rect(r.x + bounds.x - (origin.x if origin else 0),
                                 r.y + bounds.y - (origin.y if origin else 0), r.w, r.h)
                else:
                    r = _rect(node)
                if r and bounds:
                    r = r.intersect(bounds)
                    if not r:
                        continue
                item = _entry(node, role, st, r, name, len(result.controls)+1)
                if item:
                    result.controls.append(item)
            except GLib.Error:
                # Widgets routinely disappear while their application redraws.
                result.truncated = True
        if queue:
            result.truncated = True
        return result

    def perform(self, command: Command, control: Control):
        node = control.ref
        op = command.op
        if op == "click":
            name, index = _action(node)
            if index < 0 or name != control.action:
                raise Problem("The button changed. Try again.")
            ok = node.do_action(index)
        elif op in ("fill", "append"):
            if not _implements(node, "EditableText") or not _implements(node, "Text"):
                raise Problem("This field doesn't support accessible editing.")
            if node.get_character_count() > 4096:
                raise Problem("This document is too long for a safe field edit.")
            before = _text(node)
            if before != control.value:
                raise Problem("The field changed. Please check it first.")
            expected = command.text if op == "fill" else before + command.text
            if len(expected) > 4096:
                raise Problem("The result would exceed 4,096 characters.")
            if expected == before:
                return "Already matches."
            if op == "fill":
                ok = node.set_text_contents(expected)
            else:
                ok = node.insert_text(len(before), command.text, len(command.text.encode()))
            if ok:
                for _ in range(5):
                    self.sync()
                    if _text(node) == expected:
                        return f"Updated {control.label}."
                    time.sleep(.04)
                raise Problem("The app didn't echo the expected text. Check the field before retrying.")
        elif op in ("set", "scroll"):
            old, lo, hi = node.get_current_value(), node.get_minimum_value(), node.get_maximum_value()
            if op == "scroll":
                delta = max(node.get_minimum_increment(), (hi-lo) / 6)
                value = min(hi, max(lo, old + (delta if command.arg == "down" else -delta)))
            else:
                value = float(command.text)
            if not lo <= value <= hi:
                raise Problem(f"Choose a value between {lo:g} and {hi:g}.")
            ok = node.set_current_value(value)
            if ok and abs(node.get_current_value()-value) > max(.001, node.get_minimum_increment()):
                raise Problem("The value didn't match. Check it before retrying.")
        else:
            raise Problem("That action isn't supported in this window.")
        if not ok:
            raise Problem("The app declined the action. Nothing will be retried automatically.")
        return f"Activated {control.label}." if op == "click" else f"Updated {control.label}."
