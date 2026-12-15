"""Offline speech into a running vision session with every input delivery blocked.

Run directly with a cached Whisper model, local Qwen3-VL and espeak-ng.
Only synthesized PCM travels over the speech worker's stdin.
"""
import argparse
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

PHRASES = {"tap": "Click the yellow circle.", "stop": "Cancel the task.",
           "drag": "Drag the blue square onto the yellow circle.",
           "negative": "Please don't click the yellow circle.",
           "grid": "Click at thirty percent, fifty percent.",
           "shortcut": "Press Control Shift S.",
           "absent": "Click the purple hexagon."}


def prepare(folder):
    for name, text in PHRASES.items():
        audio = subprocess.check_output(["espeak-ng", "--stdout", "-v", "en-us", "-s", "145",
                                         "-g", "2", text], timeout=10)
        subprocess.run(["ffmpeg", "-v", "error", "-threads", "1", "-i", "pipe:0",
                        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                        str(folder/(name+".wav"))], input=audio, check=True, timeout=10)


def start(session, wait, folder):
    from paraglide.session import Worker, voice_argv
    from paraglide.speech import RATE, FRAME
    results = []

    def event(worker, message):
        if message["event"] in ("transcript", "unclear", "error", "skipped", "exit"):
            results.append(message)
        session.voice_event(worker, message)

    def write(data):
        def flush():
            nonlocal data
            try:
                data = data[os.write(pipe, data):]
            except BlockingIOError:
                return False
            return not data
        wait(flush)

    # Issue the WAV header once. Keep Whisper resident during model loading,
    # proposal review and cancellation. The test ends by muting the worker.
    with io.BytesIO() as buf, wave.open(buf, "wb") as header:
        header.setparams((1, 2, RATE, RATE*150, "NONE", ""))
        header.writeframesraw(b"")
        prefix = buf.getvalue()
    assert session.voice is None
    session.voice = Worker(voice_argv(session.config)+["--wav", "/dev/stdin"], event, voice=True)
    pipe = session.voice.process.stdin.fileno()
    os.set_blocking(pipe, False)
    write(prefix)
    wait(lambda: session.listening or results, 25)
    assert not results, results

    def speak(case):
        with wave.open(str(folder/(case+".wav")), "rb") as source:
            assert (source.getnchannels(), source.getsampwidth(), source.getframerate()) == (1, 2, RATE)
            pcm = source.readframes(RATE*12)
        results.clear()
        # Include a full second of silence on each side to close the VAD
        # segment, and align the end with the worker's frame size.
        write(bytes(2*RATE) + pcm + bytes(2*RATE + (-len(pcm)-4*RATE) % (2*FRAME)))
        wait(lambda: bool(results), 15)
        assert len(results) == 1 and results[0]["event"] == "transcript", results
        print("Heard", results[0]["text"], results[0]["elapsed_ms"], "ms", flush=True)

    return speak


def main():
    from replay import ROOT, voice_files
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cpu")
    parser.add_argument("--model", default="base.en")
    parser.add_argument("--from-menu", type=Path, help="Check an installed Control entry with matching voice settings.")
    args = parser.parse_args()
    snapshot, venv = voice_files(args.model)
    with tempfile.TemporaryDirectory(prefix="paraglide-wav-") as dest:
        prepare(Path(dest))
        subprocess.run([sys.executable, ROOT/"tests/headless.py", sys.executable,
                        ROOT/"tests/vision.py", "--local-spoken", args.device, args.model, snapshot, venv, dest,
                        str(args.from_menu.resolve()) if args.from_menu else ""],
                       check=True)


if __name__ == "__main__":
    main()
