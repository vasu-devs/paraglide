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
- `lip_ui.py` owns the silent draft and camera approval. `lip_stream.py` supplies only pixels to `lip_worker.py`. Landmark alignment and the visual encoder run there. `lip_decode.py` combines frame scores with visual attention and local word prediction.
- `intent.py` handles direct phrases and quotes. `scene.py` holds undoable state. `paint.py` draws both the live surface and SVG output.
- `session.py` owns cancellation, reviews, worker lifetime and recent context. `task.py` runs a short-lived worker for app actions.
- `controls.py` checks capabilities, ambiguity and consent. `desktop.py` talks to Linux accessibility. `web.py` and `page.js` provide an optional window with a fixed set of page actions.
- `planner.py` validates proposed actions. `local.py` owns the optional per-session Ollama service.
- `actions.py` parses private input. `desk.py` owns the virtual display and `viewer.py` mirrors it in GTK.
- `film.py` holds the edit history and allowed effects. `media.py` runs cancellable FFmpeg processes and `video.py` owns the timeline viewer and reviews.
- `referee.py` owns the scoreboard and camera consent. `hand_stream.py` sends frames to the isolated Python environment. `rounds.py` decides when a hold counts.

For a change, supply a minimal reproduction, the actual result, the affected desktop and toolkit versions, and what remains unverified. Add a failing test before changing a safety check. Include only your own anonymised screenshots and fixtures. Never commit model weights or parts of the reference video.
