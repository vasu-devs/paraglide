"""Guest for tests/control.py. Only records events GTK actually delivers."""
import json
import os
from pathlib import Path
import sys

assert os.environ.get("GDK_BACKEND") == "x11"
assert not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-display-")
assert Path.home().parent.name == "desktops"
assert Path(sys.argv[1]).parent.name.startswith("paraglide-test-")

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

path = Path(sys.argv[1])


def record(*values):
    with path.open("a") as file:
        print(json.dumps(values), file=file)
    return False


win = Gtk.Window(title="Drawing board")
win.set_decorated(False)
win.set_default_size(1024, 640)
win.fullscreen()
win.connect("destroy", Gtk.main_quit)
fixed = Gtk.Fixed()
win.add(fixed)

canvas = Gtk.DrawingArea()
canvas.set_size_request(1024, 640)
canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                  Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK)

lines = []
heading = "Drawing board"


def draw(widget, cr):
    cr.set_source_rgb(.91, .95, .94)
    cr.paint()
    cr.set_source_rgb(.70, .79, .81)
    for x in range(16, 1024, 20):
        for y in range(140, 640, 20):
            cr.rectangle(x, y, 2, 2)
    cr.fill()
    cr.set_source_rgb(.07, .17, .21)
    cr.set_font_size(17)
    cr.move_to(56, 34)
    cr.show_text("Subject")
    cr.set_font_size(28)
    cr.move_to(420, 82)
    cr.show_text(heading)
    cr.set_line_width(6)
    cr.set_line_cap(1)
    cr.set_source_rgb(.02, .51, .72)
    for points in lines:
        cr.move_to(*points[0])
        for point in points[1:]:
            cr.line_to(*point)
        cr.stroke()
    return True


def press(widget, event):
    if event.type == Gdk.EventType.BUTTON_PRESS:
        lines.append([(event.x, event.y)])
        return record("press", event.button, int(event.x), int(event.y))
    if event.type == Gdk.EventType._2BUTTON_PRESS:
        return record("double", event.button)
    return False


def motion(widget, event):
    if event.state & Gdk.ModifierType.BUTTON1_MASK and lines:
        lines[-1].append((event.x, event.y))
        widget.queue_draw()
        record("motion", int(event.x), int(event.y))
    return False


def key(widget, event):
    if event.state & Gdk.ModifierType.CONTROL_MASK and event.keyval == Gdk.KEY_s:
        record("save")
        return True
    if event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Down, Gdk.KEY_Up):
        record("key", Gdk.keyval_name(event.keyval))
        return True
    return False


canvas.connect("draw", draw)
canvas.connect("motion-notify-event", motion)
canvas.connect("button-press-event", press)
canvas.connect("button-release-event", lambda _, e: record("release", e.button, int(e.x), int(e.y)))
canvas.connect("scroll-event", lambda _, e: record("wheel", int(e.direction)))
win.connect("key-press-event", key)
fixed.put(canvas, 0, 0)
entry = Gtk.Entry()
entry.set_size_request(324, 44)
entry.get_accessible().set_name("Subject")
entry.connect("changed", lambda field: record("text", field.get_text()))
fixed.put(entry, 56, 52)
win.show_all()


def change():
    global heading
    if path.with_suffix(".rename").exists() and heading == "Drawing board":
        heading = "Sketch pad"
        canvas.queue_draw()
        record("renamed")
    if path.with_suffix(".change").exists():
        win.set_title("Replaced document")
        record("changed")
        return False
    return True


GLib.timeout_add(50, change)
GLib.timeout_add(550, lambda: record("mapped", *win.get_size()))
Gtk.main()
