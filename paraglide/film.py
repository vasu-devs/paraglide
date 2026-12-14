"""Non-destructive, single-source video edits. All positions are source time."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata

from .intent import Problem, strip_intro, unquote

# No network, playlists, shell expansion or arbitrary filter expressions.
LIMITS = ["-protocol_whitelist", "file,pipe",
          "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,ogg"]
NUM = r"[+-]?(?:\d{1,4}(?:\.\d{1,3})?|\.\d{1,3})"
UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
         "fifteen sixteen seventeen eighteen nineteen").split()
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
VALUES = {word: i for i, word in enumerate(UNITS)}
VALUES.update({word: i*10 for i, word in enumerate(TENS) if word})


def number_words(text):
    def convert(match):
        a, b = match[1], match[2]
        n = VALUES[a]
        if b and n >= 20 and n % 10 == 0 and 0 < VALUES[b] < 10:
            return str(n+VALUES[b])
        return str(n) + ((" "+str(VALUES[b])) if b else "")
    words = "|".join(VALUES)
    return re.sub(rf"\b({words})(?:[ -]({words}))?\b", convert, text)


def seconds(text):
    value = number_words(text.strip().casefold().rstrip(" .,!?"))
    if re.search(r"\band$", value):
        raise Problem("The time is incomplete. Include the remaining seconds.")
    if re.fullmatch(r"\d{1,6}(?:\.\d{1,3})?", value):
        return float(value)
    if re.fullmatch(r"(?:\d{1,3}:)?\d{1,3}:\d\d(?:\.\d{1,3})?", value):
        parts = list(map(float, value.split(":")))
        if all(n < 60 for n in parts[1:]):
            return sum(n*60**i for i, n in enumerate(reversed(parts)))
    else:
        value = re.sub(r"(?:,|\band\b)", " ", value)
        match = re.fullmatch(r"\s*(?:(\d{1,3})\s*(?:hours?|hrs?|h))?\s*"
                             r"(?:(\d{1,4})\s*(?:minutes?|mins?|m))?\s*"
                             r"(?:(\d{1,5}(?:\.\d{1,3})?)\s*(?:seconds?|secs?|s))?\s*", value)
        if match and any(match.groups()):
            return sum(float(v or 0)*n for v, n in zip(match.groups(), (3600, 60, 1)))
    raise Problem("Use a time like 01:25, 20 seconds or 1 minute and 25 seconds.")


def timecode(n):
    ms = round(n*1000)
    minutes, ms = divmod(ms, 60_000)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours:02}:" if hours else "") + f"{minutes:02}:{ms//1000:02}.{ms%1000:03}"


def movie_name(text):
    text = unicodedata.normalize("NFC", unquote(text)).strip()
    if text.casefold().endswith(".mp4"):
        text = text[:-4]
    if (not text or text.startswith(".") or len(text.encode()) > 160
            or any(c in "/\\" or unicodedata.category(c)[0] == "C" for c in text)):
        raise Problem("Choose a short filename with no path or hidden characters.")
    return text + ".mp4"


def identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@dataclass(frozen=True)
class Source:
    path: Path
    fingerprint: tuple
    duration: float
    width: int
    height: int
    fps: float
    audio: bool

    def verify(self):
        try:
            if self.fingerprint == identity(self.path):
                return
        except OSError:
            pass
        raise Problem("The source video changed or went away. Reopen it before continuing.")


def probe(path):
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise Problem("Install FFmpeg, including ffprobe, for local video editing.")
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise Problem("Choose a local video file.")
    try:
        fingerprint = identity(path)
        result = subprocess.run(["ffprobe", "-v", "error", *LIMITS, "-show_entries",
                                 "format=duration:stream=codec_type,duration,width,height,avg_frame_rate:"
                                 "stream_disposition=attached_pic:stream_side_data=rotation", "-of", "json", str(path)],
                                check=True, capture_output=True, timeout=8)
        info = json.loads(result.stdout)
        streams = info["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video"
                     and not s.get("disposition", {}).get("attached_pic"))
        audio = any(s.get("codec_type") == "audio" for s in streams)
        duration = float(video.get("duration") or info["format"]["duration"])
        width, height = video["width"], video["height"]
        if any(int(data.get("rotation", 0)) % 180 == 90 for data in video.get("side_data_list", [])):
            width, height = height, width
        fps = float(Fraction(video["avg_frame_rate"]))
        if not (0 < fps <= 240 and .08 <= duration <= 86400 and min(width, height) >= 16
                and width*height <= 36_000_000):
            raise ValueError
    except (KeyError, StopIteration, OSError, TypeError, ValueError, ZeroDivisionError, subprocess.SubprocessError):
        raise Problem("Can't read this video. Try a local MP4, MOV, MKV or WebM with a known duration.") from None
    return Source(path, fingerprint, duration, width, height, fps, audio)


@dataclass(frozen=True)
class Edit:
    start: float
    end: float
    cut: float | None = None
    zoom: float = 100
    saturation: float = 100
    exposure: float = 0
    gain: float = 0
    x: float = 50
    y: float = 50

    @property
    def length(self):
        return self.end-self.start

    @property
    def summary(self):
        return (f"Zoom {self.zoom:g}%    Saturation {self.saturation:g}%    "
                f"Exposure {self.exposure:+g}    Audio {self.gain:+g} dB")

    def filters(self, source):
        chain = []
        if self.zoom != 100:
            crop = 100/self.zoom
            # Clamp the crop to the input when the centre is near an edge.
            x = min(1-crop, max(0, self.x/100-crop/2))
            y = min(1-crop, max(0, self.y/100-crop/2))
            chain.append(f"crop=iw*{crop:.8f}:ih*{crop:.8f}:iw*{x:.8f}:ih*{y:.8f}")
        if self.saturation != 100:
            chain.append(f"eq=saturation={self.saturation/100:.5f}")
        if self.exposure:
            chain.append(f"exposure=exposure={self.exposure:.4f}")
        return chain

    def input_args(self, source, at=None):
        source.verify()
        start = self.start if at is None else at
        return ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-filter_threads", "1",
                "-threads", "1", *LIMITS, "-ss", f"{start:.6f}", "-t", f"{self.end-start:.6f}",
                "-i", str(source.path)]

    def export_args(self, source, path, name):
        video = self.filters(source)
        video.extend([f"scale={source.width//2*2}:{source.height//2*2}:flags=lanczos", "format=yuv420p"])
        args = [*self.input_args(source), "-map", "0:V:0", "-vf", ",".join(video),
                "-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast", "-crf", "18"]
        if source.audio:
            args += ["-map", "0:a:0", "-af", f"volume={self.gain:g}dB", "-c:a", "aac", "-b:a", "192k"]
        return [*args, "-map_metadata", "-1", "-map_chapters", "-1", "-metadata", f"title={name[:-4]}",
                "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", "-y", str(path)]


class Timeline:
    """In-memory edit history. A seek alone never uses up an undo step."""
    def __init__(self, source):
        self.source = source
        self.position = 0.
        self.edit = Edit(0., source.duration)
        self.history = deque(maxlen=64)
        self.future = deque(maxlen=64)
        self.last_control = "zoom"

    def seek(self, value):
        if not self.edit.start <= value <= self.edit.end:
            raise Problem(f"Use a time between {timecode(self.edit.start)} and {timecode(self.edit.end)}.")
        self.position = min(value, max(self.edit.start, self.edit.end-1/self.source.fps))

    def change(self, op, value=None):
        before, pos = self.edit, self.position
        if op in ("undo", "redo"):
            source, target = (self.history, self.future) if op == "undo" else (self.future, self.history)
            if not source:
                raise Problem(f"No video edit to {op}.")
            target.append((before, pos))
            self.edit, self.position = source.pop()
            return
        if op == "reset":
            after, pos = Edit(0., self.source.duration), 0.
        elif op == "cut":
            pos = self.position if value is None else value
            if not before.start < pos < before.end:
                raise Problem("Place the playhead strictly inside the clip first.")
            after = replace(before, cut=pos)
        elif op in ("before", "after", "trim"):
            if op == "trim":
                a, b = value
            else:
                if before.cut is None:
                    raise Problem("Cut at a time first.")
                a, b = (before.start, before.cut) if op == "before" else (before.cut, before.end)
            if not 0 <= a < b <= self.source.duration or b-a < max(.08, 1/self.source.fps):
                raise Problem("Select a longer range inside the source video.")
            after, pos = replace(before, start=a, end=b, cut=None), a
        elif op == "centre":
            x, y = value
            if not 0 <= x <= 100 or not 0 <= y <= 100:
                raise Problem("Use a centre between 0 and 100 on each axis.")
            after = replace(before, x=x, y=y)
        else:
            if op == "more":
                op = self.last_control
                value += getattr(before, op)
            limits = {"zoom": (100, 400), "saturation": (0, 300), "exposure": (-3, 3), "gain": (-48, 12)}
            if op not in limits:
                raise Problem("Unknown video control.")
            lo, hi = limits[op]
            if not math.isfinite(value) or not lo <= value <= hi:
                raise Problem(f"Use {op} between {lo} and {hi}.")
            if op == "gain" and not self.source.audio:
                raise Problem("There is no audio track in this video.")
            after = replace(before, **{op: value})
            self.last_control = op
        if before != after:
            self.history.append((before, self.position))
            self.future.clear()
            self.edit = after
        self.seek(pos)


def edit_command(original, timeline):
    """Return a typed operation. Never interpolate the instruction in FFmpeg."""
    raw = strip_intro(original).strip()
    s = raw.rstrip(" .!?").casefold()
    if s in {"play", "play it", "play video", "resume", "play the clip", "play that"}:
        return "play", None
    if s in {"play muted", "silent preview", "preview silently"}:
        return "silent", None
    if s in {"pause", "pause video", "pause playback", "pause it"}:
        return "pause", None
    if s in {"undo", "undo that", "no, i don't like that. go back", "go back", "revert that"}:
        return "undo", None
    if s in {"redo", "redo that"}:
        return "redo", None
    if s in {"reset edits", "reset video", "restore original"}:
        return "reset", None
    if s in {"start over", "jump to start", "go to the beginning", "go to start"}:
        return "seek", timeline.edit.start
    if s in {"next frame", "previous frame"}:
        return "seek", timeline.position + (1 if s.startswith("next") else -1)/timeline.source.fps
    if s in {"next scene", "previous scene", "find cuts", "detect scenes", "find scenes"}:
        return "scenes", s.split()[0]
    if s in {"next match", "another match", "previous match", "first match", "clear matches"}:
        return "match", s.split()[0]
    if m := re.fullmatch(r"(?:find|locate|show me|look for|go to|search for) (?:a |the )?"
                         r"(?:shot|scene|moment|part|point|spot|frame)(?: in (?:the |this )?(?:video|clip))? "
                         r"(?:showing|of|with|when|where(?: there's| there is| you see)?) (.+)", s):
        query = unquote(m[1]).strip()
        if not 2 <= len(query) <= 180 or not query.isprintable():
            raise Problem("Describe a shot in 2 to 180 characters.")
        return "search", query
    if s in {"cut here", "cut there", "cut", "split here", "cut at the playhead"}:
        return "cut", timeline.position
    if s in {"keep before the cut", "keep the first part", "keep before", "keep the beginning"}:
        return "before", None
    if s.replace(", and ", " and ") in {"keep after the cut", "keep the second part", "keep after", "keep the rest",
             "move the rest to a new sequence", "take what we just cut and move it to a new sequence"}:
        return "after", None
    if m := re.fullmatch(r"(?:trim|select|keep)(?: the (?:clip|video))? (?:from )?(.+?) (?:to|through|until) (.+)", s):
        return "trim", (seconds(m[1]), seconds(m[2]))
    if m := re.fullmatch(r"(?:put|set|move)(?: the)? playhead (?:at|to|on|about) (.+)|"
                         r"(?:seek|skip|go|jump)(?: to)? (.+)|cut (?:at|from) (.+)", s):
        stamp = m[1] or m[2] or m[3]
        cut = re.search(r"[, .!]+(?:and )?cut (?:there|here)$", stamp)
        stamp = stamp[:cut.start()] if cut else stamp
        if d := re.fullmatch(r"(back|backwards|forward|ahead) (.+)", stamp):
            return "seek", timeline.position + seconds(d[2])*(-1 if d[1].startswith("back") else 1)
        return "cut" if cut or m[3] else "seek", seconds(stamp)
    if m := re.fullmatch(r"(?:export|save)(?: the| this| that)?(?: video| clip| movie)?"
                         r"(?: (?:as|and (?:title|name) it|called|to) (.+))?[.!?]?", raw, re.I):
        return "export", movie_name((m[1] or timeline.source.path.stem+" edited").rstrip(" .!?"))
    if s in {"open that clip", "open export", "open the export", "review export", "open the exported video"}:
        return "open_export", None
    s = number_words(s)
    if m := re.fullmatch(r"(?:i want to )?(?:play with|adjust|change) (?:the )?(saturation|exposure|zoom)"
                         r"[,.] (?:let's |let us )?(?:set|put) it (?:at|to) (.+)", s):
        s = m[1]+" "+m[2]
    if m := re.fullmatch(r"(?:center|centre|focus|anchor)(?: the zoom)? (?:at|on) (\d+)%?[, ]+(\d+)%?", s):
        return "centre", (int(m[1]), int(m[2]))
    if m := re.fullmatch(rf"zoom (in|out)(?: (?:by )?({NUM})\s*(?:%|percent)?)?(?: a little(?: bit)?)?", s):
        return "zoom", timeline.edit.zoom + (float(m[2] or 10)*(1 if m[1] == "in" else -1))
    if m := re.fullmatch(rf"(?:do |go )?({NUM}) (more|less)", s):
        return "more", float(m[1])*(1 if m[2] == "more" else -1)
    if m := re.fullmatch(rf"(?:set |put |change |make )?(?:the )?(exposure|saturation|zoom|volume|gain|audio)"
                         rf"(?: level)?(?: to| at| of)? ({NUM})\s*(?:%|percent|db|decibels?|stops?)?", s):
        return {"volume": "gain", "audio": "gain"}.get(m[1], m[1]), float(m[2])
    if m := re.fullmatch(rf"(raise|boost|lower|reduce|increase|decrease|turn up|turn down)"
                         rf" (?:the )?(volume|gain|audio|saturation|exposure|zoom)(?: by)? ({NUM})\s*"
                         rf"(?:%|percent|db|decibels?|stops?)?", s):
        op = {"volume": "gain", "audio": "gain"}.get(m[2], m[2])
        scale = -1 if m[1] in ("lower", "reduce", "decrease", "turn down") else 1
        return op, getattr(timeline.edit, op)+scale*float(m[3])
    return None
