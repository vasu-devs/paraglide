"""One disposable, bounded task worker. No microphone, no long-lived listening socket.

The parent owns the stop button and can discard this process, even during a
stuck accessibility call or model request. A review is single-use and does
not authorize the rest of a plan.
"""
from __future__ import annotations

import json
import os
import re
import select
import sys
import time
from collections import Counter
from dataclasses import asdict

from .controls import (PRIVATE, NotFound, Rect, Target, control_number, needs_review, norm, review_text,
                       short, validate_action)
from .intent import Command, Problem
from .planner import Planner

MAX_STEPS = 8


def emit(event, **data):
    print(json.dumps({"event": event, **data}, ensure_ascii=False), flush=True)


def review(message):
    if len(message) > 750:
        raise Problem("That edit is too long to review safely. Split it into smaller parts.")
    emit("review", text=message)
    if not select.select([sys.stdin], [], [], 45)[0] or sys.stdin.readline().strip() != "approve":
        raise Problem("Skipped. The approval expired or was declined.")


def mark_for(item, screen, kind="circle", label=""):
    rect = item.rect.intersect(screen) if item.rect else None
    if not rect:
        raise Problem("That control is off this monitor or has no screen position.")
    return {"kind": kind, "box": rect.relative(screen), "text": short(label, 60)}


class Task:
    def __init__(self, desktop, options, send=emit, approve=review):
        self.desktop = desktop
        self.opts = options
        self.send = send
        self.approve = approve
        target = options.get("target")
        self.target = Target(**target) if isinstance(target, dict) else target
        self.screen = Rect(*options["screen"])
        self.pace = options.get("pace", .16)
        self.source = options.get("source", "text")
        self.context = options.get("context", [])
        self.numbers = options.get("numbers", {})
        self.planner = None

    def observe(self):
        snapshot = self.desktop.observe(self.target)
        if self.numbers and self.target != snapshot.target:
            # A new document can occupy the same window and reuse its paths.
            self.numbers = {}
            self.send("numbers", value={})
        self.target = snapshot.target
        self.send("target", target=asdict(snapshot.target))
        return snapshot

    def access(self):
        """Report observed capabilities without changing the selected window or taking a picture."""
        private = self.opts.get("control")
        try:
            snap = self.desktop.observe(self.target)
        except Problem:
            if private:
                return "No accessible window in the private desktop. Only this separate desktop accepts pointer input."
            if self.opts.get("web"):
                return "I can't read the separate web window right now."
            if not self.target and not self.opts.get("pinned"):
                from .desktop import hypr_window
                name = hypr_window().get("class")
                if name:
                    return (f"I see {short(name, 45)} on the desktop, but it exposes no accessible window. "
                            "Say “List windows” or use ParaGlide Control for a separate copy of the app.")
            return ("I can't see controls in the selected window. Say “List windows” or open "
                    "ParaGlide Control to use a separate copy of an app.")
        scope = ("Only the private desktop" if private else
                 "Only the separate web window" if self.opts.get("web") else "Limited desktop access")
        if snap.protected:
            return f"{scope}. This window has protected fields. Handle any password prompt yourself. Vision is paused."
        clicks = sum("click" in n.ops for n in snap.controls)
        fields = sum("fill" in n.ops and not (snap.truncated and n.private_paste) for n in snap.controls)
        visible = (f"I found {clicks} clickable control{'s' if clicks != 1 else ''} and "
                   f"{fields} editable field{'s' if fields != 1 else ''}." if snap.controls
                   else "This window exposes no readable controls.")
        vision = "Model vision is off."
        if self.opts.get("vision"):
            vision = ("Vision is paused for this window." if snap.truncated else
                      "Vision is on for one active window.")
        if snap.truncated:
            visible += " Some controls may be missing."
        hint = " Say “Show controls” to see available targets." if clicks or fields else ""
        return f"{scope}. {visible} {vision}{hint}"

    def window_list(self):
        """Report compositor-only windows without treating them as action targets."""
        if self.opts.get("pinned"):
            window = self.desktop.observe(self.target).target
            return window.app if PRIVATE.search(window.title) else window.label
        regular = not (self.opts.get("control") or self.opts.get("web"))
        try:
            visible = self.desktop.windows()
        except Problem:
            if not regular:
                raise
            visible = []
        names = [short(t.app) if PRIVATE.search(t.title) else t.label for t, _, _ in visible]
        if regular:
            from .desktop import hypr_clients
            covered = Counter(t.pid for t, _, _ in visible)
            extra = Counter()
            for pid, _, app in sorted(hypr_clients()):
                if covered[pid]:
                    covered[pid] -= 1
                elif pid not in {os.getpid(), os.getppid()}:
                    extra[short(app, 45)] += 1
            names.extend(f"{app}{' ×'+str(n) if n > 1 else ''} (window only)" for app, n in extra.items())
        if len(names) > 8:
            names = [*names[:7], f"… and {len(names)-7} more entries"]
        return "\n".join(names) or "No accessible windows."

    def execute(self, cmd):
        if cmd.op == "access":
            self.send("say", text=self.access())
            return
        if cmd.op == "agent" and self.opts.get("agent"):
            from .agent import Agent
            return Agent(self).run(cmd.text)
        if cmd.op == "format" and not self.opts.get("web"):
            raise Problem("Formatting needs a rich-text field in a ParaGlide web window.")
        if self.opts.get("control") and (cmd.op in {"gesture", "shortcut", "key"}
                                         or (cmd.op in {"append", "scroll"} and not cmd.target)):
            from .actions import operate
            return operate(self, cmd, self.source)
        if cmd.op == "ocr" and self.opts.get("control"):
            from .recognition import handle_text
            self.send("working", text="Reading")
            return handle_text(self, self.observe(), cmd)
        if cmd.op in {"gesture", "shortcut", "ocr"}:
            raise Problem("This needs a private desktop. Start with “paraglide control -- APP”.")
        if cmd.op == "launchers":
            if self.opts.get("control") or self.opts.get("web") or self.opts.get("pinned"):
                raise Problem("This session is limited to the selected app. Use ParaGlide Wake to launch other apps.")
            from .launch import menu_examples
            self.send("say", text=menu_examples())
            return
        if cmd.op == "windows":
            self.send("say", text=self.window_list())
            return
        if cmd.op == "use":
            self.target = cmd.target
            self.numbers = {}
        if cmd.op == "open":
            from .launch import open_apps
            open_apps(self, cmd.target)
            return
        if cmd.op == "ask" and not self.opts.get("model"):
            raise Problem("Try “show controls” or “help”. For open-ended tasks, start with --model.")
        snap = self.observe()
        if cmd.op == "use":
            self.send("say", text=f"Using {snap.target.label}.")
            return
        if cmd.op == "ask":
            return self.plan(cmd.text, snap)
        if cmd.op == "inspect":
            marks, numbers = [], {}
            for n in snap.controls:
                if n.ops and n.rect and n.rect.intersect(self.screen) and len(marks) < 40:
                    marks.append(mark_for(n, self.screen, "number", str(n.id)))
                    numbers[str(n.id)] = [n.path, n.name, n.role]
            self.numbers = numbers
            self.send("numbers", value=numbers)
            if not marks:
                names = [n.label for n in snap.controls if n.ops]
                self.send("say", text="\n".join(names[:8]) or "No accessible controls in this window.")
            else:
                self.send("marks", marks=marks,
                          text="Some controls may be missing." if snap.truncated else "")
            return
        if cmd.op == "key" and not self.opts.get("web"):
            # Activate an actual arrow/labelled button. Never inject a key
            # into an arbitrary focused app or terminal.
            key = {"return": "enter"}.get(cmd.target, cmd.target)
            alternatives = {key, key+" arrow", "arrow "+key,
                            {"left": "←", "right": "→", "up": "↑", "down": "↓"}.get(key, key)}
            choices = [n for n in snap.controls if "click" in n.ops and norm(n.name) in alternatives]
            if len(choices) != 1:
                raise Problem("No matching key control. Global keyboard injection is off.")
            cmd = Command("click", choices[0].name)
        try:
            item = snap.resolve(cmd)
        except NotFound:
            if (self.opts.get("control") and cmd.op in {"fill", "append"} and cmd.target
                    and any(n.role == "entry" and norm(n.name) == norm(cmd.target) for n in snap.controls)):
                raise Problem("I can't edit that field. Choose an empty, labelled text input.") from None
            if (not self.opts.get("model") or norm(cmd.target).startswith(("#", "number "))
                    or cmd.op not in {"mark", "point", "fill", "click", "append"}):
                raise
            if cmd.op in {"mark", "point"}:
                return self.plan(f"Point to {cmd.target}", snap)
            # Retain the original words on a single, indirect request.
            if self.opts.get("instruction"):
                return self.plan(self.opts["instruction"], snap)
            raise
        if self.opts.get("expected_field") and (
                cmd.op != "format" or item.path != self.opts["expected_field"]):
            raise Problem("The draft field changed. Ask for the format again.")
        if control_number(cmd.target) is not None:
            if self.numbers.get(str(item.id)) != [item.path, item.name, item.role]:
                raise Problem("Control numbers changed. Say “show controls” again.")
        if cmd.op in {"mark", "point"}:
            return self.point(snap, item, cmd)
        if cmd.op in {"read", "watch"}:
            return self.read(snap, item, cmd.op == "watch")
        self.act(snap, item, cmd, self.source)

    def point(self, snap, item, cmd):
        kind = "point" if cmd.op == "point" else cmd.arg or "circle"
        self.send("marks", marks=[mark_for(item, self.screen, kind, cmd.text or item.label)], text="")

    def read(self, snap, item, watch):
        last = None
        for i in range(120 if watch else 1):
            if i:
                time.sleep(.5)
                snap = self.observe()
                item = next((c for c in snap.controls if (c.path, c.name, c.role)
                             == (item.path, item.name, item.role)), None)
                if not item:
                    raise Problem("The watched control disappeared.")
            value = item.value or item.state or item.name or "Empty"
            if value != last:
                last = value
                self.send("say", text=short(value, 480))

    def act(self, snap, item, cmd, source):
        cmd = validate_action(cmd, item)
        if item.private_paste and (snap.truncated or snap.protected or not self.opts.get("control")):
            raise Problem("Please choose an unprotected field on the private desktop.")
        if snap.truncated and source != "model" and control_number(cmd.target) is None:
            raise Problem("The window is too large to match safely. Use “show controls” and a number.")
        reviewed = (needs_review(cmd, item, source, self.opts.get("hands_free", False))
                    or (self.opts.get("web") and cmd.op in {"click", "fill", "append"}))
        if reviewed:
            self.approve(review_text(cmd, item, snap.target.label))
        fresh = self.observe()
        if fresh.target != snap.target:
            raise Problem("The window changed during this step. Please check it.")
        if reviewed and (cmd.op == "click" or item.private_paste) and fresh.form_state() != snap.form_state():
            raise Problem("The form changed during review. Check it before continuing.")
        if item.private_paste:
            from .workspace import fingerprint
            if fingerprint([snap]) != fingerprint([fresh]):
                raise Problem("The page changed during review. Check it before continuing.")
        item = fresh.recheck(item)
        if source != "model" and cmd.target and control_number(cmd.target) is None:
            if fresh.resolve(cmd).path != item.path:
                raise Problem("The target changed. Try the step again.")
        if item.rect and item.rect.intersect(self.screen):
            self.send("aim", mark=mark_for(item, self.screen, "box"))
        if item.private_paste:
            from .actions import fill_private_entry
            message = fill_private_entry(self, fresh, item, cmd)
        else:
            message = self.desktop.perform(cmd, item)
        if cmd.op == "format" and source == "speech":
            self.send("acted", text=message, formatted=[cmd.target, item.path])
        else:
            self.send("acted", text=message)
        self.numbers = {}
        self.send("numbers", value={})

    def plan(self, goal, snap):
        if not self.planner:
            self.planner = Planner(self.opts.get("model"), self.opts.get("port", 11434),
                                   self.opts.get("vision", False), self.opts.get("control", False))
        completed = []
        seen = set()
        for index in range(MAX_STEPS):
            self.send("working", text=f"Thinking  {index+1}/{MAX_STEPS}")
            cmd = self.planner.step(goal, snap, completed, self.context, self.screen)
            if cmd.op in {"tap_at", "drag_between"}:
                from .recognition import handle_model
                return handle_model(self, snap, cmd)
            if cmd.op == "answer":
                self.send("say", text=cmd.text)
                return
            if cmd.op == "region":
                from .recognition import check_pixels, region_pixels, solid_target
                r = snap.bounds
                guess = region_pixels(Rect(*(int(v) for v in cmd.text.split(","))), r)
                client, guard = solid_target(self.planner.pixels, guess)
                check_pixels(self, snap, self.planner.pixels, [guard])
                box = Rect(r.x+client.x, r.y+client.y, client.w, client.h)
                self.send("marks", marks=[{"kind": "box", "box": box.relative(self.screen)}],
                          text="", visual=True)
                return
            if cmd.op == "wait":
                if "wait" in seen:
                    raise Problem("The model is waiting for the app. Try again when it responds.")
                seen.add("wait")
                time.sleep(.6)
                completed.append("wait")
            else:
                item = snap.resolve(cmd)
                if cmd.op in {"mark", "point"}:
                    return self.point(snap, item, cmd)
                # Values and states *should* change on success. They don't
                # turn a second "append" or "send" into a different action.
                signature = (cmd.op, item.path, item.name, cmd.text if cmd.op != "click" else "")
                if cmd.op == "fill" and item.value == cmd.text:
                    self.send("say", text=f"{item.label} already matches.")
                    return
                if signature in seen:
                    raise Problem("Stopped before repeating the same change.")
                seen.add(signature)
                self.act(snap, item, cmd, "model")
                # An explicit restriction to one change is a hard stop,
                # even if a model would suggest another step afterwards.
                if re.search(r"\b(?:leave (?:everything|all) else (?:untouched|unchanged)|"
                             r"nothing else|no other (?:edits|changes)|only (?:this|one) (?:edit|change)|"
                             r"without changing (?:anything else|the other fields))\b", goal, re.I):
                    return
                completed.append({"action": cmd.op, "name": item.name, "value": cmd.text})
                time.sleep(max(.18, self.pace))
            snap = self.observe()
        raise Problem("Paused after eight steps. Check the result before continuing.")

    def run(self, commands):
        for i, cmd in enumerate(commands):
            if i:
                time.sleep(self.pace)
            self.execute(cmd)


def main():
    from .desktop import Desktop, GLib
    try:
        request = json.loads(sys.stdin.readline())
        if request["options"].get("web"):
            from .web import WebDesktop
            desktop = WebDesktop(emit)
        else:
            desktop = Desktop(os.getppid(), private=request["options"].get("control", False))
        task = Task(desktop, request["options"])
        task.run([Command(**step) for step in request["commands"]])
        emit("finished")
    except Problem as exc:
        emit("problem", text=str(exc))
        return 1
    except GLib.Error:
        emit("problem", text="The app or accessibility service stopped responding. Try again.")
        return 1
    except Exception:
        emit("problem", text="Couldn't complete that step. Run paraglide doctor to check dependencies.")
        if os.getenv("PARAGLIDE_DEBUG") == "1":
            raise
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
