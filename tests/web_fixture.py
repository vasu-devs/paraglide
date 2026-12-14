"""A mail-shaped DOM with no transport. All network and form submissions are blocked."""
from unittest.mock import patch

from paraglide.ui import Gdk, Gtk, Overlay
from paraglide.web import WebWindow

HTML = """<!doctype html>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; form-action 'none'">
<title>Mail test</title>
<input aria-label="To" id="to" type="email">
<input aria-label="Subject" id="subject">
<p><textarea aria-label="Message body" id="message"></textarea></p>
<input aria-label="Password" type="password" value="never-copy">
<button type="button" id="send">Send</button>
<output aria-label="Status" id="result">Draft</output>
<script>
const result = document.querySelector('#result');
document.querySelector('#send').onclick = () => {
    result.textContent = [document.querySelector('#to').value,document.querySelector('#subject').value,
                          document.querySelector('#message').value].join(' | ');
};
document.addEventListener('keydown', e => { result.textContent += ' ' + e.key; });
</script>
"""


def load_local(self):
    self.window.set_default_size(700, 500)
    self.window.show_all()
    self.view.load_html(HTML, self.address)


def offline_window(config):
    # Disconnected Broadway reports -1 DPI. WebKit uses that in its CSS zoom.
    Gtk.Settings.get_default().set_property("gtk-xft-dpi", 96*1024)
    Gdk.Screen.get_default().set_resolution(96.)
    with patch.object(WebWindow, "open", load_local):
        return Overlay(None, config)
