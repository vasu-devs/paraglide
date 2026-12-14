"""An opt-in, two-player scoreboard for a recording or a reviewed camera."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import tempfile
import time

import cairo
from gi.repository import Gdk, GLib

from . import hand_stream as stream, media, paint as p
from .film import timecode
from .intent import Problem
from .rounds import SIDES, SIGNS, Scoreboard, command
from .viewer import Workspace


@dataclass(frozen=True)
class WinPhoto:
    side: str
    name: str
    folder: Path

    def save(self, frame):
        """Publish only a complete PNG, never replace an existing file."""
        if self.folder.resolve() != self.folder:
            raise Problem("The photo folder changed. Check the destination.")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        dest = self.folder / datetime.now().strftime("ParaGlide-round-%Y%m%d-%H%M%S-%f.png")
        with tempfile.NamedTemporaryFile(dir=self.folder, prefix=".paraglide-") as f:
            frame.write_to_png(f)
            f.flush()
            os.link(f.name, dest)
        return dest


class Referee(Workspace):
    unsaved = False

    def __init__(self, host, source, device, court):
        self.host, self.session = host, host.session
        self.source, self.device, self.court = source, device, court
        stream.geometry(source, court)
        self.board = Scoreboard()
        self.show_move = False
        self.position = 0.
        self.frame = self.job = self.pending = self.timer = None
        self.photo = self.photo_timer = self.review_timer = None
        self.pair = ("", "")
        self.playing = False
        self.buttons = (
            ("award_l", "Score left", lambda: self.session.submit("score left")),
            ("reverse", "Undo round", lambda: self.session.submit("undo round")),
            ("capture", "Start scoring", self.toggle),
            ("draw_game", "Draw", lambda: self.session.submit("draw")),
            ("award_r", "Score right", lambda: self.session.submit("score right")),
        )
        host.window.connect("window-state-event", self.window_state)
        host.window.connect("unmap", self.hide_camera)

    def window_state(self, _w, event):
        if event.new_window_state & (Gdk.WindowState.ICONIFIED | Gdk.WindowState.WITHDRAWN):
            self.hide_camera()
        return False

    def hide_camera(self, *_):
        if self.device and (self.playing or self.pending):
            self.cancel()
            self.session.note("Camera off.", 2)
        elif self.photo or (self.pending and isinstance(self.pending[0], WinPhoto)):
            self.cancel()
            self.session.note("Photo cancelled.", 2)

    def is_cut_followup(self, *_):
        return False

    def cancel(self):
        self.disarm()
        self.clear_review()
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = None
        if self.job:
            self.job.cancel()
        self.job = None
        self.playing = False
        self.pair = ("", "")
        self.board.reset_hold()
        if self.device:
            self.frame = None
            self.position = 0
        self.session.status = ""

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
            if self.position+1./stream.FPS >= self.source.duration:
                self.position = 0
            self.session.status = "Loading poses"
        self.job = media.Work(self, stream.stream, self.source, self.device,
                              self.court, self.position, play)
        self.job.start()
        self.session.refresh()

    def timeout(self):
        self.timer = None
        self.cancel()
        self.session.note("Camera time limit reached.", 3)
        return False

    def disarm(self):
        if self.photo_timer:
            GLib.source_remove(self.photo_timer)
        self.photo_timer = self.photo = None

    def expire_photo(self):
        self.photo_timer = self.photo = None
        self.session.note("Photo request expired.", 2)
        return False

    def request_photo(self, player):
        if self.device and not self.playing:
            raise Problem("Start the camera and approve it first.")
        side = self.board.side_for(player)
        name = self.board.names[SIDES.index(side)]
        try:
            folder = Path(self.session.config.export_dir).expanduser().resolve()
        except RuntimeError:
            raise Problem("Choose a valid export folder.") from None
        if not str(folder).isprintable():
            raise Problem("Choose an export folder with a readable name.")
        self.disarm()
        if self.source:
            self.session.cancel()  # Hold the recording still during review.
        prompt = "Use the live camera" if self.device else "Start scoring this recording"
        self.review(WinPhoto(side, name, folder),
                    f"{prompt} and save one photo if {name} ({side}) wins?\n"
                    "Next automatic win within 60 seconds. Both sides of the preview will be saved "
                    f"without a countdown. Get everyone's consent.\nPNG in {folder}")

    def save_photo(self):
        rule, approved = self.photo
        self.disarm()
        if not 0 <= time.monotonic()-approved < 60:
            self.session.note("Photo request expired.", 2)
            return
        try:
            if self.source:
                self.source.verify()
            dest = rule.save(self.frame)
        except (cairo.Error, OSError, Problem, RuntimeError):
            self.session.note("Couldn't save the photo. Check the source and export folder.", 5)
        else:
            self.session.note(f"Saved {dest}", 5)

    def receive(self, job, event, *args):
        s = self.session
        if job is not self.job or s.closed or job.stopped.is_set():
            return False
        if event == "image":
            w, h, raw, at, pair, received = args
            self.frame = cairo.ImageSurface.create_for_data(bytearray(raw), cairo.FORMAT_RGB24, w, h)
            self.position = at
            if pair is not None:
                s.status = "Camera on" if self.device else "Scoring"
                self.pair = tuple(pair)
                # A frame could have been waiting in the recognizer at approval.
                if not self.photo or received >= self.photo[1]:
                    result = self.board.observe(at, *pair)
                    if result and self.photo and result.winner == self.photo[0].side:
                        self.save_photo()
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
        self.review_timer = GLib.timeout_add(45000, self.expire_review)
        self.session.refresh()

    def expire_review(self):
        self.review_timer = None
        self.respond(False)
        return False

    def clear_review(self):
        if self.review_timer:
            GLib.source_remove(self.review_timer)
        self.review_timer = self.pending = None
        self.session.review = ""

    def respond(self, yes, previous=None):
        if not self.pending:
            return
        action, deadline = self.pending
        self.clear_review()
        now = time.monotonic()
        if not yes or now >= deadline:
            self.session.note("Skipped.", 2)
        elif isinstance(action, WinPhoto):
            self.photo = action, now
            self.photo_timer = GLib.timeout_add(60000, self.expire_photo)
            self.board.reset_hold()
            if self.source:
                self.begin(True)
            self.session.refresh()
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
                            "Local mirrored preview and hand scoring. Photos require separate approval. "
                            "Pause or minimise to switch it off.")
            else:
                self.begin(True)
        elif op == "photo":
            self.request_photo(value)
        elif op == "cancel_photo":
            self.disarm()
            s.note("Photo cancelled.", 2)
        elif op == "show_move":
            self.show_move = value
            if value and not self.winning_move():
                s.note("I'll draw the next winning move.", 2)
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
            if op == "name":
                self.disarm()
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

    def winning_move(self):
        if self.show_move and self.board.rounds:
            return self.board.rounds[-1].winning_sign
        return ""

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
        if move := self.winning_move():
            p.winning_move(cr, w-68, top+vh/2, move)
        p.write(cr, self.result(), x, h-117, 17, p.PAPER, weight=600, width=w-32)
        hint = "Lower both hands before the next round" if board.locked else "Hold each throw for one second"
        if self.device and not self.playing:
            hint = "Camera starts only after your approval"
        if self.photo:
            hint = f"One photo if {self.photo[0].name} wins   ·   Say “Cancel photo” to stop"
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
