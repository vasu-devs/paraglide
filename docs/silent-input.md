# Read lips

ParaGlide can turn a short, silently mouthed English phrase into an editable instruction. The reader sees video only. It works offline after setup. It doesn't need a microphone, Whisper, an account or a model server.

**Read the draft before you use it.** A mouth shape can fit several sounds. The model can guess a fluent sentence you never intended. On [nine distinct silent examples](#measured-errors), its first reading matched three phrases exactly. For names, money, addresses and critical instructions, type the exact words.

## Set up once

Use the [Linux checkout](../README.md#run-it) and run the following as your regular user. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), curl and FFmpeg including ffprobe first. Check the [model terms](#models-and-terms) before running setup. The optional weights are for **non-commercial research**.

~~~sh
./bin/setup-lips
./bin/paraglide doctor --check-lips
./bin/paraglide lips
~~~

The installer downloads about 715 MB of model data plus Python packages. Allow 3 GB of free space during setup. It builds an isolated Python 3.12 environment under `.paraglide/lips`. To store it elsewhere, use `./bin/setup-lips --directory "$HOME/.local/share/paraglide-lips"` on the first run. Keep that directory in place. Repeating setup checks existing files and leaves an unrecognised directory untouched.

The check runs the detector and speech models on blank pixels. Neither setup nor the check opens a camera. Development runs used x86-64 Linux and CPU inference. The desktop uses GTK 3. A video file can also be read without a graphical session.

## Give a silent instruction

Open **Read lips** from the app launcher, click the mouth next to the microphone, or press **Ctrl+L** in the command field. This stops ParaGlide's voice input. It stays off when you leave.

<img src="images/silent.png" width="490" alt="Read lips with the camera and microphone off">

1. Choose **Open clip** or **Start camera**. If several camera devices appear, click the device name to cycle through them. To preselect a camera for a new session, use `./bin/paraglide lips --camera /dev/video2`. You still have to start it.
2. For a camera, face the light, keep your whole mouth in view and wait for **Face in view**. Choose **Record phrase**, mouth a short phrase at a natural pace and press **Finish**. The preview is mirrored. It expires after 25 seconds. A phrase can last up to 16 seconds. The camera closes before text decoding. You can see the amount of video scanned and how long decoding has taken. Cancel at any time.
3. Edit the first reading, choose an alternative or try again. **Insert draft** adds the words at the cursor or replaces the selected text. You can type part of the command first. **Esc** discards the current reading.
4. Check the complete instruction and press **Enter**. The ordinary command parser or configured planner takes over. A proposed change to an app still needs separate approval, including in `--hands-free` mode.

<img src="images/silent-review.png" width="490" alt="Edit an example reading or choose a different interpretation">
<img src="images/silent-insert.png" width="490" alt="The edited phrase in the command field before submission">

These are native GTK screenshots with a scripted example for the review and insert steps. The recognition measurements below use the actual models.

### Read a local file

~~~sh
./bin/paraglide read-lips ./phrase.mp4
./bin/paraglide read-lips ./phrase.mp4 --json
~~~

The first command prints one reading. The second returns a JSON object with a `readings` array of up to three distinct guesses, in preference order. Both exit with a nonzero status on failure. Neither command submits text. Treat the output as untrusted and keep it out of shell commands.

Use one continuous shot of one consenting speaker, about half a second to 16 seconds long, at 15 fps or higher. Aim for a stable 25–30 fps. Use a local file such as MP4 or WebM. URLs, input devices and playlists are unsuitable. FFmpeg selects the first video stream excluding attached pictures. The recogniser never receives the sound, subtitles, filename or captions.

### If a turn fails

- **No camera frames** · Close other programs using the camera and try another capture device. Some Linux video nodes expose metadata only. The [V4L2 input](https://ffmpeg.org/ffmpeg-devices.html#video4linux2_002c-v4l2) requests 25 fps. Use a short file if the device can't supply a usable stream.
- **No clear reading** · Use a steady, front-facing shot. Move closer, avoid backlighting and leave a little room before and after the words. A second face, lost tracking or too little movement can stop a turn. These checks can miss people or accept non-speech movement.
- **Missing files** · Run `./bin/paraglide doctor --check-lips`. If a download was interrupted, check available space and HTTPS access, including byte-range support. The installer verifies checksums and doesn't replace an unknown directory.

## Privacy

Use only your own recordings or material you have permission to process. Get consent from everyone visible. Camera approval covers one preview and phrase. The preview is visible on your screen. Cancel before sharing the screen or leaving the desk. There is no background listening or continuous camera mode for lip reading.

The worker receives raw pixels through a pipe. It holds frames, landmarks and mouth crops in memory and doesn't write a recording or training set. Model telemetry is disabled. During a reading, a private temporary folder holds library caches. Text you insert becomes part of your instruction. Text you submit follows the usual [app and planner rules](../SECURITY.md). Your desktop may remember files you open, and a terminal can retain printed readings.

## Measured errors

Word error rate is the number of substituted, missing and extra words divided by the number of reference words. Lower is better. A rejected reading counts every reference word as missing. Exact means all words match in order after normalising case and punctuation. These are development measurements. The samples are small, and some helped choose decoder settings. They don't establish a personal accuracy rate.

### Silently mouthed English

The [opt-in heard pairs](https://huggingface.co/datasets/eschmechel/heard-lipread-pairs/tree/765c9c4a8831c32a9e0f099a587bd2705f616cc4/pairs) supply confirmed text and aligned 96 × 96 grayscale mouth frames. The test uses the central 88 × 88 pixels. This measures visual recognition after alignment. It doesn't test a camera or face detection.

| How identical frames are handled | Phrases | Exact first readings | Edits / words | Word error rate |
| --- | ---: | ---: | ---: | ---: |
| First file by name per unique sequence | 9 | 3 | 12 / 54 | 22.22% |
| Exclude all sequences that repeat | 7 | 3 | 8 / 33 | 24.24% |
| Count all supplied labels | 12 | 3 | 26 / 78 | 33.33% |

Two groups have identical pixels paired with different confirmed text. The three rows are different ways of counting the **same** material. No readings were rejected. The alternatives didn't add any fully correct phrases. Choosing the closest of three with the reference in hand would still leave seven errors across the 54 words. ParaGlide doesn't know the reference.

For each phrase the encoder processes the mouth images twice, once as captured and once mirrored. The reader averages frame probabilities and visual features before decoding the words. On these nine examples, this reduced word errors from 15 to 12 and raised the number of exact readings from two to three. Counting all 12 labels instead increased errors from 25 to 26.

The second view costs time. With one thread for the language and attention layers, nine phrases took 42 seconds in total, up from 30 seconds for a single view. With two threads, the two-view reader took 37 seconds. The same models stayed loaded across all nine phrases in each run.

### Similar-looking single words

On [Confusable-100 by diddmstjr](https://huggingface.co/datasets/diddmstjr/confusable-100-lipreading/tree/3bdd77e08d8ef3b2607464484a5a3b1884c38b5f), the first reading matched **20 of 100** isolated English words. A correct word appeared in the top three on 32 clips. The reader rejected four clips. The other errors included extra words, so the word error rate was 86% even though the first reading was right 20% of the time.

This is a separate stress test. One speaker recorded words that look unusually similar on the lips. The test used every video as supplied, with face detection, without a vocabulary list or tuning to these words. It measures ambiguity in isolated words. It doesn't establish an accuracy rate for everyday commands or for mouthing in silence. The [dataset card](https://huggingface.co/datasets/diddmstjr/confusable-100-lipreading) describes the recordings and their [CC BY-NC-SA 4.0 terms](https://creativecommons.org/licenses/by-nc-sa/4.0/). No recording, sensor data or derived video is included here.

### Ordinary speech with audio removed

The following [Wikimedia Commons](https://commons.wikimedia.org/) recordings include full faces. Each video was stripped of its audio track before inference. People move their mouths differently when speaking aloud. Keep these results separate from the silent examples.

| Weekly address and speaker | Phrases | Rejected | Exact first readings | Edits / words | Word error rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| [2016-03-12](https://commons.wikimedia.org/wiki/File:2016-03-12_President_Obama%27s_Weekly_Address.webm) · Barack Obama | 25 | 1 | 4 | 67 / 462 | 14.50% |
| [2017-01-07](https://commons.wikimedia.org/wiki/File:2017-01-07_President_Obama%27s_Weekly_Address.webm) · Barack Obama | 26 | 0 | 1 | 125 / 435 | 28.74% |
| [2014-05-10](https://commons.wikimedia.org/wiki/File:2014-05-10_President_Obama%27s_Weekly_Address.webm) · Michelle Obama | 31 | 0 | 2 | 80 / 698 | 11.46% |
| [2016-11-19](https://commons.wikimedia.org/wiki/File:2016-11-19_President_Obama%27s_Weekly_Address.webm) · Joe Biden | 60 | 0 | 12 | 169 / 834 | 20.26% |
| **All four recordings** | 142 | 1 | 19 | 441 / 2,429 | 18.16% |

The first two recordings helped select decoder settings. The last two are different speakers. Each run kept the models loaded across phrases. With one thread for the attention and language layers, processing the four recordings took about 25 minutes on a laptop CPU for 15.4 minutes of speech. The app now uses two threads for those layers. A standalone file also takes time to start a worker and verify the models. This reader returns text after a phrase ends.

The single-view comparison took about 21 minutes and had 431 errors (17.74%) and 18 exact readings. Combining the two views improved the small set of silently mouthed phrases, but it added ten word errors on these longer recordings of ordinary speech.

For the same inputs, use the 360p MPEG-4 derivative and the raw English SRT track from each file page above. The [SHA-256 manifest](../tests/visual_speech.sha256) identifies the exact downloads under date-based filenames. The tests used FFmpeg 9.1 to select the video track.

For one selected test, the source interval ran from 51.551 to 61.461 seconds in the March recording. The first reading needed one word edit out of 32. The second matched all 32 words. Reading the standalone file took 22 seconds on the test laptop. Adding a 440 Hz tone or unrelated synthesised speech with a command in the subtitles and title produced exactly the same three readings. In the same offline test, a black video carrying speech and text commands returned no reading.

## Models and terms

ParaGlide's [MIT license](../LICENSE) covers its own code. The optional model files and evaluation material aren't distributed with the project. Review their respective terms before use. The [visual model card](https://huggingface.co/eschmechel/auto-avsr-lrs3-vsr-int8-onnx#licence-and-attribution) restricts the pretrained visual weights to non-commercial research. The install should be treated accordingly. The mirrors don't grant separate commercial rights.

- [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) locates a face. The reader uses twelve landmarks. Its eight reference positions are rounded to 0.01 pixels from `20words_mean_face.npy` in the [Auto-AVSR alignment templates](https://github.com/mpc001/auto_avsr/tree/main/preparation/detectors/mediapipe). The [upstream project](https://github.com/mpc001/auto_avsr/blob/main/LICENSE) uses the [Apache License 2.0](licenses/Apache-2.0.txt).
- Ma et al., [Auto-AVSR, ICASSP 2023](https://arxiv.org/abs/2303.14307), provide the model architecture. The [quantised encoder and vocabulary](https://huggingface.co/eschmechel/auto-avsr-lrs3-vsr-int8-onnx/tree/9359b251b8d9b8e2d63bada99013bb92eee3b087) supply frame scores. Setup exposes the encoder's final features as a second ONNX output.
- The [visual checkpoint](https://huggingface.co/Amanvir/LRS3_V_WER19.1/tree/c0b413f56b164565865a63f00774ee55a9738cc5) supplies six visual attention layers. The [English language checkpoint](https://huggingface.co/Amanvir/lm_en_subword/tree/f4e39b6d0904b2a900c53a2fff0377796c797bdc) supplies a local Transformer. A beam search keeps ten candidates at each step and combines visual attention, frame alignment scores and English context. The language model can prefer plausible words over what you meant.

[Model pins](../paraglide/lip_model.py) include byte lengths and SHA-256 checksums. [Setup](../bin/setup-lips) downloads just the required suffix of the visual checkpoint. It verifies the input archives and packed tensors, reads fixed numeric storage entries without executing pickle code and rejects unexpected data. The worker checks all five model files again at startup. The optional runtime uses [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md), NumPy and OpenCV.

## Repeat the checks

Run from the repository root after setup. Use a short, clear clip that returns alternatives for the review test. The headless GTK test needs the [integration packages](../CONTRIBUTING.md#local-checks).

~~~sh
./bin/paraglide doctor --check-lips
./bin/paraglide read-lips ./phrase.mp4 --json
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/lips.py --clip ./phrase.mp4
~~~

### Check your own instructions

Use the [offline scorer](../tests/visual_speech.py) to see how the reader handles words you use. Put a few short videos you have permission to process in a private folder outside the repository. Include a matching UTF-8 text file for each one. For example, `01.mp4` and `01.txt` might contain the video and the words you intended. Use a different filename for every take. The scorer accepts MP4, MOV, MKV and WebM. It reads existing files and never starts a camera or submits an instruction.

~~~sh
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
.paraglide/lips/.venv/bin/python -I tests/visual_speech.py --clips "$HOME/my-samples"
~~~

Only aggregate counts are printed. `exact` counts first readings that matched every word. `in_three` counts phrases matched by any of the three suggestions. `rejected` counts clips that returned no words. The scorer doesn't save readings. You keep control of the original files.

### Reproduce the published samples

For Confusable-100, use the [pinned revision](https://huggingface.co/datasets/diddmstjr/confusable-100-lipreading/tree/3bdd77e08d8ef3b2607464484a5a3b1884c38b5f) and the `--clips` command above. For each `NNN_word/video.mp4`, name the video `NNN.mp4` and put the part after the underscore in `NNN.txt`. The reader only receives the pixels. The scorer opens the reference after decoding. No EMG files are needed.

For aligned pairs, put each `.npz` with its matching `.txt` in one directory. Each array named `crops` must contain uint8 frames at 25 fps in time × 96 × 96 order.

~~~sh
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
.paraglide/lips/.venv/bin/python -I tests/visual_speech.py --pairs ./pairs
~~~

To check the handoff from a known silent sample into another app, use the following command with the indicated pair from the pinned dataset. This test skips the camera and detector. It runs the installed reader on the supplied mouth pixels, compares the first result with the reference only after decoding, then submits a reviewed field change to a disposable GTK form and reads it back. It deliberately uses a selected, correctly recognised example.

~~~sh
/usr/bin/python3 tests/headless.py /usr/bin/python3 tests/lips.py --aligned ./pairs/20261004T191813-c57617d0.npz
~~~

For a full single-speaker video with numbered English SRT cues, use the following commands. Use a new output filename. If the source is already silent, pass it directly.

~~~sh
ffmpeg -nostdin -n -i ./example.mov -an -map 0:V:0 -c:v copy -map_metadata -1 -sn -dn ./silent.mp4
.paraglide/lips/.venv/bin/python -I tests/visual_speech.py --video ./silent.mp4 --srt ./example.srt
~~~

The SRT file defines time boundaries and references for scoring. The reader receives only pixels from each interval. The scorer joins adjacent cues until a sentence ends, a group reaches nine seconds or extending it would reach 14.8 seconds. It drops introductory speaker labels for the two presidential titles in the test recordings, ignores case and punctuation, keeps contractions and doesn't expand numbers. No clip or model is downloaded by the tests.
