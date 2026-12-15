"""Process one silent phrase. Only raw pixels cross the input pipe.

The parent owns the selected camera or video. This worker gets neither a
media path nor an audio stream. Preview frames are never added to a phrase.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Set the opt-out before the native library can initialise its uploader.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
# MediaPipe imports an optional audio backend even for an image task.
sys.modules["sounddevice"] = None
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import mediapipe as mp
import numpy as np
import onnxruntime as ort

from paraglide.lip_model import (FEATURES, HEIGHT, MAX_FRAMES, MIN_FRAMES, RUNTIME, WIDTH, verify)
from paraglide.lip_decode import Decoder, EOS, Language, PIECES, greedy, untokenize

ort.disable_telemetry_events()
cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)
SIZE = WIDTH*HEIGHT*4
SINGLE = "Only one person should be in view. Try again."
MOVEMENT = "I couldn't see clear speech. Face the camera and mouth one short phrase."


class Unclear(Exception):
    """No transcript to review."""


def detect(detector, frame):
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
    result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    if len(result.face_landmarks) > 1:
        return "multiple", None
    if not result.face_landmarks:
        return "missing", None
    # Keep only the twelve points needed for alignment and mouth motion.
    face = result.face_landmarks[0]
    indexes = (197, 2, 33, 133, 362, 263, 61, 291, 13, 14, 0, 17)
    points = np.array([(face[i].x*WIDTH, face[i].y*HEIGHT) for i in indexes], dtype=np.float32)
    left, right = points[2:4].mean(axis=0), points[4:6].mean(axis=0)
    eye = right-left
    gap = float(np.linalg.norm(eye))
    if gap < 25:
        return "small", None
    mid = (left+right)/2
    mouth = points[6:].mean(axis=0)
    if (eye[0] < gap*.72 or abs(points[1, 0]-mid[0]) > gap*.58
            or not .40*gap < mouth[1]-mid[1] < gap*1.95):
        return "turn", None
    x, y = mouth
    if min(x, WIDTH-x, y, HEIGHT-y) < gap*.72:
        return "edge", None
    return "ok", points


# Eight positions from Auto-AVSR's 20words_mean_face.npy, rounded to
# 0.01 px. Source and Apache-2.0 notice in docs/silent-input.md.
TEMPLATE = np.array([[128.49, 106.92], [128.87, 137.30], [92.52, 94.37], [112.77, 94.94],
                     [145.53, 94.53], [166.68, 93.57], [107.17, 157.20], [152.19, 156.99]], np.float32)


def similarity(points):
    """Least-squares scale and rotation from eight landmarks to the reference."""
    mean = points.mean(axis=0)
    src = points-mean
    dst = TEMPLATE-TEMPLATE.mean(axis=0)
    scale = (src*src).sum()
    if scale <= 0:
        raise Unclear(MOVEMENT)
    a = (src*dst).sum()/scale
    b = (src[:, 0]@dst[:, 1]-src[:, 1]@dst[:, 0])/scale
    matrix = np.array([[a, -b, 0], [b, a, 0]], np.float32)
    matrix[:, 2] = TEMPLATE.mean(axis=0)-matrix[:, :2]@mean
    return matrix


class Track:
    def __init__(self):
        self.frames = []
        self.points = []

    def add(self, frame, status, points):
        if status == "multiple":
            raise Unclear(SINGLE)
        if len(self.frames) >= MAX_FRAMES:
            raise Unclear("Try a shorter phrase.")
        # Discard the colour image immediately. No video or landmarks are saved.
        self.frames.append(cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY))
        self.points.append(points)

    def align(self):
        good = np.array([n for n, p in enumerate(self.points) if p is not None], dtype=int)
        if len(good) < MIN_FRAMES:
            raise Unclear("Face the camera with your whole mouth visible for at least half a second.")
        if (len(good) < .85*len(self.frames) or np.diff(good).max() > 5):
            raise Unclear("I lost sight of your face. Keep your mouth in frame and try again.")
        samples = np.stack([self.points[i] for i in good])
        gaps = np.linalg.norm(samples[:, 4:6].mean(1)-samples[:, 2:4].mean(1), axis=1)
        delta = np.linalg.norm(np.diff(samples.mean(axis=1), axis=0), axis=1)
        if (delta > gaps[1:]*.65).any() or (np.abs(np.diff(gaps)) > .42*gaps[1:]).any():
            raise Unclear("The view changed too quickly. Try one continuous shot.")
        # Fill only short gaps between detections. Symmetric smoothing
        # removes scale and rotation jitter without delaying head motion.
        times = np.arange(good[0], good[-1]+1)
        track = np.stack([np.interp(times, good, col) for col in samples.reshape(len(good), -1).T],
                         axis=1).reshape(-1, 12, 2).astype(np.float32)
        # A moving camera or a nod can change pixels even when no words
        # are mouthed. Check inner-lip separation relative to eye distance.
        eye = track[:, 4:6].mean(1)-track[:, 2:4].mean(1)
        gap = np.linalg.norm(eye, axis=1)
        opening = np.linalg.norm(track[:, 8]-track[:, 9], axis=1)/gap
        low, high = np.percentile(opening, (8, 92))
        if high-low < .045:
            raise Unclear(MOVEMENT)
        patches = []
        for i, (idx, current) in enumerate(zip(times, track)):
            radius = min(i, len(track)-i-1, 6)
            smooth = track[i-radius:i+radius+1].mean(axis=0)
            smooth += current.mean(axis=0)-smooth.mean(axis=0)
            mat = similarity(smooth[:8])
            if not np.isfinite(mat).all():
                raise Unclear(MOVEMENT)
            mouth = mat[:, :2]@smooth[6:].mean(0)+mat[:, 2]
            # Warp just the centre 88 × 88 of the canonical mouth crop.
            mat[:, 2] -= np.rint(mouth)-44
            patches.append(cv2.warpAffine(self.frames[idx], mat, (88, 88), flags=cv2.INTER_LINEAR))
        self.frames.clear()
        self.points.clear()
        return np.stack(patches)


class Reader:
    def __init__(self):
        settings = ort.SessionOptions()
        settings.intra_op_num_threads = 2
        settings.inter_op_num_threads = 1
        settings.add_session_config_entry("session.intra_op.allow_spinning", "0")
        settings.add_session_config_entry("session.inter_op.allow_spinning", "0")
        self.encoder = ort.InferenceSession(str(RUNTIME/"visual.onnx"), sess_options=settings,
                                           providers=["CPUExecutionProvider"])
        self.tokens = json.loads((RUNTIME/"tokens.json").read_text())
        if len(self.tokens) != PIECES or self.tokens[0] != "<blank>" or self.tokens[EOS] != "<eos>":
            raise ValueError("Unexpected visual speech vocabulary.")
        self.decoder = Decoder(RUNTIME/"decoder.f32", Language(RUNTIME/"language.f32"))

    def encode(self, patches):
        if patches.ndim != 3 or patches.shape[1:] != (88, 88) or not MIN_FRAMES <= len(patches) <= MAX_FRAMES:
            raise Unclear("Try a phrase between half a second and 16 seconds.")
        x = (patches.astype(np.float32)/255.-.421)/.165
        y, h = self.encoder.run(["log_probs", FEATURES], {"video": x[None, None]})
        if (y.shape != (len(x), PIECES) or h.shape != (1, len(x), 768) or
                not np.isfinite(y).all() or not np.isfinite(h).all()):
            raise Unclear(MOVEMENT)
        return y, h[0]

    def read(self, patches):
        lips = patches[:, 33:58, 20:68].astype(np.float32)
        if np.mean(lips.std(axis=0)) < 2.5:
            raise Unclear(MOVEMENT)
        logp, video = self.encode(patches)
        # The same mouth can score differently under reflection. Combine
        # frame probabilities and features before a single language search.
        other, flipped = self.encode(patches[:, :, ::-1])
        logp = np.logaddexp(logp, other)-np.log(2.)
        video = (video+flipped)*.5
        if not greedy(logp):
            raise Unclear(MOVEMENT)
        guesses = self.decoder.decode(video, logp)
        if not guesses or not guesses[0][1]:
            raise Unclear(MOVEMENT)
        readings = []
        for _, ids in guesses:
            text = " ".join(untokenize(ids, self.tokens).split())
            if text and text not in readings and len(text) <= 512:
                readings.append(text)
        if not readings:
            raise Unclear(MOVEMENT)
        return readings[:3]


def report(**event):
    print(json.dumps(event, ensure_ascii=True), flush=True)


def landmarker():
    vision = mp.tasks.vision
    config = vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(RUNTIME/"landmarks.task"),
                                         delegate=mp.tasks.BaseOptions.Delegate.CPU),
        num_faces=2, min_face_detection_confidence=.46, min_face_presence_confidence=.64)
    return vision.FaceLandmarker.create_from_options(config)


def run():
    if not verify():
        raise Unclear("Lip reading files are incomplete. Check bin/setup-lips.")
    track = Track()
    with landmarker() as detector:
        if sys.argv[1:] == ["--check"]:
            if detect(detector, np.zeros((HEIGHT, WIDTH, 4), np.uint8))[0] != "missing":
                raise Unclear("Unexpected face in blank video.")
            reader = Reader()
            logp, _ = reader.encode(np.zeros((MIN_FRAMES, 88, 88), dtype=np.uint8))
            if greedy(logp):
                raise Unclear("Unexpected response to blank video.")
            reader.decoder.decode(np.zeros((MIN_FRAMES, 768), dtype=np.float32), logp, width=1)
            report(available=True)
            return
        report(ready=True)
        while True:
            kind = sys.stdin.buffer.read(1)
            if kind == b"D":
                break
            if kind not in (b"F", b"P"):
                return
            raw = sys.stdin.buffer.read(SIZE)
            if len(raw) != SIZE:
                return
            frame = np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH, 4)
            status, points = detect(detector, frame)
            if kind == b"F":
                track.add(frame, status, points)
            report(face=status)
            del frame, raw
    patches = track.align()
    result = Reader().read(patches)
    report(readings=result)


if __name__ == "__main__":
    try:
        run()
    except Unclear as exc:
        report(error=str(exc))
        sys.exit(2)
    except Exception:
        report(error="Lip reading could not finish. Run paraglide doctor --check-lips.")
        sys.exit(1)
