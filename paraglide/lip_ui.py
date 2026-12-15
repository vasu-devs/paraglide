"""One explicit, silent input turn inside the existing GTK command bar."""
from __future__ import annotations

from pathlib import Path
import re
import time

import cairo
from gi.repository import Gdk, GLib, Gtk

from . import lip_model as model, lip_stream as reader, media, paint as p
from .chooser import create

FIELD = "#274048"
MUTED = "#B6CACE"
CSS = b"""
#pg-window #lip-draft, #pg-window #lip-draft text {
  color: #eef5f6;
  font-size: 16px;
  font-weight: 500;
  caret-color: #c5e6eb;
}
#pg-window #lip-draft text selection { color: #10242b; background-color: #c5e6eb; }
#pg-window #lip-draft:focus { box-shadow: inset 0 -1px rgba(197,230,235,.65); }
#pg-window button:active { background-color: rgba(112,179,194,.24); }
"""


def mouth(cr, x, y):
    cr.save()
    cr.translate(x, y)
    cr.set_line_width(1.65)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.move_to(-11, 0)
    cr.curve_to(-6, -3, -5, -9, 0, -5)
    cr.curve_to(5, -9, 6, -3, 11, 0)
    cr.curve_to(5, 10, -5, 10, -11, 0)
    cr.close_path()
    cr.move_to(-11, 0)
    cr.curve_to(-3, 3, 3, -2, 11, 0)
    p.color(cr, p.ICE)
    cr.stroke()
    cr.restore()


def devices(preferred):
    # Discovery never opens a device. Check that it really is a V4L2 device
    # again at the point where the user actually chooses Start camera.
    paths = sorted(str(v) for v in Path("/dev").glob("video*")
                   if re.fullmatch(r"video[0-9]{1,3}", v.name))
    return list(dict.fromkeys(([preferred] if preferred else [])+paths)) or ["/dev/video0"]


class LipPanel:
    def __init__(self, host):
        self.host, self.session = host, host.session
        self.job = self.turn = self.frame = self.picker = self.timer = None
        self.draft = Gtk.TextView()
        self.draft.set_name("lip-draft")
        self.draft.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.draft.set_accepts_tab(False)
        self.draft.set_pixels_below_lines(3)
        self.draft.get_accessible().set_name("Edit the lip reading")
        self.buffer = self.draft.get_buffer()
        self.buffer.connect("changed", self.changed)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
        scroll.add(self.draft)
        host.widgets["lip_text"] = scroll
        host.fixed.put(scroll, 0, 0)
        self.buttons = (
            ("lip_close", "Cancel silent input (Esc)", self.close),
            ("lip_device", "Change camera", self.next_device),
            ("lip_clip", "Open clip", self.pick),
            ("lip_camera", "Start camera", self.camera),
            ("lip_record", "Record phrase", self.record),
            ("lip_finish", "Finish", self.finish),
            ("lip_first", "First alternative", lambda: self.choose(0)),
            ("lip_second", "Second alternative", lambda: self.choose(1)),
            ("lip_again", "Try again", self.reset),
            ("lip_insert", "Insert draft", self.insert),
        )
        host.window.connect("unmap", self.hidden)
        host.window.connect("window-state-event", self.window_state)

    @property
    def active(self):
        return self.session.lips is self

    def hidden(self, *_):
        if self.active and self.job:
            self.close()

    def window_state(self, _, event):
        if event.new_window_state & (Gdk.WindowState.ICONIFIED | Gdk.WindowState.WITHDRAWN):
            self.hidden()
        return False

    def open(self):
        s = self.session
        if s.closed or s.review or self.active:
            return
        if getattr(s.video, "progress", None) is not None:
            s.note("Let the video finish saving before starting lip reading.")
            return
        self.selection = self.host.entry.get_selection_bounds() or (self.host.entry.get_position(),)*2
        s.disable_voice(wait=True)
        s.cancel()
        s.note("")
        s.editor = True
        if self.host.viewer:
            self.host.viewer.leave()
        self.cameras = devices(s.config.camera if s.config.action == "lips" else None)
        s.lips = self
        self.reset()

    def release(self):
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = None
        job, self.job = self.job, None
        if job:
            job.cancel()
        self.frame = self.turn = None

    def close(self):
        if not self.active:
            return
        self.session.lips = None
        self.state = "closed"
        self.release()
        if self.picker:
            self.picker.destroy()
            self.picker = None
            if not self.session.closed and self.host.layer:
                self.host.window.show()
        self.clear_text()
        self.host.refresh(force=True)

    def clear_text(self):
        self.alternatives = []
        self.original = ""
        for key in ("lip_first", "lip_second"):
            self.label(key, "")
        self.buffer.set_text("")

    def reset(self):
        self.release()
        self.error = ""
        self.face, self.count = "missing", 0
        self.state = "idle" if model.installed() else "missing"
        self.clear_text()
        self.host.refresh(force=True)

    def next_device(self):
        if not self.active or self.job:
            return
        self.cameras.append(self.cameras.pop(0))
        self.host.refresh(force=True)

    def pick(self):
        if not self.active or self.picker or self.job:
            return
        dialog = self.picker = create("lips")
        if self.host.layer:
            # A normal GTK chooser would sit behind a layer-shell surface.
            self.host.window.hide()
        else:
            dialog.set_transient_for(self.host.window)
        dialog.set_modal(True)

        def done(widget, response):
            path = widget.get_filename() if response == Gtk.ResponseType.OK else None
            widget.destroy()
            self.picker = None
            if self.active:
                if self.host.layer:
                    self.host.window.show()
                if path:
                    self.start(path=path)
        dialog.connect("response", done)
        dialog.show()

    def camera(self):
        if self.active and self.state in {"idle", "error"} and not self.picker:
            self.start(device=self.cameras[0])

    def start(self, *, path=None, device=None):
        if not self.active or self.job:
            return
        self.error = ""
        self.count, self.total = 0, 0
        self.since, self.elapsed = time.monotonic(), 0
        self.state = "opening" if device else "loading"
        self.turn = reader.Turn() if device else None
        self.job = media.Work(self, reader.stream, path, device, self.turn)
        self.host.refresh(force=True)
        self.job.start()

    def expire(self):
        self.timer = None
        self.release()
        self.fail("Camera time limit reached. Start a new preview to try again.")
        return False

    def record(self):
        if self.state == "preview" and self.face == "ok":
            self.turn.record.set()
            self.state = "recording"
            self.host.refresh(force=True)

    def finish(self):
        if self.state == "recording" and self.count >= model.MIN_FRAMES:
            self.turn.finish.set()
            self.state = "closing"
            self.frame = None
            self.host.refresh(force=True)

    def fail(self, message):
        self.state, self.error = "error", message
        self.face, self.count = "missing", 0
        self.host.refresh(force=True)

    def tick(self):
        if self.state in {"loading", "opening", "reading"}:
            elapsed = int(time.monotonic()-self.since)
            if elapsed != self.elapsed:
                self.elapsed = elapsed
                self.host.canvas.queue_draw()

    def receive(self, job, event, *args):
        if not self.active or job is not self.job or job.stopped.is_set():
            return False
        if event == "camera" and self.state == "opening" and not self.timer:
            # File hashing and model startup happen before the camera opens.
            self.timer = GLib.timeout_add(reader.CAMERA_SECONDS*1000, self.expire)
        elif event == "scanned" and self.state == "loading":
            self.count, self.total = args
            self.host.canvas.queue_draw()
        elif event == "image" and self.state in {"opening", "preview", "recording"}:
            data, self.face, self.count = args
            self.frame = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, model.WIDTH, model.HEIGHT)
            if self.state == "opening":
                self.state = "preview"
                self.host.refresh(force=True)
            self.host.widgets["lip_record"].set_sensitive(self.face == "ok")
            self.host.widgets["lip_finish"].set_sensitive(self.count >= model.MIN_FRAMES)
            self.host.canvas.queue_draw()
        elif event == "decoding":
            self.state, self.count = "reading", args[0]
            self.since, self.elapsed = time.monotonic(), 0
            self.frame = self.turn = None
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = None
            self.host.refresh(force=True)
        elif event in ("result", "error"):
            self.release()
            if event == "error":
                self.fail(args[0])
            else:
                self.state = "review"
                self.original = args[0][0]
                self.alternatives = args[0][1:]
                self.set_text(args[0][0])
        return False

    def text(self):
        return " ".join(self.buffer.get_text(*self.buffer.get_bounds(), False).split())

    def changed(self, *_):
        if self.active and self.state == "review":
            self.error = ""
            value = self.text()
            self.host.widgets["lip_insert"].set_sensitive(bool(value) and len(value) <= 512)
            self.host.canvas.queue_draw()

    def set_text(self, text):
        self.buffer.set_text(text)
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.draft.scroll_to_mark(self.buffer.get_insert(), 0., False, 0., 0.)
        self.host.refresh(force=True)

    def choose(self, index):
        if not self.active or self.state != "review" or index >= len(self.alternatives):
            return
        value = self.alternatives[index]
        self.alternatives[index] = self.text() or self.original
        self.set_text(value)

    def insert(self):
        if not self.active or self.state != "review" or not self.text() or len(self.text()) > 512:
            return
        entry = self.host.entry
        left, right = self.selection
        a, b = entry.get_text()[:left], entry.get_text()[right:]
        part = self.text()
        if a and a[-1].isalnum():
            part = " "+part
        if b and b[0].isalnum():
            part += " "
        if len(a+part+b) > entry.get_max_length():
            self.error = "The instruction is full. Shorten the draft first."
            self.host.canvas.queue_draw()
            return
        self.close()
        entry.set_text(a+part+b)
        self.host.lip_draft = True
        if self.host.window.is_active():
            self.host.window.set_focus(entry)
        entry.set_position(len(a+part))
        self.session.note("Draft inserted. Check it, then press Enter to run.", 4)

    def label(self, key, text):
        button = self.host.widgets[key]
        button.get_accessible().set_name(text)
        button.set_tooltip_text(text or None)

    def layout(self):
        w = min(self.host.w-24, 468)
        live = self.state in ("preview", "recording")
        h = 332 if live else 324 if self.state == "review" else 216
        x = (self.host.w-w)//2
        y = max(6, min(94 if self.host.viewer else 123, self.host.h-h-12))
        self.bounds = (x, y, w, h)
        self.items = {}
        zones = {"lip_close": (x+w-51, y+10, 38, 38)}
        bottom = y+h-58
        half = (w-56)//2

        def button(key, label, rect, primary=False):
            self.label(key, label)
            self.items[key] = (label, primary)
            zones[key] = rect

        if self.state in {"idle", "error"}:
            if len(self.cameras) > 1:
                zones["lip_device"] = (x+12, bottom, w-304, 40)
                self.label("lip_device", "Change camera, currently "+self.cameras[0])
            button("lip_clip", "Open clip", (x+w-278, bottom, 112, 40))
            button("lip_camera", "Start camera", (x+w-156, bottom, 136, 40), True)
        elif live:
            if self.state == "preview":
                button("lip_record", "Record phrase", (x+w-166, bottom, 146, 40), True)
                self.host.widgets["lip_record"].set_sensitive(self.face == "ok")
            else:
                button("lip_finish", "Finish", (x+w-142, bottom, 122, 40), True)
                self.host.widgets["lip_finish"].set_sensitive(self.count >= model.MIN_FRAMES)
        elif self.state == "review":
            zones["lip_text"] = (x+32, y+75, w-64, 68)
            for i, (key, line) in enumerate(zip(("lip_first", "lip_second"), self.alternatives)):
                button(key, line, (x+19, y+166+36*i, w-38, 35))
            button("lip_again", "Try again", (x+22, bottom, half, 40))
            button("lip_insert", "Insert draft", (x+w-half-22, bottom, half, 40), True)
        elif self.state == "missing":
            button("lip_again", "Check installation", (x+w-192, bottom, 172, 40))
        else:
            button("lip_again", "Cancel", (x+w-132, bottom, 112, 40))
        return zones

    def preview(self, cr, x, y, w, h):
        ph = h-138
        pw = round(ph*model.WIDTH/model.HEIGHT)
        cr.save()
        cr.translate(x+(w+pw)/2, y+56)
        p.box(cr, -pw, 0, pw, ph, 12)
        cr.clip()
        cr.scale(-pw/model.WIDTH, ph/model.HEIGHT)
        cr.set_source_surface(self.frame)
        cr.paint()
        cr.restore()
        if self.state == "recording":
            progress = self.count/model.MAX_FRAMES
            p.surface(cr, x+20, y+h-70, w-40, 3, 2, FIELD, shadow=False)
            p.surface(cr, x+20, y+h-70, max(2, (w-40)*progress), 3, 2, p.ROSE, shadow=False)
            label = f"{self.count/model.FPS:.1f} / {model.MAX_SECONDS} s"
            if self.face != "ok":
                label = reader.GUIDANCE[self.face]
        else:
            label = reader.GUIDANCE[self.face]
        p.write(cr, label, x+21, y+h-38, 14, p.ICE, center=False, width=w-206, lines=2)

    def draw(self, cr):
        x, y, w, h = self.bounds
        live = self.state in ("preview", "recording")
        p.surface(cr, x, y, w, h, 22, p.INK, .995)
        mouth(cr, x+31, y+30)
        title = "Check the words" if self.state == "review" else "Read lips"
        p.write(cr, title, x+54, y+30, 17, p.PAPER, weight=600, center=False)
        status = {"preview": "Preview", "recording": "Recording", "opening": "Opening",
                  "closing": "Closing"}.get(self.state, "Camera off")
        if self.state == "recording":
            p.dot(cr, x+w-206, y+30, 4, p.ROSE)
        p.write(cr, status+"  ·  Mic off", x+w-127, y+30, 13, p.ICE, width=147)
        for dy in (-5, 5):
            p.line(cr, x+w-37, y+29-dy, x+w-27, y+29+dy, MUTED, 1.8)
        if live:
            self.preview(cr, x, y, w, h)
        elif self.state == "review":
            p.surface(cr, x+19, y+60, w-38, 96, 12, FIELD, shadow=False)
            note = self.error or ("Shorten the draft to 512 characters." if len(self.text()) > 512
                                  else "Edit above or pick another reading. Nothing has run."
                                  if self.alternatives else "Edit the draft before inserting it. Nothing has run.")
            p.write(cr, note, x+w/2, y+h-76, 12, MUTED, width=w-36)
        else:
            lines = {
                "idle": "Face the camera and mouth one English phrase, up to 16 seconds. You can edit the words before using them.",
                "missing": "Run bin/setup-lips to add the local English reader. Its model is for non-commercial research.",
                "opening": "Starting a local camera preview…",
                "loading": "Tracking lip movement in your clip…",
                "closing": "Closing the camera…",
                "reading": "Reading the phrase on this device…",
            }
            p.write(cr, self.error or lines.get(self.state, ""), x+22, y+101, 15, p.PAPER,
                    center=False, width=w-44, lines=4)
            if self.state in {"idle", "error"}:
                source = self.cameras[0]+("  ›" if "lip_device" in self.host.zones else "")
                p.write(cr, source, x+22, y+h-38, 13, p.ICE, center=False, width=w-310)
            elif self.state in {"opening", "loading", "reading"}:
                detail = f"{self.elapsed} s elapsed"
                if self.state == "loading" and self.total:
                    detail = f"{min(self.count, self.total)/model.FPS:.1f} of {self.total/model.FPS:.1f} s scanned"
                elif self.state == "reading":
                    detail = f"{self.count/model.FPS:.1f} s of video  ·  "+detail
                p.write(cr, detail, x+22, y+h-38, 13, p.ICE, center=False, width=w-176)
        for key, (label, primary) in self.items.items():
            bx, by, bw, bh = self.host.zones[key]
            if key in ("lip_first", "lip_second"):
                p.write(cr, "↳", bx+15, by+bh/2, 16, MUTED)
                p.write(cr, label, bx+34, by+bh/2, 14, p.ICE, center=False, width=bw-48)
                continue
            enabled = self.host.widgets[key].get_sensitive()
            light = primary and enabled
            p.surface(cr, bx, by, bw, bh, bh/2, p.ICE if light else FIELD, shadow=False)
            p.write(cr, label, bx+bw/2, by+bh/2, 14, p.INK if light else p.PAPER if enabled else MUTED,
                    width=bw-12, weight=600)
