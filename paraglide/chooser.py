"""Native, user-invoked application and video pickers."""
from __future__ import annotations

import os
from pathlib import Path
import shutil

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from .intent import Problem


def application_argv(info):
    """Resolve a selected desktop entry to a direct argv without a shell."""
    if not info or not info.get_commandline():
        raise Problem("Choose an installed desktop application.")
    # Some GLib versions expose this as an unbound GioUnix function.
    # Passing the instance explicitly works with both introspection layouts.
    if hasattr(type(info), "get_boolean") and type(info).get_boolean(info, "Terminal"):
        raise Problem("Choose a graphical application.")
    try:
        _, argv = GLib.shell_parse_argv(info.get_commandline())
    except GLib.Error:
        raise Problem("Can't read this launcher. Supply the program directly after control --.") from None
    arguments = []
    for token in argv:
        if token in ("%f", "%F", "%U", "%u", "%i", "%k", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        if token == "%c":
            arguments.append(info.get_name())
        elif "%" in token.replace("%%", ""):
            raise Problem("This launcher expects a file. Use control -- APP and an absolute path.")
        else:
            arguments.append(token.replace("%%", "%"))
    if not arguments or not shutil.which(arguments[0]):
        raise Problem("The selected program isn't available.")
    program = Path(arguments[0]).name
    if program in {"env", "sh", "bash", "dash", "zsh", "fish", "flatpak", "snap", "pkexec", "sudo"}:
        raise Problem("This launcher uses a wrapper. Select a native app or pass its command to control --.")
    if program == "mousepad" and "--disable-server" not in arguments:
        arguments.append("--disable-server")
    if program in ("gedit", "gnome-text-editor") and "--standalone" not in arguments:
        arguments.append("--standalone")
    return arguments


def create(action):
    if action == "control":
        # There is no file to open. Even with show_all, a content type
        # silently excludes apps whose launchers don't accept files or URIs.
        dialog = Gtk.AppChooserDialog(modal=True)
        dialog.set_title("ParaGlide · Control an app")
        dialog.set_heading("Choose a trusted app for the private desktop")
        widget = dialog.get_widget()
        widget.set_show_all(True)
        widget.set_show_other(True)
        widget.set_show_recommended(False)
    else:
        title = {"referee": "Score a recording", "lips": "Read lips from a local clip"}.get(action, "Edit a local video")
        dialog = Gtk.FileChooserDialog(title="ParaGlide · "+title,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Open", Gtk.ResponseType.OK)
        dialog.set_local_only(True)
        dialog.set_select_multiple(False)
        movie = Gtk.FileFilter()
        movie.set_name("Video")
        movie.add_mime_type("video/*")
        for extension in ("mp4", "m4v", "mov", "webm", "avi", "mkv", "ts", "ogv"):
            movie.add_pattern("*."+extension)
            movie.add_pattern("*."+extension.upper())
        dialog.add_filter(movie)
    dialog.set_focus_on_map(False)
    return dialog


def choose(dialog, config):
    try:
        while dialog.run() == Gtk.ResponseType.OK:
            try:
                if config.action == "control":
                    config.control = application_argv(dialog.get_app_info())
                else:
                    config.video = dialog.get_filename()
                    if not config.video or not os.path.isfile(config.video):
                        raise Problem("Choose a local video file.")
                return True
            except Problem as exc:
                alert = Gtk.MessageDialog(transient_for=dialog, modal=True,
                                          message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK,
                                          text=str(exc))
                alert.run()
                alert.destroy()
    finally:
        dialog.destroy()
    return False
