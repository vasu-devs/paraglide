"""Stable, capability-checked references to controls in one Linux window."""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field

from .intent import Command, Problem
from .numerals import number_words


class NotFound(Problem):
    """No label matched. Distinct from ambiguous or stale controls."""


def norm(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold().strip()
    return " ".join(value.replace("…", "").split()).rstrip(":")


def control_number(target: str) -> int | None:
    """Use the same identifier grammar for selection and stale-number checks."""
    match = re.fullmatch(r"(?:# ?|number )(.+)", norm(target))
    if match and re.fullmatch(r"[0-9]{1,4}", digits := number_words(match[1])):
        return int(digits)
    return None


def short(text: str, length: int = 70) -> str:
    clean = " ".join("".join(c for c in text if unicodedata.category(c) != "Cf").split())
    return clean if len(clean) <= length else clean[:length-1] + "…"


# This is a second line of defence. All model-proposed changes require explicit
# human confirmation, even if the UI uses an innocuous or unfamiliar verb.
SENSITIVE = re.compile(
    r"\b(send|post|tweet|share|submit|publish|commit|merge|deploy|buy|purchase|order|"
    r"pay|transfer|checkout|donate|delete|remove|trash|empty|erase|clear|discard|"
    r"destroy|reset|overwrite|close|quit|exit|cancel|shut down|restart|reboot|"
    r"log ?(?:out|in)|sign ?(?:out|in|up)|install|uninstall|download|upload|"
    r"grant|approve|confirm|agree|accept|allow|authorize|enable|unlock|execute|"
    r"run|subscribe|unsubscribe|invite|block|report|yes|ok|continue|save)\b",
    re.I,
)
PRIVATE = re.compile(
    r"\b(password|passcode|passphrase|secret|pin|otp|one[- ]time (?:code|password)|"
    r"verification code|credit card|security code|card number|cvv|cvc|access token|"
    r"(?:api|private|secret|recovery) key|seed phrase)\b", re.I,
)

# Exact and unique labels always win. Only email-specific aliases are
# eligible for a fallback, and only when editing an accessible field.
FIELD_NAMES = {
    "recipient": {"to", "to recipients", "recipients"},
    "to": {"recipient", "to recipients", "recipients"},
    "subject": {"subject line", "email subject"},
    "body": {"message", "message body", "email body"},
    "message": {"body", "message body", "email body"},
}
FORMATS = {
    "underline": "Underline", "bold": "Bold", "italic": "Italicise",
    "fonts": "Vary the font by paragraph", "sizes": "Vary the size by paragraph",
    "fonts-sizes": "Vary font and size by paragraph", "comic": "Use Comic Sans",
    "large-comic": "Use large Comic Sans", "sans": "Use sans serif",
    "serif": "Use serif", "mono": "Use monospace",
    "large-sans": "Use large sans serif", "large-serif": "Use large serif",
    "large-mono": "Use large monospace",
}


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    def intersect(self, other: Rect) -> Rect | None:
        x, y = max(self.x, other.x), max(self.y, other.y)
        w = min(self.x + self.w, other.x + other.w) - x
        h = min(self.y + self.h, other.y + other.h) - y
        return Rect(x, y, w, h) if w > 0 and h > 0 else None

    def relative(self, screen: Rect) -> list[float]:
        return [(self.x-screen.x) / screen.w, (self.y-screen.y) / screen.h,
                self.w / screen.w, self.h / screen.h]


@dataclass(frozen=True)
class Target:
    pid: int
    path: str
    app: str
    title: str

    @property
    def label(self) -> str:
        return short(self.title or self.app, 60)


@dataclass(frozen=True)
class Control:
    id: int
    path: str
    name: str
    role: str
    ops: tuple[str, ...]
    rect: Rect | None = None
    value: str = ""
    focused: bool = False
    state: str = ""
    action: str = ""
    ref: object = field(default=None, repr=False, compare=False)
    revision: str = ""
    private_paste: bool = False

    @property
    def label(self) -> str:
        return short(self.name or f"{self.role} #{self.id}")

    @property
    def fingerprint(self) -> tuple:
        # A new object at the old position, a renamed button, or text edited
        # during a review must invalidate the proposed operation.
        return (self.path, self.name, self.role, self.ops, self.value, self.state, self.action,
                self.revision, self.private_paste)


@dataclass
class Snapshot:
    target: Target
    controls: list[Control]
    bounds: Rect | None = None
    protected: bool = False
    truncated: bool = False

    def form_state(self) -> dict:
        """Catch a changed recipient or checkbox while a button is under review."""
        return {n.path: n.fingerprint for n in self.controls
                if "fill" in n.ops or "set" in n.ops or n.role in {"entry", "check box"}
                or n.state in {"checked", "unchecked", "selected"}}

    def resolve(self, command: Command) -> Control:
        key = norm(command.target)
        candidates = [n for n in self.controls if supports(n, command.op)]
        if not key:
            if command.op == "scroll":
                choices = candidates
            else:
                choices = [n for n in candidates if n.focused]
                if not choices and len(candidates) == 1:
                    choices = candidates
        elif (number := control_number(command.target)) is not None:
            choices = [n for n in candidates if n.id == number]
        else:
            choices = [n for n in candidates if norm(n.name) == key]
            if not choices and command.op in {"fill", "append", "format"} and key in FIELD_NAMES:
                choices = [n for n in candidates if norm(n.name) in FIELD_NAMES[key] and command.op in n.ops]
            if not choices and command.op in {"mark", "point", "read", "watch"}:
                choices = [n for n in candidates if norm(n.value) == key]
                if not choices and len(key) >= 3:
                    choices = [n for n in candidates if key in norm(n.name)]
            if len(choices) > 1 and command.op in {"mark", "point"}:
                actionable = [n for n in choices if n.ops]
                if len(actionable) == 1:
                    choices = actionable
        if len(choices) > 1:
            ids = ", ".join(f"#{n.id}" for n in choices[:5])
            raise Problem(f"Several matches. Say “show controls”, then choose {ids}.")
        if not choices:
            if not key:
                raise Problem("Name a field or choose a control with “show controls”.")
            raise NotFound(f"Can't {command.op} “{short(command.target, 40)}” in {self.target.label}. Try “show controls”.")
        return choices[0]

    def recheck(self, previous: Control) -> Control:
        for item in self.controls:
            if item.fingerprint == previous.fingerprint:
                return item
        raise Problem("That control changed. Please check it and try again.")


def supports(node: Control, op: str) -> bool:
    if op in {"mark", "point"}:
        return node.rect is not None
    if op in {"read", "watch"}:
        return True
    if op == "fill" and "set" in node.ops:
        return True
    return op in node.ops


def validate_action(cmd: Command, control: Control) -> Command:
    if not supports(control, cmd.op):
        raise Problem(f"{control.label} doesn't support that action.")
    if control.private_paste and (cmd.op != "fill" or control.value or not cmd.text.strip()
                                  or not cmd.text.isprintable() or len(cmd.text) > 600):
        raise Problem("Use an empty browser field and up to 600 visible characters on one line.")
    if cmd.op == "format":
        phrase = cmd.arg in ("underline", "bold", "italic")
        if (cmd.arg not in FORMATS or (phrase and not cmd.text.strip()) or (not phrase and cmd.text)
                or len(cmd.text) > 120 or not cmd.text.isprintable()):
            raise Problem("Choose a supported format and up to 120 visible characters.")
    if cmd.op in {"fill", "append", "set"}:
        if len(cmd.text) > 4000 or any(ord(c) < 32 and c not in "\n\t" for c in cmd.text):
            raise Problem("Use plain text up to 4,000 characters.")
        if "set" in control.ops and "fill" not in control.ops:
            try:
                if not math.isfinite(float(cmd.text)):
                    raise ValueError
            except ValueError:
                raise Problem(f"{control.label} needs a number.") from None
            return Command("set", cmd.target, cmd.text)
    if cmd.op == "scroll" and cmd.arg not in ("up", "down"):
        raise Problem("Choose “scroll up” or “scroll down”.")
    return cmd


def needs_review(cmd: Command, control: Control, source: str, hands_free: bool = False) -> bool:
    if control.private_paste or source in {"model", "lips"} or (source == "speech" and not hands_free):
        return True
    if cmd.op == "key" and control.role == "page key" and control.name in {"left", "up", "right", "down"}:
        return False
    if cmd.op in ("key", "open", "format") or not control.name.strip():
        return True
    if cmd.op == "click":
        # Only unambiguous low-impact controls can activate without review.
        return bool(SENSITIVE.search(control.name + " " + control.action)) or (
            control.role not in {"check box", "radio button", "toggle button", "page tab"}
            and not re.fullmatch(r"(?:[0-9+×÷−=+*/.%-]|next|previous|back|forward|play|pause|"
                                 r"zoom (?:in|out)|left|right|up|down|compose|new draft|bold|italic|underline|"
                                 r"search|find|show|hide|copy|refresh|preview)", norm(control.name))
        )
    return cmd.op in {"append", "fill"} and (
        bool(control.value and cmd.op == "fill")
        or "\n" in cmd.text
        or bool(re.search(r"\b(command|console|terminal|shell|address|url|location|script)\b", control.name, re.I))
    )


def review_text(cmd: Command, item: Control, title: str) -> str:
    if item.private_paste:
        return f"Paste into empty “{item.label}” in {title} using the private clipboard?\n\n{cmd.text}"
    if cmd.op == "format":
        phrase = f" every occurrence of “{cmd.text}”" if cmd.text else ""
        return f"{FORMATS[cmd.arg]}{phrase} in “{item.label}”?\n{title}"
    if cmd.op in ("fill", "append", "set"):
        verb = "Append to" if cmd.op == "append" else "Set"
        return f"{verb} “{item.label}” in {title}\n{cmd.text}"
    if cmd.op == "scroll":
        return f"Scroll {cmd.arg} in {title}"
    return f"Activate “{item.label}” in {title}?"
