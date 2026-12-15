# Privacy and safety

Use ParaGlide only in windows and on sites where you have permission to act. A wrong instruction can have a real effect. Check the actual target and contents before authorising a change.

## What may leave this process

| Feature | Data and destination |
| --- | --- |
| Typed commands | The launcher forwards instructions over your session bus. A disposable worker can read accessible windows, labels, values and positions through AT-SPI. |
| Voice | PipeWire or ALSA supplies audio to a local speech worker. Audio stays in memory during ordinary operation. The UI receives transcripts and microphone levels. Voice setup downloads packages and model files. The optional CUDA installer fetches pinned NVIDIA wheels under their own terms. Only the GPU speech worker loads these local libraries. |
| Silent input | The app stops its microphone worker. FFmpeg selects video only from a local file or an approved V4L2 device. A local worker gets raw pixels. Frames, landmarks and guesses are processed in memory. The preview is visible on screen. A submitted draft follows the usual app or planner path. The standalone `read-lips` command prints guesses to stdout. Setup downloads packages and [research models](docs/silent-input.md#models-and-terms). |
| Open-ended requests | When enabled, the planner sends the task, bounded UI data, previous steps and up to three recent turns to an Ollama-compatible service on `127.0.0.1`. Simple location matching uses just names, roles and the question. |
| Vision | With `--vision` and either `--local` or `--model`, a verified active-window image can go to that same service. On Hyprland the rectangular region can show overlapping windows, notifications or the overlay. X11 reads the active window's drawable. |
| Web window | The optional [ephemeral WebKit context](https://webkitgtk.org/reference/webkit2gtk/stable/ctor.WebContext.new_ephemeral.html) is separate from other browser profiles. Sites still contact their own servers and can load third-party resources. They can observe field edits before submission. |
| Private desktop | Xvfb frames go to the viewer in memory. The separate profile is kept on disk, including app settings, documents and any cookies, history or caches the app saves. Typed text goes to the private clipboard. |
| Visible words | In the private viewer only, explicit text-recognition commands send the active app image through a pipe to local Tesseract. They do not require a model or save screenshots. |
| Hand gestures | The optional referee pipes the selected frame area to offline MediaPipe. No face recognition or audio capture is needed. Scores and labels stay in memory. Frames stay in memory unless you separately approve a winning photo. Setup fetches the Python packages and gesture weights. |
| Video | FFmpeg and ffprobe read a chosen local file. Decoded previews are kept in memory. Audible playback sends samples to the local sound system. An approved export uses a temporary file in the chosen directory and publishes the finished MP4 without overwriting another file. |
| Scene search | Setup downloads pinned model files and verifies their SHA-256 digests. An explicit search reads the selected clip through PyAV. A local ONNX worker compares the query to sampled frames. The viewer retains timestamps and numerical image representations in memory for the selected range. Clear matches or close the clip to discard them. |
| Live diagrams | An explicit live diagram uses rules. **Map our conversation** opts in to interpretation with `--local`. Only the topic and up to 2,400 recent characters go to that session's model. The map worker receives no screen pixels, app controls, action history or permission to execute the returned labels. Muting or finishing drops pending work and the app's note buffer. Diagram history and the model's own cache can still hold data until the session ends. |
| Exports | An explicit SVG export records the drawing, including text and annotations. A requested Excalidraw file contains the diagram's labels and connections. Both use new owner-only files. Backup and sync tools may still copy them. |

Direct commands do not require a model. With `--local`, ParaGlide starts a separate Ollama process on a free IPv4 loopback port. It sets `OLLAMA_NO_CLOUD=1` and creates a temporary home containing the selected model manifest and links to its data files. A normal exit stops this process and removes its temporary home. Local processes can connect to the unauthenticated port. Use it on a trusted machine. Setup retrieves model files from the official registry and checks their SHA-256 hashes. The runtime checks manifest structure and file sizes.

With `--model` alone, the server is yours to manage. A loopback address alone doesn't guarantee that a server keeps data local. To disable cloud features on a self-managed Ollama server, start it with `OLLAMA_NO_CLOUD=1 ollama serve`, as described in [Ollama's FAQ](https://docs.ollama.com/faq). Avoid shared or untrusted services, model aliases and remote proxies.

## Control boundaries

- Use a camera or file only with everyone's consent. In silent input, **Start camera** authorises one preview. **Record phrase** begins a separate in-memory sample. The preview expires after 25 seconds and recording stops after at most 16 seconds. Close the panel before changing workspaces. The referee has its own camera approval for up to ten minutes. Neither workflow grants camera permission to the other. Diagnostic checks never open a camera.
- The lip reader is fallible. A single-face check can miss a bystander. An editable reading is never an approval. Inserting it leaves an unsent draft, and app writes from the draft still need approval even with `--hands-free`. Avoid sensitive or high-impact instructions. Other programs can see the preview, clipboard, accessible text or terminal output according to your desktop's permissions.
- Saving a photo needs another approval identifying the player and destination. A successful match within 60 seconds saves both sides of the preview as a new owner-only PNG. An incorrect match can save an unintended frame. Backups or sync software can copy this file. Cancelling can't retract it.
- Voice is opt-in. A wake phrase filters decoded text and does not mute the recorder. Audio from speakers or other people can count as an instruction. Vocabulary hints can bias a transcript and appear in command lines. Keep them short and non-sensitive.
- Direct, typed commands can change an app without review. Spoken changes require review unless you opt into `--hands-free` for low-impact commands. Every model-proposed change, web click, web field edit and app launch requires review. A sensitive-label list is a precaution and cannot recognise every language or consequence.
- Review uses the displayed buttons or focused Ctrl+Enter. An approval applies to one step for at most 45 seconds. The worker checks the target and accessible values again. Changed form inputs can invalidate a button approval. A change invisible to the app's accessibility API can escape detection.
- Labels, screen text, model responses and web pages are untrusted. The planner is restricted to predefined actions, with up to eight steps. It has no arbitrary command, script, file or URL tool. Typed URL and app-launch requests are handled separately. Never approve a change solely because a page or a model tells you to.
- The web adapter runs fixed code in an isolated script world. It restricts navigation to the chosen HTTPS origin, declines permission requests and cancels downloads. Its four arrow events are scoped to the current page. It does not open a remote debugging port.
- The desktop adapter excludes terminal and password roles and filters common sensitive labels. These checks cannot detect every credential or misleading label. Avoid financial, credential, administrative, regulated or confidential workflows. A window's title and surrounding UI can also contain private information.
- The overlay and task worker run as the current user. Other programs with access to your session bus or accessibility service are part of the trust boundary. Do not run ParaGlide as root.
- The application has no persistent activity log. Shell history, a local model server, crash logs, debug mode and third-party apps have independent retention policies. Prefer the overlay over command-line arguments for private text.

## Private input

In `control` mode, input goes through a Unix connection to the Xvfb process started for that session. The viewer checks its peer PID and user ID before each event. It never falls back to the host display. Automated clicks and drags are tied to one approval, the active window, focus, geometry and a small pixel sample at each endpoint. Focus inside a widget, overlays and changes elsewhere can escape those checks. Raw shortcuts, coordinates and text can affect anything reachable from the guest app, including sensitive fields. Review the live view before allowing a step.

The private display separates input. It provides **no filesystem or network sandbox**. The applications are normal processes under your account. They can read files outside the separate profile and interact with other processes. Only use trusted apps with non-sensitive data. Keep the desktop visible during use. No approval is needed for your manual actions in the viewer. The guest clipboard can be read by other clients on that display. Profile directories are retained to preserve user data.

A local vision model can propose one image-relative click or drag only after an explicit request in private mode with `--vision`. The viewer shows the destination or path for review. The program checks the original window, form state and target pixels again before applying input. Image matching can still be wrong. It doesn't establish what a button does.

## Stop and report

Click the square or run `paraglide stop`. In private mode, confirm the additional close prompt only after saving. A crash, a termination signal or a display failure can end the session without that prompt. `paraglide cancel` interrupts the current task and leaves the session open. Cancellation cannot undo completed actions. Check the application before repeating a step after a timeout or ambiguous result.

Report a security concern privately through the repository owner's GitHub contact or private vulnerability reporting if available. Include a minimal reproduction using invented content. Please omit personal screenshots, audio, model prompts, session keys and account data.
