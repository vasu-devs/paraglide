"""Direct input grammar for a process-owned display. No shell or host input."""
from __future__ import annotations

from dataclasses import asdict
import json
import re
import select
import sys

from .intent import Command, Problem
from .numerals import number_words

MODIFIERS = {
    "ctrl": "Control_L", "control": "Control_L", "shift": "Shift_L", "alt": "Alt_L",
    "super": "Super_L", "meta": "Super_L", "win": "Super_L",
}
KEYS = {
    "left": "Left", "right": "Right", "up": "Up", "down": "Down",
    "home": "Home", "end": "End", "page up": "Page_Up", "page down": "Page_Down",
    "pageup": "Page_Up", "pagedown": "Page_Down", "escape": "Escape", "esc": "Escape",
    "tab": "Tab", "enter": "Return", "return": "Return", "backspace": "BackSpace",
    "delete": "Delete", "del": "Delete", "insert": "Insert", "space": "space",
    "minus": "minus", "equal": "equal", "comma": "comma", "period": "period",
    "slash": "slash", "bracketleft": "bracketleft", "bracketright": "bracketright",
}
POINTER = {"click", "double click", "right click", "middle click", "drag", "move"}


def key_names(label):
    """Resolve common shortcut notation to a bounded key chord."""
    text = re.sub(r"\s*(?:\+|\bplus\b)\s*", " ", label.strip().casefold())
    names = []
    while text.partition(" ")[0] in MODIFIERS and " " in text:
        part, _, text = text.partition(" ")
        name = MODIFIERS[part]
        if name in names or len(names) >= 4:
            raise Problem("Use each modifier once.")
        names.append(name)
        text = text.strip()
    if text in KEYS:
        symbol = KEYS[text]
    elif re.fullmatch(r"[a-z0-9]", text):
        symbol = text
    elif re.fullmatch(r"f(?:[1-9]|1[012])", text):
        symbol = text.upper()
    else:
        raise Problem("Use a single key or a shortcut such as Ctrl+Shift+S.")
    return [*names, symbol]


def direct_input(text):
    """Extra commands recognised before a named button such as 'click Send'."""
    low = re.sub(r"^(double|right|middle)(?:-|, +)click\b", r"\1 click", text.casefold())
    if move := re.fullmatch(r"(click|double click|right click|middle click|move(?: the pointer)?|drag)"
                            r" (?:(at|from|to),? )?(.+)", low):
        op = move[1].removesuffix(" the pointer")
        # Keep button names intact. Only expand words after a position cue.
        coords = number_words(move[3]) if move[2] else move[3]
        coords = re.sub(r"(?<=\d) *(?:per ?cent\b|%)", "%", coords)
        pair = r"([0-9]{1,4})%?(?: *, *| +)([0-9]{1,4})%?"
        if m := re.fullmatch(pair + rf"(?: to {pair})?(?: (px|pixels))?", coords):
            if (op == "drag") != bool(m[3]):
                raise Problem("For a drag, give both ends. For a click, give one position.")
            if m[5] and "%" in coords:
                raise Problem("Use either percentages or pixels for the whole gesture.")
            return Command("gesture", op, "px" if m[5] else "%", ",".join(s for s in m.groups()[:4] if s))
        if (move[2] or op == "drag") and re.match(r"[+-]?\d", coords):
            raise Problem("Give two whole coordinates for each position, for example “click at 30, 50”.")
    if m := re.fullmatch(r"(?:press|hit|shortcut|key) (?:the )?(.+?)(?: key)?", low):
        # Whisper writes spoken combinations as “Ctrl-S” or “Control,
        # Shift, S”. Only split after a modifier. Keep button labels intact.
        key = re.sub(rf"\b({'|'.join(MODIFIERS)})(?:, +| *[-‐‑–—] *)(?=\w)", r"\1 ", m[1])
        if (low.startswith(("shortcut ", "key ")) or "+" in key
                or key.split()[0] in MODIFIERS or re.fullmatch(r"f(?:[1-9]|1[012])", key)
                or key in {"delete", "home", "end", "page up", "page down", "insert", "esc"}):
            key_names(key)
            return Command("shortcut", key)
    return None


def prepare(cmd, width, height):
    """Coordinates are percentages unless explicitly marked as pixels."""
    if cmd.op == "gesture":
        if cmd.target not in POINTER or cmd.text not in {"px", "%"}:
            raise Problem("Unsupported pointer action.")
        coords = cmd.arg.split(",")
        if len(coords) != (4 if cmd.target == "drag" else 2):
            raise Problem("Check the number of coordinates.")
        points = []
        for i, word in enumerate(coords):
            size = height if i % 2 else width
            if not word.isdecimal() or len(word) > 4:
                raise Problem("Use positive whole coordinates.")
            n = int(word)
            if n > (100 if cmd.text == "%" else size-1):
                raise Problem("That position is outside the private desktop.")
            points.append(round((size-1)*n/100) if cmd.text == "%" else n)
        return dict(op=cmd.target, points=points)
    if cmd.op in ("key", "shortcut"):
        return dict(op="key", keys=key_names(cmd.target))
    if cmd.op == "append" and not cmd.target:
        if not cmd.text or len(cmd.text) > 600 or any(ord(c)<32 and c not in "\n\t" for c in cmd.text):
            raise Problem("Paste up to 600 plain-text characters in a single step.")
        return dict(op="paste", text=cmd.text)
    if cmd.op == "scroll" and not cmd.target and cmd.arg in ("up", "down"):
        return dict(op="wheel", direction=cmd.arg)
    raise Problem("Choose a supported desktop input.")


def prompt(action, window):
    op = action["op"]
    if op == "key":
        keys = "+".join(k.removesuffix("_L") for k in action["keys"])
        return f"Press {keys} in {window}?"
    if op == "paste":
        return f"Paste into the focused field in {window}?\n" + action["text"]
    if op == "wheel":
        return f"Scroll {action['direction']} at the current position in {window}?"
    p = action["points"]
    end = f" to ({p[2]}, {p[3]})" if len(p) == 4 else ""
    return f"{op.capitalize()} at ({p[0]}, {p[1]}){end} on the private desktop?\nActive window · {window}"


def control_query(send, operation, **data):
    send("control", request=dict(operation=operation, **data))
    if not select.select([sys.stdin], [], [], 8)[0]:
        raise Problem("The private desktop didn't respond. Check the app before repeating.")
    try:
        response = json.loads(sys.stdin.readline())
    except ValueError:
        raise Problem("The private desktop disconnected.") from None
    if response.get("error"):
        raise Problem(response["error"])
    return response


def fill_private_entry(task, snap, item, cmd):
    """Deliver one already reviewed field edit, only to our own X server."""
    from .controls import validate_action
    from .workspace import fingerprint
    r = snap.bounds
    if (not task.opts.get("control") or not item.private_paste or not task.desktop.private
            or snap.protected or snap.truncated or not r or not item.rect
            or task.screen.intersect(r) != r or item.rect.intersect(r) != item.rect):
        raise Problem("Choose an empty field in a fully visible, unprotected private window.")
    validate_action(cmd, item)
    expected = [snap.target.pid, snap.target.title, r.x, r.y, r.w, r.h]
    paste = Command("append", text=cmd.text)
    preview = control_query(task.send, "preview", command=asdict(paste), expected=expected)
    task.desktop.focus_empty_entry(item)
    fresh = task.desktop.observe(snap.target)
    current = fresh.recheck(item)
    if (not current.focused or current.rect != item.rect or fresh.bounds != r
            or fingerprint([snap]) != fingerprint([fresh])):
        raise Problem("The private page or field changed when focused. Nothing was pasted.")
    task.desktop.check_entry(current)
    control_query(task.send, "apply", token=preview["token"])
    task.desktop.check_entry(current, cmd.text)
    return f"Verified {item.label} in {snap.target.label}."


def operate(task, cmd, source, *, window=None, verify=None, description=""):
    """Prepare and review using the exact same virtual display and target."""
    screen = task.screen
    action = prepare(cmd, screen.w, screen.h)
    initial = control_query(task.send, "preview", command=asdict(cmd), expected=window)
    simple = (action["op"] == "key" and len(action["keys"]) == 1 and
              action["keys"][0] in {"Left", "Up", "Right", "Down"})
    lightweight = simple or action["op"] in {"move", "wheel"}
    if source in {"model", "lips"} or not lightweight or (source == "speech" and not task.opts.get("hands_free")):
        task.approve(description + prompt(action, initial["window"]))
    if verify:
        verify()
    result = control_query(task.send, "apply", token=initial["token"])
    task.send("acted", text=result["text"])
    task.numbers = {}
    task.send("numbers", value={})
