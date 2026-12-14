"""Load a real GTK export into the official editor library without network access."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2


def run(packages, path):
    assert os.getenv("GDK_BACKEND") == "broadway" and Path.home().name.startswith("paraglide-test-")
    assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
    raw = path.read_text(encoding="utf-8")
    doc = json.loads(raw)
    assert doc["type"] == "excalidraw" and not doc["files"]
    assert {el["type"] for el in doc["elements"]} <= {"rectangle", "text", "arrow"}
    script = subprocess.check_output(
        [packages/"node_modules/.bin/esbuild", "--bundle", "--minify", "--log-level=error",
         '--define:process.env.NODE_ENV="production"', "--define:import.meta.env={}",
         "--format=iife", "--platform=browser", "--target=es2022"],
        input=Path(__file__).with_suffix(".js").read_text(), text=True,
        env={**os.environ, "GOMAXPROCS": "2"}, cwd=packages, timeout=45)
    html = """<!doctype html>
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline';
        style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'">
    <body><script>
    window.report = data => window.webkit.messageHandlers.receipt.postMessage(JSON.stringify(data));
    window.onerror = message => window.report({error: message});
    window.diagram = """ + json.dumps(raw).replace("<", "\\u003c") + ";</script><script>"
    html += script.replace("</script", "<\\/script") + "</script>"
    win = Gtk.Window()
    view = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
    receipts = []
    manager = view.get_user_content_manager()
    manager.connect("script-message-received::receipt",
                    lambda _, message: receipts.append(json.loads(message.get_js_value().to_string())))
    assert manager.register_script_message_handler("receipt")
    win.add(view)
    win.show_all()
    try:
        view.load_html(html, None)
        end = time.monotonic()+32
        while not receipts and time.monotonic() < end:
            for _ in range(40):
                if not GLib.MainContext.default().iteration(False):
                    break
            time.sleep(.01)
        assert len(receipts) == 1 and receipts[0].get("ok"), receipts
        n = receipts[0]["labels"]
        assert receipts[0]["edges"] == n-1 and len(doc["elements"]) == 3*n-1
        print("PASS  Imported, edited, saved, reopened and rendered", n, "labels and", n-1,
              "bound arrows in Excalidraw")
    finally:
        win.destroy()


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
