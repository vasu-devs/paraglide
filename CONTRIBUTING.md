# Contributing

Start with [the interaction design](docs/design.md) and the [privacy boundaries](SECURITY.md). Keep new actions narrow. A model or website must never supply executable code or arbitrary input events.

## Local checks

Use the system Python and GTK packages listed in the [README](README.md). For the integration suite, also install the system tools for D-Bus, GTK 3 Broadway, AT-SPI, WebKitGTK 4.1 and desktop entry validation. The Wayland test additionally needs Sway, swaybg, grim and Pillow. The exact Ubuntu packages and test order are in [the Linux workflow](.github/workflows/linux.yml).

~~~sh
/usr/bin/python3 tests/install.py
/usr/bin/python3 tests/headless.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/ui.py /tmp/paraglide-frames
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/launch.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/choosers.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/runtime.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/web.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/video.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/referee.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/lips.py
/usr/bin/python3 tests/headless.py --wayland
/usr/bin/python3 tests/headless.py --wayland /usr/bin/python3 tests/control.py
/usr/bin/python3 -m unittest discover -s tests -v
~~~

Run these in order from the repository root as a normal user. The headless harness creates a temporary home, accessibility service, bus and display. It doesn't attach to the desktop. GTK can report an unavailable systemd service or OpenGL acceleration on Broadway. A test passes only when its assertions pass and the process exits successfully.

The GTK form and WebKit document have no mail transport. Their Send buttons update a local receipt. The UI test activates native widgets programmatically. The video test needs FFmpeg with libx264 and AAC, and Pillow. It uses a generated pattern and reads the decoded sound into a temporary file. The Wayland test uses a headless compositor, reads compositor pixels and checks that the fixture keeps focus. No test needs microphone access or global keyboard or pointer injection.

The private desktop checks require Xvfb, Openbox, python-xlib, Tesseract with English data and Pillow. The read-only `runtime.py` check blocks all input and also checks Meld and GNOME Text Editor if installed. The full `control.py` check runs under headless Sway with no host display and additionally needs Mousepad. It verifies actual GTK events in a child X server, the pixels left by a drag, local word recognition, portable Unicode text on disk, review handling and process cleanup. Run it on a disposable test machine. Do not change the peer-identity check or point a test at your desktop.

## Nested Hyprland

On Arch or CachyOS you can exercise the installed compositor at 100% and 125% scaling. The optional check builds one temporary Wayland test host with an empty seat. It runs a separate Hyprland session inside bubblewrap. It uses a GPU render device. There is no connection to your open desktop, network, physical keyboard, mouse, sound card or camera.

This needs a C compiler, pkg-config, wlroots 0.20 headers, Wayland development files, bubblewrap with user namespaces, Hyprland with Lua configuration and `start-hyprland`, grim, Pillow and the GTK dependencies. It was tested with Hyprland 0.57.2. If Meld is installed, the test also inspects a fresh Meld window.

Use the render node for your GPU. The example below is for a single NVIDIA device. Omit `--nvidia /dev/nvidia0` when using a Mesa driver. Never supply a modesetting card or run as root.

~~~sh
/usr/bin/python3 -I tests/hyprland.py --render-node /dev/dri/renderD128 --nvidia /dev/nvidia0
~~~

Add `--frames /tmp/new-test-folder` to save screenshots of the synthetic form to a new folder. Add `--reference /path/to/reference.mp4` for the rapid direction replay using the local `base.en` speech setup, FFmpeg and the isolated PipeWire tools described below. Only the second scale runs audio. That test turns on hands-free mode for a local button panel and checks the panel's event log after muting.

Add `--silent-clip /path/to/phrase.mp4` to exercise the installed lip reader on a short, single-speaker test video. The isolated session sees a read-only copy of the input path and the reader's runtime. A file supplies the camera frames. The harness never binds a camera. Use a clear phrase that produces at least two readings so the test can switch between them.

## Goal agent

Install Ollama and the [agent model](docs/agent.md) for the optional live tests. Each check uses a fresh home and a private display. The first uses two separate GTK processes and changes one of the fields while a proposal is pending. The second uses a disconnected WebKit page with form submission blocked. The third needs Sway and GNOME Text Editor. It checks an untitled draft, a revision and a switch to a different tab with identical contents. Generated prose can vary across backends. Inspect the actual result before changing an assertion.

~~~sh
./bin/setup-model --agent
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/agent_live.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/agent_web.py
/usr/bin/python3 tests/headless.py --wayland /usr/bin/python3 tests/agent_draft.py
~~~

For the combined test, use the [Piper environment](#voice-wake) below, bubblewrap, the private PipeWire prerequisites, Mousepad, GNOME Text Editor, Sway and grim. The accelerated run uses the installed CUDA speech libraries and cached `large-v3-turbo`. It binds NVIDIA compute devices into the test namespace. No physical audio, camera, desktop socket, internet connection or user documents are available there. All input is synthetic. The test activates the real GTK approval button programmatically.

~~~sh
"$work/tts/bin/python" -I tests/wake_samples.py /path/to/en_US-lessac-medium.onnx "$work/agent" --agent
/usr/bin/python3 tests/pipewire.py --agent "$work/agent" "$work/agent-frames" --cuda
/usr/bin/python3 -I tests/hyprland.py --render-node /dev/dri/renderD128 --nvidia /dev/nvidia0 \
  --agent-cues "$work/agent" --agent-cuda --frames "$work/agent-hyprland"
~~~

The latter command runs the [nested Hyprland](#nested-hyprland) checks at 100% and the agent at 125%. Adjust the GPU nodes for your machine. Omitting `--cuda` or `--agent-cuda` selects CPU speech with `base.en`, which can mishear the app names. Generate fresh cues if an older set lacks `miccheck.wav` or `retry.wav`. The test activates the GTK **Talk** button, checks the local mic response, then repeats the entire spoken wake request in a single turn. It also checks the actual speech, draft, revision, field value, file, cancellation, timeout and mute.

For the desktop launch check, install GNOME Calculator, GNOME Text Editor and `dbus-update-activation-environment`. The test starts with no app windows. It approves only the expected launchers and document reviews, then uses a separate accessibility client to check the windows and both drafts.

~~~sh
"$work/tts/bin/python" -I tests/wake_samples.py /path/to/en_US-lessac-medium.onnx "$work/launch" --launch
/usr/bin/python3 tests/pipewire.py --launch "$work/launch" "$work/launch-frames" --cuda
/usr/bin/python3 -I tests/hyprland.py --render-node /dev/dri/renderD128 --nvidia /dev/nvidia0 \
  --launch-cues "$work/launch" --agent-cuda --frames "$work/launch-hyprland"
~~~

For a private browser, use the same audio and compositor dependencies, [private display helpers](docs/commands.md#private-desktop), Brave or Chromium and the [vision model](README.md#use-a-local-model). The test opens a local HTML fixture in a blank profile, with no network or host browser session. Only the accessibility service is available for D-Bus activation, so a desktop keyring prompt can still appear outside the test. This check uses the Control launcher's continuous listening mode.

~~~sh
"$work/tts/bin/python" -I tests/wake_samples.py /path/to/en_US-lessac-medium.onnx "$work/browser" --browser
/usr/bin/python3 tests/pipewire.py --browser "$work/browser" "$work/browser-frames" --cuda
~~~

Check the actual click and paste reviews, the returned input and the page's independent confirmation. The test also attempts an overwrite and a paste into a field that moves focus. Both must stop before delivery.

For the standalone agent wake benchmark, run `.venv-voice/bin/python -I tests/wake_eval.py --agent --device cuda --model large-v3-turbo --details "$work"/fresh/*` after generating the 24-speaker sample below. No actions are executed by this benchmark.

For longer requests, repeat the [24-speaker generation loop](#voice-wake) with `--agent` in place of `--challenge` and a new folder `"$work/goals"` in place of `"$work/fresh"`. Then run the following.

~~~sh
.venv-voice/bin/python -I tests/wake_eval.py --agent --goals --device cuda \
  --model large-v3-turbo --details "$work"/goals/*
~~~

The four scenarios per speaker cover a single request, a correction, a checklist and a retraction. Each starts from standby. The test inserts 1.5 seconds of silence between utterances. It checks the exact ordered listen events and transcript words after normalising case, punctuation and numbers. A missing or extra turn fails the entire scenario. This measures recognition only. Use the real app checks above to test actions.

To test a silent reading as part of a drafting goal, install the [optional lip reader](docs/silent-input.md) and supply a short, single-speaker clip with at least two readings.

~~~sh
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/lips.py --agent --clip /path/to/phrase.mp4
~~~

The harness uses a typed prefix and inserts the real reading, submits it, checks the proposed message and activates **Allow once**. It verifies the text in a second GTK process. The camera checks use frames from the file. This exercises the handoff and cannot measure how accurately the model read the speaker.

## Voice wake

The keyword checks use the real speech worker. Make a fresh set of synthetic test phrases with [Piper](https://huggingface.co/rhasspy/piper-voices/tree/58a8b9408e89ae616f72cdef2df05ebce43aa58d/en) and a local `en_US-lessac-medium.onnx` with its matching `.onnx.json`. Read the voice's model card before downloading it. The generator uses its own environment. No app launches, microphone capture or playback occur when generating or scoring files.

~~~sh
./bin/setup-wake
./bin/paraglide doctor --check-wake
work=$(mktemp -d)
uv venv --python 3.12 "$work/tts"
uv pip install --python "$work/tts/bin/python" --only-binary :all: \
  piper-tts==1.9.1 onnxruntime==1.32.0 numpy==2.5.5 pathvalidate==3.3.1
"$work/tts/bin/python" -I tests/wake_samples.py /path/to/en_US-lessac-medium.onnx "$work/cues"
"$work/tts/bin/python" -I tests/wake_samples.py /path/to/en_US-lessac-medium.onnx "$work/challenge" --challenge
.venv-voice/bin/python -I tests/wake_eval.py --details "$work/challenge"
~~~

To test more voices, pass multiple challenge folders. The generator accepts `--speaker` for multi-speaker voices, `--speed` for the length scale and `--seed` for the ONNX random seed. Each challenge folder has 14 intended triggers and 16 negatives. The scorer distinguishes five measurements.

| Field | Meaning |
| --- | --- |
| `activated` | Positive clips with at least one listening cue or accepted transcript |
| `correct` | Exactly one expected result, including the requested command |
| `after_pause` | One listening cue followed by exactly the requested command in the same file |
| `completed` | Sum of `correct` and `after_pause`. Repeated listening cues and extra commands don't count |
| `false_clips` | Negative files with any unintended activation. `false_activations` counts all resulting listening cues and transcripts |

For example, a single negative file can produce both a listening cue and a command. A keyword candidate by itself doesn't count as an activation. All scoring stops before execution.

To reproduce the independent synthetic set, place the three medium Piper voices [Ryan](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ryan/medium/MODEL_CARD), [Cori](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/cori/medium/MODEL_CARD) and [L2-ARCTIC](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/l2arctic/medium/MODEL_CARD) and their corresponding JSON files in one directory. Check each voice's terms, including the noncommercial dataset restrictions, before use. The other five L2-ARCTIC voices were used during development. The seed defaults to 1.

~~~sh
voices=/path/to/piper-voices
generate="$work/tts/bin/python"
"$generate" -I tests/wake_samples.py "$voices/en_US-ryan-medium.onnx" "$work/set/ryan" --challenge
"$generate" -I tests/wake_samples.py "$voices/en_GB-cori-medium.onnx" "$work/set/cori" --challenge
for id in 1 3 4 5 6 7 8 9 11 12 13 14 15 16 17 18 20 21 22; do
  "$generate" -I tests/wake_samples.py "$voices/en_US-l2arctic-medium.onnx" \
    "$work/set/l2arctic$id" --speaker "$id" --challenge
done
.venv-voice/bin/python -I tests/wake_eval.py "$work"/set/*
~~~

The second sample uses 24 more speakers. These come from the medium [VCTK](https://huggingface.co/rhasspy/piper-voices/blob/58a8b9408e89ae616f72cdef2df05ebce43aa58d/en/en_GB/vctk/medium/MODEL_CARD) and [LibriTTS-R](https://huggingface.co/rhasspy/piper-voices/blob/58a8b9408e89ae616f72cdef2df05ebce43aa58d/en/en_US/libritts_r/medium/MODEL_CARD) models. Each set uses the same prompts. The chosen speaker numbers are evenly spaced and fixed before scoring.

~~~sh
for i in $(seq 0 11); do
  uk=$((9*i+4))
  us=$((75*i+32))
  "$generate" -I tests/wake_samples.py "$voices/en_GB-vctk-medium.onnx" \
    "$work/fresh/vctk$uk" --speaker "$uk" --challenge
  "$generate" -I tests/wake_samples.py "$voices/en_US-libritts_r-medium.onnx" \
    "$work/fresh/libritts$us" --speaker "$us" --challenge
done
.venv-voice/bin/python -I tests/wake_eval.py "$work"/fresh/*
~~~

For custom names, use `--wake-only` and `--ordinary` with mono 16 kHz 16-bit PCM WAVs or folders of WAVs. Each positive file should contain one instance of the name with no command. Run the [Picovoice benchmark](https://github.com/Picovoice/wake-word-benchmark/tree/84919190fb1891bf0936dcb577d9268e467f876f/audio) locally by pointing `audio` at its extracted audio directory. Omit `--device cuda` to use the CPU.

~~~sh
audio=/path/to/wake-word-benchmark/audio
.venv-voice/bin/python -I tests/wake_eval.py --device cuda --phrase "Smart Mirror" \
  --wake-only "$audio/smart mirror" --ordinary "$audio/view glass" \
  --ordinary "$audio/computer" --ordinary "$audio/jarvis" --ordinary "$audio/snowboy"
~~~

Swap the first two audio folders and set `--phrase "View Glass"` to test the second name. For the [OpenVoiceOS community dataset](https://github.com/OpenVoiceOS/ovos-ww-community-dataset/tree/914a79326fbee6bbadbb67cd177a0634c625d6da), use only 16 kHz mono 16-bit PCM WAVs named in the contributor licences. The sample uses 56 files in `wake-words/en/hey_chatterbox`, 10 in `wake-words/en/hey_computer` and 40 in `not-wake-words/en`. Test each name separately with the remaining two folders as negatives.

For a longer negative test, get the unmodified `test-other.tar.gz` from [LibriSpeech, OpenSLR 12](https://www.openslr.org/12/). This English audiobook corpus is by Vassil Panayotov, Guoguo Chen, Daniel Povey and Sanjeev Khudanpur, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Install the `flac` command. The scorer checks the [archive digest](https://github.com/pytorch/audio/blob/main/src/torchaudio/datasets/librispeech.py), decodes a single temporary WAV at a time and resets the detector between clips. No audio leaves the machine.

~~~sh
.venv-voice/bin/python -I tests/wake_eval.py --librispeech /path/to/test-other.tar.gz
~~~

With the [PipeWire prerequisites](#optional-checks), run the following checks separately. They create a private microphone, speakers and session bus in a fresh namespace. The first checks Linux mute and unmute, timeouts, cancellation, consent, lip reading and recorder shutdown. The last reads compositor pixels and exercises installed shortcuts. It needs the [nested Hyprland prerequisites](#nested-hyprland). Keep generated audio and local recordings out of the repository.

~~~sh
/usr/bin/python3 tests/pipewire.py --wake "$work/cues" "$work/frames"
/usr/bin/python3 tests/pipewire.py --wake "$work/cues" "$work/editor" --editor
/usr/bin/python3 -I tests/hyprland.py --render-node /dev/dri/renderD128 --nvidia /dev/nvidia0 \
  --wake-cues "$work/cues" --frames "$work/compositor"
~~~

The separate `--editor` check needs headless Sway, grim, Mousepad and the private desktop tools from [Local checks](#local-checks). It uses a disposable file. The wake word must precede the paste and the save shortcut, and each operation needs a separate approval. The harness compares the bytes on disk with the approved text.

Add `--silent-clip /path/to/phrase.mp4` to the PipeWire command to go through the real lip reader after “Hey Glide, read my lips”. Use a [short clip](#nested-hyprland) and the installed visual speech models. The harness checks that inserting the reading leaves an unsent draft and the other app's field stays unchanged.

To reproduce the human-speech test, add `--human "$audio/smart mirror/007b3f76-b1a0-4c5c-aeb9-d9422a36f666.wav" "$work/requests.wav"` to the PipeWire command. Supply a local copy of the reference video you may use. Start after the introduction, in the pause before the first instruction. The following 14.3 seconds include four requests. Only the first should reach the app.

~~~sh
ffmpeg -nostdin -v error -ss 456.5 -i /path/to/reference.mp4 -t 14.3 \
  -vn -ar 16000 -ac 1 -c:a pcm_s16le -n "$work/requests.wav"
~~~

## Optional checks

For the [visual speech checks](docs/silent-input.md#repeat-the-checks), supply local media you have permission to use. The default GTK test injects a transcript. The optional test runs the installed model on both a file and a file-backed substitute for the camera. Never put face images, mouth crops, transcripts, raw recordings or downloaded checkpoints in a commit or a CI artifact.

With the local `base.en` voice model and the PipeWire prerequisites below, run `/usr/bin/python3 tests/pipewire.py --switch` to check that entering silent input stops a real capture stream and that voice stays off until explicitly requested. This test needs no recording or physical device.

~~~sh
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/meld.py
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/local_model.py 11434
~~~

Meld is a separate GTK app. The second check requires a trusted local Ollama server with `qwen2.5:3b-instruct` already installed. It approves only one exact edit on a private GTK form. Model results vary across versions and machines.

For a temporary server and the default local model, install Ollama and use these checks. The first measures the text-only form task. The second opens a generated canvas in a private X server. It measures the proposed positions on the actual GTK pixels and rejects every input. Use a machine with enough free memory for the model. An initial CPU-only image request can take several minutes.

~~~sh
./bin/setup-model
./bin/paraglide doctor --local
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/local_model.py --local
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/vision.py --local tap moved duplicate drag locate absent
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/vision.py --local-cpu tap
~~~

After `./bin/install-desktop --vision`, pass `--from-menu "$HOME/.local/share/applications/io.github.vasu_devs.ParaGlide.Control.desktop" tap moved duplicate drag locate absent` in place of `--local` and its cases above to test the installed shortcut. The disconnected picker must return the exact test entry before the fixture can launch. It uses the default private screen size and blocks all input.

With Meld installed and a local model available, run `/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/runtime.py --meld-vision`. This compares three proposed clicks with button bounds from the app's accessibility tree and checks an absent target. It rejects every proposal.

To exercise the voice and local vision workers together, install espeak-ng and FFmpeg. With both models cached, run `/usr/bin/python3 tests/voice_vision.py`. It generates speech in a temporary directory and streams it into a single Whisper worker. The test speaks click and drag requests, interrupts both proposals, checks a missing target and mutes. Input delivery stays blocked. Add `--device cuda` for GPU transcription.

To replay the reference, supply a local video you are entitled to use. The tests never fetch the video. The voice environment and cached model must already be available. Install FFmpeg for extraction. The replay commands except `--pipewire` accept `--device cuda` after [GPU setup](docs/commands.md#gpu-speech).

~~~sh
./bin/setup-voice base.en
/usr/bin/python3 tests/replay.py /path/to/reference.mp4
/usr/bin/python3 tests/replay.py /path/to/reference.mp4 --desktop --frames /tmp/paraglide-replay
/usr/bin/python3 tests/replay.py /path/to/reference.mp4 --web
/usr/bin/python3 tests/replay.py /path/to/reference.mp4 --pipewire
/usr/bin/python3 tests/replay.py /path/to/reference.mp4 --sample formatting
/usr/bin/python3 tests/replay.py /path/to/reference.mp4 --sample diagram --frames /tmp/paraglide-board
~~~

Keep the original broadcast timeline. The first command after setup tests decoding and command order. The second feeds the same audio at its original speed through the GTK session and a real fixture, then checks two reviewed edits in memory. Use `--sample editing` to isolate the fourth clip. The third checks the page's received arrow events. See [what the measurements mean](docs/evidence.md).

The fourth runs the live recorder against a private [PipeWire loopback](https://docs.pipewire.org/page_module_loopback.html). It needs bubblewrap, unprivileged user namespaces, PipeWire tools and WirePlumber's policy profile. The test mounts selected code and speech files read-only and supplies a fresh device tree, network namespace, home and session bus. It checks the GTK states and confirms that muting removes the capture stream. It cannot access your microphone or speakers.

The formatting check runs separately. It gives Whisper the spelling of the product name, uses a 1,408 ms pause, and replays the original audio against a local editable draft. The test authorises only three specific format proposals. It verifies the actual DOM, rendered typographic styles and unchanged draft text in WebKit.

The conversation check requires the local model from `./bin/setup-model`. It supplies only the topic and spelling hint, reads the same timed speech as the application and checks the entire parent-child tree. With `--frames`, it writes the rendered overlay and an editable file.

To test the actual Excalidraw importer, use a fresh temporary directory for the test libraries. They are optional and never used by the installed app. This also works with a board from the GTK `tests/ui.py` run. Pass one file to the checker.

~~~sh
packages=$(mktemp -d)
npm install --prefix "$packages" --ignore-scripts --no-fund --no-audit \
  @excalidraw/excalidraw@0.18.1 react@18.3.1 react-dom@18.3.1 esbuild@0.25.12
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/excalidraw.py \
  "$packages" /tmp/paraglide-board/*.excalidraw
~~~

WebKit blocks network content by policy. The test checks label and connector bindings, edits one label, serializes with the editor library, reloads and renders to SVG in memory.

To test visual search, use the full broadcast timeline and the model from `./bin/setup-scene-search`. No reference frames are saved.

~~~sh
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/scene_search.py /path/to/reference.mp4
~~~

For the recorded game, use the full 1280 × 720 recording at its original timestamps. The check selects the two hand areas, expects just the first round to be clear, and applies a manual correction. The live input test substitutes an FFmpeg test pattern before starting the app. No camera device is opened.

To check a spoken correction, add `--correction /path/to/round.wav /path/to/whisper-snapshot` to the reference run. Supply a mono 16 kHz 16-bit WAV saying **Record left scissors and right rock**. The check expects the worker to decode one line, the board to mark the correction as manual and the right side to receive the point.

Use `--move-request WAV MODEL` to replay **Draw the winning move** after the first detection. For a separate hand-only recording, `--examples FILE --photo-request WAV MODEL` tests an instruction to take a photo if Luke wins. The harness names the left player Luke, checks one PNG against the matching frame in a temporary home and confirms that a second win produces no extra file. The optional `--device cuda` applies to the speech workers. No sample images, recordings or model weights ship with the tests.

The example reel is 640 × 320 at six frames per second. Each half shows one pose. Use rock/scissors for nine frames, swap for six without lowering, then rock/paper, scissors/paper and scissors/scissors for eight frames each, and finally a pointing finger/rock for nine frames. Insert seven empty frames after the swap and after each following pair.

~~~sh
./bin/setup-gestures
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/referee.py --reference /path/to/720p.mp4
~~~

### Synthetic voice comparison

Install eSpeak NG and FFmpeg. Cache each speech model you plan to test with `./bin/setup-voice MODEL`. For a CPU-only check, omit `--device cuda` and start with just `--model base.en`.

~~~sh
/usr/bin/python3 tests/voice_samples.py --device cuda --model base.en --model small.en --model large-v3-turbo --model large-v3
~~~

This measures command interpretation at a 448 ms pause, using identical WAVs across models. It never opens a microphone or sends commands to an app. It stops if the number of detected segments prevents one-to-one scoring. The separate combined check below reads the installed GPU shortcut, opens only the test fixture on an isolated display and uses synthesized speech to cancel visual proposals.

~~~sh
/usr/bin/python3 tests/voice_vision.py --device cuda --model large-v3-turbo \
  --from-menu "$HOME/.local/share/applications/io.github.vasu_devs.ParaGlide.Control.desktop"
~~~

## How the project fits together

- `cli.py` and `ui.py` own the single-instance launcher and GTK windows. The overlay's input region covers its actual controls.
- `speech.py` runs in a separate Python environment. A voice activity detector and a bounded decoder queue feed the main session through JSON lines.
- `wake.py` gates the recorder's output in standby and times out single turns. `wake_model.py` verifies the keyword model and builds the keyword list in memory.
- `lip_ui.py` owns the silent draft and camera approval. `lip_stream.py` supplies only pixels to `lip_worker.py`. Landmark alignment and the visual encoder run there. `lip_decode.py` combines frame scores with visual attention and local word prediction.
- `intent.py` handles direct phrases and quotes. `scene.py` holds undoable state. `paint.py` draws both the live surface and SVG output.
- `session.py` owns cancellation, reviews, worker lifetime and recent context. `task.py` runs a short-lived worker for app actions.
- `controls.py` checks capabilities, ambiguity and consent. `desktop.py` talks to Linux accessibility. `web.py` and `page.js` provide an optional window with a fixed set of page actions.
- `planner.py` validates proposed actions. `local.py` owns the optional per-session Ollama service.
- `actions.py` parses private input. `desk.py` owns the virtual display and `viewer.py` mirrors it in GTK.
- `film.py` holds the edit history and allowed effects. `media.py` runs cancellable FFmpeg processes and `video.py` owns the timeline viewer and reviews.
- `referee.py` owns the scoreboard and camera consent. `hand_stream.py` sends frames to the isolated Python environment. `rounds.py` decides when a hold counts.

For a change, supply a minimal reproduction, the actual result, the affected desktop and toolkit versions, and what remains unverified. Add a failing test before changing a safety check. Include only your own anonymised screenshots and fixtures. Never commit model weights or parts of the reference video.
