"""Generate spoken test cues locally. No app, microphone, network or playback."""
from argparse import ArgumentParser
from pathlib import Path
import wave

PROMPTS = {
    "ordinary": "Please draw a clock.",
    "similar": "Hey guys, draw a clock.",
    "quoted": "Then say hey Glide to wake it.",
    "hear": "Hey Glide, can you hear me?",
    "short": "Hey Glide.",
    "clock": "Hey Glide, draw a clock.",
    "turn": "Hey Glide, turn on.",
    "clear": "Clear the screen.",
    "fill": "Hey Glide, set the subject to amber.",
    "approve": "Hey Glide, yes.",
    "lips": "Hey Glide, read my lips.",
    "mute": "Hey Glide, mute the microphone.",
    "stop": "Hey Glide, stop listening.",
    "sleep": "Hey Glide, go to sleep.",
    "end": "Hey Glide, end the session.",
}
CHALLENGE = {
    "para": "Hey Paraglide.",
    "together": "Hey Glide draw a clock.",
    "brand": "Hey Paraglide, draw a clock.",
    "clyde": "Hey Clyde, draw a clock.",
    "clive": "Hey Clive, can you hear me?",
    "guide": "Hey guide, what time is it?",
    "glad": "Hey, glad to see you again.",
    "glides": "He glides, just like a bird.",
    "unnamed": "Hey, turn on the light.",
    "wrong": "Okay Glide.",
    "bare": "Paraglide, set the subject to amber.",
    "remote": "Hey Siri, start a timer.",
    "talk": "Have you seen the new guide?",
    "ambient": "Please send the message.",
    "mentioned": "My friend said hey Glide, read my lips.",
}
EXTRA = {
    "computer": "Hello Computer.",
    "computer_clock": "Hello Computer, draw a clock.",
    "computer_mute": "Hello Computer, mute the microphone.",
    "question": "Can you hear me?",
    "paste": "Type Hello from London.",
    "save": "Press Control S.",
}
AGENT = {
    "go": "Hey Glide, stay with me.",
    "native": "Use the launch notes in Mousepad to write a one sentence reminder in Text Editor.",
    "positive": "Yes.",
    "nativechange": "Actually, make it about the date and the city only.",
    "note": "Create a note with three ways to stay organized.",
    "cancel": "Actually, don't save it.",
    "autonomous": "Hey Glide, create a note with three ways to stay organized.",
    "mute": "Hey Glide, mute the microphone.",
    "checklist": "Use the launch notes in Mousepad to make a checklist with two tasks and save it as a note.",
    "sleep": "Go back to sleep.",
    "miccheck": "Can you hear my voice?",
    "retry": "Hey Glide, stay with me. Hey Glide, stay with me.",
}
BROWSER = {
    "access": "Can you see my screen?",
    "travel": "Use the itinerary to fill the destination field with just the city.",
    "positive": "Yes.",
}
LAUNCH = {
    "go": AGENT["go"], "positive": AGENT["positive"], "mute": AGENT["mute"],
    "capabilities": "What can you actually do for me on my computer?",
    "open": "Can you open Calculator and a text editor and type Hello from London?",
    "two": "Hey Glide, open two new calculator windows.",
    "newdraft": "Open a new text editor window and write a one sentence welcome message for the design team.",
}


def generate(path, output, terms, speaker=None, speed=None, seed=1):
    import numpy as np
    import onnxruntime as ort
    from piper_tts import PiperVoice, SynthesisConfig
    from piper_tts.config import PiperConfig
    import json
    ort.disable_telemetry_events()
    ort.set_seed(seed)
    with Path(str(path)+".json").open() as f:
        config = PiperConfig.from_dict(json.load(f))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    voice = PiperVoice(config=config, session=ort.InferenceSession(
        str(path), sess_options=options, providers=["CPUExecutionProvider"]))
    cfg = SynthesisConfig(speaker_id=speaker, length_scale=speed)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, text in terms.items():
        raw = np.concatenate([chunk.audio_float_array for chunk in voice.synthesize(text, cfg)])
        rate = config.sample_rate
        positions = np.arange(round(len(raw)*16000/rate)) * rate / 16000
        samples = np.interp(positions, np.arange(len(raw)), raw)
        with wave.open(str(output/(name+".wav")), "wb") as dest:
            dest.setparams((1, 2, 16000, 0, "NONE", ""))
            dest.writeframes(np.asarray(samples.clip(-1, 1)*21600, dtype="<i2").tobytes())
    print(f"Generated {len(terms)} test cues in {output}")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("voice", type=Path, help="Local Piper .onnx model with matching .onnx.json")
    cli.add_argument("folder", type=Path, help="New output folder")
    cli.add_argument("--speaker", type=int)
    cli.add_argument("--seed", type=int, default=1, help="ONNX noise seed for repeatable cues")
    cli.add_argument("--speed", type=float, help="Length scale for synthetic utterances")
    sets = cli.add_mutually_exclusive_group()
    sets.add_argument("--challenge", action="store_true", help="Also generate brand, near-miss and ordinary speech samples.")
    sets.add_argument("--agent", action="store_true", help="Generate the isolated cross-app conversation.")
    sets.add_argument("--browser", action="store_true", help="Generate the private browser task.")
    sets.add_argument("--launch", action="store_true", help="Generate the desktop launch task.")
    args = cli.parse_args()
    cues = PROMPTS | CHALLENGE if args.challenge else PROMPTS
    terms = AGENT if args.agent else BROWSER if args.browser else LAUNCH if args.launch else cues | EXTRA
    generate(args.voice, args.folder, terms, args.speaker, args.speed, args.seed)
