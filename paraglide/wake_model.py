"""Pinned English keyword spotter. Importing this file needs no ML packages."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT/".paraglide"/"wake"
MODEL = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/{MODEL}.tar.bz2"
ARCHIVE = 17626723, "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a"
SUFFIX = "-epoch-12-avg-2-chunk-16-left-64.onnx"
FILES = {
    "encoder"+SUFFIX: (12174219, "063fbc1aeae8a9b574607a331a00e60371846ef9eaa3c1d9ea48176665dfc693"),
    "decoder"+SUFFIX: (1063189, "f61ebd3eed3773a44d088d53dfae92dbb6aec4839f4dcaee2d402414741663a3"),
    "joiner"+SUFFIX: (642462, "0d7a37e749d8055223029318d6ffae82db1dae2d315d0892a68ba5dad17c1d2d"),
    "tokens.txt": (5006, "fd2ded4050a55d2b1578870ba8697d02371980217806b7558bd0a5cc60f3ba53"),
    "bpe.model": (244837, "c8a2a0129c4ab8e463164c142f82d25649661b122c8cd0b7aab5c9e80b90ad24"),
}
DEPS = ("sherpa-onnx==2.0.4", "sherpa-onnx-core==2.0.4", "sentencepiece==0.2.3")
DEFAULT = "Hey Glide"
NAMES = (DEFAULT, "Hey ParaGlide", "Hey Para Glide")
SETUP = "Voice wake needs its offline detector. Run bin/setup-wake."


def validate(phrase):
    if len(phrase) > 32 or not re.fullmatch(r"[a-zA-Z]+(?: [a-zA-Z]+){1,3}", phrase):
        raise ValueError("Use two to four English words with letters and spaces, up to 32 characters.")
    return phrase


def matches(path, spec):
    try:
        return (path.is_file() and not path.is_symlink() and path.stat().st_size == spec[0]
                and sha256(path.read_bytes()).hexdigest() == spec[1])
    except OSError:
        return False


def installed(folder=RUNTIME):
    return (all((folder/"deps"/package).is_dir() for package in ("sherpa_onnx", "sentencepiece"))
            and all(matches(folder/name, spec) for name, spec in FILES.items()))


def load(folder=RUNTIME, phrase=""):
    """Initialize and actually run the native model before opening the recorder."""
    if not installed(folder):
        raise ValueError(SETUP)
    names = (validate(phrase),) if phrase else NAMES
    import numpy as np
    sys.path.insert(0, str(folder/"deps"))
    try:
        import sherpa_onnx
        import sentencepiece
        pieces = sentencepiece.SentencePieceProcessor(model_file=str(folder/"bpe.model"))
        encoded = [pieces.encode(name.upper(), out_type=str) for name in names]
        # sherpa expects a filename. Give it an anonymous, RAM-backed Linux
        # file, avoiding persistent preferences and any shared writable path.
        with os.fdopen(os.memfd_create("paraglide-wake"), "w", encoding="utf8") as keywords:
            for tokens in encoded:
                keywords.write(" ".join(tokens)+" @wake\n")
            keywords.flush()
            # More paths preserve rare multi-token words. A wide beam also
            # admits more sound-alikes of short names such as Glide.
            long_name = bool(phrase) and len(encoded[0]) >= 6
            detector = sherpa_onnx.KeywordSpotter(
                tokens=str(folder/"tokens.txt"), keywords_file=f"/proc/self/fd/{keywords.fileno()}",
                encoder=str(folder/("encoder"+SUFFIX)), decoder=str(folder/("decoder"+SUFFIX)),
                joiner=str(folder/("joiner"+SUFFIX)), num_threads=1, provider="cpu",
                max_active_paths=48 if long_name else 32, keywords_score=1.6,
                keywords_threshold=.08, num_trailing_blanks=0,
            )
        stream = detector.create_stream()
        stream.accept_waveform(16000, np.zeros(16000, dtype="float32"))
        if not detector.is_ready(stream):
            raise ValueError("No samples received.")
        detector.decode_stream(stream)
        result = detector.keyword_spotter.get_result(stream)
        if result.keyword or result.timestamps:
            raise ValueError("Unexpected trigger on silence.")
        return detector
    except Exception as exc:
        raise ValueError(SETUP) from exc
    finally:
        sys.path.pop(0)
