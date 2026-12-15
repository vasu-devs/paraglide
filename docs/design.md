# ParaGlide on Linux

The reference is [the Skydive demonstration](https://www.youtube.com/watch?v=suIHOhNhgao&t=455s).
Keep the active app as the canvas. A compact canopy, a short status and a separate
reply sit at the top centre. The only extra controls in the resting state are
ways to start speaking, lip reading or typing. A sidebar or persistent chat history
would cover the work the user is trying to see.

```
                 folded canopy
               [ Listening  ■ ]
            ( Yes, I can hear you. )

       label ──────╮
                   ◯  control in the app
```

Use Inter for dialogue and controls, with the desktop sans as the fallback,
and tabular numerals for clock or measurement labels. Use frost #C5E6EB,
paper #EEF5F6, ink #10242B, ocean #087FBB, sky #4FCFEC and rose #FF777A.
The canopy is a hand-drawn parafoil with three fabric cells, no borrowed logo.
Its response to audio is the only ambient motion. Button and focus feedback
is instant. Keep the close target in a fixed position as status text changes.
Use the real desktop underneath, never a screenshot as a substitute for it.

The hit region covers only the controls. The rest of the display, including
instruction marks and callouts, belongs to the underlying app. Use native
keyboard entry on demand. Do not synthesize physical pointer movement.
On an uncomposited display, keep a small opaque fallback window.

In standby the canopy carries a microphone badge. The label shows the wake
name, **Listening** for a turn, or **Mic muted** while waiting for Linux.
Custom names appear in a temporary prompt and the accessible microphone
label. A crossed mic distinguishes system mute. Stopping the worker removes
the badge. The overlay keeps its existing position and input region.

The outlined mouth beside the mic opens a temporary silent input panel.
Keep the preview, recording indicator and editable alternatives in the existing
surface. The camera and mic states must be legible without relying on colour.
Only show the mirrored preview during an approved camera turn. Returning to the
bar inserts text at the current selection and leaves submission to the user.
