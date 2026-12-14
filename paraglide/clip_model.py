"""Verify the optional, offline CLIP encoders. No network calls."""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT/".paraglide"/"clip"
REPO = "Xenova/clip-vit-base-patch32"
REVISION = "6b7c523703ae26e39be4b03774966f8571c7f523"
# Each entry is an immutable upstream path, byte length and SHA-256.
FILES = {
    "tokenizer.json": (2224119, "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd"),
    "onnx/text_model_quantized.onnx": (
        64504507, "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a"),
    "onnx/vision_model_quantized.onnx": (
        89117001, "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"),
}


def verify(folder=MODEL):
    for name, (size, digest) in FILES.items():
        path = folder/Path(name).name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            return False
        hashed = hashlib.sha256()
        with path.open("rb") as f:
            for data in iter(lambda: f.read(1024*1024), b""):
                hashed.update(data)
        if hashed.hexdigest() != digest:
            return False
    return True
