"""Rock, paper, scissors with explicit display sides and a release latch."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

from .film import seconds
from .intent import Problem, strip_intro, unquote

SIGNS = ("rock", "paper", "scissors")
SIDES = ("left", "right")
NO_HAND = ""
UNCLEAR = "unclear"


def from_hand(label, confidence, joints):
    """Require a recognisable pose. Also handle an edge-on hand.

    Four fingers each have three segments. Compare the straight-line reach
    to those lengths and to the wrist-to-knuckle distance, in world space.
    Avoid using the thumb alone to distinguish a fist from a pointing hand.
    """
    if len(joints) != 21 or not all(len(p) == 3 and all(map(math.isfinite, p)) for p in joints):
        return UNCLEAR
    reach, straight = [], []
    for i in (5, 9, 13, 17):
        span = math.dist(joints[0], joints[i])
        length = sum(math.dist(joints[j], joints[j+1]) for j in range(i, i+3))
        if min(span, length) < .001:
            return UNCLEAR
        reach.append(math.dist(joints[0], joints[i+3])/span)
        straight.append(math.dist(joints[i], joints[i+3])/length)
    known = {"Closed_Fist": "rock", "Open_Palm": "paper", "Victory": "scissors"}
    if not math.isfinite(confidence) or not 0 <= confidence <= 1:
        return UNCLEAR
    if label in known and confidence >= .62:
        return known[label]
    if label not in (*known, "None"):
        return UNCLEAR
    predicted = UNCLEAR
    if (min(reach[:2]) > 1.52 and max(reach[2:]) < 1.15 and min(straight[:2]) > .88):
        predicted = "scissors"
    elif min(reach) > 1.18 and sum(reach)/4 > 1.48 and min(straight) > .76:
        predicted = "paper"
    elif max(reach) < 1.04 and max(straight) < .79:
        predicted = "rock"
    if label in known and known[label] != predicted:
        return UNCLEAR
    return predicted


@dataclass(frozen=True)
class Round:
    winner: str
    left: str = ""
    right: str = ""
    manual_signs: bool = False

    @property
    def winning_sign(self):
        return {"left": self.left, "right": self.right}.get(self.winner, "")

    @classmethod
    def from_poses(cls, left, right, *, manual=False):
        if left not in SIGNS or right not in SIGNS:
            raise Problem("Give both signs using rock, paper or scissors.")
        diff = (SIGNS.index(left) - SIGNS.index(right)) % 3
        return cls(("draw", "left", "right")[diff], left, right, manual)


class Scoreboard:
    """One score per hold, regardless of frame rate, pauses or corrections."""
    def __init__(self):
        self.names = ["Left", "Right"]
        self.rounds = []
        self.locked = False
        self.reset_hold()

    def reset_hold(self):
        self.candidate = None
        self.samples = 0
        self.last = self.since = self.release = None

    @property
    def totals(self):
        return tuple(sum(r.winner == side for r in self.rounds) for side in SIDES)

    def side_for(self, player):
        key = player.strip().casefold()
        matches = [side for side, name in zip(SIDES, self.names) if key in (side, name.casefold())]
        if len(matches) != 1:
            raise Problem("Use left, right or an exact player name.")
        return matches[0]

    def append(self, result):
        self.rounds.append(result)
        self.locked = True
        self.reset_hold()

    def observe(self, at, left, right):
        if not math.isfinite(at) or at < 0:
            self.reset_hold()
            return
        if self.last is not None and (at <= self.last or at-self.last > .55):
            self.reset_hold()
        self.last = at
        pair = left, right
        if self.locked:
            # Require an actual gap. A different pose, a frozen video,
            # two overlapping hands or a dropped detection cannot score.
            if pair != (NO_HAND, NO_HAND):
                self.release = None
            elif self.release is None:
                self.release = at
            elif at-self.release >= .8:
                self.locked = False
                self.reset_hold()
            return
        if any(hand not in SIGNS for hand in pair):
            self.candidate = None
            self.samples = 0
            return
        if pair != self.candidate:
            self.candidate = pair
            self.since = at
            self.samples = 0
        self.samples += 1
        if self.samples >= 4 and at-self.since >= .49:
            result = Round.from_poses(*pair)
            self.append(result)
            return result

    def correct(self, op, value=None):
        if op == "award":
            if value not in (*SIDES, "draw"):
                raise Problem("Choose left, right or a draw.")
            self.append(Round(value))
        elif op == "signs":
            if not isinstance(value, tuple) or len(value) != 2:
                raise Problem("Give the left sign and then the right sign.")
            self.append(Round.from_poses(*value, manual=True))
        elif op == "undo":
            if not self.rounds:
                raise Problem("There are no rounds to undo.")
            self.rounds.pop()
            self.reset_hold()
        elif op == "name":
            side, name = value
            if not name or len(name) > 22 or not name.isprintable():
                raise Problem("Choose a name of 1 to 22 characters.")
            other = 1-SIDES.index(side)
            if name.casefold() in (SIDES[other], self.names[other].casefold()):
                raise Problem("Choose two distinct player names.")
            self.names[SIDES.index(side)] = name
        elif op == "reset":
            self.rounds.clear()
            self.reset_hold()
        else:
            raise Problem("Unknown scoreboard action.")


def command(text):
    raw = strip_intro(text).strip().rstrip(".!?")
    s = raw.casefold()
    if s in ("start", "play", "resume", "start scoring", "keep score", "start the game", "start camera"):
        return "play", None
    if s in ("pause", "stop scoring", "camera off", "turn off the camera", "stop camera"):
        return "pause", None
    if s in ("undo", "undo round", "undo last round", "undo the last round"):
        return "undo", None
    if s in ("reset", "reset score", "reset scores", "clear scores", "clear score"):
        return "reset", None
    if s in ("draw", "tie", "it's a tie"):
        return "award", "draw"
    if s in ("help", "help me"):
        return "help", None
    if s in ("cancel photo", "cancel the photo", "cancel picture", "cancel the picture"):
        return "cancel_photo", None
    win = r"if (.{1,22}?) wins(?: rock(?:,? |-)paper(?:,? |-)scissors)?"
    photo = r"(?:take|save) a (?:photo|picture)(?: without a countdown)?"
    if m := (re.fullmatch(win+r"[,.:]? (?:i want you to |please )?"+photo, s)
             or re.fullmatch(photo+" "+win, s)):
        return "photo", m[1]
    sign = r"(rock|paper|scissors)"
    if m := re.fullmatch(r"(?:record|score)(?: (?:this|the) round)?[,:]? left (?:played |threw )?"
                         +sign+r"[,;]? (?:and )?right (?:played |threw )?"+sign, s):
        return "signs", (m[1], m[2])
    if m := re.fullmatch(r"(?:(?:score|(?:a )?point (?:for|to)) (?:the )?(left|right)|(left|right) wins?)", s):
        return "award", m[1] or m[2]
    if m := re.fullmatch(r"(?:name (?:the )?(left|right)(?: player)?|(?:the )?(left|right)(?: player)? is) (.+)",
                         raw, re.I):
        return "name", ((m[1] or m[2]).casefold(), unquote(m[3]).strip())
    # A visual-only follow-up can come after spoken commentary. Never
    # extract a score, camera or photo instruction from part of a sentence.
    last = strip_intro(re.split(r"(?<=[.?!]) +", s)[-1])
    if m := re.fullmatch(r"(draw|show|hide|remove) (?:the )?winning (?:move|sign)"
                         r"(?: on (?:the )?screen)?(?: also| too)?", last):
        return "show_move", m[1] in ("draw", "show")
    if m := re.fullmatch(r"(?:seek|go|jump)(?: to)? (.+)", s):
        return "seek", seconds(m[1])
    raise Problem("Try “Start scoring”, “Score left”, “Undo round” or “Name right Sam”.")
