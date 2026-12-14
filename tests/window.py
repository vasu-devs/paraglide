"""An actual GTK window with no external side effects, only for integration tests."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

GLib.set_application_name("Field test")
window = Gtk.Window(title="Draft editor")
window.set_default_size(540, 330)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
window.add(box)
fields = {}
for name in ("Recipient", "Subject", "Message", "Password", "Tag", "Tag"):
    entry = Gtk.Entry()
    entry.set_placeholder_text(name)
    entry.get_accessible().set_name(name)
    if name == "Password":
        entry.set_visibility(False)
        entry.set_text("never-copy-this")
    box.add(entry)
    fields[name] = entry

row = Gtk.Box(spacing=8)
box.add(row)
switch = Gtk.CheckButton(label="Priority")
row.add(switch)
slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
slider.get_accessible().set_name("Zoom")
row.pack_start(slider, True, True, 0)
result = Gtk.Label(label="Draft")
result.get_accessible().set_name("Status")
box.add(result)
sends = 0


def change_status(button):
    global sends
    if button.get_label() == "Send":
        sends += 1
        result.set_text(f"Local test {sends}")
    else:
        result.set_text(button.get_label())
        print("direction", button.get_label().lower(), flush=True)


for label in ("Left", "Down", "Up", "Right", "Send"):
    b = Gtk.Button(label=label)
    b.connect("clicked", change_status)
    row.add(b)
window.connect("destroy", Gtk.main_quit)
window.show_all()
print("mapped", flush=True)
Gtk.main()
