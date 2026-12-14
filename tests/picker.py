"""Select a known test-only .desktop entry inside the isolated GTK picker."""
import os
from pathlib import Path
import time

from paraglide.chooser import create, choose, GLib, Gtk
try:
    import gi
    gi.require_version("GioUnix", "2.0")
    from gi.repository import GioUnix as Gio
except (ValueError, ImportError):
    from gi.repository import Gio


def choose_test_app(config, target):
    assert os.environ.get("GDK_BACKEND") == "broadway"
    assert Path.home().name.startswith("paraglide-test-")
    assert target.parent == Path.home()/"applications"
    picker = create(config.action)

    def lists(widget):
        if isinstance(widget, Gtk.TreeView):
            yield widget
        elif isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from lists(child)

    def pick():
        for view in lists(picker.get_widget()):
            for row in view.get_model():
                if any(isinstance(cell, Gio.DesktopAppInfo) and cell.get_id() == target.name for cell in row):
                    view.get_selection().select_path(row.path)
                    if picker.get_app_info() and picker.get_app_info().get_id() == target.name:
                        picker.response(Gtk.ResponseType.OK)
                        return False
        if time.monotonic() > deadline:
            picker.response(Gtk.ResponseType.CANCEL)
            return False
        return True

    deadline = time.monotonic()+5
    GLib.timeout_add(100, pick)
    if not choose(picker, config):
        raise AssertionError("The picker didn't list and return the test entry.")
