"""Disposable local worker. Read two hand regions from a raw pixel stream.

No display, input device, network API, name, player history or file path is
needed. Frames live in memory only. Output is one pair of gesture labels.
"""
from __future__ import annotations

from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paraglide.hand_model import RUNTIME, verify
from paraglide.rounds import NO_HAND, UNCLEAR, from_hand


def recognise(mp, model, image):
    result = model.recognize(mp.Image(image_format=mp.ImageFormat.SRGB, data=image))
    if not result.hand_landmarks:
        return NO_HAND
    if len(result.hand_landmarks) != 1 or not result.gestures[0]:
        return UNCLEAR
    points = result.hand_landmarks[0]
    if any(not -.04 < k < 1.04 for p in points for k in (p.x, p.y)):
        return UNCLEAR
    if max(max(c)-min(c) for c in ([p.x for p in points], [p.y for p in points])) < .09:
        return UNCLEAR
    gesture = result.gestures[0][0]
    return from_hand(gesture.category_name, gesture.score,
                     [(p.x, p.y, p.z) for p in result.hand_world_landmarks[0]])


def run(w, h):
    if w%2 or not 64 <= w <= 1280 or not 32 <= h <= 800 or not verify():
        return 2
    # MediaPipe imports its audio module unconditionally. Disable the
    # optional PortAudio binding before import, including device discovery.
    sys.modules["sounddevice"] = None
    import mediapipe as mp
    import numpy as np
    import json

    vision = mp.tasks.vision
    opts = vision.GestureRecognizerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(RUNTIME/"hand.task")),
        num_hands=3, min_hand_detection_confidence=.32, min_hand_presence_confidence=.35)
    with vision.GestureRecognizer.create_from_options(opts) as model:
        print("ready", flush=True)
        while True:
            raw = sys.stdin.buffer.read(w*h*4)
            if not raw:
                return 0
            if len(raw) != w*h*4:
                return 1
            # Cairo's RGB24 on little-endian Linux is stored as B,G,R,pad.
            pixels = np.frombuffer(raw, np.uint8).reshape(h, w, 4)
            results = [recognise(mp, model, np.ascontiguousarray(side[:, :, 2::-1]))
                       for side in (pixels[:, :w//2], pixels[:, w//2:])]
            print(json.dumps(results), flush=True)


if __name__ == "__main__":
    sys.exit(run(int(sys.argv[1]), int(sys.argv[2])))
