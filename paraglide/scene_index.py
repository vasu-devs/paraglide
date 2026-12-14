"""Local image-to-text retrieval for the selected range of a single video.

A disposable worker decodes frames, never executes model output and returns
only a bounded in-memory index plus candidate times. It has no downloader.
"""
from __future__ import annotations

import base64
import json
import math
import os
from pathlib import Path
import signal
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.clip_model import MODEL, verify
from paraglide.film import LIMITS, identity
from paraglide.intent import Problem

MAX_FRAMES = 384
MAX_LENGTH = 1800
SIDE = 224


def emit(event, **data):
    print(json.dumps({"event": event, **data}, separators=(",", ":")), flush=True)


def rank(times, scores, length, count=5):
    """Avoid returning five neighbouring frames of one shot."""
    separation = min(8., max(.7, length/200))
    hits = []
    for at, score in sorted(zip(times, scores), key=lambda pair: -pair[1]):
        if not math.isfinite(score) or not math.isfinite(at):
            raise Problem("The scene index produced an invalid match.")
        if all(abs(at-other) >= separation for other in hits):
            hits.append(at)
            if len(hits) == count:
                break
    return hits


def encoder(name):
    import onnxruntime as rt
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.execution_mode = rt.ExecutionMode.ORT_SEQUENTIAL
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return rt.InferenceSession(str(MODEL/(name+"_model_quantized.onnx")),
                               opts, providers=["CPUExecutionProvider"])


def normalise(array):
    import numpy as np
    length = np.linalg.norm(array)
    if not np.isfinite(length) or length <= 0:
        raise Problem("Couldn't interpret this frame or query.")
    return array/length


def describe(text):
    import numpy as np
    from tokenizers import Tokenizer
    tokens = Tokenizer.from_file(str(MODEL/"tokenizer.json"))
    model = encoder("text")
    def encode(description):
        vectors = []
        for phrase in (description, "A photo of "+description+".", "A video frame showing "+description+"."):
            ids = tokens.encode(phrase).ids
            if len(ids) > 77:
                raise Problem("Use a shorter visual description.")
            values = {"input_ids": np.array([ids], dtype=np.int64)}
            vectors.append(normalise(model.run(["text_embeds"], values)[0][0]))
        return normalise(np.mean(vectors, axis=0))

    # Some frames match generic prompts well irrespective of the request.
    # Give the distinguishing words more influence over the ranking.
    baseline = normalise(np.mean([encode(p) for p in ("something", "a person", "a screen", "a scene")], axis=0))
    return normalise(encode(text) - .5*baseline)


def pixels(frame, rotation):
    """CLIP's 224-pixel centre crop, RGB scaling and channel normalisation."""
    import numpy as np
    width, height = frame.width, frame.height
    if min(width, height) < 16 or width*height > 36_000_000:
        raise Problem("Unsupported video dimensions.")
    scale = SIDE/min(width, height)
    w, h = (min(896, max(SIDE, round(dim*scale))) for dim in (width, height))
    img = frame.reformat(width=w, height=h, format="rgb24", interpolation="BICUBIC").to_ndarray()
    x, y = (w-SIDE)//2, (h-SIDE)//2
    rgb = img[y:y+SIDE, x:x+SIDE]
    if rotation % 360:
        rgb = np.rot90(rgb, rotation//90)
    rgb = rgb.astype(np.float32)/255.
    rgb -= np.array([.48145466, .4578275, .40821073], np.float32)
    rgb /= np.array([.26862954, .26130258, .27577711], np.float32)
    return np.ascontiguousarray(rgb.transpose(2, 0, 1)[None, ...])


def views(frame):
    """Combine context and a closer look at a small subject or inset video."""
    import av
    import numpy as np
    rotation = int(getattr(frame, "rotation", 0))
    context = pixels(frame, rotation)
    w, h = frame.width, frame.height
    scale = min(1., 1280/max(w, h))
    img = frame.reformat(width=max(1, round(w*scale)), height=max(1, round(h*scale)), format="rgb24").to_ndarray()
    h, w = img.shape[:2]
    side = int(min(h, w)*.64)
    if side < 32:
        return context
    x, y = (w-side)//2, (h-side)//2
    centre = np.ascontiguousarray(img[y:y+side, x:x+side])
    detail = av.VideoFrame.from_ndarray(centre, format="rgb24")
    return np.concatenate((context, pixels(detail, rotation)), axis=0)


def frames(path, start, end):
    """Sample short selections twice a second. Prefer keyframes on long takes."""
    import av
    length = end-start
    step = max(.5, length/MAX_FRAMES)
    options = dict(zip((arg[1:] for arg in LIMITS[::2]), LIMITS[1::2]))
    for keyframes in ([True, False] if length > 180 else [False]):
        with av.open(str(path), "r", options=options) as container:
            stream = next(v for v in container.streams.video if not int(v.disposition) & 1024)
            stream.codec_context.thread_count = 1
            if keyframes:
                stream.codec_context.skip_frame = "NONKEY"
            origin = stream.start_time or 0
            if start:
                container.seek(origin+int(start/float(stream.time_base)), stream=stream, backward=True)
            previous = -1
            for frame in container.decode(stream):
                if frame.pts is None:
                    continue
                at = float((frame.pts-origin)*stream.time_base)
                if at < start:
                    continue
                if at >= end:
                    break
                slot = math.floor((at-start)/step)
                if slot <= previous:
                    continue
                previous = slot
                yield at, frame
            if previous >= 0:
                return


def index(path, start, end):
    import numpy as np
    model = encoder("vision")
    rows, times = [], []
    signatures = np.empty((MAX_FRAMES, 24*40*3), dtype=np.float32)
    batch = []

    def encode():
        tensor = np.concatenate(batch, axis=0)
        encoded = model.run(["image_embeds"], {"pixel_values": tensor})[0]
        i = 0
        for pair in batch:
            rows.append(np.mean([normalise(v) for v in encoded[i:i+len(pair)]], axis=0))
            i += len(pair)
        batch.clear()

    for i, (at, frame) in enumerate(frames(path, start, end)):
        if i % 4 == 0:
            emit("progress", percent=min(99, round(100*(at-start)/(end-start))))
        # Skip nearly identical shots before the costly encoders. Use all
        # three channels to retain colour changes on otherwise static slides.
        thumb = frame.reformat(width=40, height=24, format="rgb24", interpolation="AREA")
        signature = thumb.to_ndarray().reshape(-1).astype(np.float32)
        if times and end-start > 8:
            delta = signatures[:len(times)] - signature
            mse = np.einsum("ij,ij->i", delta, delta)/signature.size
            if np.any(mse <= 4**2):
                continue
        signatures[len(times)] = signature
        times.append(at)
        batch.append(views(frame))
        if len(batch) == 2:
            encode()
        if len(times) == MAX_FRAMES:
            break
    if batch:
        encode()
    if not times:
        raise Problem("No frames found in the selected range.")
    return times, np.asarray(rows, dtype="<f2")


def main():
    signal.alarm(180)
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["HF_HUB_OFFLINE"] = "1"
    import numpy as np
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    data = json.loads(sys.stdin.buffer.readline(900_000))
    path = Path(data["path"])
    start, end = data["start"], data["end"]
    if not path.is_absolute() or not path.is_file() or not 0 <= start < end <= 86400:
        raise Problem("Choose a local video and a valid time range.")
    if not 0 < end-start <= MAX_LENGTH:
        raise Problem("Trim to 30 minutes or less before looking for a shot.")
    if not verify():
        raise Problem("Run bin/setup-scene-search to install verified scene weights.")
    before = identity(path)
    if list(before) != data["fingerprint"]:
        raise Problem("The video changed. Reopen it before searching.")
    prompt = describe(data["query"])
    cached = data.get("cache")
    if cached:
        times = cached["times"]
        if not (1 <= len(times) <= MAX_FRAMES and all(start <= t < end for t in times)):
            raise Problem("The scene index is stale. Reopen the clip.")
        rows = np.frombuffer(base64.b64decode(cached["data"], validate=True), "<f2").reshape(len(times), 512)
    else:
        times, rows = index(path, start, end)
    if before != identity(path):
        raise Problem("The source video changed during the search.")
    hits = rank(times, rows.astype(np.float32) @ prompt, end-start)
    emit("result", matches=hits, count=len(times),
         cache=None if cached else dict(times=times, data=base64.b64encode(rows.tobytes()).decode("ascii")))


if __name__ == "__main__":
    try:
        main()
    except Problem as exc:
        emit("error", text=str(exc))
        sys.exit(1)
    except ImportError:
        emit("error", text="Scene search needs its local runtime. Run bin/setup-scene-search.")
        sys.exit(1)
    except Exception as exc:
        emit("error", text=f"Scene search stopped ({type(exc).__name__}). Check the file and model.")
        sys.exit(1)
