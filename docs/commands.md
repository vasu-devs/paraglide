# Using ParaGlide

Start `./bin/paraglide` and click the instruction field. If the bar is folded, click the status below the blue canopy. The canopy toggles the microphone and the square ends the session.

<img src="images/ask.png" width="560" alt="The ParaGlide command field, microphone, lips, submit arrow and stop button">

## Goal agent

After [local model setup](agent.md), use `paraglide agent` to type or `paraglide wake --agent` to speak. Say **“Hey Glide, stay with me”** to give follow-ups without repeating the name. A correction can replace a pending draft. No spoken phrase approves an app change.

| Say or type | What happens |
| --- | --- |
| Which apps can you open? | Show examples from the installed application menu |
| Open Calculator and Text Editor | Review each launch in order and check for the windows |
| Open two new Calculator windows | Request two distinct windows, each with its own review |
| Open Brave and go to example dot org | Review the browser and full address together, then request the page |
| Open YouTube · Open Gmail · Open GitHub | Review the website address before passing it to the default browser |
| Open a new Text Editor window and type hello from London | Review the launch and the exact text, then verify it in the blank document |
| Make a packing list for two days in Goa and save it as a note | Preview and create a private text file |
| Actually, include only three things | Revise the last draft and leave the saved file alone |
| Save it as a note | Make a separate copy of the current draft |
| Open Mousepad and write a one-sentence welcome message for the design team | Review the launch if needed, then review the text |
| What time does the train arrive in Trip Desk? | Read the named window if the details are accessible |
| What about the departure time? | Ask a follow-up using the same window |
| Put that in the message in Draft editor | Review an exact copy of the last answer in the named field |
| Cancel the task | Interrupt the current step and drop the pending review |

The app names in these examples must correspond to open windows or an installed launcher. **Trip Desk** and **Draft editor** are example windows from the test suite.

## Silent input

With [the optional reader](silent-input.md) installed, click the lips or press **Ctrl+L** in the editor. `paraglide lips` also works with an open session. To preselect a device at launch, use `paraglide lips --camera /dev/video2`. The camera stays off until **Start camera**. **Esc** closes the panel. The microphone stays off.

You can mix typing and lip reading. Type **Set the subject to** followed by a space, then mouth the subject. Choose **Insert draft** to add the words at the cursor or replace the selection. Check the full instruction before pressing Enter and review the proposed field change separately.

A draft such as **left down up** uses the same direction grammar as speech. You can approve or decline each action in turn. A microphone wake phrase doesn't apply to an explicitly submitted silent draft. To return to voice input, close the panel and use the microphone button.

`paraglide read-lips "short clip.mp4"` prints the top English guess without opening a window. Append `--json` to include alternatives. A rejected clip exits with status 1 and a message on stderr. Keep the result as untrusted text.

## Working with applications

| Say or type | What happens |
| --- | --- |
| List windows | List accessible window titles |
| Use Draft editor | Pin that window by name, even when you type into the overlay |
| Use active window | Choose the current application again |
| Show controls · Show the controls | Label up to 40 visible, actionable controls on this monitor |
| Circle Send · Point to Subject · Highlight Priority | Locate a control without changing it |
| Click number seven · Click #7 | Use a number from the most recent inspection. A change of window or document title clears the numbers |
| Click Priority · Set Zoom to 72 | Activate a control or set a numeric value |
| Set Subject to "We leave at nine" | Replace a field |
| Type "Hi!" in Message · Append " See you soon." to Message | Replace text or add to the end |
| Type "A little more" | Append to a focused field, or the only editable field |
| Make the subject Trip and write, See you tomorrow. | Fill the subject and body as two separate steps |
| Read Subject · Watch Status | Show a value once or check for changes every half second for about a minute |
| Scroll down · Scroll up in History | Move a uniquely identifiable vertical scrollbar |
| Open Calculator · Open https://example.org | Review an application or URL launch |
| Left · Right · Up · Down | Activate a matching accessible button, or dispatch a page event in web mode |

Choose **Use active window** after switching apps. A pin follows one application window, whose title or document can change. A closed target needs to be selected again. A partial accessibility tree can require numbered choices. Use a short descriptive label when an app offers duplicate names.

You can chain up to twelve steps with “then”. Quote payloads when following them with another command. **Set Subject to "Today" then click Priority** is two operations. An unquoted “then” in dictated text can belong to the message.

The program rechecks a target before acting. The review expires after 45 seconds. Click **Allow once** or press **Ctrl+Enter** while focused. Cancel, change the instruction or press **Esc** to decline. Each reviewed step is independent.

<img src="images/review.png" width="760" alt="One-time approval for the Send button in the local GTK test form">

## Private desktop

Use `./bin/paraglide control` to pick a trusted native app. The picker reads graphical desktop entries and skips file placeholders. Some launchers require a wrapper or arguments. To specify the program yourself, use `./bin/paraglide control -- APP [ARGUMENTS]`. Options such as `--listen`, `--wake Glide` and `--size 1280x800` go before the double dash. Do not combine this with `--compact`, `--web` or a host `--target`. The desktop runs Xvfb and Openbox and accepts X11 clients. Apps that need a hardware GPU, Wayland-only protocols or existing login sessions may not work.

| Instruction | Effect inside the private display |
| --- | --- |
| Show grid · Hide grid | Overlay percentage guides |
| Find text Drawing board · Click text Drawing board | Locate a unique phrase in the active window, or propose a click with a preview |
| Click at 30 55 · Double click at 40 25 | Left click at percentages from the top left |
| Click at thirty percent, fifty percent | Give coordinates in words after “at”, “to” or “from”. Say both positions together |
| Right click at 242 340 px · Middle click at 25 75 | Specify exact pixels with a trailing px or pixels |
| Drag from 10 40 to 72 50 | Press the left button, move along the line, then release |
| Move to 30 45 · Scroll down | Move the virtual pointer or send three wheel steps |
| Press Ctrl+Shift+S · Press F5 · Key A | Send a shortcut or key to the focused window |
| Type "Halló, 東京" | Paste up to 600 characters into the focused field using the private clipboard |
| Left then up then right | Send three arrow keys in order |

The toolbar stays above the app. Click inside the app to take over with your own keyboard and mouse. Click the middle toolbar button and the instruction field to return to commands. The host compositor can reserve shortcuts. The viewer forwards only keys it receives and can map to the private keymap. Losing focus releases held input. During a review, cancel the proposed step before resuming manual input.

For English text recognition, install `tesseract tesseract-data-eng python-pillow` on Arch or `tesseract-ocr tesseract-ocr-eng python3-pil` on Ubuntu. The explicit **Find text** and **Click text** commands read the active private app into memory. They require one confident, whole phrase on a single line. No model is involved. Small lettering, decorative fonts, repeated text or inaccessible window information can prevent a match.

With a local vision model, `control --model MODEL --vision -- APP` also allows one proposed image click or drag for an explicit request such as “Click the round blue icon”. Check the preview. The model cannot issue raw keyboard events. Both visual input paths need an identifiable active window, a complete accessibility snapshot with no detected private fields, and unchanged target pixels at confirmation. Use the grid when the app cannot provide that information.

Check **both the window and the focused field** in the viewer. A gesture can affect any part of the private screen. Clicks, drags, pasted text and shortcuts ask first even with `--hands-free`. Direct arrows, moves and wheel steps run immediately when typed. For speech they need review unless hands-free mode is enabled. A sent event is no guarantee the app acted on it. Check the app, or ask it to **Read** a named field.

The stop square or `paraglide stop` asks before closing the desktop. Cancel keeps your work open with the microphone off. Save before confirming. The guest profile under `$XDG_DATA_HOME/paraglide/desktops` (normally `~/.local/share/paraglide/desktops`) is retained. Its path is printed at launch. Use an absolute path to save somewhere else. See [the privacy boundaries](../SECURITY.md).

### Private browser

End the current session first. With the [vision model](../README.md#use-a-local-model) and private desktop helpers installed, choose Brave in **ParaGlide Control**. Or run the following from the checkout.

~~~sh
./bin/paraglide control --agent --vision -- brave
~~~

This starts a new profile with its own display. The mic starts off. Click the canopy to listen continuously until you mute it. For the wake phrase instead, add `--standby` before the double dash. For accelerated speech, add `--device cuda --speech-model large-v3-turbo` there too after [GPU setup](#gpu-speech).

Handle first-run and keyring prompts manually. Keep sensitive pages out of the session. Open a page you trust, then ask **“Can you see my screen?”** or **“Show controls.”** When the page has a labelled empty text field, try **“Set Destination to Lisbon”** with the actual field name. A task can also use a button to reveal information, then propose filling the field. Each action needs **Allow once**. Check the page afterward.

The private launcher requests [Linux accessibility](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/ui/accessibility/platform/atk_util_auralinux.cc) and [renderer accessibility](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/tools/accessibility/inspect/) for recognised Chromium browsers. It keeps explicit renderer flags. It leaves other running browsers and system preferences alone.

Page fields that lack accessible editing can accept one reviewed paste into an empty, labelled, single-line text or search input. The limit is 600 visible characters. The browser may run page code on focus, paste or typing. A field that redirects focus, becomes unavailable or fails readback can stop the task. This check cannot establish that a site saved a change. The [separate WebKit window](#dedicated-web-window) has different navigation and editing rules.

### Arch helpers

Prefer distro packages for automatic updates. On an existing x86-64 Arch or CachyOS desktop, `./bin/setup-arch-runtime` can install the display helpers locally. Add `--ocr` for Tesseract, Leptonica and English data. Keep `python-xlib`, `python-pillow`, D-Bus, X11 libraries and `xorg-xkbcomp` available on the system. The script checks dynamic library dependencies. It doesn't resolve or install system packages.

The script needs a current Extra package index and [Arch keyring](https://man.archlinux.org/man/pacman-key.8.en), bsdtar, GnuPG, curl and ldd. It first tries the package cache, then the official mirror and package archive. It checks archive size, SHA-256 and signatures before extracting selected files under `.paraglide/control` and `.paraglide/ocr`. No package hooks run. Existing helper directories are left alone. Use system updates or a fresh checkout to get new versions. System executables take precedence. Verify availability with `./bin/paraglide doctor`.

## Drawing and revision

| Say or type | What happens |
| --- | --- |
| Say "Meet here" · Make it bigger · Write that in red | Display and restyle a reply |
| Make the background white · Make it smaller | Change contrast or size |
| Draw a clock · Add minute ticks · Add a second hand | Show the current local time |
| Show ideas for a Swiss railway clock · Apply those | Revise the clock and tick off the changes |
| Draw a diagram of Server with API, Queue and Database | Make a tree |
| Add validation and routing under API | Add two children to a named branch |
| Draw a flowchart of record → transcribe → review | Make a chain |
| Make a checklist of pack, book and confirm · Check off book | Track short tasks |
| Label Start at 30 45 · Arrow from 30 48 to 60 70 | Place a label and line using screen percentages |
| Circle at 60 70 size 12 16 | Set the centre, width and height in percentages |
| Undo · Clear | Step back through up to 24 overlay states, or clear the drawing |
| Export SVG | Save the current drawing in `~/Documents/ParaGlide` with owner-only file permissions |

The SVG records one frame, without the desktop or command bar. Text may be represented by glyph paths. Undo applies to this overlay. Other applications have their own undo history.

### Live diagrams

Give one instruction at a time. These phrases work with voice or text.

~~~text
Start a live diagram of Studio
The three components are Sound, Picture and Lighting.
Sound includes the Microphone and the Mixer.
Finish the diagram
Export SVG
~~~

<img src="images/live-map.png" width="760" alt="A Studio diagram with three components and two children under Sound">

Use an existing branch name with “includes”, “depends on”, “contains”, “has”, “consists of” or “branches into”. Try “Under Sound, add Headphones”. This explicit mode uses local grammar and never calls the model.

For a less structured discussion, launch with `--local` and ask **Map our conversation about Studio**. This requires the [session model](#local-inference) and a short root topic. With voice enabled, pause between thoughts. ParaGlide groups recent words into candidate branches. A group needs at least two supported names, and the proposed parent must already have a unique label. The model can misinterpret relationships. Watch the diagram update and check the result.

In either mode, the live map ignores app commands. Use **Finish the diagram** or **Stop** before asking it to work in another app. Wait for the desired branches to appear before finishing. Ending a map drops pending interpretation. The displayed diagram remains editable.

| Command | Result |
| --- | --- |
| Rename branch Sound to Audio | Keep the children and change the label |
| Move branch Mixer under Picture | Move the entire branch to a different parent |
| Remove branch Picture | Remove that subtree from the drawing |
| Undo | Restore the previous drawing |
| Export Excalidraw | Write an editable diagram to a new `.excalidraw` file |
| Export SVG | Save a vector picture of the overlay |

Diagrams support 14 labels of up to 52 characters, six levels and up to five labels per level. Exports go to `~/Documents/ParaGlide` or the directory passed with `--export-dir`. The [Excalidraw file](https://docs.excalidraw.com/docs/codebase/json-schema) contains labelled boxes and bound arrows. Open it in a trusted editor. ParaGlide never uploads the file or synchronises future changes.

## Video editing

Start `./bin/paraglide video` for the file picker or `./bin/paraglide --video clip.mp4` for a specific file. Add `--listen` for voice and `--export-dir /path/to/folder` to choose where new files go. The editor runs local FFmpeg and ffprobe. It accepts ordinary files such as MP4, MOV, MKV and WebM, up to 24 hours, 240 fps and 36 megapixels per frame. Use a trusted source. In video mode commands stay in this workspace. Optional scene search runs on the machine. The desktop planner never receives the video.

| Instruction | Effect |
| --- | --- |
| Play · Play muted · Pause | Play a scaled preview at up to 15 fps. Space and the play button work too |
| Seek to 01:25 · Jump forward 3 seconds | Move the playhead. You can also click the timeline |
| Next frame · Previous frame | Step by the video's average frame interval |
| Find scenes · Next scene · Previous scene | Detect sharp visual cuts in up to 30 minutes of selected video |
| Find a scene with a red bicycle | Find the closest visual matches in that selection |
| First match · Next match · Previous match · Clear matches | Step through visual results or discard the in-memory index |
| Put the playhead at 15 minutes and 50 seconds. Cut there. | Set a single marker in source time |
| Keep after · Keep before | Retain one side of the current marker |
| Trim from 00:04.5 to 00:12 | Select a range using the original timestamps |
| Zoom in · Do ten more · Centre at 65 40 | Change magnification and crop centre by percentage |
| Set saturation to 130 · Set exposure to 1 | Adjust colour intensity and exposure |
| Raise audio by 2 · Set volume to -3 dB | Change gain on the first audio stream |
| Undo · Redo · Reset edits | Revisit up to 64 edits |
| Export as "First cut" · Open that clip | Review a new MP4 and reopen the last export in the viewer |

The marker alone doesn't remove footage. Inspect the selected range in the export prompt. A spoken cut, trim, reset or choice of side always needs confirmation. An instruction already being decoded as you confirm a cut can propose a separate choice of side. It can't confirm either operation. Video mode defaults to a longer pause of 1,472 ms between spoken instructions. Confirm the number on screen, especially when speaking a timestamp.

Playback uses `pw-play` or `aplay` and stays muted when started with the microphone on. Pause before enabling the microphone if a video is already playing. The preview uses the first picture and audio streams. Exports use H.264 and AAC, even dimensions and one selected range. The clip is re-encoded. Secondary tracks, subtitles, chapters and project timelines are not carried across. Variable frame rates, phone rotation and colour profiles can affect the output. Keep the original. Closing the viewer discards unsaved edit history.

### Search by description

The optional `./bin/setup-scene-search` command installs [quantised CLIP weights](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/6b7c523703ae26e39be4b03774966f8571c7f523) and a tokenizer, about 149 MiB. It needs curl and either a working voice environment or uv. It reuses the voice environment for ONNX Runtime, NumPy, tokenizers and PyAV. It can also create that environment without downloading Whisper. To store the weights elsewhere, supply `--directory /path/to/new-folder`. Keep that folder in place.

Describe visible objects, colours and surroundings, such as **Find a scene with a yellow bus on a rainy street**. The first search compares a wider crop and a detail crop of each sample. On selections up to three minutes the worker tries twice a second. Longer selections use keyframes. The worker skips near-duplicates and indexes up to 384 samples from at most 30 minutes. It searches the original picture in the selected range, before any zoom or colour changes.

The playhead jumps to the closest candidate. Use **Next match** or the **[** and **]** keys with the instruction field closed. Five candidates at most appear as dots on the timeline. The worker ranks similarity even when the thing you asked for is absent. Short shots, objects at the edges and small details can be missed. Select a shorter range to search more densely. **Clear matches**, a range change or closing the session drops the index. **Esc** cancels a search.

## Rock, paper, scissors

Use a local recording or choose a particular Linux video device. The microphone is independent and starts off unless you ask for it.

~~~sh
./bin/setup-gestures
./bin/paraglide referee --video /path/to/game.mp4
./bin/paraglide referee --camera /dev/video0
~~~

Setup uses uv, curl and Python 3.12. It installs a separate environment, including [MediaPipe](https://developers.google.com/edge/mediapipe/solutions/vision/gesture_recognizer?tab=Python), and verifies the gesture task file against its pinned SHA-256. Allow about 1 GB for installation. Use `./bin/setup-gestures --directory /path/to/new-folder` to keep it on another disk. The manual scoreboard for a recording requires only the main app and FFmpeg.

1. Frame one hand in each half. A closed fist means rock, an open hand means paper, and a V means scissors. Show the entire hand to the lens. Use **Name left Avery** and **Name right Alex** for custom labels. The app assigns sides by position only.
2. Start scoring. Hold both signs steady for about one second. A win or draw requires four consistent samples over at least 490 ms. The recognizer uses hand poses and relative finger extension. It can't tell whether a throw was intentional.
3. Take both hands completely out of view for a second to unlock the next round. Use **Score left**, **Score right**, **Draw** or **Undo round** to correct the last result. **Reset scores** asks first and keeps the names. The score and player names disappear on exit.

When a throw is missed, try **Record left scissors and right rock**. The scorer adds a round, calculates the winner and displays both signs with a manual label. This records only the result in memory. If a point was already scored, use **Undo round** first.

**Draw the winning move** shows a small drawing of the winning rock, paper or scissors beside the game. It follows the score, including corrections. A draw or a point without signs clears the illustration. **Hide the winning move** turns this off.

For a recording, **Seek to 00:23** pauses at the requested time. Seeking preserves the existing score. To isolate a game within a larger recording, pass `--court X,Y,W,H`. Use even pixel coordinates and a width and height of at least 64, measured after video rotation. The preview shows the crop and its centre line.

Camera mode requires a local V4L2 device. **Use camera** opens a confirmation. Each approval lasts for one session of up to ten minutes. The camera preview uses the left and right sides you see on screen. Use **Stop camera**, **Pause**, **Esc** or the stop square to end capture. Hiding or minimising the window also stops it when GTK reports that state. Switching workspaces may keep a window mapped. Check the indicator or stop capture explicitly before walking away.

### A photo of one winning throw

Get everyone's permission first. Say **If Alex wins, take a photo** or **Take a picture if right wins**. Check the exact player, side and folder before choosing **Allow once**. This starts scoring a recording. For a live game, approve the camera separately first. A spoken “yes” can't approve either step.

The next automatic win by that side within 60 seconds saves one PNG immediately, without a countdown. The image includes both sides of the preview, cropped or mirrored as shown, without the overlay. Draws, another player's wins and manual corrections don't trigger it. Recognition can be wrong. **Cancel photo** cancels just the photo. Pausing, hiding, seeking, renaming a player or leaving the game also cancels it. An undo after capture doesn't remove a saved image.

The default folder is `~/Documents/ParaGlide`. Choose another with `--export-dir`. Avoid synced folders for private images.

## Voice and models

`./bin/setup-voice base.en` caches the English model. `./bin/paraglide listen` starts a session with voice on, or toggles voice if a session exists. `--wake Glide` filters incoming instructions. `--hands-free` lets direct, low-impact speech actions such as directional buttons run without review. Leave it off in shared spaces.

### Voice wake

Run `./bin/setup-wake` once. Run `./bin/paraglide doctor --check-wake` to load the detector and Whisper offline, decode silence and report the default input's mute state when available. It doesn't record audio. Then run `./bin/paraglide wake`. In a running session, **Ctrl+Shift+M** with ParaGlide focused, or the same `wake` command, enables standby. Repeating it leaves standby on.

| Say | Effect |
| --- | --- |
| “Hey Glide, draw a clock” | Run one instruction and return to standby |
| “Hey Glide” or “Hey Glide, turn on” | Wait for **Listening**, then begin one instruction within eight seconds |
| “Hey Glide, stay with me” | With `--agent`, accept follow-ups until 30 seconds of silence, a review decision, cancellation or standby |
| “Hey Glide, go to sleep” | Cancel the turn. Keep the mic open for the next wake phrase. The computer stays on |
| “Hey Glide, read my lips” | Stop the microphone and open the silent panel. You still choose when to start the camera |
| “Hey Glide, mute the microphone” or “Hey Glide, stop listening” | Stop capture. Relaunch voice wake manually to use it again |

Run `./bin/paraglide voice-status` from the same graphical session to check the microphone mode. For 20 seconds after a missed wake in agent mode, the status can distinguish speech without an initial keyword match from a name that Whisper couldn't confirm. It reports only the stage. It never returns a transcript.

If an active `wake --agent` session misses the name, click **Talk** next to the badge or run `./bin/paraglide talk`. Wait for **Listening** before speaking. If you see **Pause…**, give the mic a moment of quiet. The app discards speech already in progress. If it cannot find a pause within three seconds, try again. The text on the badge still opens the keyboard entry. The canopy controls the mic, and the square closes ParaGlide. Neither command starts a stopped microphone.

**“Hey ParaGlide”** is another default trigger. To replace both names, run `./bin/paraglide wake --phrase "Hello Computer"`. This can switch a running session to a new phrase. Choose two to four English words with single spaces, up to 32 letters and spaces in total. Try distinctive words that are easy for you to pronounce. The custom phrase is visible in the launcher arguments. Very long phrases may run past the detector's 2.24-second window. The option lasts for this session. You can also pass `--phrase` to `doctor --check-wake`.

Use `./bin/paraglide mute` to stop capture even when speech recognition fails. It leaves the session open and is safe to repeat. `./bin/paraglide cancel` interrupts the current task or listening window. If you see **Mic muted**, check Linux sound settings. With PipeWire and [wpctl](https://pipewire.pages.freedesktop.org/wireplumber/man/wpctl.html), the worker periodically checks the default source and releases the recorder on a detected mute. While it waits, unmuting in Linux resumes capture. Mute ParaGlide itself to prevent that.

To wake inside another workspace, start it with `--standby`, for example `./bin/paraglide control --standby -- mousepad`. In an open document, say **“Hey Glide”**, wait for **Listening**, then say **“Type hello from London”**. Check the proposed text and approve it. Start another turn to say **“Press Control S”**. The private desktop understands transcriptions such as `Ctrl-S` and `Ctrl+S`. Check the window and shortcut before approving the save.

Voice wake requires a review for app changes. It can't be combined with `--listen`, `--hands-free` or the older `listen --wake Glide` mode. That older option transcribes every turn before filtering text and allows an unprefixed stop. In standby, include the phrase for each new turn, including a spoken stop. An active agent conversation accepts unprefixed instructions. You can always use the stop square.

#### Optional launcher and login

~~~sh
./bin/install-desktop --voice-wake         # searchable shortcut, no automatic recording
./bin/install-desktop --voice-wake --phrase "Hello Computer"
./bin/install-desktop --wake-at-login     # also start microphone standby at sign-in
./bin/install-desktop --no-wake-at-login  # remove just the login entry
~~~

Login uses [XDG Autostart](https://specifications.freedesktop.org/autostart/latest/). Your desktop must process these entries. Add `--phrase "Hello Computer"` to `--wake-at-login` to set both the launcher and login entry. Omitting it restores their default name. Changing the menu shortcut alone leaves any login entry untouched. Disabling login affects subsequent sign-ins. Use `./bin/paraglide mute` for an active session. Stop it before changing speech model or device.

#### How it works

Silero detects speech onset. A local [sherpa-onnx keyword model](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html) checks the beginning of the phrase on the CPU. For a candidate, Whisper also has to decode a matching name at the start. Following a successful wake without an instruction, the next utterance goes directly to Whisper. Only the instruction goes to the command handler. The microphone stays open between turns. A voice, playback or similar-sounding phrase can trigger an unintended command. See [recorded results and limitations](evidence.md#voice-wake).

In agent wake mode, the detector can retry a very quiet prefix with increased volume in memory. Whisper checks the original audio. Linux input levels stay unchanged. With the default 704 ms pause, the detector can reset after 320 ms of quiet if it has already discarded an unrelated prefix. A possible command always gets the full pause. On CUDA, the worker can begin decoding after 288 ms of quiet. If speech resumes or the remaining audio is ambiguous, it decodes the full phrase.

If you repeat “Hey Glide, stay with me” before the first pause ends, ParaGlide can combine the two requests into one conversation. Every part must be a request to start a conversation. A name inside a draft does not count as a new request.

The installer fetches the English GigaSpeech 3.3M model from [k2-fsa](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models), checks the archive and five individual files against [the pinned hashes](../paraglide/wake_model.py) and tests the detector on silence. Keyword packages live in `.paraglide/wake`. The base speech setup works independently. Use `./bin/setup-wake --directory /path/to/new-folder` at first setup to store the detector elsewhere. Keep both locations in place.

### Options

| Option | Default | Effect |
| --- | --- | --- |
| `--agent` | off | Use the local model to work towards a goal. Enable conversation mode with “Hey Glide, stay with me” during voice wake |
| `--speech-model` | `base.en` | Use a cached model name or local directory |
| `--vocabulary` | common app names in agent mode, otherwise empty | Provide up to 240 characters of spelling hints, e.g. `--vocabulary "Aster, Wayland"` |
| `--language` | `en` | Whisper language code. Use `--language ''` for detection with multilingual models |
| `--device` | `cpu` | Use `cuda` only with a compatible GPU and libraries |
| `--threads` | `2` | Speech CPU threads, from 1 to 8 |
| `--beam` | `3` | Decoder beam size, from 1 to 8 |
| `--pause` | `288`, control `448`, agent `704`, video `1472` | Milliseconds of silence to finish a phrase. Raise it if a sentence splits early |
| `--model` | off | Enable a trusted loopback Ollama model for indirect requests |
| `--local` | off | Start a temporary Ollama server for one installed model |
| `--model-device` | `auto` | For `--local`, use automatic GPU selection or restrict it to `cpu` |
| `--port` | `11434` | Local Ollama port on IPv4 loopback |
| `--vision` | off | Include a verified active window image in model requests |
| `--web` | off | Start one separate WebKit window for an explicit HTTPS site |

For dictation with longer pauses, try `./bin/paraglide listen --pause 650`. The English command grammar still expects English even with multilingual transcription. New phrases can cancel unfinished tasks. The recorder bounds speech turns to about 24 seconds and drops old queued audio under sustained overload.

In standby, say **Hey Glide, cancel the task** or **Hey Glide, please stop** to interrupt. With continuous `listen`, you can say **Cancel the task** or **Please stop** even when using the `--wake` text filter. For a direct negative like **Don't click the button**, include any configured wake phrase. You can always run `paraglide cancel` from a terminal.

Speech can miss a stop command. For an immediate interruption, use **Esc** while ParaGlide has focus or run `paraglide cancel`. The stop square ends the session and asks before closing private apps or discarding video edits.

You can set `PARAGLIDE_VOICE_ENV` for a custom voice environment, `PARAGLIDE_SPEECH_MODEL` for a cached model and `PARAGLIDE_MODEL` to opt into a default planner. Set launch options on the first invocation.

### GPU speech

Use a compatible NVIDIA driver. First run `./bin/setup-voice base.en`. Then run `./bin/paraglide doctor --check-voice --device cuda`. This loads the cached model and decodes one second of generated silence without requesting microphone access.

If the check reports missing cuBLAS or NVRTC libraries, the optional installer uses uv and pinned, hash-checked NVIDIA CUDA 12 wheels for Linux x86-64 or aarch64. Allow 2.5 GB of free space during installation. It writes to `.paraglide/cuda` or links to a new folder you supply with `--directory`. It leaves your driver and system libraries alone.

~~~sh
./bin/setup-cuda
./bin/paraglide doctor --check-voice --device cuda
./bin/paraglide listen --device cuda
~~~

To use the larger speech model with the **ParaGlide Control** shortcut, install the [local vision model](#local-inference) first, then check speech with the exact model and device before updating the shortcut.

~~~sh
./bin/setup-voice large-v3-turbo
./bin/paraglide doctor --local --vision --check-voice --device cuda --speech-model large-v3-turbo
./bin/install-desktop --vision --cuda-voice
~~~

Voice stays off until you click the canopy or use **Ctrl+M**. This setting applies only to **ParaGlide Control**. Both models can occupy GPU memory while listening. If the GPU has too little free memory, end the session and run `./bin/install-desktop --vision` to return to CPU speech. The installer updates only an unmodified shortcut from the current checkout.

Only the speech worker loads these libraries. To combine speech with [local inference](#local-inference) in one private app session, start `./bin/paraglide control --local --vision --listen --device cuda` after setting up both models. They can compete for video memory. Keep speech on `--device cpu` or run the planner on `--model-device cpu` if necessary.

### Local inference

- **One session.** Install Ollama 0.30 or later and curl. `./bin/setup-model` installs the pinned [Qwen3-VL 2B Instruct](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct) weights inside the checkout. To install elsewhere, use `./bin/setup-model --directory /path/to/new-folder`. Allow at least 2.5 GB free on the selected drive. Repeating setup verifies the cached files. The app never pulls a model during a session.
- **Already installed.** Skip the download if the model is in your Ollama store. Use `--local --model name:tag` for an alternate local library model. ParaGlide checks `OLLAMA_MODELS`, the checkout's model directory and `~/.ollama/models`, in that order. Run `./bin/paraglide doctor --local` to check local files without opening a server.
- **Already running.** Omit `--local` and use `--model name:tag --port 11434` for an existing service you control. This option accepts a loopback server only. Disable cloud features on that server before use. See [Ollama's documentation](https://docs.ollama.com/faq) and the [data boundaries](../SECURITY.md).

Use `--vision` to include an active-window image when a request needs the model. An explicit request to click or drag an unlabelled target in a **private desktop** can produce a single reviewed input. The default vision model returns a bounding box for each requested object. ParaGlide rejects empty or multiple matches, previews the centre points and compares the target areas again at approval. An incorrect single prediction can still pass these checks. Verify the position and decline if unsure.

For precise work, use named controls, recognised text or the grid when possible. With CPU-only inference, vision can take minutes per image. **Esc** or `paraglide cancel` drops the pending action.

### Dedicated web window

Run `./bin/paraglide --web https://example.org/` to work in a fresh WebKit session. You supply the site. The assistant can't choose another one. Form changes and clicks require review, including in hands-free mode. Basic text inputs, textareas and simple content-editable fields can work. Complex editors, cross-origin frames, protected fields and sites that require trusted physical input may reject operations. No other browser profile is connected. End the session to close the temporary window.

For a labelled rich-text field, use the visible name, or say **the email** for a field called Body, Message or Message body.

| Example | Effect after review |
| --- | --- |
| Underline every instance of Orbit in the email | Underline whole-word matches, including different capitalisations |
| Bold "A+B" in Message · Italicise "new moon" in Body | Emphasise literal text while preserving the rest |
| Use large Comic Sans in the email | Request a local font with a cursive fallback. Serif, sans serif and monospace also work |
| Make each paragraph a different font and size | Cycle through four styles for non-empty lines or blocks |
| Sign it, Jo and Sam | Append a blank line and the names |

Formatting is limited to short editable text with line breaks, paragraphs, spans or basic emphasis. Links, nested editors and complex structures are left alone. A change in the markup can invalidate an approval even if the words stayed the same. A spoken formatting request that overlaps confirmation of a previous format can open a **new** review only for the same field. A page may strip formatting or use fallback fonts. Review the result.

## Desktop and compositor notes

On [layer-shell](https://wmww.github.io/gtk-layer-shell/) v4 or newer, the overlay uses an on-demand keyboard region. Composited X11 uses a shaped, transparent window. Where those features are missing, including stock GNOME Wayland, ParaGlide uses a separate compact window. `--compact` forces that fallback. A compact view cannot line up with other apps on the desktop.

On Hyprland, `hyprctl` supplies the active window's position. `--monitor 0` selects the first GTK monitor. Other Wayland sessions may withhold global coordinates or report offsets, especially with multiple displays. Keep the target on the same monitor. A screen mark is a snapshot of the position when requested. Repeat **Show controls** after scrolling or resizing.

After installing the launcher, you can choose two unused shortcuts in your Hyprland config. For [Lua configurations](https://wiki.hypr.land/configuring/core/binds/), adapt these lines.

~~~lua
hl.bind("SUPER + SHIFT + G", hl.dsp.exec_cmd("~/.local/bin/paraglide toggle"))
hl.bind("SUPER + SHIFT + Escape", hl.dsp.exec_cmd("~/.local/bin/paraglide stop"))
~~~

For older Hyprland configurations that use `bind =`, the equivalent is below.

~~~ini
bind = SUPER SHIFT, G, exec, ~/.local/bin/paraglide toggle
bind = SUPER SHIFT, Escape, exec, ~/.local/bin/paraglide stop
~~~

The app never installs global shortcuts. `cancel` stops the current task while voice can remain active. `stop` closes the session. `toggle` starts a new session or ends the current one. `ask '…'` forwards a command over the session bus.

For optional vision, install Pillow and either `grim` with Hyprland or `python-xlib` with X11. Keep the complete active window on the selected monitor. Missing dependencies, detected private fields, incomplete control trees or mismatched window identities block capture. The window rectangle may still include an overlapping window. Web mode and vision cannot be combined.

For a single solid shape against a plain background, ParaGlide can refine the model's proposed box using the visible edges. The adjustment is limited to 16 pixels or 18% of the box size on each axis, whichever is smaller. The surrounding sample must still match after approval. Check the proposed point yourself, especially on detailed screens.

## Troubleshooting

- **No controls** · Check `./bin/paraglide doctor`, enable accessibility in the target app and reopen it if necessary. For a GTK 4 app, try starting just that process with [`GTK_A11Y=atspi`](https://docs.gtk.org/gtk4/running.html#gtk_a11y). The private desktop sets this for its own apps. Some canvas, game and terminal surfaces expose no usable controls.
- **No voice** · Check the selected input in your desktop sound settings and run `./bin/paraglide doctor --check-voice`. Use the same `--speech-model` as at setup.
- **Wrong display** · Restart with `--monitor N`. Try `--compact` on a compositor without supported layer-shell.
- **Slow local model** · Start with a smaller model that supports structured output. Direct commands work without a model. A model request can time out before completion.
- **Changes rejected** · Inspect the app again and try a unique label. If an app didn't return the expected text, verify its contents before repeating the operation.
