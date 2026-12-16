<img src="assets/icon.svg" width="56" height="56" alt="">

# ParaGlide

[![Linux checks](https://github.com/vasu-devs/paraglide/actions/workflows/linux.yml/badge.svg)](https://github.com/vasu-devs/paraglide/actions/workflows/linux.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-19566c)](LICENSE)

Give a Linux desktop a goal by voice. ParaGlide can look up a detail in one app, draft a reply in another, and change course when you interrupt. You can also type or [mouth an instruction silently](docs/silent-input.md).

<img src="docs/images/agent.png" width="800" alt="ParaGlide showing a revised reminder for GNOME Text Editor beside the original launch notes in Mousepad">

This experimental GTK app is inspired by [the Skydive demo](https://www.youtube.com/watch?v=suIHOhNhgao&t=455s). It is an independent implementation. Direct commands use Linux accessibility, voice uses offline Whisper, and open-ended requests can use a local Ollama model. No account or API key is required.

**[Try the agent](docs/agent.md)** · [Demo comparison and test results](docs/evidence.md) · [Commands](docs/commands.md) · [Privacy and limits](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Run it

Use Python 3.10 or later with the system GTK bindings. The desktop needs a graphical session and a session bus. On Arch or CachyOS, install the packages you need through your package manager.

~~~sh
sudo pacman -S --needed python-gobject python-cairo gtk3 gtk-layer-shell at-spi2-core
~~~

On Ubuntu 24.04 or Debian with GTK 3, use the corresponding system packages.

~~~sh
sudo apt install python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 \
  gir1.2-atspi-2.0 at-spi2-core gir1.2-gtklayershell-0.1
~~~

Clone the repository and launch it as your regular user.

~~~sh
git clone https://github.com/vasu-devs/paraglide.git
cd paraglide
./bin/paraglide doctor
./bin/paraglide
~~~

Click the field, type **Draw a clock**, and press Enter. Click the status pill to type **Show ideas for a Swiss railway clock**, then **Apply those**. The clock keeps time as each change is checked off. **Export SVG** saves the current frame in `~/Documents/ParaGlide`.

Run `./bin/install-desktop` to link this checkout into your application menu and `~/.local/bin`. Open **ParaGlide** to toggle the overlay. Desktops with launcher actions also offer **Toggle voice**, **Listen for Hey Glide**, **Mute microphone**, **Read lips**, **Control an app**, **Edit a video** and **End session**. Keep the checkout in place. The installer leaves your keybindings alone and starts nothing by default.

## Give it a goal

For open-ended work, install [Ollama](https://ollama.com/) and curl. Voice also needs [uv](https://docs.astral.sh/uv/getting-started/installation/) and either PipeWire's `pw-record` or ALSA's `arecord`. Close any earlier ParaGlide session, then run these commands in the checkout.

~~~sh
./bin/setup-model --agent
./bin/setup-wake
./bin/install-desktop --agent --voice-wake
~~~

Open **ParaGlide** to type with the mic off. For voice, unmute the selected input in Linux and open **ParaGlide Wake**. Wait for the **“Hey Glide”** badge. Say **“Hey Glide, create a note with three ways to stay organized.”** Look in `~/Documents/ParaGlide`. An explicit request for a new note can create a private text file after a brief preview, without a click.

For a conversation, say **“Hey Glide, stay with me.”** You can also click **Talk** beside the badge or run `paraglide talk` while ParaGlide Wake is active. Wait for **Listening**. Try **“Can you hear my voice?”** and then **“Which apps can you open?”** You can leave out the wake phrase for follow-ups. If the badge stays on **“Hey Glide”**, run `paraglide voice-status` to check the current mode and recent wake misses without opening the microphone.

With GNOME Calculator and GNOME Text Editor installed and closed, say **“Open Calculator and a text editor and type hello from London.”** Review each launch, then the exact text. ParaGlide checks the new editor window before typing and reads the result back. The document stays unsaved. See [opening apps by voice](docs/agent.md#open-apps-by-voice) for new windows, app names and what happens when a window is inaccessible.

With the [sample launch notes](docs/agent.md#work-across-apps) in Mousepad and a blank document open in GNOME Text Editor, try **“Use the launch notes in Mousepad to write a one-sentence reminder in Text Editor.”** During review, say **“Actually, make it about the date and the city only.”** Click **Allow once** to apply the revised text. The agent reads the field back and reports what it verified. The editor controls saving.

Standby keeps the mic open. Anyone nearby can speak during the conversation. After 30 seconds of silence, the wake phrase is required again. Click the canopy or run `./bin/paraglide mute` to close the microphone. No login service is enabled by these commands.

See [agent setup, corrections and limits](docs/agent.md) for the typed-only and GPU paths. ParaGlide works with accessible apps and short drafts. It can misunderstand speech or generate mistakes. Keep sensitive work outside the session.

## Read lips

Silent input is an **experimental English reader**. It works without a microphone, Whisper or an Ollama server. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), curl and FFmpeg including ffprobe. The [optional visual speech weights](https://huggingface.co/eschmechel/auto-avsr-lrs3-vsr-int8-onnx) are for **non-commercial research**. Use them only if those terms fit your project.

~~~sh
./bin/setup-lips
./bin/paraglide doctor --check-lips
./bin/paraglide lips
~~~

<img src="docs/images/silent.png" width="490" alt="ParaGlide's Read lips panel with the camera and microphone off, and choices to open a clip or start a camera">

In the command bar, click the lips beside the mic or press **Ctrl+L**. Choose **Start camera**, wait for **Face in view**, then press **Record phrase**. Mouth one short phrase and press **Finish**. Or use **Open clip** with a local video up to 16 seconds long. Audio is ignored.

**Check the words.** Different words can look identical. Edit the reading or choose an alternative. **Insert draft** puts the words in the command bar. Press **Enter** separately to give the instruction. See [setup, privacy, measured errors and limitations](docs/silent-input.md) before relying on the result.

For text output alone, `./bin/paraglide read-lips ./phrase.mp4 --json` prints up to three readings. This command works without a desktop session and cannot run an instruction. You can [measure accuracy on your own clips](docs/silent-input.md#check-your-own-instructions) offline.

## Speak

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) and either `pw-record` from PipeWire or `arecord` from ALSA. The setup step downloads a separate Python environment, [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and the selected model. After setup, transcription works offline.

~~~sh
./bin/setup-voice base.en
./bin/paraglide doctor --check-voice
./bin/paraglide listen
~~~

Say **Can you hear me?**, **Write that in red**, **Make it way bigger**, then **Get rid of that**. Click the canopy to mute. The square ends the whole session.

<img src="docs/images/bigger.png" width="720" alt="The red, enlarged spoken reply captured from ParaGlide during audio replay">

### Wake by voice

Say **“Hey Glide, draw a clock”**. Or say **“Hey Glide”**, wait for **Listening**, then give one instruction within eight seconds. ParaGlide returns to standby after that turn. The wake service needs an open microphone, including while it waits. It starts only when you enable it.

~~~sh
./bin/setup-wake
./bin/paraglide doctor --check-wake
./bin/paraglide wake
~~~

Setup needs `curl`, `uv` and the audio tools above. It installs both the speech model and a small English keyword detector. The check uses generated silence and never opens a microphone. When the badge says **Mic muted**, unmute your input in Linux sound settings if you want voice wake.

<img src="docs/images/wake.png" alt="ParaGlide back in standby after answering the spoken question Can you hear me?">

- **“Hey Glide, turn on”** opens one turn. **“Hey Glide, read my lips”** releases the mic and opens silent input with the camera off.
- **“Hey Glide, mute the microphone”** closes the recorder. You can always click the canopy or run `./bin/paraglide mute`. Once muted, start voice wake manually.
- Prefer a different name? Run `./bin/paraglide wake --phrase "Hello Computer"`. This replaces the default triggers.

For a searchable **ParaGlide Wake** shortcut, run `./bin/install-desktop --voice-wake`. Starting at login is a [separate opt-in](docs/commands.md#voice-wake). Audio is processed locally. Another voice or a recording can trigger a command, and similar names can be confused. See [measured errors](docs/evidence.md#voice-wake) before using it in a shared room.

For names Whisper often mishears, try `./bin/paraglide listen --vocabulary "Aster, Wayland"`. Longer sentences work better with a larger silence gap, for example `--pause 1408`. That trades response speed for fewer split instructions.

**NVIDIA acceleration** is optional. The CPU is the default. To test GPU speech without opening the microphone, run `./bin/paraglide doctor --check-voice --device cuda`. If CUDA 12 libraries are missing, see [GPU speech setup](docs/commands.md#gpu-speech). After the check passes, start with `./bin/paraglide listen --device cuda`.

## Work in an app

Ask **“Can you see my screen?”** to check what the selected window exposes. ParaGlide counts clickable controls and editable fields and reports the model’s vision setting. This check reads accessibility data locally and takes no screenshot. The regular Wake launcher uses accessibility with model vision off.

1. Focus an accessible application and ask **Show controls**. To choose a window by name, use **List windows**, then **Use** followed by the window title.
2. Try **Circle Subject**, **Set Subject to "Flight plan"**, then **Read Subject**. Control numbers from **Show controls** work too, as in **Click number 7**.
3. Review any proposed change. **Allow once** applies only the displayed step. A transcript saying “yes” cannot approve it.

ParaGlide uses [AT-SPI](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/). The application needs to expose accessible labels and actions. Editable fields are read back after a change. Unknown, ambiguous or stale controls can stop a task. There's no global keyboard or mouse injection.

**Web pages.** Install `webkit2gtk-4.1` on Arch or `gir1.2-webkit2-4.1` on Ubuntu. Start a separate session with `./bin/paraglide --web https://example.org/`. Replace the address with a site you trust. It gets its own temporary WebKit profile. Each click or edit requires review. Directions dispatch page-local arrow events on sites that accept them. The page makes normal network requests.

In a simple rich-text draft, try **Underline every instance of Orbit in the email** or **Give every paragraph a different font and size**. The [web guide](docs/commands.md#dedicated-web-window) explains the supported fields and formatting checks.

### Control an entire app

**Brave and Chromium.** Choose the browser in **ParaGlide Control** to work in a separate profile. The new browser can expose labelled buttons and empty text inputs. ParaGlide checks a proposed paste against the field and reads it back. Existing tabs on your desktop stay separate. See [browser limits and voice settings](docs/commands.md#private-browser).

For drawing surfaces, shortcuts or controls without labels, start an X11-compatible app inside ParaGlide's private desktop. You can click, drag, scroll or type directly in the viewer and take over between commands. Its virtual input stays inside that display.

~~~sh
# Arch / CachyOS
sudo pacman -S --needed xorg-server-xvfb openbox python-xlib mousepad
# Ubuntu / Debian
sudo apt install xvfb openbox python3-xlib mousepad
~~~

On x86-64 Arch and CachyOS, `./bin/setup-arch-runtime --ocr` can supply Xvfb, Openbox and English text recognition inside this checkout without root. You still need the Python bindings and shared libraries. See [how the optional setup works](docs/commands.md#arch-helpers).

Run `./bin/paraglide control` to choose an app, or specify it directly.

~~~sh
./bin/paraglide control -- mousepad --disable-server
~~~

Try **Type "First draft"**, **Press Ctrl+S**, or **Show grid** and **Click at 25 60**. Each click, paste, drag and shortcut needs a separate review. Replace Mousepad with an installed graphical application and its arguments. Use absolute paths for files.

<img src="docs/images/private-control.png" width="760" alt="An actual app on a private display, with the proposed drag path and its approval prompt">

For words painted directly onto an app's surface, try **Find text Drawing board** or **Click text Drawing board**. This optional feature uses local Tesseract and Pillow. See the [package list and limits](docs/commands.md#private-desktop).

This creates a separate X server, clipboard, session bus and app profile. Apps still have your file and network permissions. Only launch software you trust. Save changes before confirming the end of a session. See [how private control works](docs/commands.md#private-desktop).

### Use a local model

For requests like “Point out where the recipient’s email address belongs”, install [Ollama](https://ollama.com/) and run the optional setup. It checks the download against a pinned manifest and SHA-256 hashes. [Qwen3-VL 2B Instruct](https://ollama.com/library/qwen3-vl:2b-instruct) takes about 1.93 GB. The server starts with ParaGlide and stops when you end the session.

~~~sh
./bin/setup-model
./bin/paraglide doctor --local
./bin/paraglide --local
~~~

To work with unlabelled objects, end the current session and run `./bin/paraglide control --local --vision`. Choose an app, then try **Click the blue square** or **Drag the blue square onto the yellow circle**. Check the proposed position before approving. You can add `--listen` to speak.

For a shortcut after model setup, run `./bin/install-desktop --vision`. Search the application menu for **ParaGlide Control**. It opens the same picker with local vision enabled and the microphone off. Click the canopy to speak. The regular **ParaGlide** entry stays unchanged. `./bin/install-desktop --remove` removes this checkout's unmodified launchers, including its optional login entry and command link.

On a compatible NVIDIA system, [test GPU speech](docs/commands.md#gpu-speech) and cache `large-v3-turbo` first. Then run `./bin/install-desktop --vision --cuda-voice` to use it in **ParaGlide Control**. Running `./bin/install-desktop --vision` again restores the default voice settings. Neither launcher starts recording on its own.

Images are opt-in. Direct actions, voice commands and private control work without the planning model. See [model options](docs/commands.md#local-inference) and [what gets shared](SECURITY.md).

## Map a discussion

Try **Start a live diagram of Studio** and say **The three components are sound, picture and lighting**. Say **Sound includes the microphone and the mixer**. Explicit relationships work without a model.

For conversational speech, set up voice and the local model above. Start a new session with your chosen topic.

~~~sh
./bin/paraglide ask "Map our conversation about Studio" --local --listen
~~~

ParaGlide looks for related groups in recent speech. Check its interpretation and try **Rename branch Sound to Audio**, **Undo** or **Move branch Mixer under Picture**. Say **Finish the diagram**, then **Export Excalidraw**. The file contains editable shapes, text and arrows. See [live diagrams](docs/commands.md#live-diagrams).

## Edit a video

Install FFmpeg with H.264 and AAC support. Use `./bin/paraglide video` to choose a local clip, or give its path.

~~~sh
./bin/paraglide --video "/path/to/clip.mp4" --listen
~~~

Try **Next scene**, **Cut here**, **Keep after**, **Zoom in**, **Saturation 130** and **Export as First cut**. A spoken cut shows its timestamp for review. The editor previews changes in memory. An approved export writes a new MP4 without replacing an existing file. See [the editing guide](docs/commands.md#video-editing).

To search by appearance, run `./bin/setup-scene-search` once. Then try **Find a shot of a man wearing sunglasses on stage**, followed by **Next match**. The first search builds a temporary index. Later searches on the same range reuse it. The local [CLIP encoders](https://huggingface.co/Xenova/clip-vit-base-patch32) compare descriptions with sampled frames. Results are suggestions and can miss short or ambiguous shots.

## Keep score

Run `./bin/setup-gestures` once for automatic rock, paper, scissors scoring. Use `./bin/paraglide referee` to select a recording. One player goes on each side. Press **Start scoring**, hold one sign each for a second, then lower both hands. **Score left**, **Score right** and **Undo** also work manually.

For a live game, choose a V4L2 device explicitly, for example `./bin/paraglide referee --camera /dev/video0`. **Use camera** asks for a one-time approval before opening it. The preview is mirrored. [Read about scoring, consent and corrections](docs/commands.md#rock-paper-scissors).

With both players' consent, try **Name left Avery**, then **If Avery wins, take a photo**. A separate approval lets ParaGlide save one PNG of the next qualifying throw within a minute. Say **Cancel photo** to withdraw it.

## Stop or steer

Give a new command to interrupt a task. While the overlay has focus, **Esc** cancels and a second **Esc** within 650 ms exits. **Ctrl+M** toggles voice. The launcher can control the running session from a terminal or a compositor shortcut.

~~~sh
./bin/paraglide ask 'Draw a diagram of Studio with Sound, Picture and Lighting'
./bin/paraglide ask 'Add Microphone and Mixer under Sound'
./bin/paraglide cancel
./bin/paraglide stop
~~~

Set launch options on the first invocation. Stop the existing session before changing target, model, monitor or web mode. See the [command reference](docs/commands.md) for live maps, shortcuts, vision, supported desktops and troubleshooting.

## Scope

The full overlay targets Wayland compositors with layer-shell and composited X11. Other desktops get a compact window. Screen positioning depends on what the compositor and app expose. Annotations use ParaGlide's own drawing surface. General autonomous gameplay and importing arbitrary design or editing projects are outside this release.

This is an early release. Review the target and contents before approving an action. Cancellation can't reverse an action already delivered to another app. See [the evidence](docs/evidence.md) before relying on it for a workflow.

## License

[MIT](LICENSE) covers ParaGlide's code. Third-party software and downloaded models retain their own licenses. The reference video, its audio, model weights, sample recordings and proprietary Skydive code are excluded. [Visual speech terms and credits](docs/silent-input.md#models-and-terms).
