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

from .intent import HEY_GLIDE as PREFIX, QUIT, STOP, strip_intro, wake_control
from .speech import (FRAME, MAX_QUEUE_AGE, RATE, Gate, emit, input_muted, probabilities,
                     publish, source, transcribe)

WINDOW = 8
CONVERSATION = 30
PREFIX_FRAMES = 70  # 2.24 seconds, including the VAD pre-roll.
EARLY_FRAMES = 9  # 288 ms of silence, leaving 416 ms of the usual agent pause.
RESET_FRAMES = 10  # 320 ms of quiet after a rejected prefix, never during a command.
TALK_WAIT = 3  # Never leave a manual request pending in a noisy room.
# Include ordinary, similar-sounding alternatives. A prompt with only the
# product name can turn a greeting like “hey, glad…” into a false command.
HINTS = "Hey Glide. Hey ParaGlide. Hey, glad you came. Clive. Mute the microphone. Read my lips."
MUTE_HINTS = "Hey Glide, mute the microphone. Hey ParaGlide. Hey, glad you came. Clive. End the session. Read my lips."


class InputMuted(Exception):
    """Leave the recorder context before waiting for the user to unmute."""


def command(text, followup, prefix=PREFIX):
    """None rejects a candidate. An empty string opens a single timed turn."""
    text = text.lstrip()
    match = prefix.match(text)
    if not match and (not followup or not text.strip()):
        return None
    # Two quick attempts can arrive in the same utterance. Consume only
    # consecutive, complete names at the start, never a name in dictation.
    while match:
        text = text[match.end():]
        match = prefix.match(text)
    value = text.strip()
    if wake_control(value) == "arm":
        return ""
    return value


def conversation_request(value, prefix=PREFIX):
    """Two complete retries can share one pause. Every part must ask to talk."""
    if wake_control(value) == "talk":
        return True
    attempts = prefix.split(value)
    return len(attempts) > 1 and all(wake_control(part) == "talk" for part in attempts)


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
            self.prefix = re.compile(r"\b"+words+r"\b[\s,.!?:;–—-]*", re.I)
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
        self.talk_at = None
        self.stream = None
        self.early = None
        self.tried_early = False

    def standby(self, skip=False):
        self.deadline = self.origin = 0.
        self.conversation = False
        self.active = self.followup = False
        self.stream = None
        self.early = None
        self.tried_early = False
        self.gate = Gate(self.args.pause)
        self.discard = False
        self.skip_quiet = self.gate.quiet_limit if skip else 0
        self.talk_at = None
        emit("standby")

    def manual_talk(self, now):
        if self.skip_quiet:
            # Speech from before the click must end before Listening appears.
            self.talk_at = now
            emit("pause-for-talk")
        else:
            self.converse(now, now)

    def converse(self, clock, recorded_at):
        self.talk_at = None
        self.conversation = True
        self.deadline = clock + CONVERSATION
        self.origin = 0.
        emit("conversation", recorded_at=recorded_at)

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

    def quiet_keyword(self, frames):
        """Retry a faint prefix at a bounded gain, without changing mic volume."""
        import numpy as np
        samples = np.concatenate(frames)
        peak = float(np.max(np.abs(samples)))
        if not 0 < peak < .05:
            return False
        self.stream = self.detector.create_stream()
        return self.detect(samples * min(16., .4 / peak), True)

    def feed(self, index, frame, probability, now):
        import numpy as np
        clock = now if self.live else index*FRAME/RATE
        if index != self.last+1 or (self.live and time.monotonic()-now > MAX_QUEUE_AGE):
            self.standby(skip=True)
            emit("skipped")
        self.last = index
        if self.skip_quiet:
            self.skip_quiet = self.skip_quiet-1 if probability < .35 else self.gate.quiet_limit
            if self.talk_at is not None:
                if clock - self.talk_at >= TALK_WAIT:
                    self.talk_at = None
                    emit("talk-timeout")
                elif not self.skip_quiet:
                    if not self.args.wav and input_muted():
                        raise InputMuted
                    self.converse(clock, self.talk_at)
            return
        if self.deadline and not self.gate.frames and clock > self.deadline:
            self.standby()
        event, audio = self.gate.feed(frame, probability)
        if probability >= .35:
            self.until, self.speech_end = now, clock
        if event == "start":
            self.early = None
            self.tried_early = False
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
            final = bool(audio) or limit
            if self.detect(samples, final) or (
                    final and self.stream is not None and getattr(self.args, "conversation", False)
                    and self.quiet_keyword(audio or self.gate.frames)):
                self.active = True
                emit("start")
            elif self.stream is None or limit:
                self.stream = None
                self.discard = True
        if (self.discard and self.gate.frames and self.gate.quiet >= RESET_FRAMES
                and getattr(self.args, "conversation", False) and self.args.pause == 704):
            # Once we've discarded an unrelated prefix, allow a fresh attempt
            # after a short break. A live candidate always gets the full pause.
            audio = self.gate.finish()
        if self.discard and self.gate.frames:
            # Keep the silence counter, not a recording of unrelated speech.
            del self.gate.frames[:-1]
        if self.active and index % 3 == 0 and self.live:
            emit("level", amount=round(min(1, np.sqrt(np.mean(frame**2)).item()*12), 3))
        # During the final pause, the reader keeps capturing and scoring
        # every frame. Start one CUDA pass while waiting for the full gap.
        # If speech resumes, throw the guess away and decode the whole turn.
        # Be more conservative than the gate for the tail we haven't
        # decoded. A weak syllable or a sharp sound warrants a full pass.
        if self.early and (probability >= .15 or np.max(np.abs(frame)) > .04):
            self.early = None
        if (self.active and not audio and not self.tried_early and self.gate.quiet == EARLY_FRAMES
                and self.args.pause == 704 and getattr(self.args, "conversation", False)
                and getattr(self.args, "device", None) == "cuda"):
            self.tried_early = True
            pad = [np.zeros(FRAME, dtype="float32")] * (self.gate.quiet_limit - self.gate.quiet)
            self.early = transcribe(self.model, self.gate.frames + pad,
                                    self.follow_args if self.followup else self.hinted)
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
            if not self.args.wav and getattr(self.args, "conversation", False):
                emit("wake-missed", stage="keyword")
            return
        self.active = False
        emit("end")
        text, elapsed = self.early or transcribe(
            self.model, audio, self.follow_args if self.followup else self.hinted)
        self.early = None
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
                and conversation_request(value, self.prefix)):
            self.converse(clock, self.origin or self.onset)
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
        elif not self.args.wav and getattr(self.args, "conversation", False):
            emit("wake-missed", stage="verification")
        self.standby()


def listen(detector, model, args):
    wake = Wake(detector, model, args)
    check_at = time.monotonic()+3
    after = 0.
    with source(args.wav) as stream, closing(buffered(stream, args)) as audio_frames:
        for item in audio_frames:
            if not wake.last:
                emit("listening")
                emit("standby")
            if args.watch_parent and not args.wav and select.select([sys.stdin], [], [], 0)[0]:
                control = os.read(sys.stdin.fileno(), 4096)
                if not control:
                    return
                # Only an explicit manual request may open a conversation.
                # Disarm wins over coalesced messages, gaps and partial input.
                wake.standby(skip=bool(wake.gate.frames or wake.skip_quiet))
                if control == b"talk\n" and args.conversation:
                    if input_muted():
                        raise InputMuted
                    after = time.monotonic()
                    wake.manual_talk(after)
            if item[3] <= after:
                # Don't authorise queued audio from before manual activation.
                wake.last = item[0]
                continue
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
