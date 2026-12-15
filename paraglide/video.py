"""Local video workspace. Preview effects, inspect timing, approve a new file."""
from __future__ import annotations

import os
from pathlib import Path
import time

import cairo
from gi.repository import Gdk, GLib

from . import media, paint as p
from .film import Timeline, edit_command, probe, timecode
from .intent import Problem, strip_intro, voice_text
from .viewer import Workspace


class VideoViewer(Workspace):
    def __init__(self, host, source):
        self.host, self.session = host, host.session
        self.timeline = Timeline(source)
        self.saved_edit = self.timeline.edit
        self.last_file = None
        self.frame = None
        self.job = None
        self.playing = False
        self.pending = None
        self.cut_followup = None
        self.expiry = None
        self.scenes = ()
        self.scan_range = None
        self.scene_index = self.index_range = None
        self.matches = ()
        self.match_number = 0
        self.direction = None
        self.progress = None
        host.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        host.canvas.connect("button-press-event", self.pointer)

    @property
    def unsaved(self):
        return self.timeline.edit != self.saved_edit or self.progress is not None

    def cancel(self):
        self.cut_followup = None
        self.direction = None
        if self.job:
            self.job.cancel()
        self.job = None
        self.playing = False
        self.progress = None
        self.pending = None
        if self.expiry:
            GLib.source_remove(self.expiry)
            self.expiry = None
        self.session.status = self.session.review = ""

    def work(self, name, function, *args):
        self.session.status = name
        self.job = media.Work(self, function, *args)
        self.job.start()
        self.session.refresh()

    def preview(self, play=False, audio=False):
        t = self.timeline
        self.playing = play
        if play and t.position+1.1/t.source.fps >= t.edit.end:
            t.seek(t.edit.start)
        self.work("Playing" if play else "", media.preview, t.source, t.edit, t.position, play, audio)

    def receive(self, job, event, *args):
        if job is not self.job or self.session.closed or job.stopped.is_set():
            return False
        t, s = self.timeline, self.session
        if event == "image":
            w, h, raw, at = args
            self.frame = cairo.ImageSurface.create_for_data(bytearray(raw), cairo.FORMAT_RGB24, w, h)
            t.seek(min(t.edit.end, at))
        elif event == "progress":
            self.progress = args[0]
            s.status = f"Saving  {self.progress}%"
        elif event == "searching":
            s.status = f"Searching  {args[0]}%"
        elif event == "found":
            self.matches, _, self.scene_index = args
            self.index_range = t.source.fingerprint, t.edit.start, t.edit.end
            self.direction = "match"
        elif event == "saved":
            self.last_file = args[0]
            self.saved_edit = t.edit
            s.note(f"Saved {self.last_file}", 7)
        elif event == "scenes":
            self.scenes = args[0]
            self.scan_range = t.edit.start, t.edit.end
        elif event in {"finished", "error"}:
            self.playing = False
            self.job = None
            self.progress = None
            s.status = ""
            if event == "error":
                self.direction = None
                s.note(args[0], 6)
            elif self.direction:
                direction, self.direction = self.direction, None
                if direction == "match":
                    self.go_to_match("first")
                else:
                    self.go_to_scene(direction)
        s.refresh()
        return False

    def go_to_scene(self, direction):
        t, s = self.timeline, self.session
        if direction not in {"next", "previous"}:
            s.note(f"{len(self.scenes)} scene changes found.", 2)
            return
        sign = 1 if direction == "next" else -1
        hits = (at for at in self.scenes[::sign] if sign*(at-t.position) > .06)
        at = next(hits, None)
        if at is None:
            s.note("No further scene change in that direction.", 2)
            return
        t.seek(at)
        self.preview()

    def clear_matches(self):
        self.matches = ()
        self.match_number = 0
        self.scene_index = self.index_range = None

    def go_to_match(self, direction):
        t, s = self.timeline, self.session
        if direction == "clear":
            self.clear_matches()
            s.note("Cleared matches and the in-memory index.", 2)
            return
        if not self.matches:
            s.note("Try “Find a scene with a yellow bus” first.", 3)
            return
        delta = -1 if direction == "previous" else 1
        k = 0 if direction == "first" else self.match_number + delta
        if not 0 <= k < len(self.matches):
            s.note("No further match in that direction.", 2)
            return
        self.match_number = k
        t.seek(self.matches[k])
        self.preview()
        s.note(f"Closest shots  ·  {k+1} of {len(self.matches)}  ·  {timecode(t.position)}", 4)

    def submit(self, raw, source):
        s, t = self.session, self.timeline
        cmd = edit_command(raw, t)
        if cmd is None:
            if strip_intro(raw).casefold().rstrip(".!?") in {"hear me", "are you listening"}:
                s.note("Yes, I can hear you.", 2)
            else:
                s.note("Try “Seek to 00:04”, “Cut here”, “Saturation 120” or “Export as Draft”.", 5)
            return
        op, value = cmd
        s.cancel()
        s.note("")
        s.editor = False
        if op == "export":
            directory = Path(s.config.export_dir).expanduser().resolve()
            dest = directory/value
            if os.path.lexists(dest):
                raise Problem("That file exists. Choose another name.")
            t.source.verify()
            e = t.edit
            message = (f"Export a new video?  {timecode(e.start)} – {timecode(e.end)}\n"
                       f"{e.summary}\n{dest}")
            if e.cut is not None:
                message += "\nBoth sides of the marker are included. To trim, cancel and choose a side first."
            self.review(message, ("export", dest))
        elif op in {"cut", "trim", "before", "after", "reset"} and source in {"speech", "lips"}:
            if op == "cut":
                if not t.edit.start < value < t.edit.end:
                    raise Problem("Choose a cut inside the selected clip.")
                t.seek(value)
                self.preview()
                question = f"Mark a cut at {timecode(value)}?"
            elif op == "trim":
                question = f"Keep {timecode(value[0])} – {timecode(value[1])}?"
            elif op == "reset":
                question = "Discard the current video edits?"
            else:
                if t.edit.cut is None:
                    raise Problem("Mark a cut first.")
                question = f"Keep the part {op} {timecode(t.edit.cut)}?"
            self.review(question+"\nYou can undo this edit. The source stays unchanged.", cmd)
        else:
            self.perform(op, value)
        s.refresh()

    def review(self, message, command):
        self.pending = command
        self.session.review = message
        def expire():
            self.expiry = None
            self.respond(False)
            return False
        self.expiry = GLib.timeout_add(45_000, expire)

    def is_cut_followup(self, text, at):
        """Allow only a *second reviewed proposal* from a phrase already
        being decoded as its cut was confirmed. Never treat audio as consent.
        """
        if not self.cut_followup or self.pending:
            return False
        previous, confirmed = self.cut_followup
        self.cut_followup = None
        if not (previous < at <= confirmed == self.session._speech_cutoff
                and time.monotonic()-at <= 12 and self.timeline.edit.cut is not None):
            return False
        try:
            return edit_command(voice_text(text, self.session.config.wake), self.timeline) in (
                ("before", None), ("after", None))
        except Problem:
            return False

    def respond(self, yes, previous=None):
        cmd = self.pending
        self.cancel()
        if not yes:
            self.session.note("Skipped.", 1.5)
            return
        try:
            self.perform(*cmd)
            if previous is not None and cmd[0] == "cut":
                self.cut_followup = (previous, self.session._speech_cutoff)
        except (OSError, Problem) as exc:
            self.session.note(str(exc), 5)
        self.session.refresh()

    def perform(self, op, value):
        t, s = self.timeline, self.session
        if op == "export":
            t.source.verify()
            self.progress = 0
            self.work("Saving  0%", media.export, t.source, t.edit, value)
            return
        if op in ("play", "silent"):
            # Avoid sending loudspeaker playback back into the command stream.
            if op == "play" and s.voice and t.source.audio:
                s.note("Playing muted while the microphone is on.", 2)
            self.preview(True, audio=op == "play" and not s.voice)
            return
        if op == "pause":
            return
        if op == "search":
            self.matches = ()
            self.match_number = 0
            if self.index_range != (t.source.fingerprint, t.edit.start, t.edit.end):
                self.clear_matches()
            self.work("Searching", media.search, t.source, t.edit, value, self.scene_index)
            return
        if op == "match":
            self.go_to_match(value)
            return
        if op == "scenes":
            if self.scan_range == (t.edit.start, t.edit.end):
                self.go_to_scene(value)
            else:
                self.direction = value
                self.work("Scanning", media.detect, t.source, t.edit)
            return
        if op == "open_export":
            if not self.last_file:
                raise Problem("Export a video first.")
            if self.unsaved:
                raise Problem("Export the latest edits before leaving this sequence.")
            self.timeline = Timeline(probe(self.last_file))
            self.saved_edit = self.timeline.edit
            self.host.window.set_title("ParaGlide · "+self.last_file.name)
            self.scenes, self.scan_range = (), None
            self.clear_matches()
        elif op == "seek":
            t.seek(value)
        else:
            t.change(op, value)
            if self.index_range != (t.source.fingerprint, t.edit.start, t.edit.end):
                self.clear_matches()
            if self.scan_range != (t.edit.start, t.edit.end):
                self.scenes, self.scan_range = (), None
            if op == "cut":
                s.note("Cut marked. Choose “Keep before” or “Keep after”.", 3)
            elif op in {"before", "after", "trim"}:
                s.note(f"Selected {timecode(t.edit.start)} – {timecode(t.edit.end)}", 2.5)
        self.preview()

    def pointer(self, _canvas, event):
        if self.session.closed or self.session.review or self.session.lips or self.progress is not None:
            return True
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return True
        w, h = self.host.w, self.host.h
        if h-78 <= event.y <= h-38 and 68 <= event.x <= w-25:
            t = self.timeline
            pos = t.source.duration * (event.x-68)/(w-93)
            self.session.cancel()
            t.seek(max(t.edit.start, min(t.edit.end, pos)))
            self.preview()
        elif h-88 <= event.y <= h-22 and 10 <= event.x <= 59:
            self.submit("pause" if self.playing else "play", "text")
        return True

    def key(self, event, down):
        if self.session.editor or self.session.review or not down:
            return False
        if event.keyval == Gdk.KEY_space:
            self.submit("pause" if self.playing else "play", "text")
            return True
        if self.matches and event.keyval in (Gdk.KEY_bracketleft, Gdk.KEY_bracketright):
            self.submit("Previous match" if event.keyval == Gdk.KEY_bracketleft else "Next match", "text")
            return True
        return False

    def paint(self, cr, w, h):
        t, e = self.timeline, self.timeline.edit
        video_h = h-105
        p.color(cr, "#0B171B")
        cr.paint()
        if self.frame:
            fw, fh = self.frame.get_width(), self.frame.get_height()
            scale = min(w/fw, video_h/fh)
            cr.save()
            cr.translate((w-fw*scale)/2, (video_h-fh*scale)/2)
            cr.scale(scale, scale)
            cr.set_source_surface(self.frame)
            cr.paint()
            cr.restore()
        else:
            p.write(cr, "Opening clip…", w/2, video_h/2, 15, p.ICE)
        p.surface(cr, 0, video_h, w, 105, 0, p.INK, shadow=False)
        y = h-57
        if self.playing:
            for x in (27, 36):
                p.line(cr, x, y-8, x, y+8, p.ICE, 4)
        else:
            cr.move_to(26, y-10)
            cr.line_to(42, y)
            cr.line_to(26, y+10)
            cr.close_path()
            p.color(cr, p.ICE)
            cr.fill()
        def x_at(value):
            return 68+(w-93)*value/t.source.duration
        p.write(cr, timecode(t.position), 68, y-26, 14, p.PAPER, center=False, weight=600)
        p.write(cr, timecode(t.source.duration), w-75, y-26, 13, p.ICE)
        p.line(cr, 68, y, w-25, y, "#335560", 8)
        p.line(cr, x_at(e.start), y, x_at(e.end), y, p.ICE, 8)
        for at in self.scenes:
            if e.start < at < e.end:
                p.line(cr, x_at(at), y-4, x_at(at), y+4, "#427F90", 2)
        for at in self.matches:
            p.dot(cr, x_at(at), y, 3.5, "#087FBB")
        if e.cut is not None:
            x = x_at(e.cut)
            p.line(cr, x, y-10, x, y+10, p.ROSE, 3)
        p.dot(cr, x_at(t.position), y, 7, p.SKY)
        p.write(cr, e.summary, 68, h-24, 13, p.PAPER, center=False, width=w-100)
        if e.cut is not None:
            p.write(cr, "Cut  "+timecode(e.cut), w/2, y-26, 13, p.ROSE, weight=600)
