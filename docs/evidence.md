# What was reproduced

The target is the interaction in [the Skydive presentation](https://www.youtube.com/watch?v=suIHOhNhgao&t=455s) and [OpenAI's description](https://openai.com/index/meet-skydive/). ParaGlide uses independent Linux components. The results below concern these specific tasks.

## Proven on a real run

### Goal agent

The [agent checks](../CONTRIBUTING.md#goal-agent) used Qwen3 4B Instruct on this Linux laptop. For the voice run, a private PipeWire recorder received synthetic English speech. The recogniser used Whisper `large-v3-turbo` with 8-bit weights on CUDA. The test activated the GTK review button programmatically. No personal files or accounts were involved.

- **Spoken work across apps.** On a headless Sway desktop, the agent read three lines from Mousepad and wrote a reminder for GNOME Text Editor. Saying “yes” left the destination blank. A spoken revision removed the project name and kept Thursday and Bristol. The actual editor text matched the approved revision. The original notes were unchanged.
- **Hands-free work.** One utterance created a private note with three suggestions. A second task selected the two outstanding assignments from Mousepad and wrote an owner-only checklist. Both sentences, including “on Monday” and “for Friday”, matched the source. The test checked the files on disk. Saying “Actually, don't save it” during a different preview prevented the write.
- **Multiple steps.** A separate GTK application exposed an itinerary only after a button press and a delay. The agent proposed revealing it, waited, read the destination city and proposed writing that city into another GTK app. Both steps needed approval. The test read back the field. A follow-up question used the same window to distinguish departure from arrival. A manual change during another review stopped the edit.
- **Web drafts.** The agent prepared a subject and body in a disconnected WebKit form. A change to the recipient invalidated the proposal. A fresh approved draft matched both fields and remained unsent.
- **Untitled drafts.** One spoken request opened GNOME Text Editor and wrote a welcome message after separate approvals. The editor named the unsaved draft after its opening words. ParaGlide verified the same text field and its full contents. In a separate check, switching to another tab with identical text during review stopped the proposed edit.
- **Silent input.** With a typed prefix and 32 words from the video-only clip described below, the agent drafted a short message. Approval and readback succeeded in another process. The test checked the handoff, without scoring the meaning of the message.

Earlier development runs exposed two failure modes. A generated checklist changed “on Monday” to “by Monday”. The extractor now selects whole source passages. A misheard opening word also caused a correction to be missed. The app can recognise editing instructions after a hesitation, but a review can still contain an earlier or incorrect draft. Read it before accepting.

#### Opening windows from the regular agent

Before the launcher change, **“Open Calculator and Text Editor”** opened Calculator after approval, then waited 20 seconds for a change. The list of windows still contained only Calculator. A separate question about the agent's capabilities elicited general advice about using a terminal.

The [launch check](../CONTRIBUTING.md#goal-agent) started with no windows in a separate Hyprland session at 125% scale. It used generated speech through a virtual PipeWire input and activated the real GTK approval buttons programmatically. The main desktop, personal apps and physical microphone were outside the test.

- **“What can you actually do for me on my computer?”** received a local answer. An unknown second launcher and a declined first launch both left the desktop empty.
- **“Can you open Calculator and a text editor and type hello from London?”** opened both GNOME apps after two reviews. A spoken “yes” left the first review pending. A third approval placed the exact reviewed words in the blank editor. A separate accessibility client checked the document.
- A new Text Editor window received a generated welcome message for the design team. The first document kept its original value and identity. **“Hey Glide, open two new calculator windows”** then produced two additional Calculator windows from standby. The test counted three and checked both drafts again.

<img src="images/launch.png" width="800" alt="Hyprland with Calculator on the left, the unsaved Text Editor draft on the right and the ParaGlide verification message above them">

In a separate offline run with a fresh Brave profile, the agent received the transcripts directly. **“Open up the Brave browser”** and **“Open a new window”** produced two distinct Hyprland window IDs. Brave exposed no controls to this session. **“Open the Brave browser and go to example dot org”** offered the full HTTPS address for review. The browser tab then showed the domain. The test had no network access and could not check page content.

#### Private Brave window

The [browser check](../CONTRIBUTING.md#goal-agent) used a fresh profile, a local page, the Qwen3-VL 2B Instruct model and generated speech through an isolated PipeWire microphone. “Can you see my screen?” reported the private desktop and one editable field. The spoken request “Use the itinerary to fill the destination field with just the city” led to two separate proposals. Saying “yes” left the itinerary hidden. The test activated **Allow once** for the disclosure and again for the paste. A separate accessibility client read **Lisbon** in the field and **Current destination is Lisbon** from the page.

<img src="images/private-browser.png" width="800" alt="ParaGlide verified Lisbon in the private Brave window. The page also displayed the new destination.">

A later request to replace the populated field with Madrid left Lisbon intact. The next field redirected focus when selected. The approved paste stopped before Madrid reached the clipboard.

The browser test had no network or keyring service. In a separate run with a fresh keyring, the browser opened a password dialog. The access check reported protected fields and the agent stopped before proposing an action. These checks say nothing about existing tabs, signed-in sites or arbitrary desktop control.

#### Speech in agent mode

In continuous listening mode (`listen --agent`), a virtual PipeWire microphone played “Can you hear my voice?” followed by “Hey Glide, open Calculator.” Whisper returned “HeyGlide” as one word. Initially the old mic reply remained visible and no launch review appeared. Replaying the same audio after the change produced the Calculator review. A single utterance of “Can you hear me? Open Text Editor.” then produced the editor review. The test activated each GTK approval button and independently verified [both windows on isolated Hyprland](images/continuous.png). This used generated speech and did not test a physical microphone.

In separate CPU and CUDA runs, `paraglide talk` opened a conversation. The agent answered “Can you hear my voice?” locally and drew a clock on the next request without another wake phrase. “Go back to sleep” returned it to standby. The CUDA run also opened a conversation with “Hey Glide, stay with me”. Both runs used synthetic speech through a private PipeWire input with the language model disconnected. Physical microphone sensitivity remains untested by this check.

The GTK **Talk** button opened a conversation in the two-editor test. The button was absent during review. A second wake attempt repeated “Hey Glide, stay with me” twice in one utterance. It opened one conversation and accepted a separate instruction to use the two editors.

On the private microphone, a manual start during background speech showed **Pause…**. Continuous speech for three seconds let the request expire without opening a conversation. When the prior speaker finished sooner, **Listening** appeared after the pause and the agent answered a new mic check. In a separate run, `paraglide voice-status` distinguished a missed initial keyword from a rejected “Hey Guide” without returning any words from the recording.

In a 51-clip CUDA replay using three synthetic voices, rapid repeats of “Hey Glide, stay with me” opened one conversation in all six trials. Previously, five went to the task handler. All 21 negative clips in this small set stayed inactive. A short pause after unrelated speech could still hide the name. After counting to five, two of three attempts worked with a 320 ms gap and all three worked with an 850 ms gap. After a shorter introduction, all three attempts with a 350 ms gap failed.

In nine paced CUDA replays of three short synthetic utterances, the median delay from the final detected speech frame to the wake or transcript event was 705 ms with a 704 ms pause. This excludes model startup and the time to plan, approve or execute a task. It does not measure the response time on a physical microphone.

The [agent replay](../CONTRIBUTING.md#goal-agent) scored the words and listening events before any actions. The tests used the default English wake phrase, a 704 ms pause and `large-v3-turbo` on CUDA. These synthetic samples were available during development. They can't predict accuracy on a personal microphone.

- For 24 Piper VCTK and LibriTTS-R voices, “Hey Glide” alone worked 24 times. The expected response occurred on 300 of 336 short requests. One of 384 negative clips caused an activation on “Hey Clyde”.
- For 21 Ryan, Cori and L2-ARCTIC voices, the expected response occurred on 209 of 294 short requests. Twenty of 336 negative clips activated the assistant. Fifteen said “Hey Clyde” and five said “Hey Clive”.
- Four longer scenarios across the 24 voices matched all expected events and words 70 times in 96 attempts. A single request matched 19 times, a revision 13 times, a checklist 21 times and a cancellation 17 times. An extra turn or a single changed word could fail the entire scenario. The scores held on a second run.

One recording gave “don't say that” in place of “don't save it”. The app treated both as a stop. In other recordings “note” became “node” or “know”, and the intended file was missing. Check the **Saved** notice and the actual file.

### Voice wake

In an isolated Linux session, PipeWire delivered speech through a virtual microphone to the normal `pw-record` process. The worker used the English CPU keyword detector and Whisper `base.en`. The test checked the GTK states, the effect on a separate app and the recording streams in the PipeWire graph.

<img src="images/wake.png" alt="ParaGlide's GTK response and standby indicator after a voice command">

- An ordinary instruction, “Hey guys” and a quoted wake phrase left the drawing unchanged. After one request, after the eight-second window and after a cancellation, an unprefixed “Clear the screen” was ignored.
- In another GTK app, a spoken request proposed an exact edit. Saying “yes” left the input untouched. Clicking **Allow once** applied the proposal and the field read back correctly.
- In a private Mousepad window on headless Sway, “Type hello from London” did nothing in standby. After the wake, the editor received the exact approved words. A new turn transcribed “Press Ctrl-S”. After a second approval, the file on disk matched the reviewed text. Spoken mute left the editor open.
- A muted virtual source prevented recording. Muting the source during capture released the stream. Unmuting resumed it. Both spoken mute commands stopped the worker. Closing the parent's input pipe also ended the worker during both recording and a muted wait.
- “Hey Glide, read my lips” stopped the recorder and opened the silent panel. The test then supplied a [video](https://commons.wikimedia.org/wiki/File:2016-03-12_President_Obama%27s_Weekly_Address.webm) with its audio track removed. The real decoder inserted a 32-word reading into an unsent draft. The other app's field stayed unchanged. Neither microphone nor camera was active during the reading.
- Under nested Hyprland the regular launcher opened with no recording stream or login entry. **ParaGlide Wake** started standby. “Hey Glide, turn on” showed **Listening**. The following command drew a clock, verified in compositor pixels and a new SVG. A second shortcut used “Hello Computer”, ignored the old trigger and accepted a one-breath request. The test also changed the name in a running session. The systemd XDG generator recognised an optional login entry in a temporary home.

For a human-speech check, the virtual mic played a recording of “Smart Mirror” followed by [the first four requests in the presentation](https://www.youtube.com/watch?v=suIHOhNhgao&t=456s). ParaGlide answered the first and ignored the rest. The name in the question was misheard, but the question was understood. Starting the excerpt earlier let introductory speech consume the turn. The test therefore starts in the pause at 456.5 seconds. Anyone speaking during this window can use the turn.

**Default wake phrases.** On 21 synthetic voices, the CPU setup activated on 241 of 294 intended requests. It gave the expected response on **206 of 294**. That includes 187 single responses and 19 commands after a separate listening cue. A response had to match the requested command, including the target and text for a field edit. The scorer classified the results without executing them.

Of 336 negative clips, **nine triggered the assistant**. Six used “Hey Clyde”, two used “Hey guide” and one used “Hey Clive”. Those files produced 13 listening cues or transcripts in total. The test deliberately includes sound-alikes. In a separate development sample one spoken “stop listening” was heard as “start listening”. To be certain the recorder has stopped, click the canopy or use `paraglide mute` and check that the mic badge disappears.

The 21 voices came from Piper's Ryan, Cori and L2-ARCTIC models. The words were known during development. We used this set to compare models and check speech prompts. More hints helped some voices and hurt others. With the same detector and prompts, the larger `large-v3-turbo` on CUDA gave 201 expected responses and activated on 17 negative clips. The default remains `base.en` on CPU. See [the test procedure](../CONTRIBUTING.md#voice-wake) for the separate VCTK, LibriTTS-R and audiobook checks.

**Human wake phrases.** In a separate file test using `base.en` on CUDA, each positive clip had to open exactly one listening window with no command. The negative clips contained other keywords or ordinary speech. A negative file counts once if it triggers any listening window or transcript.

| Selected name | Exactly one wake | Unintended wakes in other files |
| --- | ---: | ---: |
| Smart Mirror | 364 / 369 | 0 / 1,595 |
| View Glass | 390 / 399 | 0 / 1,565 |
| Hey Chatterbox | 50 / 56 | 0 / 50 |
| Hey Computer | 9 / 10 | 0 / 96 |

The first two names use the [Picovoice benchmark](https://github.com/Picovoice/wake-word-benchmark/tree/84919190fb1891bf0936dcb577d9268e467f876f/audio). “Smart Mirror” was used to tune detection. The initial detector accepted 328 of 369 clips. Keeping more candidate token sequences for longer names raised the count to 364. Both versions rejected all 1,595 other recordings. The other two names use a small [OpenVoiceOS community sample](https://github.com/OpenVoiceOS/ovos-ww-community-dataset/tree/914a79326fbee6bbadbb67cd177a0634c625d6da). These are custom names. The same recordings recur as negatives in different rows. The results don't estimate false wakes per hour.

See [how to repeat the checks](../CONTRIBUTING.md#voice-wake). The source distribution includes test scripts and GTK images, without recordings or weights.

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
| Goal agent | No guarantee of correct reasoning, factual accuracy, successful completion in arbitrary software or recovery from partial edits. The agent uses selected windows, checks up to eight decisions and asks for approval before acting in an app. It can create a new local text note on an explicit request. |
| Voice wake | No test on a personal physical microphone, the user's voice, a live sign-in, far-field conversation or sustained room noise. A custom-name score can't predict recognition of “Hey Glide”. Anyone or any recording can trigger it. |
| Silent input | Personal accuracy, physical camera compatibility and arbitrary silent instructions are unverified. The small silent sample starts with aligned mouth crops. The full-frame tests use ordinary speech and can't establish accuracy for silent mouthing. |
| Always-on computer understanding and fast interruption | No continuous desktop video stream or proprietary model. Live microphone quality, room noise, accents, user-specific shortcuts and full end-to-end latency need separate checks. |
| [Autonomous game play](https://www.youtube.com/watch?v=suIHOhNhgao&t=500s) | Spoken directions were tested against controls and a WebKit keyboard receiver. Autonomous game strategy and compatibility with a particular game are unverified. |
| [Email](https://www.youtube.com/watch?v=suIHOhNhgao&t=530s) | Local forms exercised drafting, formatting and review. No Gmail account, external send, automatic contact selection or delivery was used. Real sites may reject the edits. |
| [Live illustration](https://www.youtube.com/watch?v=suIHOhNhgao&t=614s) | The map extracts short lists and explicit relationships. Other discussions, live collaboration and synchronisation with an open Excalidraw tab are unverified. |
| [Media and camera](https://www.youtube.com/watch?v=suIHOhNhgao&t=705s) | Search ranks a sample of the selected video. Short or absent shots can produce misleading results. Physical camera capture is unverified. The second recorded throw needed a manual correction. Lighting, viewing angle and overlapping hands affect recognition. |
| [Illustrator](https://www.youtube.com/watch?v=suIHOhNhgao&t=835s) and [video editing](https://www.youtube.com/watch?v=suIHOhNhgao&t=1095s) | The clock uses a GTK overlay and SVG export. The single-clip editor uses FFmpeg. Native Adobe project manipulation, speaker isolation, physical speaker playback and multi-track timelines are unverified. |
| Other desktops and model configurations | The tests used a clean, nested Hyprland session. Personal desktop settings, physical multi-monitor alignment, visually complex third-party apps, unrelated websites, other accessibility toolkits and arbitrary local models haven't been verified. |
