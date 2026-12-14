"""An opt-in, two-player scoreboard for a recording or a reviewed camera."""
from __future__ import annotations

import time

import cairo
from gi.repository import Gdk, GLib

from . import hand_stream as stream, media, paint as p
from .film import timecode
from .intent import Problem
from .rounds import SIDES, SIGNS, Scoreboard, command
from .viewer import Workspace


class Referee(Workspace):
    unsaved = False

    def __init__(self, host, source, device, court):
        self.host, self.session = host, host.session
        self.source, self.device, self.court = source, device, court
        stream.geometry(source, court)
        self.board = Scoreboard()
        self.position = 0.
        self.frame = self.job = self.pending = self.timer = None
        self.pair = ("", "")
        self.playing = False
        self.buttons = (
            ("award_l", "Score left", lambda: self.session.submit("score left")),
            ("reverse", "Undo round", lambda: self.session.submit("undo round")),
            ("capture", "Start scoring", self.toggle),
            ("draw_game", "Draw", lambda: self.session.submit("draw")),
            ("award_r", "Score right", lambda: self.session.submit("score right")),
        )
        if device:
            host.window.connect("window-state-event", self.window_state)
            host.window.connect("unmap", self.hide_camera)

    def window_state(self, _w, event):
        if event.new_window_state & (Gdk.WindowState.ICONIFIED | Gdk.WindowState.WITHDRAWN):
            self.hide_camera()
        return False

    def hide_camera(self, *_):
        if self.playing or self.pending:
            self.cancel()
            self.session.note("Camera off.", 2)

    def is_cut_followup(self, *_):
        return False

    def cancel(self):
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = self.pending = None
        if self.job:
            self.job.cancel()
        self.job = None
        self.playing = False
        self.pair = ("", "")
        self.board.reset_hold()
        if self.device:
            self.frame = None
            self.position = 0
        self.session.review = self.session.status = ""

    def toggle(self):
        self.session.submit("pause" if self.playing else "start scoring")

    def preview(self):
        if self.source:
            self.begin(False)

    def begin(self, play):
        self.playing = play
        if self.device:
            self.session.status = "Opening camera"
            self.timer = GLib.timeout_add(stream.CAMERA_SECONDS*1000, self.timeout)
        elif play:
            self.session.status = "Loading poses"
        self.job = media.Work(self, stream.stream, self.source, self.device,
                              self.court, self.position, play)
        self.job.start()
        self.session.refresh()

    def timeout(self):
        self.timer = None
        note = "Request expired." if self.pending else "Camera time limit reached."
        self.cancel()
        self.session.note(note, 3)
        return False

    def receive(self, job, event, *args):
        s = self.session
        if job is not self.job or s.closed or job.stopped.is_set():
            return False
        if event == "image":
            w, h, raw, at, pair = args
            self.frame = cairo.ImageSurface.create_for_data(bytearray(raw), cairo.FORMAT_RGB24, w, h)
            self.position = at
            if pair is not None:
                s.status = "Camera on" if self.device else "Scoring"
                self.pair = tuple(pair)
                self.board.observe(at, *pair)
        elif event in ("finished", "error"):
            was_playing = self.playing
            self.cancel()
            if event == "error":
                s.note(args[0], 5)
            elif was_playing:
                s.note("Camera off." if self.device else "End of recording.", 2)
        s.refresh()
        return False

    def review(self, action, text):
        self.pending = action, time.monotonic()+45
        self.session.review = text
        self.timer = GLib.timeout_add(45000, self.timeout)
        self.session.refresh()

    def respond(self, yes, previous=None):
        if not self.pending:
            return
        action, deadline = self.pending
        self.cancel()
        if not yes or time.monotonic() > deadline:
            self.session.note("Skipped.", 2)
        elif action == "camera":
            self.begin(True)
        else:
            self.board.correct("reset")
            self.session.refresh()

    def submit(self, text, source):
        s = self.session
        try:
            op, value = command(text)
        except Problem:
            if source == "speech":
                return
            raise
        if self.pending or op in ("pause", "play", "seek", "reset"):
            s.cancel()
        s.editor = False
        s.note("")
        if op == "play":
            if self.device:
                self.review("camera", f"Use {self.device} for up to ten minutes?\n"
                            "Mirrored preview and hand scoring stay on this device. "
                            "No recording. Pause or minimise to switch it off.")
            else:
                if self.position+1./stream.FPS >= self.source.duration:
                    self.position = 0
                self.begin(True)
        elif op == "seek":
            if not self.source or not 0 <= value < self.source.duration:
                raise Problem("Choose a time inside a recorded video.")
            self.position = value
            self.frame = None
            self.preview()
        elif op == "reset":
            self.review("reset", "Clear the score and all round history? Player names will stay.")
        elif op == "help":
            s.note("Hold one hand in each half, then lower both. Try “Score left”, "
                   "“Record left rock and right paper” or “Undo round”.", 6)
        elif op != "pause":
            self.board.correct(op, value)
        s.refresh()

    def labels(self):
        label = "Start scoring"
        if self.device:
            label = "Stop camera" if self.playing else "Use camera"
        elif self.playing:
            label = "Pause"
        return ("Score left", "Undo", label, "Draw", "Score right")

    def layout(self, x):
        zones = super().layout(x)
        if not self.session.review:
            width = min(152, (self.host.w-20)//5)
            for i, (key, _, _) in enumerate(self.buttons):
                zones[key] = (int(x+(i-2.5)*width)+3, self.host.h-60, width-6, 40)
            button = self.host.widgets["capture"]
            button.get_accessible().set_name(self.labels()[2])
            button.set_tooltip_text(self.labels()[2])
        return zones

    def result(self):
        board = self.board
        if not board.rounds:
            if self.playing:
                if board.candidate:
                    return "Hold steady"
                return "Hold one clear sign on each side"
            return "Rock, paper, scissors"
        last = board.rounds[-1]
        result = "Draw" if last.winner == "draw" else board.names[SIDES.index(last.winner)]+" wins"
        method = f"{last.left} vs {last.right}" if last.left else "manual"
        if last.manual_signs:
            method += " (manual)"
        return f"Round {len(board.rounds)}   ·   {result}   ·   {method}"

    def paint(self, cr, w, h):
        p.color(cr, p.INK)
        cr.paint()
        x, board = w/2, self.board
        p.line(cr, 24, 0, w-24, 0, "#35525B", 1.5)
        for i, (name, score) in enumerate(zip(board.names, board.totals)):
            side = 2*i-1
            p.write(cr, name, x+side*w*.26, 41, 21, p.ICE, width=w*.3, weight=600)
            p.write(cr, str(score), x+side*w*.075, 40, 38, p.PAPER, width=w*.13, weight=700)
        p.line(cr, x-8, 40, x+8, 40, "#91B9C1", 3)
        top, vh = 81, max(32, h-221)
        p.surface(cr, 16, top, w-32, vh, 12, "#09191D", shadow=False)
        if self.frame:
            fw, fh = self.frame.get_width(), self.frame.get_height()
            ratio = min((w-32)/fw, vh/fh)
            cr.save()
            p.box(cr, 16, top, w-32, vh, 12)
            cr.clip()
            cr.translate(x-fw*ratio/2, top+(vh-fh*ratio)/2)
            cr.scale(ratio, ratio)
            cr.set_source_surface(self.frame)
            cr.paint()
            cr.restore()
        else:
            note = "Camera off" if self.device else "Recording"
            if self.device and self.playing:
                note = "Starting camera"
            p.write(cr, note, x, top+vh/2-15, 22, p.PAPER, weight=600)
            p.write(cr, "One player on each side, one hand each.", x, top+vh/2+16, 15, p.ICE, width=w-64)
        if self.frame or self.playing:
            cr.set_dash([5, 6])
            p.line(cr, x, top+10, x, top+vh-10, p.PAPER, 1.5)
            cr.set_dash([])
            p.surface(cr, 28, top+12, 136, 29, 14, p.INK, .91, shadow=False)
            if self.device:
                p.dot(cr, 43, top+26, 4, p.ROSE)
                stamp = "CAMERA ON"
            else:
                stamp = timecode(self.position)
            p.write(cr, stamp, 96, top+26, 13, p.PAPER, weight=600)
            for i, sign in enumerate(self.pair):
                if sign:
                    cx = w*(i+.5)/2
                    p.surface(cr, cx-47, top+vh-44, 94, 32, 16, p.INK, .94, shadow=False)
                    p.write(cr, sign.title() if sign in SIGNS else "Unclear", cx, top+vh-28, 15, p.PAPER)
        p.write(cr, self.result(), x, h-117, 17, p.PAPER, weight=600, width=w-32)
        hint = "Lower both hands before the next round" if board.locked else "Hold each throw for one second"
        if self.device and not self.playing:
            hint = "Camera starts only after your approval"
        p.write(cr, hint, x, h-90, 14, p.ICE, width=w-32)
        for i, (key, _, _) in enumerate(self.buttons):
            if key not in self.host.zones:
                continue
            a, b, c, d = self.host.zones[key]
            b -= self.header
            primary = key == "capture"
            fill = p.ICE if primary else "#274048"
            if primary and self.device and self.playing:
                fill = p.ROSE
            p.surface(cr, a, b, c, d, d/2, fill, shadow=False)
            p.write(cr, self.labels()[i], a+c/2, b+d/2, 14, p.INK if primary else p.PAPER,
                    width=c-6, weight=600)
