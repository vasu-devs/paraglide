"""Limit a goal to its initial window and the other apps the user names."""
from __future__ import annotations

import re
import time
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import Path

from .controls import PRIVATE, Target, norm
from .goals import read_only
from .intent import Problem, strip_intro


def words(text):
    return " ".join(re.findall(r"\w+", norm(text)))


def aliases(target):
    title = target.title.strip(" *•")
    app = target.app.removesuffix(".py").rsplit(".", 1)[-1]
    document = re.split(r" (?:—|–|-) ", title)[0]
    return {words(name) for name in (title, app, app.removeprefix("gnome-"),
                                     Path(document.partition(" (")[0]).stem) if name}


def destination(target, request):
    """Respect a named destination without relying on the model to infer direction."""
    text = words(request)
    return any(re.search(r"\b(?:into|in|to|inside|on) (?:the )?" + re.escape(name)
                         + r"(?:(?: please)?$| (?:with|using|from|based on|and then|then)\b)",
                         text) for name in aliases(target) if len(name) > 2)


def source_only(target, request):
    """Keep explicitly identified source material out of the set of writable destinations."""
    text = words(request)
    for name in aliases(target):
        if len(name) < 3:
            continue
        key = re.escape(name)
        if (re.search(r"\b(?:from|according to|based on) (?:the )?" + key + r"\b", text)
                or re.search(r"\b(?:notes|text|source|details|data|material|itinerary|information|content|"
                             r"report|message|document|instructions) (?:from|in|on) (?:the )?" + key
                             + r" (?:to|and|then|into)\b", text)):
            return True
    return False


def mentioned(windows, text):
    """Match whole app names and unique titles. Never ask the model to pick a window."""
    words_spoken = " " + words(text) + " "
    tokens = words_spoken.split()
    compounds = {"".join(tokens[i:i+size]) for size in (2, 3) for i in range(len(tokens)-size+1)}
    names = defaultdict(set)
    for target in windows:
        app = words(target.app.removesuffix(".py").rsplit(".", 1)[-1])
        for key in aliases(target):
            # Whisper may separate a compound name ("Mousepad" -> "mouse pad").
            joined = key == app and len(key) >= 6 and key in compounds
            if len(key) > 2 and (" " + key + " " in words_spoken or joined):
                # Avoid choosing a window on a stray word like "notes".
                if (len(key.split()) == 1 and key != app and
                        not re.search(r"\b(?:in|from|using|into|on|to|with|of|open) (?:the )?"
                                      + re.escape(key) + r"\b", words_spoken)):
                    continue
                names[key].add(target)
    result = {next(iter(group)) for group in names.values() if len(group) == 1}
    for group in names.values():
        if len(group) > 1 and not group.intersection(result):
            raise Problem("Several windows match. Please say the full title of the one you want.")
    return [t for t in windows if t in result]


def fingerprint(views):
    return tuple((s.target, s.truncated, s.protected, tuple(c.fingerprint for c in s.controls)) for s in views)


def draft_heading(title, body):
    """GNOME Text Editor titles an unsaved draft with its first few words."""
    suffix = " (Draft) - Text Editor"
    if not title.endswith(suffix):
        return False
    heading = title.removesuffix(suffix)
    if not body:
        return heading == "New Document"
    words = " ".join(re.findall(r"[^\W_]+", body))
    return heading == words or (len(heading) >= 20 and words.startswith(heading + " "))


def renamed_draft(target, snapshot, edit):
    """Allow a content-derived title only on readback of the exact approved edit."""
    if target.app != "gnome-text-editor" or not edit or snapshot.truncated or snapshot.protected:
        return False
    field, text = edit
    if (field.role != "text" or field.name or "fill" not in field.ops
            or not draft_heading(target.title, field.value)
            or not draft_heading(snapshot.target.title, text)):
        return False
    # A different tab can have the same text and window. Its editable object
    # must still have the original accessibility path, role and operations.
    fields = [c.fingerprint for c in snapshot.controls if "fill" in c.ops]
    return fields == [replace(field, value=text).fingerprint]


class Workspace:
    """Keep identities stable throughout a turn, including a spoken revision."""
    def __init__(self, task):
        self.task = task
        self.desktop = task.desktop
        self.targets = []

    def launch(self, turn):
        """Resolve an explicit launch in the user's own words before involving a model."""
        if any(self.task.opts.get(k) for k in ("web", "control", "pinned")) or "windows" in turn:
            return turn
        match = re.fullmatch(r"(?:open|launch|start) ([\w +.-]{2,64}?)(?:,\s*|\s+(?:and|then)\s+)"
                             r"(?:(?:and|then) )?(.+)", strip_intro(turn["request"]), re.I | re.S)
        if not match:
            return turn
        from .task import installed_apps
        name, request = match.groups()
        candidates = installed_apps(name)
        if not candidates:
            return turn  # "Open the results" can still refer to an in-app control.
        if len(candidates) != 1:
            raise Problem("More than one app has that launcher name. Open the one you want first.")
        app = candidates[0]
        if hasattr(type(app), "get_boolean") and type(app).get_boolean(app, "Terminal"):
            raise Problem("Choose a graphical app.")

        def find():
            key = words(name)
            return [t for t, _, _ in self.desktop.windows() if key in aliases(t)
                    and not PRIVATE.search(t.title)]

        matches = find()
        if not matches:
            self.task.approve(f"Open {app.get_display_name()} for this task?\n{app.get_id()}")
            self.task.send("working", text="Opening")
            if not app.launch([], None):
                raise Problem("The desktop declined the launch.")
            for _ in range(40):
                time.sleep(.2)
                matches = find()
                if matches:
                    break
        if len(matches) != 1:
            raise Problem("I couldn't verify one matching app window. Choose the window and try again.")
        self.task.target = matches[0]
        self.task.send("opened", text=request)
        return dict(turn, request=request)

    def select(self, turn, document=False):
        previous = [Target(**t) for t in turn.get("windows", [])]
        if "windows" in turn:
            self.targets = previous
            return
        if self.task.opts.get("web") or self.task.opts.get("control") or self.task.opts.get("pinned"):
            self.targets = [self.desktop.observe(self.task.target).target]
            return
        user = " ".join([turn["request"], *turn.get("changes", [])])
        windows = [t for t, _, _ in self.desktop.windows() if not PRIVATE.search(t.title)]
        matches = mentioned(windows, user)
        contextual = re.search(r"\b(?:this|these|here|on screen|screen|window|current|active|open|"
                               r"the notes|my notes|from the|based on|using the|selected|visible)\b", user, re.I)
        # Creative work can start with no active app at all. Do not include
        # unrelated app data in a new file or a revision of an earlier draft.
        if ((document and (matches or turn.get("draft") or not contextual))
                or (matches and (turn.get("transfer") or read_only(user)))):
            self.targets = matches
        else:
            if self.task.target or len(matches) < 2:
                try:
                    active = self.desktop.choose(self.task.target)[0]
                except Problem:
                    if self.task.target or (not matches and contextual):
                        raise
                else:
                    if active in windows and active not in matches:
                        self.targets.append(active)
            self.targets.extend(matches)
        if len(self.targets) > 3:
            raise Problem("Please limit this task to three named windows.")
        if len({norm(t.label) for t in self.targets}) != len(self.targets):
            raise Problem("I need distinct window titles to tell these apps apart.")
        if contextual and not self.targets and not turn.get("draft"):
            raise Problem("I can't see that material. Choose an accessible window or include the details.")

    def identities(self):
        return [asdict(t) for t in self.targets]

    def read(self, allow_dirty=None, *, edit=None):
        views = []
        for i, target in enumerate(self.targets):
            snap = self.desktop.observe(target)
            if snap.target != target:
                if (target != allow_dirty or (target.pid, target.path, target.app) !=
                        (snap.target.pid, snap.target.path, snap.target.app)):
                    raise Problem("The selected document changed. Please check the window.")
                if (target.title.strip("* •") != snap.target.title.strip("* •")
                        and not renamed_draft(target, snap, edit)):
                    raise Problem("The selected document changed. Please check the window.")
                self.targets[i] = snap.target
            views.append(snap)
        return views

    def unchanged(self, expected):
        views = self.read()
        if fingerprint(expected) != fingerprint(views):
            raise Problem("The source or destination changed during review. Ask again for a fresh draft.")
        return views
