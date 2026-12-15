# What was reproduced

The target is the interaction in [the Skydive presentation](https://www.youtube.com/watch?v=suIHOhNhgao&t=455s) and [OpenAI's description](https://openai.com/index/meet-skydive/). ParaGlide uses independent Linux components. The results below concern these specific tasks.

## Proven on a real run

### Silent input

Three of nine distinct, silently mouthed English phrases matched on the first reading. The [measurements](silent-input.md#measured-errors) also report 100 deliberately similar isolated words and 142 intervals of ordinary speech with the audio removed. These sets test different things and have separate scores.

With only a loopback network and no host audio or video devices, one selected nine-word silent sample matched on the first reading. The test supplied aligned mouth pixels, combined those words with the typed prefix “Set the subject to” and inserted the result into the command bar. After separate submission and approval, the second GTK app's Subject field contained exactly the nine words. This checks the handoff from a real reading to a real field. The command prefix was supplied by the test.

A standalone reading of a full-frame clip produced the same three suggestions with no audio, with a 440 Hz tone and with unrelated speech plus a command in the subtitles and title. A black video carrying audio and text commands returned no reading.

In an isolated Linux session, the GTK panel opened a local clip, decoded its frames, offered alternate readings and inserted the selected text into an existing instruction. A second GTK process received the field change only after submission and approval. The test then read the field back. A separate run supplied camera frames from a file, stopped early, cancelled a second turn and checked process cleanup. No physical camera was connected to the test environment.

With a private PipeWire loopback as the sole audio input, opening **Read lips** removed the active recording stream and stopped the Whisper process. Voice stayed off after the panel closed. Explicit unmute started a new stream. A separate WebKit form received no key after a silent direction was declined. A declined silent cut left the local video's timeline intact. These last two tests supplied the commands directly to check review handling.

### Voice and drawing

On a CachyOS laptop, three excerpts were played in real time through Silero voice activity detection, offline `base.en` Whisper transcription, the command parser and a live GTK session. The service used one CPU decoder with two threads, int8 computation, beam size 3 and a 288 ms silence threshold. The isolated display used GTK Broadway, with no host input devices or microphone.

| Excerpt | Expected and observed | Evidence from the run |
| --- | --- | --- |
| [07:35–07:51](https://www.youtube.com/watch?v=suIHOhNhgao&t=455s) | Reply, recolour, enlarge, clear | Four ordered operations, correct final empty overlay |
| [08:06–08:19](https://www.youtube.com/watch?v=suIHOhNhgao&t=486s) | Eleven directions | All eleven appeared in the second GTK process's button log, in order |
| [13:53–14:55](https://www.youtube.com/watch?v=suIHOhNhgao&t=833s) | Draw a clock, request numerals and the current time, suggest changes, apply | Five ordered intents, final railway face and three checked steps on the overlay |

The combined replay matched all 20 expected operations with no dropped utterances. The three median decoder times were 1.32 s, 1.30 s and 1.39 s respectively. Those measurements cover inference only. They exclude speaking time, silence detection, queueing and final app response. Timing varies with hardware and load.

A fourth timed [editing excerpt](https://www.youtube.com/watch?v=suIHOhNhgao&t=1108s) from 18:28–18:44 used the video workspace and a 1,472 ms pause. It produced two separate reviews, a cut at **15:50.000** and a request to keep the second part. The harness accepted only those exact operations. The source file stayed unchanged. Shorter pauses split the time across utterances, and a separate `small.en` trial misheard it as 15:15. Check numbers before approving them.

In a separate [email formatting excerpt](https://www.youtube.com/watch?v=suIHOhNhgao&t=563s) from 09:23.4–09:48, a disconnected WebKit draft received three reviewed changes. It underlined two occurrences, requested large Comic Sans and varied each paragraph's font and size. The page returned three distinct computed families and sizes, unchanged words and a draft receipt. This test used `--vocabulary Skydive --pause 1408`. Without the hint, one trial transcribed the name as “Scottive”. The test verified a CSS family request. Installed fonts determine the actual typeface.

The clock starts with numerals and local time already present. The two refinement commands preserve those properties. Clock styling and the revision checklist use drawing rules. No model was required for these clips.

The tests compare ordered actions, state changes and receipts. Unrecognised comments have no direct action and are excluded from the sequence. The vocabulary and pause threshold were tuned on these excerpts. These results establish regression coverage for these clips only. An earlier two-slot queue dropped directions under load. The decoder now combines short queued directions, limits backlog age and exposes dropped turns to the replay test.

### Speech on the laptop GPU

One paced replay with `base.en` on a laptop RTX 4060 produced the same 20 operations with no dropped utterances and the same two reviewed edits. The first three clips had median decoder times of 62, 35 and 53 ms, respectively. This excludes model startup, speech, silence detection, queueing and UI work.

A separate offline comparison used the same three clips, silence threshold and beam size on that GPU. Each model ran alone. The columns count actions in their original order, with the missing directions identified from the sequence.

| Whisper model | Opening | Directions | Clock | Median decode time for directions |
| --- | --- | --- | --- | --- |
| `base.en` | 4/4 | 11/11 | 5/5 | 37 ms |
| `small.en` | 4/4 | 10/11 | 5/5 | 85 ms |
| `large-v3-turbo` | 4/4 | 11/11 | 5/5 | 300 ms |
| `large-v3` | 4/4 | 9/11 | 5/5 | 361 ms |

In the selected excerpts, `base.en` decoded the short directions fastest. All four models sometimes misheard instructions in a longer post-production excerpt. A request to change one speaker's audio can't be fulfilled with the global gain control. Check the target, numbers and effects before approving a step.

### Synthetic voice comparison

In a [separate test](../tests/voice_samples.py), eSpeak NG read 15 commands with each of three voice and speed settings. All four GPU models processed the same WAV files serially with a 448 ms pause. A match required one correct command and its arguments. No decoded command was executed. This measures those synthetic recordings only. Voice and speaking rate varied together.

| Whisper model | US, 148 wpm | UK variant, 162 wpm | Scotland, 170 wpm | Total |
| --- | --- | --- | --- | --- |
| `base.en` | 13/15 | 11/15 | 5/15 | 29/45 |
| `small.en` | 13/15 | 14/15 | 10/15 | 37/45 |
| `large-v3-turbo` | 15/15 | 14/15 | 9/15 | 38/45 |
| `large-v3` | 14/15 | 13/15 | 10/15 | 37/45 |

Even the best overall model missed a spoken cancellation. **Esc** while focused, the stop square and `paraglide cancel` work independently of transcription. Avoid relying on speech alone for interruptions.

The optional [CUDA voice shortcut](commands.md#gpu-speech) uses `large-v3-turbo`. With the installed shortcut, the local speech and vision models ran together on the laptop GPU. A separate synthetic stream exercised the grid, shortcut review, spoken cancellations of a click and a drag, and refusal of a missing target. No input reached the guest.

### Conversation to an editable diagram

The [whiteboard excerpt](https://www.youtube.com/watch?v=suIHOhNhgao&t=621s) ran at its original speed from 10:21.68 to 10:44.55. The harness supplied the root topic and the same word as a spelling hint, then played the discussion. The local model and grouping rules added the three components, and then the three subparts under Speed. A separate spoken app command produced no app action. The GTK screenshot below was taken after muting.

<img src="images/discussion.png" width="720" alt="The spoken discussion mapped to three main branches and three subparts under Speed">

With `base.en` on the CPU, the two visible updates occurred 18.26 and 20.27 seconds after starting the worker. With GPU speech they occurred after 17.22 and 19.52 seconds. Both used a local GPU for Qwen3-VL. Unlike the decoder measurements, these times include speech playback and worker startup. The implementation uses [Ollama preloading](https://docs.ollama.com/faq#how-can-i-preload-a-model-into-ollama-to-get-faster-response-times) when the user requests a conversation map.

An earlier run missed the second level. The mapper now checks for explicit named lists as well as model-suggested groups. This clip helped develop the rules. Long pauses, unfamiliar topics and inferred connections can still produce incorrect or missing branches.

Excalidraw 0.18.1 loaded each real export in a disconnected WebKit instance. Its API changed a label, saved, reopened and rendered the result to SVG. The test checked all seven original labels, six connectors and their bindings in both directions. A separate GTK run renamed and moved a branch, removed a subtree, undid all three edits and exported a six-label board with owner-only permissions.

### Captured from the running overlay

<img src="images/reply.png" width="640" alt="Initial white reply in the GTK overlay">
<img src="images/colour.png" width="640" alt="The reply after the recorded colour instruction">
<img src="images/bigger.png" width="640" alt="Enlarged red reply from the next turn">

The images show ParaGlide's own transparent GTK surface. The reply images come from paced voice replay. The clock, live diagram, approval and input screenshots in the guide come from the GTK interaction run. The repository contains no video frames or recorded audio.

### Hyprland on the laptop

The [nested display test](../CONTRIBUTING.md#nested-hyprland) used Hyprland 0.57.2 on CachyOS with one 1280 × 800 virtual output, a render device and no physical input devices. At both 100% and 125% scaling, the layer-shell overlay changed colour and size, drew a ticking clock and kept focus on a separate GTK form. The form returned an exact Unicode field edit. Its password field blocked vision. A separate, fresh instance of Meld exposed its Folder control and allowed a window-only capture measuring 1216 × 736 and 960 × 576 logical pixels respectively.

The first run revealed a label under the microphone. The test now checks both the outline over the actual field and the visible label beside the microphone. This is a compositor screenshot of the disposable test form. Its password field contains test characters.

<img src="images/hyprland.png" width="760" alt="A labelled Subject field under the running ParaGlide overlay on an isolated Hyprland desktop">

At 125% scaling, the [rapid directions](https://www.youtube.com/watch?v=suIHOhNhgao&t=486s) also ran through a virtual PipeWire source, the normal recorder, CPU transcription and the installed compositor. All eleven buttons in the GTK form fired in the expected order with `--hands-free`. Muting closed the recording stream. The test used no audio hardware, personal configuration or open desktop windows.

### Application checks

- **Rock, paper, scissors** · The [recorded game](https://www.youtube.com/watch?v=suIHOhNhgao&t=773s) ran from 12:53 to 13:09 in GTK with a manually chosen play area. The first round registered paper against scissors, 0–1. Overlapping hands made the second throw ambiguous. The score stayed at 0–1 until an explicit **Score right** brought it to 0–2. In another run, synthetic speech supplied both signs for the missed round. Whisper decoded the correction, the scoreboard calculated the same 0–2 result and the label identified the manual entry. A separate vision-model trial produced false positives during setup, so the scorer does not use that model. In a separate reel made with public MediaPipe examples, three wins and one draw were exact. A pose swap without a release and an unrelated pointing gesture did not score. A generated video feed tested approval, denial, expiry, stopping and clearing the preview with the camera adapter replaced.
- **Winning photo and drawing** · A [recorded voice request](https://www.youtube.com/watch?v=suIHOhNhgao&t=769s) went through `base.en` with a 512 ms pause. The named side won twice on the hand-only example reel. After one approval, exactly one PNG matched the first winning frame byte for byte. The generated test pattern covered cancellation, expiry, denial and manual scores. For the [drawing request](https://www.youtube.com/watch?v=suIHOhNhgao&t=779s), `base.en` missed a word in the overlapping speech. `large-v3-turbo` on the GPU decoded the request, and the scoreboard showed scissors, then rock after the correction. The three shapes also produced distinct pixels in the GTK screenshot test.

- **Recorder and mute** · The opening clip went through an isolated PipeWire source into the production `pw-record` path. Whisper and GTK reproduced all four actions. Muting closed the recording stream and ended the worker. A fresh device namespace excluded physical audio and input devices.
- **Video** · A four-second generated clip had a sharp transition at two seconds. GTK found the change, previewed a one-second cut, adjusted zoom and saturation, reversed exposure and raised gain. The new MP4 measured 3.000 seconds and +2.00 dB in the test tone. The test decoded the frames and sound, checked cancellation and no-overwrite behaviour, reopened the result and verified the original's SHA-256. No speaker or microphone was used.
- **Visual search** · The local editor searched the entire 29:50 recording. The first result for each of five descriptions was in its expected window. [The speaker wearing sunglasses on stage](https://www.youtube.com/watch?v=suIHOhNhgao&t=750s) appeared at 12:30.016, the clock at 14:45.017, the email draft at 09:39.979, the coloured flowchart at 10:35.034 and the editing timeline at 19:30.036. I inspected those frames. The first scan compared 238 distinct samples in 54.27 seconds. Reusing the in-memory index took 1.36–1.76 seconds per query on this CPU. Next, previous, clear and cancellation all worked. These prompts and the ranking were developed on this recording. General accuracy on unfamiliar footage remains unmeasured.
- **Visible text** · [The private viewer test](https://github.com/vasu-devs/paraglide/actions/runs/49390660786) used Tesseract on X11 pixels to find a heading drawn directly with Cairo. The app received the approved click. Changing only the painted words invalidated a second proposal.
- **Private desktop** · A [headless Ubuntu run](https://github.com/vasu-devs/paraglide/actions/runs/49389536011) used a new Xvfb server inside a Sway viewer. The guest's GTK event log confirmed button presses, double clicks, scrolling, a cancelled drag, ordered arrows and manual takeover. The compositor showed the resulting line. AT-SPI read the Unicode field back independently. A real Mousepad process saved an exact Unicode line to a temporary file. The close prompt was cancelled once, then confirmed. All tracked processes exited.
- **Wayland** · The same run verified a layer-shell surface with the underlying GTK form still focused, changed text colour and size in compositor pixels, and observed the clock's seconds hand move.
- **GTK and AT-SPI** · A separate process exposed recipient, subject, message, private and duplicate fields. The run verified Unicode appends, numeric zoom, a toggle, all four directional buttons, control labels and field read-back. A changed field and a changed recipient invalidated pending reviews.
- **WebKit** · An isolated HTML document without network or submission access received field edits and returned the exact local form values. Cancellation left the receipt unchanged. A changed recipient or a change to just the draft styling blocked a pending approval. The test also checked signatures, emphasis, whole words and paragraph styles. A separate replay delivered the eleven spoken directions to the page's keyboard handler in the expected order.
- **Meld** · The desktop adapter located the Folder control in a separately installed GTK application and matched its returned rectangle.
- **CachyOS helpers and GTK 4** · A private Xvfb and Openbox session used the signed Arch packages installed inside the checkout. With virtual input blocked, it found a painted label, cancelled a click and identified both Meld and GNOME Text Editor. The GTK 4 editor returned eight actionable controls at distinct positions within the verified window. The test file stayed unchanged and all tracked processes exited.
- **Local inference** · The text-only GTK form test passed with the default `qwen3-vl:2b-instruct` on the temporary server and with `qwen2.5:3b-instruct` on a separately managed loopback service. It identified the recipient by meaning and applied one approved subject edit. The test read the result and checked that the other fields were unchanged.
- **Image guidance** · Qwen3-VL proposed targets on a private GTK canvas at 800 × 520 and 1280 × 800. The largest distance from the intended centre in a baseline run at the larger size was 7.1 pixels. For an isolated solid shape, ParaGlide now checks its edges and rechecks the surrounding pixels before applying an action. At both sizes the click, moved click and both drag endpoints matched the circle and square centres exactly. The triangle outline matched its bounds within one pixel. A missing shape and duplicated squares gave no action. These results apply to the test canvas. The harness declined all proposals and blocked input. Separate hosted checks exercise actual input delivery.
- **Real application icons** · On an untouched Meld start screen at 1280 × 800, the local model proposed clicks on the File, Folder and Version Control icons. All three points fell inside the corresponding buttons reported independently over AT-SPI. A request for an absent purple hexagon produced no proposal. The harness declined the clicks, closed the test app and stopped the model service.
- **Voice and vision together** · Each run received seven synthetic English phrases from eSpeak NG with CPU or GPU transcription and a local Qwen3-VL model. The grid command produced a preview at (240, 260) on an 800 × 520 desktop. The shortcut preview showed Ctrl+Shift+S. Two spoken interruptions cancelled the visual click and drag. Requesting an absent purple hexagon produced no gesture. The test blocked all input, muted the speech stream and checked that the model server stopped.
- **Control numbers and pauses** · A GTK test located the Subject field by a spoken number, changed the window title and refused to reuse that number. A 288 ms pause split a synthetic grid instruction at the comma. The default in private control is now 448 ms. In other trials, Whisper sometimes transcribed “show the controls” as “shoulder controls” and “seventy two” as “seventy to”. Check the preview or type the instruction if the transcript is wrong.
- **Vision latency** · Before the edge adjustment, in one six-request run on a laptop RTX 4060 the first proposal took 6.8 seconds, including loading the model. Later requests took 0.4–1.7 seconds. A separate two-core CPU-only run took 139.7 seconds for the first proposal and landed 4.1 pixels from the circle's centre. A previous 80-second timeout cut this workload off. Vision requests now allow up to five minutes of socket inactivity and remain cancellable.
- **Drawing and interruption** · A real GTK window rendered the editable clock, checked revisions, updated a diagram from explicit relationships and exported an owner-only SVG. The run interrupted a watch, rejected late results and exercised both review buttons. The input-region assertion and programmatic Esc checks run without physical input.
- **Packaging** · An isolated home passed install, repeated install, desktop-file validation, a launcher invocation, removal and collision checks. A distinct process forwarded commands over a private D-Bus session and stopped its own instance. Both menu pickers accepted cancellation from a separate invocation and the video picker returned the exact selected path. The optional **ParaGlide Control** shortcut was discovered by its desktop ID. The isolated GTK picker returned both a standalone app and a file-aware editor. The installed shortcut was also exercised with the generated shapes app at 1280 × 800 and input blocked. The previous file-type filter had hidden apps without file arguments.

See [the reproduction commands](../CONTRIBUTING.md) and [the current Linux checks](https://github.com/vasu-devs/paraglide/actions/workflows/linux.yml). The hosted workflow does not have the reference audio, personal settings, cached speech weights or a running model server.

## Not proven

| Part of the demonstration | Current boundary |
| --- | --- |
| Silent input | Personal accuracy, physical camera compatibility and arbitrary silent instructions are unverified. The small silent sample starts with aligned mouth crops. The full-frame tests use ordinary speech and can't establish accuracy for silent mouthing. |
| Always-on computer understanding and fast interruption | No continuous desktop video stream or proprietary model. Live microphone quality, room noise, accents, user-specific shortcuts and full end-to-end latency need separate checks. |
| [Autonomous game play](https://www.youtube.com/watch?v=suIHOhNhgao&t=500s) | Spoken directions were tested against controls and a WebKit keyboard receiver. Autonomous game strategy and compatibility with a particular game are unverified. |
| [Email](https://www.youtube.com/watch?v=suIHOhNhgao&t=530s) | Local forms exercised drafting, formatting and review. No Gmail account, external send, automatic contact selection or delivery was used. Real sites may reject the edits. |
| [Live illustration](https://www.youtube.com/watch?v=suIHOhNhgao&t=614s) | The map extracts short lists and explicit relationships. Other discussions, live collaboration and synchronisation with an open Excalidraw tab are unverified. |
| [Media and camera](https://www.youtube.com/watch?v=suIHOhNhgao&t=705s) | Search ranks a sample of the selected video. Short or absent shots can produce misleading results. Physical camera capture is unverified. The second recorded throw needed a manual correction. Lighting, viewing angle and overlapping hands affect recognition. |
| [Illustrator](https://www.youtube.com/watch?v=suIHOhNhgao&t=835s) and [video editing](https://www.youtube.com/watch?v=suIHOhNhgao&t=1095s) | The clock uses a GTK overlay and SVG export. The single-clip editor uses FFmpeg. Native Adobe project manipulation, speaker isolation, physical speaker playback and multi-track timelines are unverified. |
| Other desktops and model configurations | The tests used a clean, nested Hyprland session. Personal desktop settings, physical multi-monitor alignment, visually complex third-party apps, unrelated websites, other accessibility toolkits and arbitrary local models haven't been verified. |
