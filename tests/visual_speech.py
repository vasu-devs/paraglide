"""Score the installed models, offline, with no device or transcript output.

Run using .paraglide/lips/.venv/bin/python -I. See docs/silent-input.md.
Inputs and predictions remain local. Only aggregate counts go to stdout.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paraglide.film import Edit, probe
from paraglide.lip_model import HEIGHT, MAX_FRAMES, WIDTH, verify
from paraglide.lip_stream import video_args
from paraglide.media import Work


def words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.casefold().replace("’", "'"))


def distance(a, b):
    row = list(range(len(b)+1))
    for i, word in enumerate(a):
        previous, row = row, [i+1]
        for j, other in enumerate(b):
            row.append(min(row[j]+1, previous[j+1]+1, previous[j]+int(word != other)))
    return row[-1]


def timestamp(value):
    hours, minutes, seconds, ms = map(int, re.split(r"[:,]", value))
    return 3600*hours+60*minutes+seconds+ms/1000


def segments(srt):
    """Bounded sentence groups, chosen before and independently of inference."""
    groups = []
    for part in re.split(r"\n\s*\n", srt.strip()):
        lines = part.strip().splitlines()
        if len(lines) < 3 or " --> " not in lines[1]:
            raise ValueError("Expected numbered English SRT cues.")
        begin, end = map(timestamp, lines[1].split(" --> "))
        text = re.sub(r"^The (?:Vice )?President:\s*", "", " ".join(lines[2:])).strip()
        if (groups and groups[-1][1]-groups[-1][0] < 9 and end-groups[-1][0] < 14.8
                and not groups[-1][2].endswith((".", "?", "!"))):
            groups[-1][1:] = end, groups[-1][2]+" "+text
        else:
            groups.append([begin, end, text])
    return groups


def pairs(folder):
    """Keep the first file in name order for each unique frame sequence."""
    seen = {}
    for path in sorted(folder.glob("*.npz")):
        key = hashlib.sha256(load_crops(path).tobytes()).digest()
        if key not in seen:
            seen[key] = path
        yield key, seen[key], path


def clips(folder):
    """Match one whole video per reference without passing labels to the reader."""
    movies = sorted(p for p in folder.iterdir() if p.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"})
    labels = [p.with_suffix(".txt") for p in movies]
    if not movies or len(labels) != len(set(labels)) or not all(p.is_file() for p in movies+labels):
        raise ValueError("Supply one video per stem and a matching .txt file for each video.")
    return zip(movies, labels)


def load_crops(path):
    import numpy as np
    with ZipFile(path) as archive:
        if archive.getinfo("crops.npy").file_size > MAX_FRAMES*96*96+4096:
            raise ValueError("Oversized crops")
    with np.load(path, allow_pickle=False) as data:
        x = data["crops"]
    if x.dtype != np.uint8 or x.ndim != 3 or x.shape[1:] != (96, 96):
        raise ValueError("Expected T × 96 × 96 grayscale uint8 frames")
    return x


def load_patches(path):
    return load_crops(path)[:, 4:92, 4:92]


def read_aligned(path):
    """Entry point for the GTK integration test. Only the mouth pixels are supplied."""
    from paraglide.lip_worker import Reader
    if not verify():
        raise ValueError("Check the model installation.")
    return Reader().read(load_patches(path))


def crop(detector, source, begin, end):
    from paraglide.lip_worker import SIZE, Track, detect, np
    job = Work(None, None)
    track = Track()
    with job.process(video_args(source, None, Edit(begin, end)),
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as process:
        while raw := process.stdout.read(SIZE):
            frame = np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH, 4)
            track.add(frame, *detect(detector, frame))
        if process.wait(3):
            raise ValueError("Could not decode the selected clip.")
    source.verify()
    return track.align()


def measure(reader, patches):
    from paraglide.lip_worker import Unclear
    try:
        predictions = reader.read(patches())
    except Unclear:
        predictions = []
    return predictions


def update(counts, predictions, label):
    gold = words(label)
    if not gold:
        raise ValueError("Empty reference label")
    errors = [distance(gold, words(prediction)) for prediction in predictions] or [len(gold)]
    counts.update(examples=1, words=len(gold), errors=errors[0], exact=int(errors[0] == 0), in_three=int(0 in errors),
                  rejected=int(not predictions), best_of_three_errors=min(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--pairs", type=Path, help="Directory of aligned .npz and .txt pairs")
    inputs.add_argument("--clips", type=Path, help="Directory of short local videos with same-name .txt references")
    inputs.add_argument("--video", type=Path, help="Single-speaker local video, with --srt")
    parser.add_argument("--srt", type=Path)
    args = parser.parse_args()
    if bool(args.video) != bool(args.srt):
        parser.error("Use --srt only with --video and supply both together.")
    if not verify():
        parser.error("Run bin/setup-lips in this checkout first.")
    from paraglide.lip_worker import Reader, landmarker
    start = time.monotonic()
    reader = Reader()
    result = {"unique": Counter()}
    if args.pairs:
        rows = list(pairs(args.pairs))
        frequency = Counter(key for key, _, _ in rows)
        guesses = {}
        for key, first, path in rows:
            if key not in guesses:
                guesses[key] = measure(reader, lambda: load_patches(first))
            reference = path.with_suffix(".txt").read_text()
            update(result.setdefault("all_rows", Counter()), guesses[key], reference)
            if path == first:
                update(result["unique"], guesses[key], reference)
            if frequency[key] == 1:
                update(result.setdefault("non_repeated", Counter()), guesses[key], reference)
    elif args.clips:
        with landmarker() as detector:
            for movie, label in clips(args.clips):
                source = probe(movie)
                guesses = measure(reader, lambda: crop(detector, source, 0, source.duration))
                update(result["unique"], guesses, label.read_text(encoding="utf-8-sig"))
    else:
        source = probe(args.video)
        groups = segments(args.srt.read_text(encoding="utf-8-sig"))
        with landmarker() as detector:
            for begin, end, reference in groups:
                guesses = measure(reader, lambda: crop(detector, source, begin, end))
                update(result["unique"], guesses, reference)
    if not result["unique"]["words"]:
        parser.error("No references found.")
    for counts in result.values():
        counts["word_error_percent"] = round(100*counts["errors"]/counts["words"], 2)
    result["seconds"] = round(time.monotonic()-start, 2)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
