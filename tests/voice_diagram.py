"""Timed speech to a local mind map on a private GTK surface."""
from pathlib import Path
import os
import sys
import time

import cairo

assert os.environ.get("GDK_BACKEND") == "broadway"
assert not os.getenv("DISPLAY") and not os.getenv("WAYLAND_DISPLAY")
assert Path.home().name.startswith("paraglide-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.cli import parse_args
from paraglide.session import Worker, voice_argv
from paraglide.ui import GLib, Overlay

wav, model, venv, pause, device, folder = sys.argv[1:]
assert Path(wav).is_file() and Path(model).is_dir()
os.environ["PARAGLIDE_VOICE_ENV"] = venv
out = Path(folder) if folder else Path.home()/"exports"
cfg = parse_args(["--listen", "--local", "--speech-model", model, "--device", device,
                  "--pause", pause, "--vocabulary", "Skydive", "--export-dir", str(out)])
win = Overlay(None, cfg)
s = win.session
expected = (("Skydive", -1), ("Speed", 0), ("Audio understanding", 0), ("Video understanding", 0),
            ("Model", 1), ("Network", 1), ("Client", 1))
errors, counts = [], []
result = None
host = s.model_host.process


def voice(worker, event):
    global result
    if event["event"] == "exit":
        result = event["code"]
        return
    if event["event"] in ("error", "skipped", "unclear"):
        errors.append(event["event"])
    s.voice_event(worker, event)


def pump():
    for _ in range(40):
        if not GLib.MainContext.default().iteration(False):
            break
    assert not s.closed and not s.review and not s.worker and not errors, (s.notice, errors)
    size = len(s.scene.state.diagram)
    if not counts or counts[-1] != size:
        counts.append(size)
        print("Live diagram", size, "labels", round(time.monotonic()-started, 2), "s", flush=True)
    time.sleep(.01)


try:
    print("Model host", host.pid, time.strftime("%FT%T"), s.model_host.port, flush=True)
    s.submit("Map our conversation about Skydive")
    assert s.scene.state.mapping and s.scene.state.diagram == expected[:1]
    started = time.monotonic()
    s.voice = Worker(voice_argv(cfg)+["--wav", wav, "--realtime"], voice, voice=True)
    while result is None or s.map_worker:
        assert time.monotonic() - started < 110, s.caption()
        pump()
    assert result == 0 and not errors, (result, errors)
    assert s.scene.state.diagram == expected, (s.scene.state.diagram, s.notice)
    assert not s.context and not s.review
    s.submit("Press Send.", source="speech")
    assert not s.worker and not s.map_worker and s.scene.state.diagram == expected
    s.disable_voice(wait=True)
    assert not s._map_notes and not s.voice
    until = time.monotonic()+.24
    while time.monotonic() < until:
        pump()
    if folder:
        out.mkdir(parents=True, exist_ok=True)
        w, h = win.window.get_size()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        win.window.draw(cairo.Context(surface))
        surface.write_to_png(str(out/"diagram.png"))
    s.submit("Finish the diagram")
    assert not s.scene.state.mapping and not s._conversation and not s._map_notes
    s.submit("Export Excalidraw")
    assert list(out.glob("ParaGlide-*.excalidraw"))
    print("PASS  Spoken discussion produced three components, three subparts and an editable file", flush=True)
finally:
    s.stop(force=True)
    assert host.poll() is not None
