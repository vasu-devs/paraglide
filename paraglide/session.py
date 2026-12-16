"""Event-driven session. All UI state lives on the GTK main thread."""
from __future__ import annotations

import datetime as dt
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, replace
from pathlib import Path

from gi.repository import GLib

from .controls import short
from .goals import (capability_question, read_only, retracts, revision, route, save_previous, transfer_previous,
                    uses_previous, wants_document)
from .intent import LOCAL, Command, Problem, mic_question, sequence, spoken, voice_text, wake_control
from .scene import Mark, Scene, State

ROOT = Path(__file__).resolve().parent.parent
MUTED = "Unmute your mic in Linux to use voice wake."
PAUSE_FOR_TALK = "Pause briefly. Speak when the badge says Listening."
TASK_BOOT = (
    "import sys;sys.path.insert(0,sys.argv[1]);"
    "from paraglide.task import main;raise SystemExit(main())"
)
MAP_BOOT = (
    "import sys;sys.path.insert(0,sys.argv[1]);"
    "from paraglide.discussion import main;raise SystemExit(main())"
)


def speech_python():
    env = Path(os.environ.get("PARAGLIDE_VOICE_ENV", ROOT / ".venv-voice"))
    return str(env / "bin/python") if (env / "bin/python").is_file() else sys.executable


def voice_argv(config):
    argv = [speech_python(), "-I", str(ROOT / "paraglide/speech.py"),
            "--model", config.speech_model, "--language", config.language,
            "--device", config.device, "--pause", str(config.pause), "--beam", str(config.beam),
            "--threads", str(config.threads), "--vocabulary=" + config.vocabulary]
    if getattr(config, "agent", False) and config.device == "cuda":
        argv.append("--low-vram")
    if config.standby or config.check_wake:
        argv += ["--standby", "--watch-parent"]
        if getattr(config, "agent", False):
            argv.append("--conversation")
        if config.phrase:
            argv += ["--phrase", config.phrase]
    return argv


class Worker:
    """A child with a JSON-lines pipe. Late events cannot affect a new turn."""
    def __init__(self, argv, callback, voice=False, env=None):
        self.callback = callback
        self.closed = False
        self.cancellable = None
        self.voice = voice
        self.process = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8",
            start_new_session=True, bufsize=1,
            env={**(env if env is not None else os.environ), "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "1"},
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        p = self.process
        try:
            for line in p.stdout:
                if self.closed:
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and "event" in event:
                    GLib.idle_add(self._deliver, event)
        finally:
            p.stdout.close()
            code = p.wait()
            GLib.idle_add(self._deliver, {"event": "exit", "code": code})

    def _deliver(self, event):
        if not self.closed:
            self.callback(self, event)
        return False

    def send(self, line):
        try:
            self.process.stdin.write(line + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise Problem("That step has expired. Please try again.") from None

    def close(self, wait=False):
        self.closed = True
        if self.cancellable:
            self.cancellable.cancel()
        p = self.process
        if not p.stdin.closed:
            try:
                p.stdin.close()
            except OSError:
                pass
        if p.poll() is None:
            try:
                # Voice owns a recorder in its private process group. For task
                # workers, leave any user-approved GUI applications alone.
                if self.voice:
                    os.killpg(p.pid, signal.SIGTERM)
                else:
                    p.terminate()
            except ProcessLookupError:
                pass
        if wait:
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                if self.voice:
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    p.kill()
                p.wait(timeout=1)


class Session:
    def __init__(self, config, refresh, quit_app):
        self.config, self.refresh, self.quit_app = config, refresh, quit_app
        self.scene = Scene()
        self.target = config.target
        self.numbers = {}
        self.screen = [0, 0, 1024, 768]
        self.worker = self.voice = self.lips = None
        self.web = None
        self.desk = None
        self.video = None
        self.model_host = None
        self._visual_marks = None
        self.closing_desk = False
        self.closed = False
        self.listening = False
        self.input_muted = False
        self.awake = False
        self.conversing = False
        self.waiting_for_quiet = False
        self._wake_miss = None
        self._mic_reply = None
        self.open_lips = None
        self.speaking = False
        self.decoding = False
        self.level = 0.
        self.editor = not config.listen
        self.status = ""
        self.notice = ""
        self.review = ""
        self.aim = None
        self.context = deque(maxlen=3)
        self.goal = None
        self._offered = ""
        self._preview = None
        self._checking = False
        self.pending = deque()
        self.pace = .18
        self.turn = ""
        self.source = "text"
        self.last_escape = -10.
        self._timer = None
        self._aim_timer = None
        self._notice_timer = None
        self._speech_cutoff = 0.
        self._format_followup = None
        self.expected_field = ""
        self._escape_timer = None
        self._conversation = False
        self._map_notes = ""
        self.map_worker = None

    def caption(self):
        if self.lips:
            return "Silent"
        if self.review:
            return "Review"
        if self.status:
            return self.status
        if self.scene.state.mapping:
            return "Mapping…" if self.map_worker else "Live map"
        if self.voice:
            if self.input_muted:
                return "Mic muted"
            if not self.listening:
                return "Starting…"
            if self.waiting_for_quiet:
                return "Pause…"
            if self.decoding and not self.speaking:
                return "Decoding…"
            if self.config.standby and not self.awake and not self.conversing:
                if self.speaking:
                    return "Checking…"
                if self.config.phrase:
                    return "Voice wake"
                return "“Hey Glide”"
            return "Listening"
        return "ParaGlide" if self.editor else "Type a task"

    def note(self, text, seconds=5):
        self.notice = text
        if self._notice_timer:
            GLib.source_remove(self._notice_timer)
            self._notice_timer = None
        if text and seconds:
            def dismiss():
                self.notice = ""
                self._notice_timer = None
                self.refresh()
                return False
            self._notice_timer = GLib.timeout_add(round(seconds*1000), dismiss)
        self.refresh()

    def cancel(self, closing=False):
        if self.lips:
            self.lips.close()
        self._forget_notes(wait=closing)
        self.pending.clear()
        self.goal = None
        if self._preview is not None:
            self.scene.state, self._preview = self._preview, None
        self._offered = ""
        self._checking = False
        self._format_followup = None
        self.expected_field = ""
        self.closing_desk = False
        if self.desk:
            self.desk.cancel()
        if self.video:
            self.video.cancel()
        self.review = self.status = ""
        self.aim = None
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = None
        if self.worker:
            self.worker.close(wait=closing)
            self.worker = None
        self.refresh()

    def stop(self, force=False):
        if self.closed:
            return
        if not force and (self.desk or (self.video and self.video.unsaved)):
            self.interrupt()
            self.disable_voice(wait=True)
            self.editor = False
            self.closing_desk = True
            self.review = ("Close the video and discard unsaved edits?\nThe original file will stay unchanged."
                           if self.video else "End the private desktop and close its apps?\n"
                           "Unsaved changes can be lost. Cancel to save your work first.")
            self.refresh()
            return
        self.closed = True
        if self._escape_timer:
            GLib.source_remove(self._escape_timer)
            self._escape_timer = None
        self.cancel(closing=True)
        self.disable_voice(wait=True)
        self.context.clear()
        self.numbers.clear()
        self.scene = Scene()
        self.quit_app()

    def escape(self):
        now = time.monotonic()
        if now-self.last_escape < .65:
            self.stop()
            return
        self.last_escape = now
        if self._escape_timer:
            GLib.source_remove(self._escape_timer)
        def release():
            self._escape_timer = None
            self.refresh()
            return False
        # Let an already-focused overlay receive the second Esc before it
        # gives keyboard input back. Never request exclusive focus.
        self._escape_timer = GLib.timeout_add(655, release)
        self.editor = False
        self.interrupt()
        self.note("Stopped. Esc again to exit.", 1.2)

    @property
    def keyboard(self):
        return bool(self.editor or self.review or self._escape_timer)

    def interrupt(self):
        self._speech_cutoff = time.monotonic()
        self.disarm()
        if self.scene.state.mapping:
            self.scene.do(Command("map_end"))
        self._conversation = False
        self.context.clear()
        self.cancel()

    def capabilities(self):
        if self.desk:
            return ("I can click, type, scroll and drag on this private desktop. Say “Show controls”. "
                    "Use ParaGlide Wake to open apps on your regular desktop.")
        if self.web or self.config.target:
            return ("I can read controls, click buttons and draft text in this window. "
                    "Say “Show controls”. Use ParaGlide Wake to open other apps.")
        return ("I can open apps, use visible controls and write in accessible editors. "
                "Try “Open Calculator and Text Editor”. Each launch needs an on-screen approval. "
                "I can't run shell commands or control every window.")

    def submit(self, text, source="text", expected_field=""):
        if self.lips:
            if source == "speech":
                return
            self.lips.close()
        try:
            # A submitted lip draft can contain an unpunctuated sequence
            # of directions. Only the microphone needs a wake phrase.
            natural = source in {"speech", "lips"}
            wake = self.config.wake if source == "speech" else ""
            steps = spoken(text, wake) if natural else sequence(text)
            if not steps:
                return
            if source != "speech":
                self.disarm()
            raw = voice_text(text, wake) if natural else text.strip()
            agent = getattr(self.config, "agent", False) and not self.video and not self.scene.state.mapping
            if agent and self.goal and self.worker and retracts(raw):
                self.interrupt()
                self.note("Stopped.", 1.5)
                return
            revising = (agent and self.goal and steps[0].op not in ("stop", "quit") and not save_previous(raw)
                        and revision(raw, reviewing=bool(self.review)))
            if natural and self.review and steps[0].op not in ("stop", "quit") and not revising:
                return  # A transcript is never consent.
            if len(steps) > 1 and any(step.op == "map_start" for step in steps):
                raise Problem("Start a live diagram as a separate instruction.")
            if self.scene.state.mapping and steps[0].op not in {"stop", "quit"}:
                if len(steps) != 1 or steps[0].op not in {
                    "branch", "clear", "undo", "map_start", "map_end", "export"
                }:
                    # Neither notes nor model output may enter the app worker.
                    if self._conversation:
                        if len(steps) == 1 and steps[0].op == "ask":
                            self._map_turn(steps[0].text)
                    else:
                        self.scene.listen_to_map(steps[0].text if steps[0].op == "ask" else text)
                    self.editor = False
                    self.refresh()
                    return
            if source == "speech" and steps[0].op == "ask" and not self.config.model and not self.video:
                if self.scene.state == State():
                    self.note("I didn't catch a command. Try “help”.", 2)
                return
            if steps[0].op == "quit":
                self.stop()
                return
            if steps[0].op == "stop":
                self.interrupt()
                self.note("Stopped.", 1.5)
                return
            if self.video:
                if source != "speech":
                    self._speech_cutoff = time.monotonic()
                self.video.submit(raw, source)
                return
            if agent:
                if mic_question(raw):
                    self._mic_reply = self.mic_status(source)
                    steps = [Command("answer", text=self._mic_reply)]
                elif (len(steps) == 1 and steps[0].op == "help") or capability_question(raw):
                    steps = [Command("answer", text=self.capabilities())]
                else:
                    steps = route(raw, steps, revising)
            goal = None
            if steps[0].op == "agent":
                if revising:
                    goal = dict(self.goal, changes=[*self.goal.get("changes", []), raw])
                    if len(goal["changes"]) > 5:
                        self.cancel()
                        raise Problem("Please restate the task with your latest changes.")
                else:
                    goal = {"request": raw}
                    if uses_previous(raw) and (self.goal or transfer_previous(raw) or save_previous(raw)):
                        if not self.goal or not self.goal.get("draft"):
                            self.cancel()
                            raise Problem("I need a draft first. Tell me what to include.")
                        goal["draft"] = self.goal["draft"]
                        goal["silent"] = self.goal.get("silent", False)
                        if save_previous(raw):
                            goal["copy"] = True
                        elif transfer_previous(raw):
                            goal["transfer"] = True
                        elif read_only(raw):
                            goal["windows"] = self.goal.get("windows", [])
                            goal["topic"] = self.goal["request"][:400]
                if source == "lips":
                    goal["silent"] = True
            self.cancel()
            self.goal = goal
            self.note("")
            if source != "speech":
                self._speech_cutoff = time.monotonic()
            self.editor = False
            self.turn, self.source = text, source
            self.expected_field = expected_field
            self.pending.extend(steps)
            self.next()
        except (OSError, Problem) as exc:
            self.note(str(exc))

    def next(self):
        if self.closed or self.worker or not self.pending:
            self.refresh()
            return
        cmd = self.pending.popleft()
        try:
            if cmd.op in LOCAL:
                if cmd.op == "export":
                    self.export(cmd.arg)
                elif cmd.op in {"faster", "slower"}:
                    self.pace = .05 if cmd.op == "faster" else .65
                    self.note("Quick steps" if cmd.op == "faster" else "Slower steps", 1.6)
                else:
                    if cmd.op == "map_start" and cmd.arg == "conversation" and not self.model_host:
                        raise Problem("Use --local for conversation maps, or start a live diagram without a model.")
                    self.scene.do(cmd)
                    if cmd.op == "map_start":
                        self._conversation = cmd.arg == "conversation"
                        if self._conversation:
                            self.model_host.warm()
                    elif not self.scene.state.mapping:
                        self._conversation = False
                    if cmd.op == "clear":
                        self.numbers = {}
                        self.context.clear()
                    if cmd.op == "apply":
                        self._schedule(self._advance, .58)
                        self.refresh()
                        return
                self.refresh()
                if self.pending:
                    self._schedule(self.next, self.pace)
                return
            group = [cmd]
            while self.pending and self.pending[0].op not in LOCAL:
                group.append(self.pending.popleft())
            if self._visual_marks and self.scene.state.marks is self._visual_marks:
                self.scene.annotate([], self.scene.state.text)
            self._visual_marks = None
            if self.model_host and not self.model_host.running():
                raise Problem("The local model service stopped. Reopen ParaGlide to start it again.")
            opts = dict(target=self.target, numbers=self.numbers, screen=self.screen, web=bool(self.web),
                        expected_field=self.expected_field,
                        agent=bool(self.goal), goal=self.goal, pinned=bool(getattr(self.config, "target", "")),
                        control=bool(self.desk),
                        model=self.config.model, port=self.config.port, vision=self.config.vision,
                        context=list(self.context), source=self.source,
                        instruction=self.turn if len(group) == 1 and not self.pending else "",
                        pace=self.pace, hands_free=self.config.hands_free)
            self.status = "Watching" if cmd.op == "watch" else "Working"
            self.worker = Worker([sys.executable, "-I", "-c", TASK_BOOT, str(ROOT)], self.task_event,
                                 env=self.desk.env if self.desk else None)
            self.worker.send(json.dumps({"commands": [asdict(step) for step in group], "options": opts}))
            self.refresh()
        except (OSError, Problem) as exc:
            self.cancel()
            self.note(str(exc))

    def _check_document(self):
        if not self._offered or not self.worker:
            return
        if self.speaking or self.decoding or self.awake:
            self._schedule(self._check_document, .15)
            return
        try:
            self._checking = True
            self.status = "Checking"
            self.worker.send("check")
        except Problem as exc:
            self.cancel()
            self.note(str(exc))

    def _document(self, kind, text):
        from .documents import publish
        if (not self.goal or self.goal.get("saved") or not wants_document(self.goal["request"])
                or text != self.goal.get("draft")):
            self.cancel()
            self.note("Please ask explicitly to save a note.")
            return
        if kind == "offer":
            self._offered = text
            self._preview = self.scene.state
            self.scene.state = replace(self._preview, text=text[:2000])
            self.status = "Preview"
            self._schedule(self._check_document, 1.8)
            return
        if (not self._checking or self._offered != text or self.speaking or self.decoding or self.awake):
            self.cancel()
            self.note("Paused before saving the note.")
            return
        self._checking = False
        self._offered = ""
        try:
            path = publish(self.config.export_dir, text)
        except (OSError, Problem) as exc:
            self.cancel()
            self.note(f"Couldn't verify the note. {exc}")
            return
        self.goal["saved"] = True
        self.scene.state, self._preview = self._preview, None
        self.scene.say(text)
        self.note("Saved " + str(path), 8)

    def _schedule(self, func, delay):
        def run():
            self._timer = None
            func()
            return False
        self._timer = GLib.timeout_add(round(delay*1000), run)

    def _advance(self):
        if self.scene.advance() and self.scene.state.progress < 3:
            self._schedule(self._advance, .58)
        elif self.pending:
            self._schedule(self.next, self.pace)
        self.refresh()

    def task_event(self, worker, event):
        if self.worker is not worker or self.closed:
            return
        kind, text = event["event"], event.get("text", "")
        if kind == "web" and self.web:
            self.web.request(worker, event["request"])
        elif kind == "control" and self.desk:
            self.desk.request(worker, event["request"], self)
        elif kind == "target":
            old = self.target
            self.target = event["target"]
            if old and self.target != old:
                self.context.clear()
                self.numbers = {}
        elif kind == "numbers":
            self.numbers = event["value"]
        elif kind == "scope" and self.goal:
            self.goal["windows"] = event["windows"]
        elif kind == "opened" and self.goal:
            if text:
                self.goal["request"] = text
            else:
                self.goal = None
        elif kind == "draft" and self.goal:
            self.goal["draft"] = text
        elif kind in {"offer", "document"}:
            self._document(kind, text)
        elif kind == "say":
            self.scene.say(text)
        elif kind == "notice":
            self.note(text)
        elif kind == "marks":
            self.scene.annotate([Mark(**m) for m in event["marks"]], text)
            if event.get("visual"):
                self._visual_marks = self.scene.state.marks
        elif kind == "aim":
            self.aim = Mark(**event["mark"])
            if self._aim_timer:
                GLib.source_remove(self._aim_timer)
            def clear():
                self._aim_timer = None
                self.aim = None
                self.refresh()
                return False
            self._aim_timer = GLib.timeout_add(630, clear)
        elif kind == "working":
            self.status = text
        elif kind == "acted":
            if self.web and event.get("formatted"):
                self._format_followup = (self._speech_cutoff, *event["formatted"])
            self.scene.annotate([], "" if self.desk else text)
            if self.desk and text != "Sent input to the private desktop.":
                self.note(text, 1.8)
        elif kind == "review":
            self.review = text
            self.editor = False
        elif kind == "finished":
            self.context.append([short(self.turn, 380), short(self.scene.state.text, 350)])
            self.status = self.review = ""
            self.worker = None
            worker.close()
            if self.pending:
                self._schedule(self.next, self.pace)
        elif kind in {"problem", "exit"}:
            self.cancel()
            self.note(text or "The app stopped responding. Try again.", 6)
        self.refresh()

    def respond(self, yes):
        if yes and self.goal and (self.speaking or self.decoding or self.awake):
            return  # A spoken correction in flight takes priority.
        previous = self._speech_cutoff
        self.disarm()
        if self.closing_desk:
            if yes:
                self.stop(force=True)
            else:
                self.cancel()
                self.note("Kept the video open." if self.video else "Control stopped. Your app is still open.", 1.5)
            return
        if self.video and self.video.pending:
            self._speech_cutoff = time.monotonic()
            self.video.respond(yes, previous)
            return
        if not self.worker or not self.review:
            return
        self._speech_cutoff = time.monotonic()
        self.review = ""
        if not yes:
            self.cancel()
            self.note("Skipped.", 1.5)
            return
        try:
            self.worker.send("approve")
        except Problem as exc:
            self.cancel()
            self.note(str(exc))
        self.refresh()

    def _forget_notes(self, wait=False):
        self._map_notes = ""
        if self.map_worker:
            self.map_worker.close(wait=wait)
            self.map_worker = None

    def _map_turn(self, text=""):
        """One read-only extraction at a time. Coalesce fragments during inference."""
        from .discussion import WINDOW, add_groups
        if not self.model_host or not self.model_host.running():
            self._forget_notes()
            raise Problem("The local map model stopped. Restart the session or use explicit branches.")
        if text:
            self._map_notes = (self._map_notes+" "+text).strip()[-WINDOW:]
            state = self.scene.state
            immediate = add_groups(state.diagram, None, self._map_notes)
            self.scene.set(replace(state, diagram=immediate))
        if self.map_worker or not self._map_notes:
            return
        notes = self._map_notes

        def receive(worker, event):
            if (self.map_worker is not worker or self.closed or not self.scene.state.mapping
                    or not self._conversation):
                return
            worker.close()
            self.map_worker = None
            if event["event"] == "map":
                state = self.scene.state
                updated = add_groups(state.diagram, event.get("data"), notes)
                self.scene.set(replace(state, diagram=updated))
                if self._map_notes != notes:
                    try:
                        self._map_turn()
                    except (OSError, Problem) as exc:
                        self.note(str(exc))
            else:
                self._forget_notes()
                self.note("Couldn't interpret those notes. Try an explicit branch.")
            self.refresh()

        try:
            self.map_worker = Worker([sys.executable, "-I", "-c", MAP_BOOT, str(ROOT)], receive)
            self.map_worker.send(json.dumps(dict(model=self.config.model, port=self.model_host.port,
                                                topic=self.scene.state.diagram[0][0], text=notes)))
        except (OSError, Problem):
            self._forget_notes()
            raise

    def mic_status(self, source="text"):
        """The recogniser and session know the mic state. A text model doesn't."""
        if not self.voice:
            return "The microphone is off in ParaGlide. Open ParaGlide Wake to enable it."
        if self.input_muted:
            return MUTED
        if not self.listening:
            return "The microphone is starting. Wait for the listening indicator."
        if self.waiting_for_quiet:
            return PAUSE_FOR_TALK
        heard = "I heard you. " if source == "speech" else "The microphone is on. "
        if (source != "speech" and self.config.standby and self.config.agent
                and (self.review or self.worker or self.speaking or self.decoding)):
            return heard + self.talk_problem()
        if not self.config.standby:
            if self.config.wake:
                return heard + f"Start each request with “{self.config.wake}”."
            return heard + "You can speak without a wake phrase."
        if self.conversing:
            return heard + "You can keep talking until 30 seconds of silence."
        name = self.config.phrase or "Hey Glide"
        if self.awake:
            return heard + "Listening for one request."
        if not self.config.agent:
            return heard + f"Say “{name}” before each request."
        if source != "speech" and self._wake_miss:
            stage, when = self._wake_miss
            if time.monotonic() - when <= 20:
                reason = ("Speech detected, but the wake phrase wasn't confirmed."
                          if stage == "verification" else "Speech detected. I missed the wake phrase at the start.")
                return heard + reason + f" Pause, then say “{name}” or run paraglide talk."
        return heard + f"Say “{name}, stay with me” for follow-ups."

    def talk_problem(self):
        """Explain why a manual start is unavailable, without reading any task content."""
        if self.closed or not self.config.agent or not self.config.standby or not self.voice or self.lips:
            return "Start ParaGlide Wake with paraglide wake --agent."
        if self.input_muted:
            return MUTED
        if not self.listening:
            return "The microphone is starting. Wait for the listening indicator."
        if self.waiting_for_quiet:
            return PAUSE_FOR_TALK
        if self.review:
            return "Finish the pending review before starting a conversation."
        if self.worker:
            return "A task is running. Wait for it to finish or cancel it."
        if self.speaking or self.decoding:
            return "Processing speech. Wait for the result."
        return ""

    def talk(self):
        """Open one time-limited conversation on an already active wake mic."""
        if self.talk_problem():
            return False
        try:
            self._speech_cutoff = time.monotonic()
            self.voice.send("talk")
        except Problem:
            return False
        return True

    def enable_wake(self, phrase=""):
        if phrase:
            from .wake_model import validate
            try:
                validate(phrase)
            except ValueError as exc:
                self.note(str(exc))
                return False
        if self.config.wake or self.config.hands_free:
            # Don't leave continuous listening on after a request for standby.
            self.mute()
            self.note("Microphone off. End this session before switching to Hey Glide.")
            return False
        changed = phrase and self.config.phrase != phrase
        if self.voice and (not self.config.standby or changed):
            self.disable_voice(wait=True)
        if changed:
            self.config.phrase = phrase
        self.config.standby = True
        self.enable_voice()
        return bool(self.voice)

    def disarm(self):
        if self.voice and self.config.standby:
            self.awake = self.conversing = self.waiting_for_quiet = False
            self._speech_cutoff = time.monotonic()
            try:
                self.voice.send("disarm")
            except Problem:
                self.disable_voice(wait=True)

    def mute(self):
        if self.voice:
            self.disable_voice(wait=True)
            self.editor = not self.review
            self.note("Microphone off.", 1.5)

    def enable_voice(self):
        if self.lips:
            self.lips.close()
        if not self.voice:
            try:
                self.voice = Worker(voice_argv(self.config), self.voice_event, voice=True)
                self.editor = False
            except OSError:
                self.note("Voice couldn't start. Try bin/setup-voice.")
        self.refresh()

    def disable_voice(self, wait=False):
        self._forget_notes(wait=wait)
        self._format_followup = None
        if self.voice:
            self.voice.close(wait=wait)
            self.voice = None
        self.input_muted = self.awake = self.listening = self.speaking = self.decoding = self.conversing = False
        self.waiting_for_quiet = False
        self._wake_miss = None
        if self.notice in (MUTED, PAUSE_FOR_TALK):
            self.notice = ""
        self.level = 0
        self.refresh()

    def voice_event(self, worker, event):
        if worker is not self.voice or self.closed:
            return
        kind = event["event"]
        if kind == "wake-missed":
            # Only a stage and its age are useful. Never log text or change the
            # visible overlay in response to ordinary background speech.
            self._wake_miss = (event["stage"], time.monotonic())
            return
        if kind in {"listening", "input-muted", "start", "awake", "conversation"}:
            self._wake_miss = None
        if kind in {"listening", "input-muted", "standby", "conversation", "talk-timeout"}:
            self.waiting_for_quiet = False
            if self.notice == PAUSE_FOR_TALK:
                self.notice = ""
        if kind == "listening":
            self.listening = True
            self.input_muted = False
            if getattr(self.config, "agent", False) and self.model_host:
                self.model_host.warm()
            if self.config.phrase:
                self.note(f"Say “{self.config.phrase}” to start.")
            elif self.notice == MUTED:
                self.note("")
        elif kind == "input-muted":
            self.input_muted = True
            self.speaking = self.listening = self.decoding = self.awake = self.conversing = False
            self.level = 0
            self._speech_cutoff = time.monotonic()
            self.note(MUTED, 6)
        elif kind == "standby":
            self.speaking = self.decoding = self.awake = self.conversing = False
            self.level = 0
        elif kind == "pause-for-talk":
            self.waiting_for_quiet = True
            self.note(PAUSE_FOR_TALK, 3)
        elif kind == "talk-timeout":
            self.note("I couldn't find a pause. Try Talk again when it's quieter.", 3)
        elif kind == "conversation":
            self.decoding = self.awake = False
            self.conversing = event["recorded_at"] > self._speech_cutoff
            if self.conversing:
                if self.model_host:
                    self.model_host.warm()
                self.note("Listening until 30 seconds of silence. Say “go to sleep” for standby.", 3)
            else:
                self.disarm()
        elif kind == "awake":
            self.decoding = False
            self.awake = event["recorded_at"] > self._speech_cutoff
            self.level = 0
            if not self.awake:
                self.disarm()
            elif getattr(self.config, "agent", False) and self.model_host:
                self.model_host.warm()
        elif kind == "start":
            self.speaking = True
            # A previous mic check must not look like the next task's result,
            # even when the new utterance is unclear or the task fails.
            if self._mic_reply and self.scene.state.text == self._mic_reply:
                self.scene.say("")
            self._mic_reply = None
            if self.config.phrase and self.notice == f"Say “{self.config.phrase}” to start.":
                self.note("")
        elif kind == "end":
            self.speaking, self.decoding = False, True
        elif kind == "level":
            self.level = event["amount"]
        elif kind == "transcript":
            self.decoding = self.awake = False
            at = event.get("recorded_at", time.monotonic())
            if (at > self._speech_cutoff and getattr(self.config, "agent", False)
                    and wake_control(event["text"]) == "mute"):
                self.mute()
                return
            if self.config.standby:
                if at <= self._speech_cutoff:
                    return
                control = wake_control(event["text"])
                if control == "mute":
                    self.mute()
                    return
                if control == "standby":
                    self.interrupt()
                    self.note(f"Waiting for “{self.config.phrase or 'Hey Glide'}”.", 1.5)
                    return
                if control == "lips":
                    if self.open_lips and not self.review:
                        self.open_lips()
                    return
            followup, self._format_followup = self._format_followup, None
            if at > self._speech_cutoff or (self.video and self.video.is_cut_followup(event["text"], at)):
                self.submit(event["text"], source="speech")
            elif followup and self.web and not self.worker and not self.review:
                # A sentence can start just before the previous format was
                # approved. It can request a new review only if speech continued
                # past that approval, in the same field and document.
                confirmed, target, path = followup
                if (0 <= confirmed-at < 3 and confirmed == self._speech_cutoff
                        and confirmed < event.get("recorded_until", at) and time.monotonic()-at < 12):
                    try:
                        cmds = spoken(event["text"], self.config.wake)
                    except Problem:
                        cmds = []
                    if len(cmds) == 1 and cmds[0].op == "format" and cmds[0].target == target:
                        self.submit(event["text"], source="speech", expected_field=path)
        elif kind in {"error", "exit"}:
            self.disable_voice()
            self.editor = True
            self.note(event.get("text", "The microphone stopped."), 7)
        elif kind in {"skipped", "unclear"}:
            self.decoding = False
            if self._offered:
                self.cancel()
                self.note("I missed that. Stopped before saving.")
                return
            self.note("Couldn't hear that clearly.", 2)
        self.refresh()

    def export(self, kind=""):
        if self.scene.state == State():
            raise Problem("Draw something first.")
        board = None
        if kind == "excalidraw":
            from .board import document
            board = document(self.scene.state.diagram)
        root = Path(self.config.export_dir).expanduser()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        suffix = ".excalidraw" if board else ".svg"
        path = root / (dt.datetime.now().strftime("ParaGlide-%Y%m%d-%H%M%S-%f") + suffix)
        with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            if board:
                f.write(json.dumps(board, ensure_ascii=False, indent=2).encode("utf-8"))
            else:
                from .paint import cairo, paint_scene
                width, height = self.screen[2:]
                with cairo.SVGSurface(f, width, height) as surf:
                    paint_scene(cairo.Context(surf), self.scene.state, width, height)
        self.note("Saved " + str(path))
