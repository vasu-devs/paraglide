"""Offline speech worker. Only this process needs the optional voice environment.

Input is 16 kHz mono PCM. Silero detects utterance boundaries continuously on
one thread. The bounded decoder queue never replays minutes of old commands.
Audio stays in RAM and goes away with the worker.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from collections import deque
from contextlib import contextmanager

RATE = 16000
FRAME = 512
FRAME_MS = FRAME * 1000 // RATE
PRINT_LOCK = threading.Lock()
MAX_QUEUE_AGE = 3.0


def emit(event, **data):
    with PRINT_LOCK:
        print(json.dumps({"event": event, **data}, ensure_ascii=False), flush=True)


class Gate:
    """Speech onset hysteresis with a pre-roll for clipped initial consonants."""

    def __init__(self, pause_ms=288):
        self.quiet_limit = math.ceil(pause_ms / FRAME_MS)
        self.pre = deque(maxlen=8)
        self.frames = []
        self.onset = self.quiet = 0

    def feed(self, frame, probability):
        if not self.frames:
            self.pre.append(frame)
            self.onset = self.onset + 1 if probability >= .54 else 0
            if self.onset >= 2:
                self.frames = list(self.pre)
                self.pre.clear()
                return "start", None
        else:
            self.frames.append(frame)
            self.quiet = self.quiet + 1 if probability < .35 else 0
            if self.quiet >= self.quiet_limit or len(self.frames) >= 24 * RATE // FRAME:
                return "end", self.finish()
        return None, None

    def finish(self):
        frames = self.frames
        self.frames = []
        self.onset = self.quiet = 0
        return frames or None


def probabilities(stream):
    # faster-whisper 1.2.1 bundles Silero v6. Keep state between 32 ms blocks.
    import numpy as np
    from faster_whisper.vad import get_vad_model
    session = get_vad_model().session
    h = np.zeros((1, 1, 128), dtype="float32")
    c = np.zeros_like(h)
    context = np.zeros(64, dtype="float32")
    while raw := stream(FRAME):
        frame = np.frombuffer(raw.ljust(FRAME*2, b"\0"), dtype="<i2").astype("float32") / 32768
        data = np.concatenate((context, frame))[None, :]
        prob, h, c = session.run(None, {"input": data, "h": h, "c": c})
        context = frame[-64:]
        yield frame, float(prob.item())


def input_muted():
    """Read PipeWire's default source state, if known. Never change it."""
    if not shutil.which("pw-record") or not shutil.which("wpctl"):
        return None
    try:
        result = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"],
                                env={**os.environ, "LC_ALL": "C"}, text=True,
                                capture_output=True, timeout=.7)
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None
    if not result.returncode and result.stdout.startswith("Volume:"):
        return "[MUTED]" in result.stdout
    return None


@contextmanager
def source(wav_path):
    if wav_path:
        with wave.open(wav_path, "rb") as f:
            if (f.getframerate(), f.getsampwidth(), f.getnchannels()) != (RATE, 2, 1):
                raise ValueError("Use a mono, 16 kHz, 16-bit PCM WAV.")
            yield f.readframes
        return
    if shutil.which("pw-record"):
        argv = ["pw-record", "--raw", "--format=s16", "--rate=16000", "--channels=1", "-"]
    elif shutil.which("arecord"):
        argv = ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", "16000", "-c", "1", "-"]
    else:
        raise ValueError("Install PipeWire's pw-record or ALSA's arecord.")
    recorder = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        yield lambda size: recorder.stdout.read(size*2)
    finally:
        if recorder.poll() is None:
            recorder.terminate()
            try:
                recorder.wait(.7)
            except subprocess.TimeoutExpired:
                recorder.kill()
                recorder.wait()
        recorder.stdout.close()


def transcribe(model, audio, args):
    import numpy as np
    samples = np.concatenate(audio)
    start = time.monotonic()
    segments, _ = model.transcribe(
        samples, beam_size=args.beam, language=args.language or None,
        temperature=0, condition_on_previous_text=False, without_timestamps=True,
        initial_prompt=getattr(args, "initial_prompt", None),
        hotwords=args.vocabulary.strip() or None,
        no_speech_threshold=.55, suppress_blank=True, max_new_tokens=224,
    )
    valid = [s for s in segments if s.avg_logprob > -1.05 and s.no_speech_prob < .62]
    text = " ".join(s.text.strip() for s in valid).strip()
    return text, round((time.monotonic()-start)*1000)


def directions(text):
    """Only consecutive arrow words qualify for low-latency batching."""
    words = [t for t in re.split(r"[\s,.!?;]+", text.casefold()) if t]
    if words and words[-1] in {"okay", "thanks", "please"}:
        words.pop()
    return len(words) if words and all(x in {"left", "right", "up", "down"} for x in words) else 0


def decode_queue(pending, model, args):
    # Whisper charges almost the same encoder time for one word as for two.
    # If directions are arriving faster than we decode them, join only two
    # already-queued, short utterances. Never wait for a second utterance.
    # Reject a combined decode unless it accounts for both moves. In
    # particular, a new task or a stop must keep its own boundary.
    live = not args.wav or args.realtime
    navigating = False
    held = None
    while True:
        item = held if held is not None else pending.get()
        held = None
        if item is None:
            return
        frames, onset, queued_at, recorded_until = item
        if live and time.monotonic() - queued_at > MAX_QUEUE_AGE:
            emit("skipped")
            navigating = False
            continue
        if live and navigating and len(frames)*FRAME_MS <= 1250:
            try:
                held = pending.get_nowait()
            except queue.Empty:
                pass
            else:
                if held is None:
                    text, elapsed = transcribe(model, frames, args)
                    publish(text, onset, elapsed, recorded_until)
                    return
                if held[1]-onset < 1.6 and len(held[0])*FRAME_MS <= 1250:
                    text, elapsed = transcribe(model, frames+held[0], args)
                    if directions(text) == 2:
                        publish(text, onset, elapsed, held[3])
                        held = None
                        continue
        text, elapsed = transcribe(model, frames, args)
        navigating = bool(directions(text))
        publish(text, onset, elapsed, recorded_until)


def publish(text, onset, elapsed, recorded_until):
    if text:
        emit("transcript", text=text, recorded_at=onset, recorded_until=recorded_until, elapsed_ms=elapsed)
    else:
        emit("unclear")


def cuda_libraries():
    """Use optional checkout-local CUDA libraries in this worker alone."""
    from ctypes import CDLL, RTLD_GLOBAL
    base = Path(__file__).resolve().parents[1]/".paraglide"/"cuda"/"nvidia"
    if not base.is_dir():
        return
    try:
        for filename in ("cuda_nvrtc/lib/libnvrtc.so.12", "cublas/lib/libcublasLt.so.12",
                         "cublas/lib/libcublas.so.12"):
            CDLL(str(base/filename), mode=RTLD_GLOBAL)
    except OSError:
        raise ValueError("Couldn't load the local CUDA libraries. Check bin/setup-cuda or use --device cpu.") from None


def decode_error(error, device):
    if device == "cuda":
        message = str(error).lower()
        if "cublas" in message or "nvrtc" in message:
            return "GPU speech needs cuBLAS 12. Run bin/setup-cuda or use --device cpu."
        if "out of memory" in message:
            return "Not enough GPU memory for speech. Try base.en or --device cpu."
        return "GPU speech decoding failed. Check the NVIDIA driver and libraries or use --device cpu."
    return "Voice decoding failed. Check the speech model and device."


def run(args):
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    if args.device == "cuda":
        cuda_libraries()
    try:
        from faster_whisper import WhisperModel
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        import numpy as np
    except ImportError:
        if args.standby:
            raise ValueError("Voice wake needs offline speech and keyword models. Run bin/setup-wake.") from None
        raise ValueError("Voice needs an offline model. Run bin/setup-voice first.") from None
    if args.standby:
        if __package__ in (None, ""):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from paraglide import wake, wake_model
        detector = wake_model.load(phrase=args.phrase)
    try:
        precision = "int8_float16" if args.low_vram else "float16"
        model = WhisperModel(args.model, device=args.device, compute_type="int8" if args.device == "cpu" else precision,
                             cpu_threads=args.threads, num_workers=1, local_files_only=True)
    except Exception as exc:
        if args.device == "cuda" and any(x in str(exc).lower() for x in ("cuda", "gpu", "nvidia", "cublas")):
            raise ValueError(decode_error(exc, args.device)) from None
        raise ValueError(f"Can't load {args.model} offline. Run bin/setup-voice {args.model}.") from None
    # Library loading can succeed even if the first encoder call will fail.
    # Exercise the real generator before reporting success or opening a mic.
    if args.load_only or args.device == "cuda":
        try:
            transcribe(model, [np.zeros(RATE, dtype="float32")], args)
        except Exception as exc:
            raise ValueError(decode_error(exc, args.device)) from None
    if args.load_only:
        emit("available")
        return
    if args.standby:
        return wake.monitor(detector, model, args)
    # Two pairs absorb short bursts. A separate age limit prevents an
    # overloaded decoder from executing an old backlog of instructions.
    pending = queue.Queue(maxsize=4)
    gate = Gate(args.pause)
    failed = threading.Event()
    failure = []

    def decoder():
        try:
            decode_queue(pending, model, args)
        except Exception as exc:
            failure.append(decode_error(exc, args.device))
            failed.set()

    thread = threading.Thread(target=decoder, name="whisper", daemon=True)
    thread.start()

    def enqueue(frames, onset, recorded_until):
        if frames and not failed.is_set():
            if (not args.wav or args.realtime) and pending.full():
                try:
                    pending.get_nowait()
                    emit("skipped")
                except queue.Empty:
                    pass
            while not failed.is_set():
                try:
                    pending.put((frames, onset, time.monotonic(), recorded_until), timeout=.2)
                    break
                except queue.Full:
                    pass

    with source(args.wav) as stream:
        emit("listening")
        onset = start = recorded_until = time.monotonic()
        for i, (frame, probability) in enumerate(probabilities(stream)):
            if failed.is_set():
                raise ValueError(failure[0])
            if args.wav and args.realtime:
                time.sleep(max(0, (i+1)*FRAME/RATE - (time.monotonic()-start)))
            event, samples = gate.feed(frame, probability)
            if probability >= .35:
                recorded_until = time.monotonic()
            if event == "start":
                onset = time.monotonic()
            if event:
                emit(event)
            if samples:
                enqueue(samples, onset, recorded_until)
            if i % 3 == 0 and (not args.wav or args.realtime):
                emit("level", amount=round(min(1, np.sqrt(np.mean(frame**2)).item()*12), 3))
        enqueue(gate.finish(), onset, recorded_until)
    if failed.is_set():
        raise ValueError(failure[0])
    if not args.wav:
        raise ValueError("Microphone stopped. Check the input device and permissions.")
    while not failed.is_set():
        try:
            pending.put(None, timeout=.2)
            thread.join()
            break
        except queue.Full:
            pass
    if failed.is_set():
        raise ValueError(failure[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="base.en")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--low-vram", action="store_true", help="Use 8-bit GPU weights alongside the agent model.")
    parser.add_argument("--language", default="en")
    parser.add_argument("--vocabulary", default="")
    parser.add_argument("--pause", type=int, default=288, choices=range(160, 2001), metavar="MS")
    parser.add_argument("--beam", type=int, default=3, choices=range(1, 9))
    parser.add_argument("--threads", type=int, default=2, choices=range(1, 9))
    parser.add_argument("--wav")
    parser.add_argument("--realtime", action="store_true", help="Pace a WAV like microphone audio.")
    parser.add_argument("--load-only", action="store_true")
    parser.add_argument("--standby", action="store_true", help="Require local Hey Glide detection.")
    parser.add_argument("--conversation", action="store_true", help="Allow explicit, time-limited voice conversations.")
    parser.add_argument("--phrase", default="", help="English wake phrase for --standby.")
    parser.add_argument("--watch-parent", action="store_true", help=argparse.SUPPRESS)
    try:
        args = parser.parse_args()
        if args.phrase and not args.standby:
            parser.error("--phrase needs --standby")
        run(args)
    except (ValueError, OSError, wave.Error) as exc:
        emit("error", text=str(exc))
        return 1
    except Exception:
        emit("error", text="Voice backend unavailable. Check bin/setup-voice and the selected model.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
