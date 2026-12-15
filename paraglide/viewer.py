"""Manual control of the private desktop from inside its GTK viewer."""
from __future__ import annotations

import sys
import time
from contextlib import suppress

from gi.repository import Gdk

from . import paint as p
from .intent import Problem


class Workspace:
    # Keep the toolbar outside the app, so every pixel is reachable.
    header = 74

    last_position = None

    def leave(self, *_):
        return False

    def key(self, event, down):
        return False

    def tick(self):
        return True

    def layout(self, x):
        host, s = self.host, self.session
        if s.editor or s.review or s.worker:
            self.leave()
        zones = {"canopy": (13, 9, 58, 56), "stop": (host.w-63, 16, 42, 42)}
        host.bar = min(488, host.w-156)
        left = x-host.bar//2
        if s.editor and not s.review and not s.lips:
            zones["entry"] = (left+20, 16, host.bar-76, 42)
            zones["submit"] = (left+host.bar-46, 18, 38, 38)
        else:
            zones["compose"] = (x-88, 16, 176, 42)
        return zones

    def draw(self, cr):
        host, s = self.host, self.session
        w, h = host.w, host.h-self.header
        x = w/2
        cr.save()
        cr.translate(0, self.header)
        cr.rectangle(0, 0, w, h)
        cr.clip()
        self.paint(cr, w, h)
        if not s.review and not s.notice:
            p.paint_scene(cr, s.scene.state, w, h, 25)
        if s.aim:
            p.paint_mark(cr, s.aim, w, h)
        if s.notice and not s.review:
            p.bubble(cr, s.notice, x, 22, min(w-24, 540), p.PAPER, p.INK, .92)
        cr.restore()
        p.box(cr, 0, 0, w, self.header, 0)
        p.color(cr, p.INK)
        cr.fill()
        p.canopy(cr, 42, 37, 51+4*s.level, s.level)
        if s.voice:
            p.dot(cr, 66, 19, 4, p.ICE)
        if s.editor and not s.review and not s.lips:
            p.surface(cr, x-host.bar/2, 12, host.bar, 50, 25, "#274048", shadow=False)
            bx = x+host.bar/2-27
            p.dot(cr, bx, 37, 17, p.ICE)
            p.line(cr, bx, 44, bx, 30, p.INK, 2)
            p.line(cr, bx, 30, bx-6, 36, p.INK, 2)
            p.line(cr, bx, 30, bx+6, 36, p.INK, 2)
        else:
            p.surface(cr, x-88, 16, 176, 42, 21, "#274048", shadow=False)
            p.write(cr, s.caption(), x, 37, 14, p.PAPER, width=162, weight=600)
        if self.last_position and w > 820:
            a, b = self.last_position
            p.write(cr, f"{a} × {b} px", w-137, 37, 13, p.ICE, width=124)
        p.dot(cr, w-42, 37, 17, p.ICE)
        p.box(cr, w-47, 32, 10, 10, 2)
        p.color(cr, p.INK)
        cr.fill()
        if s.review:
            host.draw_review(cr)
        return True



class Viewer(Workspace):
    def __init__(self, overlay):
        self.host = overlay
        self.session = overlay.session
        self.desk = self.session.desk
        self.manual = False
        self.scroll = 0.
        canvas = overlay.canvas
        canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                          Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK |
                          Gdk.EventMask.SMOOTH_SCROLL_MASK)
        for signal in ("button-press-event", "button-release-event", "motion-notify-event", "scroll-event"):
            canvas.connect(signal, self.pointer)
        overlay.window.connect("key-release-event", self.key_release)
        overlay.window.connect("focus-out-event", self.leave)
        self.last_position = None

    def leave(self, *_):
        if self.manual:
            self.manual = False
            with suppress(Exception):
                self.desk.release()
        return False

    def enter(self):
        s = self.session
        if s.review or s.closed or s.lips:
            return False
        if s.worker or s.pending or s._timer:
            s.interrupt()
        if not self.manual:
            self.manual = True
            s.editor = False
            s.note("")
        return True

    def position(self, x, y):
        d, host = self.desk, self.host
        if not (0 <= x < host.w and self.header <= y < host.h):
            return None
        return (int(x*d.width/host.w), int((y-self.header)*d.height/(host.h-self.header)))

    def pointer(self, _widget, event):
        d, s = self.desk, self.session
        if s.closed or s.review or s.lips:
            return True
        try:
            pos = self.position(event.x, event.y)
            if event.type == Gdk.EventType.BUTTON_RELEASE:
                if self.manual and event.button in d.buttons:
                    if pos:
                        d.move(*pos)
                    d.button(event.button, False)
                return True
            if not pos:
                self.last_position = None
                return True
            self.last_position = pos
            if event.type == Gdk.EventType.MOTION_NOTIFY:
                if self.manual and not s.worker and not s.editor:
                    d.move(*pos)
            elif event.type == Gdk.EventType.BUTTON_PRESS and event.button in (1, 2, 3):
                if self.enter():
                    d.move(*pos)
                    d.button(event.button, True)
            elif event.type == Gdk.EventType.SCROLL and self.enter():
                d.move(*pos)
                if event.direction == Gdk.ScrollDirection.SMOOTH:
                    self.scroll += event.get_scroll_deltas()[2]
                    steps = max(-5, min(5, int(self.scroll)))
                    self.scroll -= steps
                    wheel = [5 if steps > 0 else 4]*abs(steps)
                else:
                    wheel = [{Gdk.ScrollDirection.UP: 4, Gdk.ScrollDirection.DOWN: 5,
                              Gdk.ScrollDirection.LEFT: 6, Gdk.ScrollDirection.RIGHT: 7}[event.direction]]
                for button in wheel:
                    d.button(button, True)
                    d.button(button, False)
        except Exception:
            self.leave()
            s.note("Manual control paused. Check the private desktop.")
        return True

    def key(self, event, down):
        s = self.session
        if not self.manual or s.editor or s.review or s.worker or s.closed:
            return False
        try:
            code = self.desk.display.keysym_to_keycode(event.keyval)
            if not code:
                raise Problem("That key isn't in the private keymap. Use “type” for Unicode text.")
            if down or code in self.desk.keys:
                self.desk.key(code, down)
        except Exception as exc:
            self.leave()
            s.note(str(exc) if isinstance(exc, Problem) else "Manual control paused.")
        return True

    def key_release(self, _widget, event):
        return self.key(event, False)

    def tick(self):
        d = self.desk
        try:
            if not d.is_running():
                if not d.had_client:
                    print("The private app didn't open a window. Check its launch options.", file=sys.stderr)
                self.session.stop(force=True)
                return False
            d.selection()
            if time.monotonic()-d.last_frame >= .095:
                d.frame()
                self.host.canvas.queue_draw()
        except Exception as exc:
            print(f"The private display stopped ({exc}).", file=sys.stderr)
            self.session.stop(force=True)
            return False
        return True

    def paint(self, cr, w, h):
        self.desk.paint(cr, w, h)
