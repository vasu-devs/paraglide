"""Locations, pins and integrity checks for the optional lip reader."""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT/".paraglide"/"lips"
FPS = 25
WIDTH, HEIGHT = 768, 576
MAX_SECONDS = 16
MAX_FRAMES = MAX_SECONDS*FPS
MIN_FRAMES = 12
MODEL = "https://huggingface.co/eschmechel/auto-avsr-lrs3-vsr-int8-onnx"
REVISION = "9359b251b8d9b8e2d63bada99013bb92eee3b087"
BASE = f"{MODEL}/resolve/{REVISION}"
LANDMARKS = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/"
             "face_landmarker/float16/1/face_landmarker.task")
CHECKPOINT = "https://huggingface.co/Amanvir/LRS3_V_WER19.1/resolve/c0b413f56b164565865a63f00774ee55a9738cc5/model.pth"
LANGUAGE = "https://huggingface.co/Amanvir/lm_en_subword/resolve/f4e39b6d0904b2a900c53a2fff0377796c797bdc/model.pth"

# Auto-AVSR's visual-only checkpoint. Only the suffix containing the six
# attention layers and the ZIP index is needed. The hash of the suffix was
# measured against the complete, SHA-256 verified upstream checkpoint.
SUFFIX_OFFSET = 708836368
SUFFIX = 293072574, "71141d0a3377ac4cf5e99dd134caa365007992d0508af1977dad5e74887a2b72"
ONNX = 203357712, "da02d72ee472eb3d7d50f7dd309bfe81973acb4cac8bb770dd86aa97872f195b"
WORDS = 215076928, "c75aa39020dec98f432c8689b145d3f4cc407d4daa90a0c64202386c34f83c18"
FEATURES = "/encoder/after_norm/LayerNormalization_output_0"
FILES = {
    "landmarks.task": (3758596, "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
    "tokens.json": (78452, "97f0f20cfebadaf51f7cdb9e7a26835fa0fbd6a956701434e899a4f9934d979c"),
    "visual.onnx": (203357785, "c32ac322f711684c761884f61763356ff3a5853e33f5122541017e339d46515d"),
    "decoder.f32": (257890020, "dff42b4899a1e802e5c4a8490f4dcecb0addf4b867b1c3d0b1f284821ac12ac6"),
    "language.f32": (214970596, "0ab8dffa6a383e50e72f5f50663187815e8943ec803ba247d8144417b13e8132"),
}
DEPS = ("mediapipe==1.4.0", "onnxruntime==1.32.0", "numpy==2.5.5", "onnx==1.23.2",
        "opencv-contrib-python==5.1.0.95")


def python(folder=RUNTIME):
    return folder/".venv"/"bin"/"python"


def matches(path, spec, offset=0):
    length, expected = spec
    if path.is_symlink() or not path.is_file() or path.stat().st_size != offset+length:
        return False
    sha = hashlib.sha256()
    with path.open("rb") as f:
        f.seek(offset)
        for block in iter(lambda: f.read(1024*1024), b""):
            sha.update(block)
    return sha.hexdigest() == expected


def verify(folder=RUNTIME):
    return all(matches(folder/name, spec) for name, spec in FILES.items())


def installed():
    return python().is_file() and all((RUNTIME/name).is_file() for name in FILES)


if __name__ == "__main__":
    # Run only at install, using the isolated environment. Expose the
    # existing final encoder features as a second output for attention.
    import sys
    import onnx

    source, dest = map(Path, sys.argv[1:])
    if not matches(source, ONNX):
        sys.exit("Unexpected encoder weights.")
    graph = onnx.load(source, load_external_data=False)
    graph.graph.output.append(onnx.helper.make_tensor_value_info(FEATURES, onnx.TensorProto.FLOAT, [1, "T", 768]))
    with dest.open("xb") as f:
        f.write(graph.SerializeToString(deterministic=True))
