"""Undoable, local annotation state. Geometry uses fractions of the monitor."""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, replace

from .controls import norm
from .intent import Command, Problem, strip_intro

HELP = ("“Can you hear me?”   ·   “Make it bigger”\n"
        "“Show controls”   ·   “Circle Send”\n"
        "“Draw a clock”   ·   “Clear”")


@dataclass(frozen=True)
class Mark:
    kind: str
    box: tuple[float, float, float, float]
    text: str = ""
    color: str = "#4FCFEC"


@dataclass(frozen=True)
class State:
    text: str = ""
    ink: str = "#FFFFFF"
    paper: str = "#101719"
    scale: float = 1.
    marks: tuple[Mark, ...] = ()
    clock: str = ""
    ticks: bool = False
    seconds: bool = False
    suggestions: bool = False
    progress: int = 0
    diagram: tuple[tuple[str, int], ...] = ()
    mapping: bool = False
    grid: bool = False
    checklist: tuple[tuple[str, bool], ...] = ()


def items(s):
    return [item.strip() for item in re.split(r",\s*(?:and )?|\s+and\s+|\s*;\s*", s, flags=re.I)
            if item.strip()]


def diagram(s: str) -> tuple:
    if re.search(r"(?:->|→|\s+to\s+)", s):
        labels = re.split(r"\s*(?:->|→|\s+to\s+)\s*", s)
        result = [(label.strip(), i - 1) for i, label in enumerate(labels)]
    else:
        root, *branches = re.split(r"\s+with\s+|\s*:\s*|\s+into\s+", s, maxsplit=1, flags=re.I)
        labels = items(branches[0]) if branches else []
        result = [(root, -1)] + [(label, 0) for label in labels]
    return validate_tree(result)


def validate_tree(nodes):
    if not 1 <= len(nodes) <= 14 or any(not name or len(name) > 52 for name, _ in nodes):
        raise Problem("Use at most 14 short diagram labels, each up to 52 characters.")
    layers = []
    for i, (_, parent) in enumerate(nodes):
        if not (-1 <= parent < i) or (parent < 0 and i):
            raise Problem("The diagram needs a single root.")
        layers.append(0 if parent < 0 else layers[parent]+1)
    if max(layers) > 5 or any(layers.count(layer) > 5 for layer in layers):
        raise Problem("Keep each level to five branches and the diagram to six levels.")
    return tuple(nodes)


def extend_tree(tree, parent, labels):
    match = [i for i, (label, _) in enumerate(tree) if norm(label) == norm(parent)]
    if len(match) != 1:
        raise Problem("Choose one existing branch by name.")
    nodes = list(tree)
    existing = {norm(label) for label, p in tree if p == match[0]}
    for label in labels:
        if label and norm(label) not in existing:
            nodes.append((label, match[0]))
            existing.add(norm(label))
    return validate_tree(nodes)


def map_sentence(tree, sentence):
    """Listen for named branches without turning conversation into app actions."""
    def label(s):
        return re.sub(r"^(?:the|an?)\s+", "", s.strip(" .,:!?"), flags=re.I)
    text = strip_intro(sentence).strip(" .?!")
    root = tree[0][0]
    if m := re.fullmatch(r"(?:the )?(?:(?:main|key|first|\d+|two|three|four|five) )*"
                         r"(?:components|parts|branches|steps|stages|topics|sections) (?:are|include) (.+)", text, re.I):
        parent, children = root, m[1]
    elif m := re.fullmatch(r"under (.+?)(?:,? (?:we have|there are|add|put|list)|,) (.+)", text, re.I):
        parent, children = label(m[1]), m[2]
    elif m := re.fullmatch(r"(.+?) (?:has|includes|contains|uses|depends on|consists of|"
                           r"branches into|is made up of|is split into) (.+)", text, re.I):
        parent, children = label(m[1]), m[2]
    else:
        return tree
    if sum(norm(parent) == norm(name) for name, _ in tree) != 1:
        return tree
    labels = [label(s) for s in items(children)]
    return extend_tree(tree, parent, labels)


def contrast(c):
    def linear(v):
        return v / 12.92 if v <= .04045 else ((v+.055)/1.055)**2.4
    return sum(k*linear(int(c[i:i+2], 16)/255) for k, i in zip((.2126,.7152,.0722), (1,3,5)))


def contrasting(c):
    return "#101719" if contrast(c) > .19 else "#FFFFFF"


class Scene:
    def __init__(self):
        self.state = State()
        self.history = deque(maxlen=24)

    def set(self, state):
        if self.state != state:
            self.history.append(self.state)
            self.state = state

    def say(self, text):
        self.set(replace(self.state, text=text[:2000]))

    def annotate(self, marks, text=""):
        self.set(replace(self.state, marks=tuple(marks), text=text))

    def listen_to_map(self, text):
        if not self.state.mapping:
            return
        tree = self.state.diagram
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            tree = map_sentence(tree, sentence)
        self.set(replace(self.state, diagram=tree))

    def do(self, cmd: Command):
        s = self.state
        op = cmd.op
        if op == "clear":
            self.set(State())
        elif op == "grid":
            self.set(replace(s, grid=cmd.text == "show", text=""))
        elif op == "undo":
            if not self.history:
                raise Problem("There isn't an earlier overlay to restore.")
            self.state = self.history.pop()
        elif op in ("hear", "answer", "help"):
            self.say({"hear": "Yes, I can hear you.", "help": HELP}.get(op, cmd.text))
        elif op == "style":
            ink = s.ink if cmd.target == "background" else cmd.text
            paper = cmd.text if cmd.target == "background" else s.paper
            a, b = sorted((contrast(ink), contrast(paper)))
            if (b+.05)/(a+.05) < 3.5:
                if cmd.target == "background":
                    ink = contrasting(paper)
                else:
                    paper = contrasting(ink)
            marks = list(s.marks)
            if not s.text and marks and cmd.target != "background":
                marks[-1] = replace(marks[-1], color=cmd.text)
            self.set(replace(s, ink=ink, paper=paper, marks=tuple(marks)))
        elif op == "size":
            multiplier = 1.55 ** int(cmd.arg or 1)
            if cmd.text == "smaller":
                multiplier = 1/multiplier
            size = 1 if cmd.text == "normal size" else min(3.2, max(.72, s.scale*multiplier))
            self.set(replace(s, scale=size))
        elif op == "clock":
            self.set(State(clock=cmd.text, ticks=cmd.text == "railway"))
        elif op in {"suggest", "apply", "railway", "refine"}:
            if not s.clock:
                raise Problem("Draw a clock first.")
            if op == "apply" and not s.suggestions:
                raise Problem("Try “show ideas for a Swiss railway clock” first.")
            if op == "suggest":
                self.set(replace(s, suggestions=True, progress=0, text=""))
            elif op == "apply":
                note = "Applying to the overlay only." if cmd.arg == "external" else ""
                self.set(replace(s, progress=1, text=note))
            elif op == "refine":
                numerals = "numbers" in cmd.text
                self.set(replace(s, ticks=s.ticks or "tick" in cmd.text or "marks" in cmd.text,
                                 seconds=s.seconds or bool(re.search(r"seconds? hand", cmd.text)),
                                 clock="school" if numerals else s.clock, text="",
                                 suggestions=False if numerals else s.suggestions,
                                 progress=0 if numerals else s.progress))
            else:
                self.set(replace(s, clock="railway", ticks=True, text="", progress=3))
        elif op in {"diagram", "map_start"}:
            self.set(State(diagram=diagram(cmd.text), mapping=op == "map_start"))
        elif op == "map_end":
            self.set(replace(s, mapping=False))
        elif op == "branch":
            self.set(replace(s, diagram=extend_tree(s.diagram, cmd.target, items(cmd.text))))
        elif op == "checklist":
            labels = items(cmd.text)
            if not 1 <= len(labels) <= 10 or any(len(x) > 60 for x in labels):
                raise Problem("Use up to ten short checklist items.")
            self.set(State(checklist=tuple((name, False) for name in labels)))
        elif op == "check":
            if sum(norm(x) == norm(cmd.target) for x, _ in s.checklist) != 1:
                raise Problem("Choose one checklist item by name.")
            self.set(replace(s, checklist=tuple((x, done or norm(x) == norm(cmd.target))
                                                 for x, done in s.checklist)))
        elif op == "geometry":
            coords = tuple(int(v)/100 for v in cmd.arg.split(","))
            if len(coords) not in (2, 4) or not all(0 <= v <= 1 for v in coords):
                raise Problem("Use percentages from 0 to 100.")
            kind = {"ring": "circle", "rectangle": "box"}.get(cmd.target, cmd.target)
            x, y = coords[:2]
            if kind in {"arrow", "line"}:
                if len(coords) != 4:
                    raise Problem("Give both ends, for example “arrow from 20 30 to 60 80”.")
                box = (x, y, coords[2]-x, coords[3]-y)
            else:
                w, h = coords[2:] or (.09, .09)
                box = (x-w/2, y-h/2, w, h)
            mark = Mark(kind, box, cmd.text[:80])
            self.annotate((*s.marks[-39:], mark))
        else:
            raise Problem("That command needs an app.")

    def advance(self):
        s = self.state
        if s.suggestions and 0 < s.progress < 3:
            self.state = replace(s, progress=s.progress+1,
                                 text="Updated the overlay." if s.progress == 2 and s.text else s.text,
                                 clock="railway" if s.progress == 2 else s.clock)
            return True
        return False
