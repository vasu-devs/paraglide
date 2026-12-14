"""Location and checksum of the optional offline MediaPipe task."""
from __future__ import annotations

import hashlib
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[1]/".paraglide"/"gestures"
URL = "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task"
SIZE = 8373440
SHA256 = "97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482"
PACKAGE = "mediapipe==1.4.0"


def verify(folder=RUNTIME):
    path = folder/"hand.task"
    return (not path.is_symlink() and path.is_file() and path.stat().st_size == SIZE
            and hashlib.sha256(path.read_bytes()).hexdigest() == SHA256)


def python(folder=RUNTIME):
    return folder/".venv"/"bin"/"python"
