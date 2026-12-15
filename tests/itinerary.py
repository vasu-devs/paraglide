"""A test-only travel window. The destination does not exist in the UI until revealed."""
import sys
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

window = Gtk.Window(title="Trip Desk")
window.set_default_size(480, 250)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22, margin=20)
window.add(box)
box.add(Gtk.Label(label="Rail journey"))
button = Gtk.Button(label="Show itinerary")
box.add(button)
details = Gtk.Label(label="Itinerary hidden")
details.get_accessible().set_name("Details")
box.add(details)


def show_details():
    details.set_text(f"Train from Geneva to {sys.argv[1]}. Departs at 17:30. Arrival at 20:45.")
    print("Visible", details.get_text(), flush=True)
    return False


def reveal(control):
    print("Requested itinerary", flush=True)
    control.hide()
    details.set_text("Loading itinerary…")
    GLib.timeout_add(580, show_details)


button.connect("clicked", reveal)
window.connect("destroy", Gtk.main_quit)
window.show_all()
print("mapped", flush=True)
Gtk.main()
