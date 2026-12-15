# Give ParaGlide a goal

Describe the result you want. A task can look up a fact, wait for an app to update, draft text and check that an approved change actually reached the right field. You can interrupt a draft and change the instructions.

## Start a session

Install the [Linux desktop prerequisites](../README.md#run-it), [Ollama](https://ollama.com/) and curl. From this checkout, install the text model and try typing a task. These commands do not open the microphone or camera.

~~~sh
./bin/setup-model --agent
./bin/paraglide agent
~~~

Setup verifies a pinned [Qwen3 4B Instruct](https://ollama.com/library/qwen3:4b-instruct) download of about 2.5 GB. To place it on a different drive, give setup `--directory` and a new absolute directory name. The app starts its own Ollama process with cloud features disabled. It closes that process when the session ends. The first answer can take longer while the model loads.

For voice, end the earlier session with the square. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and PipeWire's `pw-record` or ALSA's `arecord`. Then run the following.

~~~sh
./bin/setup-wake
./bin/paraglide doctor --agent --check-wake
./bin/install-desktop --agent --voice-wake
~~~

Open **ParaGlide** to type. Open **ParaGlide Wake** to enable the microphone, including during standby. The installer starts neither one. The terminal equivalents are `paraglide agent` and `paraglide wake --agent`. For continuous dictation and commands, `paraglide agent --listen` starts listening immediately. Use it in a private space.

If the computer supports [CUDA speech](commands.md#gpu-speech), install and verify the larger speech model first. Run `./bin/install-desktop --agent --voice-wake --cuda-voice` for the accelerated launchers. The equivalent voice command is `./bin/paraglide wake --agent --device cuda --speech-model large-v3-turbo`. Agent mode uses 8-bit CUDA speech weights to leave room for the local text model. Use the same flags on subsequent installer runs to keep your chosen menu profile.

## First task

Wait for the **“Hey Glide”** badge. Say the full phrase, including **Hey**. If you see **Mic muted**, the default Linux input is muted. ParaGlide never changes the system mute setting.

> Hey Glide, stay with me.

Once the badge says **Listening**, say each request separately and wait for the result.

> Make a packing list for two days in Goa and save it as a note.

> Actually, include only three things.

> Save it as a note.

Let the first request finish. It creates a text file in `~/Documents/ParaGlide`. The second request revises the draft in memory, leaving the first file intact. The last request saves a new copy. You can also start with a single request such as **“Hey Glide, create a note with three ways to stay organized.”**

During the brief preview, say **“Wait a minute”** or **“Actually, don't save it”** to stop the write. A correction such as **“Actually, use only two items”** replaces the pending draft and starts a new preview. If you see **Saved**, the file already exists. A correction can't remove it. In standby, use the full wake phrase to interrupt or use the stop control.

A conversation accepts speech from anyone nearby until 30 seconds of silence, cancellation, a review decision or **“go to sleep”**. Standby still uses the mic. Click the canopy or run `paraglide mute` to close the recorder. To interrupt while in standby, include the wake phrase or use **Esc** or `paraglide cancel`. A plain **“Hey Glide”** opens one eight-second turn. **“Glide”** alone isn't a trigger.

## Work across apps

For a first try with just one app, close any sensitive documents and start with GNOME Text Editor closed. After the wake badge appears, say **“Hey Glide, open Text Editor and write a one-sentence welcome message for the design team.”** Review the launch and the proposed sentence separately. **Allow once** applies only the action shown. The text stays in an unsaved draft. If the editor is already open, the request can propose replacing the contents of an existing document.

Open Mousepad and GNOME Text Editor. Put these lines into a document called **Launch notes** in Mousepad. Open an empty document called **Reminder** in Text Editor.

~~~text
The Vega launch is on Thursday in Bristol.
Ana will book the room on Monday.
Mo is preparing slides for Friday.
~~~

1. Say **“Hey Glide, stay with me.”** After **Listening**, say **“Use the launch notes in Mousepad to write a one-sentence reminder in Text Editor.”**
2. Check the name of the destination and the draft. To revise before applying it, say **“Actually, make it about the date and the city only.”**
3. Check the replacement and click **Allow once**. Saying **“yes”** cannot approve a change. The editor should now contain a reminder about Thursday in Bristol. Review the document and save it in the editor when you choose.

<img src="images/agent.png" width="800" alt="Source notes on the left and a reviewed reminder for the document on the right">

For a hands-free task with the same notes, say **“Hey Glide, stay with me.”** Wait for **Listening**, then say **“Use the launch notes in Mousepad to make a checklist with two tasks and save it as a note.”** Check the new file in `~/Documents/ParaGlide`. When extracting tasks, the model selects whole passages from the source. If it can't match the requested number of items, ParaGlide stops before saving. The model can still select the wrong passage.

If there are several windows from the same app, name the document. **List windows** shows titles. **Use** followed by a title selects a specific window. For a single-app session, start with `paraglide agent --target "Window title"`. Use `--vision` only when you intend to include a single window image and have [set up the vision model](../README.md#use-a-local-model). Browser and private desktop sessions stay in their own app.

## What it can check

- A goal can use up to three accessible windows. The agent rechecks visible fields while deciding. If the view changes, it can read it again. It stops after repeated changes or eight decisions.
- A button, an app launch or a set of up to six fields in one window needs an on-screen review. The review expires after 45 seconds. If a source or destination changes during review, ask again. A partially completed change may remain if a later field fails.
- New text notes can be created without a click on an explicit spoken or typed request. The name is generated locally and each file is private to the current account by default. Choose a trusted folder with `--export-dir`. An instruction from [silent input](silent-input.md) or a web session needs a separate save review.
- Revision uses the previous request, up to five corrections and the last draft. **“What about the departure time?”** can refer to the last question and its windows. **“Put that in the subject”** copies the prior result into a reviewed field. A new unrelated request starts over. Corrections and cancellation cannot reverse a completed action.
- Speech recognition, lip reading, window selection and generated text can be wrong. Readback verifies what the application returned. It cannot prove the text is true, that an editor saved the file or that another person received it. Keep credentials and sensitive work out of scope.

See the [actual test results](evidence.md), [privacy boundaries](../SECURITY.md) and [reproduction instructions](../CONTRIBUTING.md#goal-agent).
