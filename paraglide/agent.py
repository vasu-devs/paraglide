"""Observe, propose, act and verify in a disposable task process."""
from __future__ import annotations

import re
import select
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from .agent_model import AgentModel, Proposal, Tool, describe
from .controls import review_text, short, validate_action
from .goals import read_only, wants_document
from .intent import Command, Problem
from .launch import dictation
from .planner import encode_image, window_pixels
from .task import MAX_STEPS, mark_for
from .workspace import Workspace, fingerprint


def lookup(views, target):
    return next(view for view in views if view.target == target)


def next_snapshot(view, path):
    hits = [c for c in view.controls if c.path == path]
    if len(hits) != 1:
        raise Problem("The field disappeared. Please check the app.")
    return hits[0]


class Agent:
    def __init__(self, task, model=None):
        self.task = task
        self.send = task.send
        self.workspace = Workspace(task)
        self.model = model or AgentModel(task.opts)
        self.completed = []
        self.used = set()

    def progress(self, text):
        self.send("working", text=text)

    def decide(self, turn, views, document):
        self.model.image = None
        if self.task.opts.get("control") and any(view.protected for view in views):
            raise Problem("This private window has protected fields. Handle any password prompt yourself.")
        if self.task.opts.get("vision") and views:
            if len(views) != 1:
                raise Problem("Vision can only use one active window. Use text mode to work across apps.")
            self.model.image = encode_image(window_pixels(views[0], self.task.screen))
        self.progress("Revising" if turn.get("changes") else "Thinking")
        before = fingerprint(views)
        changed = False
        # AT-SPI and the WebKit bridge stay on the main thread. Observe
        # changes during inference, even if a field later reverts to its
        # old value. Never run more than one inference at a time.
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self.model.propose, turn, views, self.completed, self.used,
                                     document=document)
            while True:
                try:
                    proposal = future.result(timeout=.65)
                    break
                except FutureTimeout:
                    if future.done():
                        proposal = future.result()
                        break
                    if not changed and views:
                        changed = fingerprint(self.workspace.read()) != before
        if changed or fingerprint(self.workspace.read()) != before:
            return None
        return proposal

    def aim(self, item):
        if item.rect and item.rect.intersect(self.task.screen):
            self.send("aim", mark=mark_for(item, self.task.screen, "box"))

    def press(self, views, tool):
        target, item = tool.snap.target, tool.item
        signature = ("press", item.path, target.pid)
        if signature in self.used:
            raise Problem("Stopped before pressing the same button twice.")
        self.task.approve(f"Activate “{item.label}” in {target.label}?")
        fresh = self.workspace.unchanged(views)
        current = lookup(fresh, target).recheck(item)
        self.aim(current)
        self.task.desktop.perform(validate_action(Command("click", current.name), current), current)
        self.used.add(signature)
        self.progress("Checking")
        state = fingerprint(fresh)
        stable = 0
        for _ in range(22):
            time.sleep(.2)
            after = self.workspace.read()
            observed = fingerprint(after)
            if observed != state:
                stable = 0
                state = observed
            elif observed != fingerprint(fresh):
                stable += 1
            if stable >= 3:
                self.completed.append(f"Activated {item.label} in {target.label}. The view changed.")
                return
        raise Problem(f"Activated {item.label} once. I couldn't verify a change, so I stopped.")

    def edit(self, views, proposal):
        target = proposal.tool.snap.target
        signature = ("edit", target.path, target.pid)
        if signature in self.used:
            raise Problem("Stopped before editing that form a second time.")
        rows = []
        for name, item, value in proposal.edits:
            cmd = validate_action(Command("fill", name, value), item)
            rows.append((name, item, cmd))
        if not rows or len(rows) > 6:
            raise Problem("Please choose between one and six fields at a time.")
        draft = "\n\n".join(f"{name}\n{cmd.text}" for name, _, cmd in rows)
        self.send("draft", text=rows[0][2].text if len(rows) == 1 else draft)
        if any(item.private_paste for _, item, _ in rows):
            if len(rows) != 1 or proposal.tool.snap.protected or proposal.tool.snap.truncated:
                raise Problem("Choose one empty field on an unprotected private page.")
            self.task.approve(review_text(rows[0][2], rows[0][1], target.label))
        else:
            self.task.approve(f"Set {len(rows)} field{'s' if len(rows) > 1 else ''} in {target.label}?\n\n{draft}")
        self.used.add(signature)
        self.progress("Editing")
        verified = []
        try:
            for name, item, cmd in rows:
                fresh = self.workspace.unchanged(views)
                destination = lookup(fresh, target)
                current = destination.recheck(item)
                self.aim(current)
                if current.private_paste:
                    from .actions import fill_private_entry
                    fill_private_entry(self.task, destination, current, cmd)
                else:
                    self.task.desktop.perform(cmd, current)
                self.progress("Checking")
                after = self.workspace.read(allow_dirty=target, edit=(current, cmd.text))
                result = after[fresh.index(destination)]
                check = next_snapshot(result, current.path)
                if (check.name, check.role, check.value) != (current.name, current.role, cmd.text):
                    raise Problem("The app didn't return the requested text. Check the field.")
                verified.append(name)
                # An earlier edit may trigger a script or change the source.
                # Do not silently accept its changes to the rest of the form.
                if (fingerprint([v for v in fresh if v is not destination]) !=
                        fingerprint([v for v in after if v is not result])):
                    raise Problem("The source material changed. Check the result.")
                old = destination.form_state()
                new = result.form_state()
                old.pop(current.path, None)
                new.pop(current.path, None)
                if old != new:
                    raise Problem("Another field changed. Check the form.")
                views, target = after, result.target
        except Problem as exc:
            if verified:
                raise Problem("Verified " + ", ".join(verified) + ". " + str(exc)) from None
            raise
        self.completed.append("Verified " + " and ".join(verified) + " in " + target.label + ".")

    def offer(self, views, text):
        """A file is always created by the parent for an explicit user request.

        While the user can still interrupt the preview, the worker retains
        the source references so it can check them again before publication.
        """
        self.send("draft", text=text)
        if (self.task.source == "lips" or (self.task.opts.get("goal") or {}).get("silent")
                or self.task.opts.get("web")):
            self.task.approve("Save this as a new text note?\n\n" + text)
        self.send("offer", text=text)
        if not select.select([sys.stdin], [], [], 45)[0] or sys.stdin.readline().strip() != "check":
            raise Problem("The note expired. Nothing was saved.")
        self.workspace.unchanged(views)
        self.send("document", text=text)

    def dictate(self, value):
        # A focus change must never redirect speech to another window.
        self.workspace.targets = [self.task.target]
        self.send("scope", windows=self.workspace.identities())
        snap, = self.workspace.read()
        fields = describe(snap, 4400)[2]
        if (snap.protected or snap.truncated or len(fields) != 1
                or "Document" not in fields or fields["Document"].value):
            raise Problem("I need a blank, accessible document to type there. I left the app unchanged.")
        edit = ("Document", fields["Document"], value)
        self.edit([snap], Proposal(Tool("edit", snap), edits=(edit,)))
        self.send("scope", windows=self.workspace.identities())
        self.send("acted", text=self.completed[-1])

    def run(self, goal):
        turn = self.task.opts.get("goal") or {"request": goal}
        document = wants_document(turn["request"])
        if document and turn.get("copy") and not turn.get("changes"):
            return self.offer([], turn["draft"])
        self.progress("Reading")
        if not document:
            turn = self.workspace.launch(turn)
            if turn is None:
                return
        if turn.get("launched"):
            value = dictation(turn["request"], goal, self.task.source == "speech")
            if value is not None:
                return self.dictate(value)
        self.workspace.select(turn, document)
        self.send("scope", windows=self.workspace.identities())
        changes = 0
        for _ in range(MAX_STEPS):
            views = self.workspace.read()
            proposal = self.decide(turn, views, document)
            if proposal is None:
                changes += 1
                if changes > 2:
                    raise Problem("The windows keep changing. Ask again when the view settles.")
                self.progress("Rereading")
                continue
            tool = proposal.tool
            if tool.kind == "document" and document:
                if turn.get("saved"):
                    self.send("draft", text=proposal.text)
                    self.send("say", text=proposal.text)
                    self.send("notice", text="Revised draft. Say “save it as a note” to keep a new copy.")
                    return
                return self.offer(views, proposal.text)
            if tool.kind == "answer":
                reply = " ".join(self.completed + [proposal.text])
                self.send("draft", text=proposal.text)
                self.send("say", text=reply)
                return
            if tool.kind == "done" and self.completed:
                self.send("say", text=" ".join(self.completed))
                return
            if document or read_only(turn["request"]):
                raise Problem("That step isn't available for this request.")
            if tool.kind == "wait":
                self.progress("Watching")
                for _ in range(40):
                    time.sleep(.5)
                    if fingerprint(views) != fingerprint(self.workspace.read()):
                        break
                else:
                    raise Problem("I didn't see a change in 20 seconds. I stopped watching.")
                continue
            if tool.kind == "press":
                self.press(views, tool)
            elif tool.kind == "edit":
                self.edit(views, proposal)
            else:
                raise Problem("The proposed action isn't available.")
            self.send("numbers", value={})
            self.send("scope", windows=self.workspace.identities())
            # Private control has a short-lived notice above the app. Keep
            # the latest receipt legible while retaining the full task history.
            receipt = self.completed[-1] if self.task.opts.get("control") else " ".join(self.completed)
            self.send("acted", text=short(receipt, 480))
            if tool.kind == "edit" and not re.search(
                    r"\b(?:then|both (?:windows|apps)|after that|next,|also (?:write|edit|fill))\b",
                    turn["request"], re.I):
                return
        raise Problem("Stopped after eight decisions. Please check the result.")
