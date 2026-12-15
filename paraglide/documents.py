"""Publish one new, private UTF-8 text note. No model-controlled paths."""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
import secrets

from .intent import Problem


def publish(folder, text):
    data = (text.rstrip() + "\n").encode("utf-8")
    if len(data) > 12000 or not data.strip() or b"\x00" in data:
        raise Problem("The note was empty or too large to save.")
    root = Path(folder).expanduser()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        token = secrets.token_hex(5)
        name = dt.datetime.now().strftime("Note-%Y%m%d-%H%M%S-") + token + ".txt"
        temporary = "." + token + ".part"
        handle = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600,
                         dir_fd=directory)
        try:
            with os.fdopen(handle, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory), "rb") as saved:
                if saved.read(len(data)+1) != data:
                    raise Problem("I couldn't verify the saved note. Check the export folder.")
        finally:
            os.unlink(temporary, dir_fd=directory)
    finally:
        os.close(directory)
    return root/name
