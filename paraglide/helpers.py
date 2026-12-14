"""Resolve optional programs without changing PATH or the host environment."""
from __future__ import annotations

import os
from pathlib import Path
import shutil

HOME = Path(__file__).resolve().parents[1]/".paraglide"
GROUP = {"Xvfb":"control", "openbox":"control", "tesseract":"ocr"}


def helper(name):
    path = shutil.which(name)
    if path:
        return path
    if name in GROUP:
        path = HOME/GROUP[name]/"usr/bin"/name
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def environment(name, base):
    result = dict(base)
    if name not in GROUP:
        return result
    root = HOME/GROUP[name]
    if helper(name) != str(root/"usr/bin"/name):
        return result
    if name == "openbox":
        result["LD_LIBRARY_PATH"] = str(root/"usr/lib")
        result["XDG_DATA_DIRS"] = f"{root}/usr/share:/usr/local/share:/usr/share"
        result["XDG_CONFIG_DIRS"] = f"{root}/etc/xdg:/etc/xdg"
    if name == "tesseract":
        result["TESSDATA_PREFIX"] = str(root/"usr/share/tessdata")
        result["LD_LIBRARY_PATH"] = str(root/"usr/lib")
    return result
