"""Measure keyword, wake and command errors from local audio. No UI or actions."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from itertools import chain
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import wave

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT), str(ROOT/"tests")]

from paraglide import speech, wake, wake_model
from paraglide.intent import Problem, spoken, wake_control

EXPECTED = {
    "hear": "hear", "short": "awake", "clock": "clock", "turn": "awake", "fill": "amber",
    "approve": "yes", "lips": "lips", "mute": "mute", "stop": "mute", "sleep": "standby",
    "end": "quit", "para": "awake", "together": "clock", "brand": "clock",
}


def intent(event):
    if event["event"] == "awake":
        return "awake"
    text = event["text"]
    if special := wake_control(text):
        return special
    if text.casefold().rstrip(".!?") == "yes":
        return "yes"
    try:
        step, = spoken(text)
    except (Problem, ValueError):
        return "other"
    if step.op == "fill" and step.target.casefold() == "subject" and step.text.casefold() in {"amber", "amber."}:
        return "amber"
    return step.op


def score(detector, model, path, opts):
    if not path.is_file():
        raise ValueError(f"Expected a local WAV file at {path}")
    with wave.open(str(path), "rb") as src:
        seconds = src.getnframes()/src.getframerate()
    args = SimpleNamespace(wav=str(path), realtime=False, watch_parent=False, pause=288,
                           phrase=opts.phrase, vocabulary=opts.vocabulary, beam=3, language="en")
    with redirect_stdout(StringIO()) as buf:
        wake.monitor(detector, model, args)
    events = [json.loads(line) for line in buf.getvalue().splitlines()]
    result = [intent(event) for event in events if event["event"] in {"awake", "transcript"}]
    return seconds, sum(e["event"] == "start" for e in events), result


def recordings(paths):
    for path in paths:
        if not path.is_dir():
            yield path
            continue
        files = sorted(path.glob("*.wav"))
        if not files:
            raise ValueError(f"No WAV files in {path}")
        yield from files


def narration(path):
    """Stream the pinned LibriSpeech test-other split, one file at a time."""
    if not path:
        return
    digest = sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            digest.update(block)
        if digest.hexdigest() != "d09c181bba5cf717b3dee7d4d592af11a3ee3a09e08ae025c5506f6ebe961c29":
            raise ValueError("Expected the unmodified OpenSLR 12 test-other.tar.gz archive.")
        f.seek(0)
        count = 0
        with tempfile.TemporaryDirectory() as folder, tarfile.open(fileobj=f, mode="r|gz") as archive:
            target = Path(folder)/"sample.wav"
            for member in archive:
                if not member.isfile() or not member.name.endswith(".flac"):
                    continue
                with archive.extractfile(member) as src:
                    subprocess.run(["flac", "--decode", "--silent", "--force", "-o", target, "-"],
                                   input=src.read(), timeout=15, check=True)
                count += 1
                yield target
        if count != 2939:
            raise ValueError(f"Incomplete narration set ({count} files).")


def challenge_counts(target, candidates, result):
    """Score the whole clip as well as the worker's individual events.

    A pause can create a separate listening cue before the requested command.
    Keep the strict one-event count so differences remain visible. Never
    collapse multiple commands or a second wake into a successful request.
    """
    if not target:
        return dict(negatives=1, negative_candidates=candidates,
                    false_clips=int(bool(result)), false_activations=len(result))
    exact = result == [target]
    after_pause = target != "awake" and result == ["awake", target]
    return dict(positives=1, spotted=int(bool(candidates)), activated=int(bool(result)),
                correct=int(exact), after_pause=int(after_pause), completed=int(exact or after_pause))


def main():
    os.environ.update(OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", ORT_DISABLE_TELEMETRY="1",
                      HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    from wake_samples import PROMPTS, CHALLENGE
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("folders", type=Path, nargs="*", help="Folders from tests/wake_samples.py --challenge")
    cli.add_argument("--ordinary", type=Path, action="append", default=[],
                     help="A mono PCM 16 kHz negative WAV or folder with no intended wake phrase.")
    cli.add_argument("--librispeech", type=Path, metavar="TEST-OTHER.TAR.GZ",
                     help="Test the default phrases on the LibriSpeech test-other archive. Requires flac.")
    cli.add_argument("--wake-only", type=Path, action="append", default=[],
                     help="A WAV or folder with one wake phrase per clip and no command.")
    cli.add_argument("--phrase", default="", help="Use a custom phrase with --wake-only or --ordinary.")
    cli.add_argument("--model", default="base.en")
    cli.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    cli.add_argument("--vocabulary", default="")
    cli.add_argument("--details", action="store_true", help="Include per-cue classifications without transcripts.")
    opts = cli.parse_args()
    if not (opts.folders or opts.ordinary or opts.wake_only or opts.librispeech):
        cli.error("Specify at least one audio folder or recording.")
    if opts.phrase and (opts.folders or opts.librispeech):
        cli.error("The challenge folders and narration check use the default phrases.")
    if opts.device == "cuda":
        speech.cuda_libraries()
    import onnxruntime
    from faster_whisper import WhisperModel
    onnxruntime.disable_telemetry_events()
    detector = wake_model.load(phrase=opts.phrase)
    model = WhisperModel(opts.model, device=opts.device, cpu_threads=2, num_workers=1,
                         local_files_only=True, compute_type="int8" if opts.device == "cpu" else "float16")
    total = Counter()
    for index, folder in enumerate(opts.folders):
        for name in PROMPTS | CHALLENGE:
            seconds, count, result = score(detector, model, folder/(name+".wav"), opts)
            target = EXPECTED.get(name)
            total.update(challenge_counts(target, count, result))
            if opts.details:
                print(json.dumps(dict(folder=index, cue=name, candidates=count,
                                      expected=target, observed=result)), flush=True)
    for index, path in enumerate(recordings(opts.wake_only)):
        seconds, count, result = score(detector, model, path, opts)
        total.update(name_clips=1, name_candidates=int(bool(count)),
                     name_activations=int(bool(result)), name_correct=int(result == ["awake"]))
        if opts.details:
            print(json.dumps(dict(clip=index, candidates=count, expected="awake", observed=result)), flush=True)
    for index, path in enumerate(chain(recordings(opts.ordinary), narration(opts.librispeech))):
        seconds, count, result = score(detector, model, path, opts)
        total.update(ordinary_clips=1, ordinary_seconds=seconds,
                     ordinary_candidates=count, ordinary_false_clips=int(bool(result)),
                     ordinary_activations=len(result))
        if opts.details:
            print(json.dumps(dict(negative=index, seconds=seconds, candidates=count, observed=result)), flush=True)
    if "ordinary_seconds" in total:
        total["ordinary_seconds"] = round(total["ordinary_seconds"], 2)
    print(json.dumps(dict(model=opts.model, device=opts.device, **total), sort_keys=True))


if __name__ == "__main__":
    main()
