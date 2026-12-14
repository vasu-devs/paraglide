"""Replay a *local* copy of the reference through the real offline speech worker.

No microphone, screen, remote API or download. Exact action sequence matching,
not a word-error-rate test. The source video is deliberately not distributed.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import statistics
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide.intent import spoken
from paraglide.scene import Scene, State

SAMPLES = [
    ("opening", 455, 15.8, ["hear", "style", "size", "clear"]),
    ("directions", 486, 13, "left down left up left down right up left down right".split()),
    ("clock", 833, 62, ["clock", "refine", "refine", "suggest", "apply"]),
]


def transcribe(path, model, pause, device="cpu"):
    env = pathlib.Path(os.getenv("PARAGLIDE_VOICE_ENV", ROOT / ".venv-voice"))
    argv = [str(env / "bin/python"), "-I", str(ROOT/"paraglide/speech.py"),
            "--wav", str(path), "--model", model, "--pause", str(pause), "--device", device]
    output = subprocess.check_output(argv, text=True, timeout=180,
                                     env={**os.environ, "OMP_NUM_THREADS":"2", "OPENBLAS_NUM_THREADS":"1"})
    return [obj for line in output.splitlines() if (obj := json.loads(line))["event"] == "transcript"]


def voice_files(model):
    """Locate the cached snapshot before disconnecting the desktop and HOME."""
    env = pathlib.Path(os.getenv("PARAGLIDE_VOICE_ENV", ROOT / ".venv-voice"))
    if pathlib.Path(model).is_dir():
        snapshot = str(pathlib.Path(model).resolve())
    else:
        lookup = ("from faster_whisper.utils import download_model; import sys; "
                  "print(download_model(sys.argv[1], local_files_only=True))")
        snapshot = subprocess.check_output([str(env/"bin/python"), "-I", "-c", lookup, model],
                                            text=True, timeout=30).strip()
    return snapshot, env.resolve()


def desktop(path, name, model, pause, web=False, frames=None, video=None, pipewire=False, device="cpu"):
    snapshot, env = voice_files(model)
    if pipewire:
        from pipewire import isolated
        isolated(path, snapshot, env.resolve())
        return
    if name == "diagram":
        subprocess.run([sys.executable, str(ROOT/"tests/headless.py"), sys.executable,
                        str(ROOT/"tests/voice_diagram.py"), str(path), snapshot, str(env),
                        str(pause), device, str(frames.resolve()) if frames else ""], check=True)
        return
    if name == "formatting":
        subprocess.run([sys.executable, str(ROOT/"tests/headless.py"), sys.executable,
                        str(ROOT/"tests/voice_web.py"), str(path), snapshot, str(env.resolve()),
                        str(pause), device], check=True)
        return
    if name == "editing":
        subprocess.run([sys.executable, str(ROOT/"tests/headless.py"), sys.executable,
                        str(ROOT/"tests/voice_video.py"), str(video.resolve()), str(path),
                        snapshot, str(env.resolve()), str(pause), device], check=True)
        return
    subprocess.run([sys.executable, str(ROOT/"tests/headless.py"), sys.executable,
                    str(ROOT/"tests/voice_ui.py"), name, str(path), snapshot, str(pause),
                    str(env.resolve()), "web" if web else "gtk",
                    str(frames.resolve()) if frames else "", device], check=True)


def actions(lines):
    result, scene = [], Scene()
    for line in lines:
        for cmd in spoken(line["text"]):
            if cmd.op == "ask":  # commentary produces no direct action
                continue
            if cmd.op in {"hear", "style", "size", "clear", "clock", "refine", "suggest", "apply"}:
                scene.do(cmd)
                if cmd.op == "hear":
                    assert scene.state.text == "Yes, I can hear you."
                elif cmd.op == "style":
                    assert scene.state.ink == "#FF5263"
                elif cmd.op == "size":
                    assert scene.state.scale > 2
                elif cmd.op == "clear":
                    assert scene.state == State()
                elif cmd.op == "clock":
                    assert scene.state.clock == "school"
                elif cmd.op == "suggest":
                    assert scene.state.suggestions
                elif cmd.op == "apply":
                    assert scene.advance() and scene.advance()
                    assert scene.state.clock == "railway" and scene.state.progress == 3
            result.append(cmd.target if cmd.op == "key" else cmd.op)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=pathlib.Path)
    parser.add_argument("--model", default="base.en")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--pause", type=int)
    parser.add_argument("--sample", choices=[row[0] for row in SAMPLES]+["editing", "formatting", "diagram"])
    parser.add_argument("--desktop", action="store_true",
                        help="Replay at the original speed into a private, offline GTK window.")
    parser.add_argument("--web", action="store_true",
                        help="Send the paced directions to a separate offline WebKit test page.")
    parser.add_argument("--pipewire", action="store_true",
                        help="Route the opening clip into a hardware-isolated virtual microphone.")
    parser.add_argument("--frames", type=pathlib.Path, help="Capture GTK overlay frames during desktop replay.")
    args = parser.parse_args()
    if args.pipewire:
        if args.web or args.frames or args.pause or args.sample or args.device != "cpu":
            parser.error("Use --pipewire on its own with a local reference and optional --model.")
        args.sample = "opening"
        args.desktop = True
    if args.web:
        args.sample = "directions"
        args.desktop = True
    if not args.video.is_file():
        parser.error("Supply a local reference video file.")
    correct = True
    with tempfile.TemporaryDirectory() as tmp:
        for name, start, duration, expected in SAMPLES+[("editing", 1108, 16, ["cut", "after"]),
                                                        ("formatting", 563.4, 24.6, []),
                                                        ("diagram", 621.68, 22.87, [])]:
            if args.sample and name != args.sample:
                continue
            if name == "editing" and not (args.desktop or args.sample):
                continue
            if name in {"formatting", "diagram"} and not args.sample:
                continue  # Uses an explicit vocabulary hint. Measure it separately.
            pause = args.pause or {"editing": 1472, "formatting": 1408}.get(name, 288)
            wav = pathlib.Path(tmp) / (name + ".wav")
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "1",
                            "-ss", str(start), "-t", str(duration), "-i", str(args.video.resolve()),
                            "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)], check=True)
            if args.desktop or name in {"editing", "formatting", "diagram"}:
                desktop(wav, name, args.model, pause, args.web, args.frames, args.video,
                        args.pipewire, args.device)
                continue
            lines = transcribe(wav, args.model, pause, args.device)
            result = actions(lines)
            correct &= result == expected
            print(name, "PASS" if result == expected else "MISMATCH", result, flush=True)
            if lines:
                print("Median decoder time", statistics.median(l["elapsed_ms"] for l in lines), "ms", flush=True)
    return 0 if correct else 1


if __name__ == "__main__":
    sys.exit(main())
