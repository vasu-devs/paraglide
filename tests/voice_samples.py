"""Compare local speech models without opening a microphone or executing a command.

These are synthetic command matches. The worker reads generated files without
real-time pacing. Use replay.py for the separate recorded and timed checks.
"""
import argparse
from collections import Counter
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paraglide.intent import Command, Problem, spoken

PROMPTS = (
    ("Can you hear me now?", Command("hear")),
    ("Please turn the text green.", Command("style", "text", "#68DFAD")),
    ("Make it a little larger.", Command("size", text="larger", arg="1")),
    ("Draw a railway clock.", Command("clock", text="railway")),
    ("Show the controls.", Command("inspect")),
    ("Point to the folder.", Command("point", "folder", arg="circle")),
    ("Click at forty percent, sixty percent.", Command("gesture", "click", "%", "40,60")),
    ("Press the left arrow.", Command("key", "left")),
    ("Can you show the grid?", Command("grid", text="show")),
    ("Undo that.", Command("undo")),
    ("Don't click the yellow circle.", Command("stop")),
    ("Clear the screen.", Command("clear")),
    ("Can you slow down?", Command("slower")),
    ("Cancel the task.", Command("stop")),
    ("End the session.", Command("quit")),
)
VOICES = (("en-us", 148), ("en-gb+f3", 162), ("en-gb-scotland", 170))


def generate(path, voice, speed):
    fragments = []
    for phrase, _ in PROMPTS:
        wav = subprocess.check_output(["espeak-ng", "--stdout", "-v", voice, "-s", str(speed), phrase],
                                      timeout=10)
        with wave.open(BytesIO(wav)) as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 22050):
                raise ValueError("Expected mono 16-bit, 22,050 Hz audio from eSpeak NG.")
            fragments.append(source.readframes(22050*12))
    gap = bytes(2*22050)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-f", "s16le",
                    "-ar", "22050", "-ac", "1", "-i", "pipe:0", "-vn", "-ar", "16000",
                    "-c:a", "pcm_s16le", str(path)], input=gap+gap.join(fragments)+gap,
                   check=True, timeout=20)


def compare(wav, model, device):
    env = Path(os.getenv("PARAGLIDE_VOICE_ENV", ROOT/".venv-voice"))
    output = subprocess.check_output(
        [env/"bin/python", "-I", ROOT/"paraglide/speech.py", "--wav", wav,
         "--device", device, "--model", model, "--pause", "448"],
        text=True, timeout=300, env={**os.environ, "OMP_NUM_THREADS":"2", "OPENBLAS_NUM_THREADS":"1"})
    lines = [json.loads(line) for line in output.splitlines()]
    heard = [e.get("text", "") for e in lines if e["event"] in ("transcript", "unclear")]
    if len(heard) != len(PROMPTS) or any(e["event"] in ("error", "skipped") for e in lines):
        raise ValueError(f"{model} returned {len(heard)} segments. Can't compare by position.")
    correct = 0
    for (prompt, expected), transcript in zip(PROMPTS, heard):
        try:
            actual = [replace(c, target=c.target.casefold()) for c in spoken(transcript)]
        except Problem:
            actual = []
        if actual == [expected]:
            correct += 1
        else:
            print(f"  Missed {prompt!r} (heard {transcript!r})", flush=True)
    return correct


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", help="Repeat to test multiple cached models in order.")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    totals = Counter()
    with tempfile.TemporaryDirectory(prefix="paraglide-samples-") as folder:
        for voice, speed in VOICES:
            path = Path(folder)/(voice+".wav")
            generate(path, voice, speed)
            for model in dict.fromkeys(args.model or ["base.en"]):
                print(voice, speed, "wpm", model, flush=True)
                count = compare(path, model, args.device)
                totals[model] += count
                print(f"  Matched {count}/{len(PROMPTS)} commands", flush=True)
    for model, count in totals.items():
        print(f"{model} matched {count}/{len(PROMPTS)*len(VOICES)} synthetic commands")


if __name__ == "__main__":
    main()
