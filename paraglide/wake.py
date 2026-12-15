"""On-device wake detection and one-command listening for the speech worker.

The small keyword model sees only the beginning of speech. A match is a
candidate, never a command. Whisper must also hear the name at the start.
"""
from __future__ import annotations

from contextlib import closing
from copy import copy
import os
import queue
import re
import select
import sys
import threading
import time

from .intent import QUIT, STOP, strip_intro, wake_control
from .speech import (FRAME, MAX_QUEUE_AGE, RATE, Gate, emit, input_muted, probabilities,
                     publish, source, transcribe)

WINDOW = 8
CONVERSATION = 30
PREFIX_FRAMES = 70  # 2.24 seconds, including the VAD pre-roll.
PREFIX = re.compile(r"^\s*hey[\s,.!?–—-]*(?:para[\s-]*)?glide\b[\s,.!?:;–—-]*", re.I)
# Include ordinary, similar-sounding alternatives. A prompt with only the
# product name can turn a greeting like “hey, glad…” into a false command.
HINTS = "Hey Glide. Hey ParaGlide. Hey, glad you came. Clive. Mute the microphone. Read my lips."
MUTE_HINTS = "Hey Glide, mute the microphone. Hey ParaGlide. Hey, glad you came. Clive. End the session. Read my lips."


class InputMuted(Exception):
    """Leave the recorder context before waiting for the user to unmute."""


def command(text, followup, prefix=PREFIX):
    """None rejects a candidate. An empty string opens a single timed turn."""
    match = prefix.match(text)
    if not match and not followup:
        return None
    value = text[match.end():].strip() if match else text.strip()
    if wake_control(value) == "arm":
        return ""
    if not match and not value:
        return None
    return value


def frames(stream, args):
    start = time.monotonic()
    for index, (frame, p) in enumerate(probabilities(stream), 1):
        if args.wav and args.realtime:
            time.sleep(max(0, start + index*FRAME/RATE - time.monotonic()))
        yield index, frame, p, time.monotonic()


def buffered(stream, args):
    """Keep reading during inference. A gap invalidates the entire current turn."""
    if args.wav and not args.realtime:
        yield from frames(stream, args)
        return
    items = queue.Queue(maxsize=int(MAX_QUEUE_AGE*RATE/FRAME))
    stopped = threading.Event()

    def put(item):
        while not stopped.is_set():
            try:
                items.put_nowait(item)
                return
            except queue.Full:
                try:
                    items.get_nowait()
                except queue.Empty:
                    pass

    def reader():
        try:
            for item in frames(stream, args):
                if stopped.is_set():
                    return
                put(item)
        except Exception as exc:
            put(exc)
        finally:
            put(None)

    thread = threading.Thread(target=reader, name="wake-audio", daemon=True)
    thread.start()
    try:
        while (item := items.get(timeout=8)) is not None:
            if isinstance(item, Exception):
                raise item
            yield item
    except queue.Empty:
        raise ValueError("No microphone audio arrived. Check the default input in Linux.") from None
    finally:
        stopped.set()


class Wake:
    def __init__(self, detector, model, args):
        self.detector, self.model, self.args = detector, model, args
        self.hinted = copy(args)
        phrase = getattr(args, "phrase", "")
        self.prefix = PREFIX
        hints = HINTS
        if phrase:
            words = r"[\s,.!?–—-]+".join(map(re.escape, phrase.split()))
            self.prefix = re.compile(r"^\s*"+words+r"\b[\s,.!?:;–—-]*", re.I)
            hints = phrase+". Mute the microphone. Read my lips."
        self.hinted.vocabulary = (hints+" "+args.vocabulary).strip()
        self.follow_args = copy(args)
        if getattr(args, "conversation", False) and args.vocabulary:
            # The follow-up has no wake prefix. Prime desktop terminology
            # without nudging the recogniser to insert the wake phrase.
            self.follow_args.initial_prompt = "Use the apps on this Linux desktop. " + args.vocabulary
        self.live = not args.wav or args.realtime
        self.deadline = self.origin = 0.
        self.conversation = False
        self.last = 0
        self.gate = Gate(args.pause)
        self.onset = self.until = self.speech_end = 0.
        self.active = self.discard = self.followup = False
        self.skip_quiet = 0
        self.stream = None

    def standby(self, skip=False):
        self.deadline = self.origin = 0.
        self.conversation = False
        self.active = self.followup = False
        self.stream = None
        self.gate = Gate(self.args.pause)
        self.discard = False
        self.skip_quiet = self.gate.quiet_limit if skip else 0
        emit("standby")

    def detect(self, samples, end):
        import numpy as np
        stream = self.stream
        stream.accept_waveform(RATE, samples)
        if end:
            # Flush one partial model chunk, even for a very short wake phrase.
            stream.accept_waveform(RATE, np.zeros(RATE//2, dtype="float32"))
        while self.detector.is_ready(stream):
            self.detector.decode_stream(stream)
            # Reading a hit consumes it. Take keyword and token times from
            # the same native result so a quoted name mid-sentence is ignored.
            result = self.detector.keyword_spotter.get_result(stream)
            if result.keyword:
                self.stream = None
                return (result.keyword == "wake" and bool(result.timestamps)
                        and result.timestamps[0] <= .42)
        return False

    def feed(self, index, frame, probability, now):
        import numpy as np
        clock = now if self.live else index*FRAME/RATE
        if index != self.last+1 or (self.live and time.monotonic()-now > MAX_QUEUE_AGE):
            self.standby(skip=True)
            emit("skipped")
        self.last = index
        if self.skip_quiet:
            self.skip_quiet = self.skip_quiet-1 if probability < .35 else self.gate.quiet_limit
            return
        if self.deadline and not self.gate.frames and clock > self.deadline:
            self.standby()
        event, audio = self.gate.feed(frame, probability)
        if probability >= .35:
            self.until, self.speech_end = now, clock
        if event == "start":
            # The first utterance can arrive before the pre-roll is full.
            # Keep token timestamps relative to the same onset on cold start.
            missing = self.gate.pre.maxlen - len(self.gate.frames)
            if missing:
                self.gate.frames[:0] = [np.zeros(FRAME, dtype="float32")] * missing
            self.onset = now
            self.followup = bool(self.deadline)
            self.active = self.followup
            if self.active:
                emit("start")
            elif not self.discard:
                self.stream = self.detector.create_stream()
        if self.stream is not None:
            samples = np.concatenate(self.gate.frames) if event == "start" else frame
            limit = len(self.gate.frames) >= PREFIX_FRAMES
            if self.detect(samples, bool(audio) or limit):
                self.active = True
                emit("start")
            elif self.stream is None or limit:
                self.stream = None
                self.discard = True
        if self.discard and self.gate.frames:
            # Keep the silence counter, not a recording of unrelated speech.
            del self.gate.frames[:-1]
        if self.active and index % 3 == 0 and self.live:
            emit("level", amount=round(min(1, np.sqrt(np.mean(frame**2)).item()*12), 3))
        if audio:
            if self.active and len(audio) >= 24 * RATE // FRAME:
                # A hard length limit can cut off a correction, negation or
                # second instruction. Drop it and wait for a real pause.
                self.standby(skip=True)
                emit("skipped")
                return
            self.finish(audio)

    def finish(self, audio):
        self.stream = None
        self.discard = False
        if not self.active:
            return
        self.active = False
        emit("end")
        text, elapsed = transcribe(self.model, audio, self.follow_args if self.followup else self.hinted)
        value = command(text, self.followup, self.prefix)
        # A prompt containing the complete microphone command helps with
        # accented speech but also turns sound-alikes into false wakes.
        # It can only close an already active mic. Never let a second
        # decode wake the assistant, approve a review or start a new task.
        if (getattr(self.args, "conversation", False) and not getattr(self.args, "phrase", None)
                and value and not wake_control(value)
                and re.fullmatch(r"\w+ (?:the )?(?:mic|microphone)[.!?]*", value, re.I)):
            retry = copy(self.args)
            retry.vocabulary = (MUTE_HINTS+" "+self.args.vocabulary).strip()
            heard, extra = transcribe(self.model, audio, retry)
            elapsed += extra
            candidate = command(heard, self.followup, self.prefix)
            if candidate and wake_control(candidate) == "mute":
                value = candidate
        if not self.args.wav and input_muted():
            raise InputMuted
        clock = time.monotonic() if self.live else self.speech_end
        if (value and getattr(self.args, "conversation", False)
                and wake_control(value) == "talk"):
            self.conversation = True
            self.deadline = clock + CONVERSATION
            emit("conversation", recorded_at=self.origin or self.onset)
            self.origin = 0.
            return
        if value == "":
            # A follow-up like “turn on” still belongs to the original wake.
            self.origin = self.origin or self.onset
            # Allow eight seconds after the visible cue, including on slower
            # CPUs. File replays instead use the original audio timeline.
            self.deadline = clock + (CONVERSATION if self.conversation else WINDOW)
            emit("awake", recorded_at=self.origin, elapsed_ms=elapsed)
            return
        if value:
            # An interrupted wake cannot authorize a later unprefixed command.
            publish(value, self.origin or self.onset, elapsed, self.until)
            if (self.conversation and not wake_control(value)
                    and strip_intro(value).casefold().rstrip(" .!?,") not in STOP | QUIT):
                self.origin = 0.
                self.deadline = clock + CONVERSATION
                return
        elif self.followup:
            emit("unclear")
        self.standby()


def listen(detector, model, args):
    wake = Wake(detector, model, args)
    check_at = time.monotonic()+3
    with source(args.wav) as stream, closing(buffered(stream, args)) as audio_frames:
        for item in audio_frames:
            if not wake.last:
                emit("listening")
                emit("standby")
            if args.watch_parent and not args.wav and select.select([sys.stdin], [], [], 0)[0]:
                if not os.read(sys.stdin.fileno(), 4096):
                    return
                wake.standby(skip=bool(wake.gate.frames))
            if not args.wav and time.monotonic() >= check_at:
                if input_muted():
                    raise InputMuted
                check_at = time.monotonic()+3
            wake.feed(*item)
        if not args.wav:
            raise ValueError("Microphone stopped. Check the input device and permissions.")
        if wake.gate.frames:
            # A WAV may end on its last phoneme. Flush through the same gate
            # as a quiet mic, including the normal end-of-speech events.
            import numpy as np
            quiet = np.zeros(FRAME, dtype="float32")
            for _ in range(wake.gate.quiet_limit - wake.gate.quiet):
                wake.feed(wake.last+1, quiet, 0., time.monotonic())


def monitor(detector, model, args):
    if args.wav:
        listen(detector, model, args)
        return
    muted = input_muted()
    while True:
        if muted:
            emit("input-muted")
            # Once known muted, require a positive unmute reading to resume.
            # The recorder is closed, and the worker never changes volume.
            while muted:
                if args.watch_parent:
                    if select.select([sys.stdin], [], [], 1)[0] and not os.read(sys.stdin.fileno(), 4096):
                        return
                else:
                    time.sleep(1)
                muted = input_muted() is not False
        try:
            listen(detector, model, args)
            return
        except InputMuted:
            muted = True
