"""Native GTK 3 overlay. A tightly shaped input region leaves apps usable."""
from __future__ import annotations

import os
import time

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from . import paint as p
from . import lip_ui
from .session import Session

CSS = b"""
#pg-window, #pg-window * {
  background-color: transparent;
  background-image: none;
  border: none;
  box-shadow: none;
  text-shadow: none;
  min-width: 0;
  min-height: 0;
  padding: 0;
  margin: 0;
  outline: none;
  font-family: Inter, Cantarell, sans-serif;
}
#pg-window entry {
  font-size: 16px;
  font-weight: 500;
  color: #eef5f6;
  caret-color: #c5e6eb;
}
#pg-window entry selection { color: #10242b; background-color: #c5e6eb; }
#pg-window entry placeholder { color: #b6cace; }
#pg-window headerbar, #pg-window headerbar * {
  background-color: #10242b;
  color: #c5e6eb;
}
#pg-window button { border-radius: 20px; }
#pg-window button:hover { background-color: rgba(112, 179, 194, 0.15); }
#pg-window button:focus, #pg-window entry:focus {
  box-shadow: inset 0 -1px rgba(197,230,235,0.7);
}
"""


def current_monitor(display, index):
    if index is not None:
        if 0 <= index < display.get_n_monitors():
            return display.get_monitor(index)
        raise ValueError("Monitor number out of range.")
    if os.getenv("HYPRLAND_INSTANCE_SIGNATURE") and os.getenv("WAYLAND_DISPLAY"):
        from .desktop import hypr_window
        wm = hypr_window()
        if "at" in wm:
            return display.get_monitor_at_point(*wm["at"])
    return display.get_primary_monitor() or display.get_monitor(0)


def draw_mic(cr, x, y, on):
    col = p.INK if on else p.ICE
    if on:
        p.dot(cr, x, y, 18, p.ICE)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    p.box(cr, x-3.3, y-9, 6.6, 12, 3.3)
    p.color(cr, col)
    cr.set_line_width(1.65)
    cr.stroke()
    cr.arc(x, y, 6.8, 0, p.pi)
    cr.stroke()
    p.line(cr, x, y+7, x, y+10, col, 1.7)


class Overlay:
    def __init__(self, app, config):
        self.config = config
        self.app = app
        self.session = Session(config, self.refresh, self.close)
        self.session.open_lips = self.open_lips
        self.viewer = None
        try:
            if config.local:
                from .local import ModelHost
                self.session.model_host = ModelHost(config.model, config.model_device or "auto")
                config.port = self.session.model_host.port
            if config.control:
                from .desk import DesktopSession
                self.session.desk = DesktopSession(config.control, config.size)
            self._build(app, config)
        except BaseException:
            if self.session.model_host:
                self.session.model_host.close()
            if self.session.desk:
                self.session.desk.close()
            if hasattr(self, "window"):
                self.window.destroy()
            raise

    def _build(self, app, config):
        scoring = config.action == "referee"
        source = None
        if config.video:
            from .film import probe
            source = probe(config.video)
        if config.web:
            from .web import WebWindow
            self.session.web = WebWindow(app, config.web, self.session.stop)
        self.window = Gtk.ApplicationWindow(application=app) if app else Gtk.Window()
        self.window.set_name("pg-window")
        private = bool(self.session.desk or config.video or scoring)
        title = "ParaGlide · Private desktop" if self.session.desk else "ParaGlide"
        if scoring:
            title = "ParaGlide · Rock, paper, scissors"
        elif config.video:
            title = "ParaGlide · "+source.path.name
        self.window.set_title(title)
        self.window.set_decorated(private)
        self.window.set_resizable(False)
        self.window.set_skip_taskbar_hint(not private)
        self.window.set_skip_pager_hint(not private)
        self.window.set_focus_on_map(False)
        self.window.set_app_paintable(True)
        self.window.set_keep_above(not private)
        self.window.connect("key-press-event", self.on_key)
        self.window.connect("delete-event", self.on_delete)
        self.window.connect("draw", self.clear)
        self.window.connect("realize", lambda *_: self.refresh())
        screen = self.window.get_screen()
        display = self.window.get_display()
        self.monitor = current_monitor(display, config.monitor)
        self.layer = None
        self.compact = False
        self.zones = {}
        self.review_blocked = False
        self._layout = None
        self._timer = 0
        self._tick_second = None
        self._keyboard = None
        visual = screen.get_rgba_visual()
        if visual:
            self.window.set_visual(visual)
        backend = type(display).__name__.lower()
        if config.compact or private:
            self.compact = True
        elif "wayland" in backend:
            try:
                gi.require_version("GtkLayerShell", "0.1")
                from gi.repository import GtkLayerShell as layer
                if layer.is_supported() and layer.get_protocol_version() >= 4:
                    self.layer = layer
                    layer.init_for_window(self.window)
                    layer.set_namespace(self.window, "paraglide")
                    layer.set_monitor(self.window, self.monitor)
                    layer.set_layer(self.window, layer.Layer.OVERLAY)
                    layer.set_exclusive_zone(self.window, -1)
                    for edge in (layer.Edge.TOP, layer.Edge.BOTTOM, layer.Edge.LEFT, layer.Edge.RIGHT):
                        layer.set_anchor(self.window, edge, True)
            except (ImportError, ValueError, AttributeError):
                pass
            if not self.layer:
                self.compact = True
        elif "x11" in backend:
            self.compact = not (visual and screen.is_composited())
            self.window.set_type_hint(Gdk.WindowTypeHint.UTILITY if self.compact else Gdk.WindowTypeHint.NOTIFICATION)
        elif "broadway" not in backend:
            self.compact = True
        css = Gtk.CssProvider()
        css.load_from_data(CSS + lip_ui.CSS)
        Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 5)
        self.fixed = Gtk.Fixed()
        self.window.add(self.fixed)
        self.canvas = Gtk.DrawingArea()
        self.canvas.connect("draw", self.draw)
        if scoring:
            from .referee import Referee
            self.viewer = self.session.video = Referee(self, source, config.camera, config.court)
        elif config.video:
            from .video import VideoViewer
            self.viewer = self.session.video = VideoViewer(self, source)
        elif self.session.desk:
            from .viewer import Viewer
            self.viewer = Viewer(self)
        self.fixed.put(self.canvas, 0, 0)
        self.widgets = {}
        self.lip_draft = False
        self.entry = Gtk.Entry()
        hint = "Seek, trim or adjust the video" if config.video else "What should I do?"
        self.entry.set_placeholder_text("Name a player or correct a round" if scoring else hint)
        self.entry.set_max_length(4000)
        self.entry.set_has_frame(False)
        self.entry.get_accessible().set_name("Instruction")
        self.entry.connect("activate", self.on_entry)
        self.entry.connect("changed", self.changed)
        self.widgets["entry"] = self.entry
        self.fixed.put(self.entry, 0, 0)
        self.silent = lip_ui.LipPanel(self)
        for key, label, func in (
            ("canopy", "Toggle microphone", self.toggle_voice),
            ("talk", "Talk without a wake phrase until 30 seconds of silence", self.session.talk),
            ("compose", "Type a task", self.toggle_editor),
            ("stop", "End session", self.session.stop),
            ("mic", "Toggle microphone", self.toggle_voice),
            ("lips", "Read lips (Ctrl+L)", self.open_lips),
            ("submit", "Run instruction", self.on_entry),
            ("deny", "Cancel action", lambda: self.session.respond(False)),
            ("allow", "Allow once", lambda: self.session.respond(True)),
            *self.silent.buttons,
            *getattr(self.viewer, "buttons", ()),
        ):
            button = Gtk.Button()
            button.get_accessible().set_name(label)
            button.set_tooltip_text(label)
            button.set_focus_on_click(False)
            button.set_can_focus(True)
            button.connect("clicked", lambda _btn, action=func: action())
            self.widgets[key] = button
            self.fixed.put(button, 0, 0)
        self.monitor.connect("notify::geometry", lambda *_: self.resize())
        self.resize()
        if self.session.web:
            self.session.web.open()
        self.window.show_all()
        self.refresh(force=True)
        if self.session.video:
            self.session.video.preview()
        self._timer = GLib.timeout_add(40 if self.session.desk else 200, self.tick)

    def resize(self):
        geo = self.monitor.get_geometry()
        # A disconnected GTK Broadway display has no monitor size until a
        # client connects. Use its default logical screen for off-screen runs.
        w, h = geo.width or 1024, geo.height or 768
        self.session.screen = [geo.x, geo.y, w, h]
        if self.session.video:
            w, h = min(1080, w-48), min(780, h-90)
            self.session.screen = [0, 0, w, h-self.viewer.header]
        elif self.viewer:
            d = self.session.desk
            self.session.screen = [0, 0, d.width, d.height]
            scale = max(.1, min(1., (w-48)/d.width, (h-92-self.viewer.header)/d.height))
            w, h = round(d.width*scale), round(d.height*scale)+self.viewer.header
        elif self.compact:
            w, h = min(560, w), min(510, h)
        self.w, self.h = w, h
        self.canvas.set_size_request(w, h)
        self.window.resize(w, h)
        if not self.layer and not self.viewer:
            self.window.move(geo.x+(self.session.screen[2]-w)//2, geo.y)
        self.refresh(force=True)

    def clear(self, widget, cr):
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        if self.compact:
            p.color(cr, "#365660", .99)
        else:
            cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.restore()
        return False

    def close(self):
        if self.session.model_host:
            self.session.model_host.close()
        if self.session.desk:
            self.session.desk.close()
        if self.session.web:
            self.session.web.close()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self.window.destroy()
        if self.app:
            self.app.quit()

    def on_delete(self, *_):
        self.session.stop()
        return True

    def on_key(self, _widget, event):
        if self.session.lips:
            if event.keyval == Gdk.KEY_Escape:
                self.silent.close()
                return True
            return False
        if self.viewer and self.viewer.key(event, True):
            return True
        if event.keyval == Gdk.KEY_Escape:
            self.session.escape()
            return True
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            if event.keyval == Gdk.KEY_Return and self.session.review and not self.review_blocked:
                self.session.respond(True)
                return True
            if event.keyval in (Gdk.KEY_m, Gdk.KEY_M) and event.state & Gdk.ModifierType.SHIFT_MASK:
                self.session.enable_wake()
                return True
            if event.keyval == Gdk.KEY_m:
                self.toggle_voice()
                return True
            if event.keyval == Gdk.KEY_l and not self.session.review:
                self.open_lips()
                return True
        return False

    def changed(self, *_):
        if not self.entry.get_text():
            self.lip_draft = False
        self.canvas.queue_draw()

    def open_lips(self):
        self.silent.open()

    def on_entry(self, *_):
        text = self.entry.get_text()
        if text.strip() and not self.session.lips:
            source = "lips" if self.lip_draft else "text"
            self.entry.set_text("")
            self.session.submit(text, source=source)

    def toggle_voice(self):
        if self.session.voice:
            self.session.mute()
        else:
            self.session.enable_voice()
        self.refresh()

    def toggle_editor(self):
        if self.session.review:
            self.session.respond(False)
        self.session.editor = not self.session.editor
        self.refresh()

    def tick(self):
        s = self.session
        if s.closed:
            return False
        if s.lips:
            s.lips.tick()
        if self.viewer:
            return self.viewer.tick()
        second = int(time.time())
        if s.scene.state.clock and self._tick_second != second:
            self.canvas.queue_draw()
            self._tick_second = second
        return True

    def measure_review(self):
        cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        self.review_width = min(self.w-28, 510)
        value = self.session.review
        self.review_text = p.layout(cr, value, 16, width=self.review_width-44, lines=0, center=False)
        self.review_height = self.review_text.get_pixel_size()[1] + 96
        self.review_blocked = self.review_height > self.h-150
        if self.review_blocked:
            self.review_text = p.layout(cr, "This change is too long to review here. Split it into smaller steps.",
                                        16, width=self.review_width-44, lines=3, center=False)
            self.review_height = self.review_text.get_pixel_size()[1]+96
        self.review_y = 128
        if self.viewer:
            self.review_y = self.viewer.header + 14
            if self.session.aim and self.session.aim.box[1] < .5:
                self.review_y = max(self.review_y, self.h-self.review_height-16)

    def refresh(self, force=False):
        s = self.session
        if s.closed or not hasattr(self, "canvas"):
            return
        self.canvas.queue_draw()
        talk = (not self.viewer and not s.editor and not s.awake and not s.conversing
                and not s.status and not s.scene.state.mapping and not s.talk_problem())
        key = (self.w, self.h, s.editor, s.review, s.caption(), self.compact, s.keyboard, s.lips,
               bool(s.voice), s.input_muted, talk)
        if key == self._layout and not force:
            return
        self._layout = key
        mic_label = "Mute microphone" if s.voice else "Turn on microphone"
        if s.input_muted:
            mic_label = "Stop waiting for an unmuted microphone"
        elif s.config.standby:
            phrase = s.config.phrase or "Hey Glide"
            mic_label += " · " + (s.caption() if s.voice else f"Listen for “{phrase}”")
            if s.voice and s.config.phrase:
                mic_label += f" · {phrase}"
        else:
            mic_label += " · Ctrl+Shift+M to listen for “Hey Glide”"
        for name in ("canopy", "mic"):
            self.widgets[name].set_tooltip_text(mic_label)
            self.widgets[name].get_accessible().set_name(mic_label)
        x = self.w//2
        self.zones = {}
        self.zones["canopy"] = (x-31, 11, 62, 58)
        self.zones["compose"] = (x-56, 69, 79, 36)
        self.zones["stop"] = (x+23, 69, 36, 36)
        if talk:
            # Keep the existing typing, mute and stop targets in place.
            self.zones["talk"] = (x-128, 69, 64, 35)
        self.review_blocked = False
        self.bar = min(self.w-28, 454)
        left = x - self.bar//2
        if self.viewer:
            self.zones = self.viewer.layout(x)
        if s.lips:
            self.zones = {"stop": self.zones["stop"], **s.lips.layout()}
        elif s.review:
            self.measure_review()
            bottom = self.review_y + self.review_height - 54
            self.zones["deny"] = (x-123 if not self.review_blocked else x-54, bottom, 108, 38)
            if not self.review_blocked:
                self.zones["allow"] = (x-5, bottom, 128, 38)
        elif s.editor and not self.viewer:
            self.zones["mic"] = (left+9, 131, 40, 40)
            self.zones["entry"] = (left+56, 130, self.bar-116, 42)
            self.zones["submit"] = (left+self.bar-49, 131, 40, 40)
        if "entry" in self.zones:
            bx, by, bw, bh = self.zones["entry"]
            self.zones["lips"] = (bx-6, by+1, 40, 40)
            self.zones["entry"] = (bx+42, by, bw-42, bh)
        region = cairo.Region()
        if s.lips:
            region.union(cairo.RectangleInt(*s.lips.bounds))
        for key, widget in self.widgets.items():
            if key in self.zones:
                bx, by, bw, bh = self.zones[key]
                widget.set_size_request(bw, bh)
                self.fixed.move(widget, bx, by)
                widget.show()
                region.union(cairo.RectangleInt(bx, by, bw, bh))
            else:
                widget.hide()
        self.region = region
        if self.window.get_realized() and not self.compact:
            self.window.input_shape_combine_region(region)
        keyboard = s.keyboard or bool(self.viewer)
        if self._keyboard != keyboard:
            self._keyboard = keyboard
            self.window.set_accept_focus(keyboard)
            if self.layer:
                mode = self.layer.KeyboardMode.ON_DEMAND if keyboard else self.layer.KeyboardMode.NONE
                self.layer.set_keyboard_mode(self.window, mode)

    def draw(self, _widget, cr):
        s, w, h = self.session, self.w, self.h
        x = w/2
        top = 201 if s.editor else 133
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        if self.viewer:
            self.viewer.draw(cr)
            self.draw_input(cr)
            return True
        if not s.review and not s.notice and not s.lips:
            header = (self.bar/2, 179) if s.editor else (128 if "talk" in self.zones else 58, 104)
            p.paint_scene(cr, s.scene.state, w, h, top, header=header)
            if s.aim:
                p.paint_mark(cr, s.aim, w, h, header)
        p.canopy(cr, x, 42, 66+4*s.level, s.level)
        if s.config.standby and s.voice:
            cr.save()
            cr.translate(x+21, 54)
            cr.scale(.62, .62)
            p.dot(cr, 0, 0, 18, p.INK)
            draw_mic(cr, 0, 0, False)
            if s.input_muted:
                p.line(cr, -9, -9, 9, 9, p.INK, 5)
                p.line(cr, -9, -9, 9, 9, p.PAPER, 2.2)
            cr.restore()
        if "talk" in self.zones:
            tx, ty, tw, th = self.zones["talk"]
            p.surface(cr, tx, ty, tw, th, th/2, p.ICE, .97)
            mid = ty+th/2
            for i, height in enumerate((2, 5, 8, 4, 2)):
                bx = tx+11+i*3
                p.line(cr, bx, mid-height, bx, mid+height, p.INK, 1.6)
            p.write(cr, "Talk", tx+42, mid, 12, p.INK, weight=600)
        p.surface(cr, x-58, 69, 116, 35, 18, "#E7F3F5", .91)
        p.write(cr, s.caption(), x-14, 86.5, 12, p.INK, width=78, weight=600)
        p.dot(cr, x+40, 86.5, 10.3, p.INK)
        p.box(cr, x+36, 82.5, 8, 8, 1.8)
        p.color(cr, p.PAPER)
        cr.fill()
        if s.lips:
            self.draw_input(cr)
            return True
        if s.review:
            self.draw_review(cr)
        elif s.editor:
            p.surface(cr, x-self.bar/2, 123, self.bar, 56, 28, p.INK, .97)
            draw_mic(cr, x-self.bar/2+29, 151, bool(s.voice and not s.input_muted))
            bx = x+self.bar/2-29
            p.dot(cr, bx, 151, 18, p.ICE if self.entry.get_text().strip() else "#365660")
            col = p.INK if self.entry.get_text().strip() else p.ICE
            p.line(cr, bx, 158, bx, 144, col, 2)
            p.line(cr, bx, 144, bx-6, 150, col, 2)
            p.line(cr, bx, 144, bx+6, 150, col, 2)
            self.draw_input(cr)
        if s.notice and not s.review:
            p.bubble(cr, s.notice, x, top, min(w-24, 540), p.PAPER, p.INK, .92)
        return True

    def draw_input(self, cr):
        if self.session.lips:
            self.silent.draw(cr)
        elif "lips" in self.zones:
            x, y, w, h = self.zones["lips"]
            lip_ui.mouth(cr, x+w/2, y+h/2)

    def draw_review(self, cr):
        x, w, h = self.w//2, self.review_width, self.review_height
        p.surface(cr, x-w/2, self.review_y, w, h, 22, p.INK, .99)
        p.color(cr, p.PAPER)
        cr.move_to(x-w/2+22, self.review_y+20)
        p.PangoCairo.show_layout(cr, self.review_text)
        cr.new_path()
        for key, label, bg, fg in (("deny", "Cancel", "#365660", p.PAPER),
                                    ("allow", "Allow once", p.ICE, p.INK)):
            if key in self.zones:
                bx, by, bw, bh = self.zones[key]
                p.surface(cr, bx, by, bw, bh, 19, bg, shadow=False)
                p.write(cr, label, bx+bw/2, by+bh/2, 14, fg, weight=600)
