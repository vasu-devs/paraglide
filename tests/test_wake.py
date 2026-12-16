"""Wake controls, timeouts and failure boundaries. See wake_live.py for hardware-free audio."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from paraglide import cli, speech, wake, wake_model
from paraglide.intent import wake_control
from paraglide.session import Session, voice_argv


class Options(unittest.TestCase):
    def test_live_controls_do_not_start_a_microphone(self):
        for name in ("talk", "voice-status"):
            args = cli.parse_args([name])
            self.assertFalse(args.listen or args.standby or args.agent)
            for extra in ("--listen", "--standby", "--agent", "--hands-free", "another"):
                with self.subTest(name=name, extra=extra), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    cli.parse_args([name, extra])

    def test_custom_trigger_is_explicit_and_passed_as_one_argument(self):
        for cmd in (["wake"], ["doctor", "--check-wake"], ["control", "--standby"]):
            config = cli.parse_args([*cmd, "--phrase", "Hello Computer"])
            argv = voice_argv(config)
            self.assertEqual(argv[argv.index("--phrase")+1], "Hello Computer")
        for args in (["--phrase", "Hey Kitty"], ["listen", "--phrase", "Hello World"],
                     *(["wake", "--phrase", value] for value in
                       ("", "single", "too many words to remember", "x @wake", "One\nTwo",
                        "Hello  Computer", "say this!", "a "+"b"*31))):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                cli.parse_args(args)

    def test_explicit_only(self):
        for args in ([], ["listen"], ["lips"], ["listen", "--wake", "Glide"]):
            self.assertNotIn("--standby", voice_argv(cli.parse_args(args)))
        for args in (["wake"], ["--standby"], ["control", "--standby", "--", "mousepad"],
                     ["video", "--standby"], ["doctor", "--check-wake"]):
            cfg = cli.parse_args(args)
            self.assertIn("--standby", voice_argv(cfg))
            self.assertTrue(cfg.listen or cfg.check_wake)
            self.assertFalse(cfg.hands_free)
        for args in (["wake", "--hands-free"], ["wake", "--listen"], ["wake", "--wake", "Glide"],
                     ["mute", "--listen"], ["lips", "--standby"], ["read-lips", "clip", "--standby"],
                     ["--check-wake"], ["listen", "--standby"], ["stop", "--standby"]):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                cli.parse_args(args)

    def test_partial_install_cannot_fall_back_to_direct_listening(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "setup-wake"):
                wake_model.load(Path(folder))
        with (patch("sys.argv", ["speech.py", "--standby"]), patch.dict("os.environ"),
              patch.dict("sys.modules", {"onnxruntime": Mock(), "faster_whisper": Mock()}),
              patch.object(wake_model, "load", side_effect=ValueError(wake_model.SETUP)),
              patch.object(speech, "source") as source, patch.object(speech, "emit") as emit):
            self.assertEqual(speech.main(), 1)
            source.assert_not_called()
            emit.assert_called_once_with("error", text=wake_model.SETUP)

    def test_input_check_never_changes_volume(self):
        for line, state in [("Volume: 0.20 [MUTED]\n", True), ("Volume: 0.59\n", False), ("", None)]:
            with patch("shutil.which", return_value="tool"), patch("subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, line)
                self.assertIs(speech.input_muted(), state)
                self.assertEqual(run.call_args.args[0], ["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"])
                run.side_effect = subprocess.TimeoutExpired("wpctl", 1)
                self.assertIsNone(speech.input_muted())


class WakeWords(unittest.TestCase):
    def test_repeated_talk_requires_complete_requests_with_the_right_name(self):
        for text in ("  Hey Glide, stay with me. Hey Glide, stay with me.",
                     "Hey Glide, stay with me Hey Para Glide, please keep listening.",
                     "Hey Glide! Stay with me. Hey Glide! Stay with me. Hey Glide! Stay with me."):
            self.assertTrue(wake.conversation_request(wake.command(text, False)), text)
        for text in ("Hey Glide, type stay with me. Hey Glide, stay with me.",
                     "Hey Glide, stay with me. Hey Glide, save this.",
                     "Hey Glide, stay with me. Hey Clyde, stay with me.",
                     "Hey Glide, stay with me. They glide, stay with me.",
                     "Hey Glide, don't stay with me. Hey Glide, stay with me.",
                     "Hey Glide, stay with me. Hey Glide, stop listening."):
            self.assertFalse(wake.conversation_request(wake.command(text, False)), text)
        self.assertIsNone(wake.command("Tell her Hey Glide, stay with me. Hey Glide, stay with me.", False))
        custom = wake.Wake(None, None, SimpleNamespace(wav="local", realtime=False, pause=160,
                           vocabulary="", phrase="Hello Computer")).prefix
        self.assertTrue(wake.conversation_request("Stay with me. Hello Computer, stay with me.", custom))
        self.assertFalse(wake.conversation_request("Stay with me. Hey Glide, stay with me.", custom))

    def test_consecutive_attempts_only_strip_leading_complete_names(self):
        for text in ("Hey Glide. Hey Glide, stay with me.", "Hey Glide. Hey Glide. Stay with me.",
                     "Hey ParaGlide, Hey Glide, hey, Glide! Stay with me."):
            self.assertEqual(wake_control(wake.command(text, False)), "talk")
        self.assertEqual(wake.command("Hey Glide, hey Glide.", False), "")
        self.assertEqual(wake.command("Hey Glide. Type Hey Glide, stay with me.", False),
                         "Type Hey Glide, stay with me.")
        self.assertIsNone(wake.command("Tell him, Hey Glide. Hey Glide.", False))
        self.assertEqual(wake.command("Hey Glide. Hey Clyde, stay with me.", False),
                         "Hey Clyde, stay with me.")

    def test_whole_prefix(self):
        for text in ("Hey Glide", "Hey, Glide.", "HEYGLIDE!", "Hey Para Glide?", "Hey Paraglide, turn on."):
            self.assertEqual(wake.command(text, False), "")
        for text in ("Hey glider", "Hey, Clyde.", "Glide", "Did he say Hey Glide?", "Yes", "stop", ""):
            self.assertIsNone(wake.command(text, False))
        self.assertEqual(wake.command("Hey, Glide. Write A, then B!", False), "Write A, then B!")
        self.assertEqual(wake.command("Hey Glide, please turn on.", False), "")
        self.assertEqual(wake.command("Hey Glide, turn on the light.", False), "turn on the light.")
        self.assertIsNone(wake.command("Turn on the mic.", False))
        self.assertEqual(wake.command("Turn on the mic.", True), "")
        self.assertEqual(wake.command("Draw a clock.", True), "Draw a clock.")
        self.assertIsNone(wake.command(" ", True))

    def test_controls_cannot_be_extracted_from_messages(self):
        for text in ("Do not mute", "Write read my lips.", "Say go to sleep.",
                     "Please tell her to turn off the mic", "Set subject to stop listening"):
            self.assertFalse(wake_control(text))
        self.assertEqual(wake_control("Please, mute the microphone."), "mute")
        self.assertEqual(wake_control("Stop listening, please."), "mute")
        self.assertEqual(wake_control("Read my lips."), "lips")
        self.assertEqual(wake_control("Go back to sleep."), "standby")

    def test_custom_name_replaces_aliases_and_requires_whole_words(self):
        w = wake.Wake(None, None, SimpleNamespace(wav="local", realtime=False,
                      pause=160, vocabulary="", phrase="Hello Computer"))
        for other in ("Hey Glide.", "Hey ParaGlide.", "Hello computers.",
                      "Say hello computer.", "hello", "computer", "HelloComputer"):
            self.assertIsNone(wake.command(other, False, w.prefix))
        self.assertEqual(wake.command("Hello, computer! Turn on.", False, w.prefix), "")
        self.assertEqual(wake.command("Hello computer, help.", False, w.prefix), "help.")


class WakeScoring(unittest.TestCase):
    def test_count_successful_turns_without_hiding_extra_commands(self):
        if __package__:
            from .wake_eval import challenge_counts
        else:
            from wake_eval import challenge_counts
        exact = challenge_counts("clock", 1, ["clock"])
        delayed = challenge_counts("clock", 2, ["awake", "clock"])
        self.assertEqual((exact["correct"], exact["after_pause"], exact["completed"]), (1, 0, 1))
        self.assertEqual((delayed["correct"], delayed["after_pause"], delayed["completed"]), (0, 1, 1))
        for result in ([], ["awake"], ["clock", "clock"], ["awake", "clock", "other"]):
            self.assertEqual(challenge_counts("clock", 2, result)["completed"], 0)
        self.assertEqual(challenge_counts("awake", 2, ["awake", "awake"])["completed"], 0)
        negative = challenge_counts(None, 2, ["awake", "clock"])
        self.assertEqual((negative["false_clips"], negative["false_activations"]), (1, 2))
        self.assertEqual(challenge_counts(None, 1, [])["false_clips"], 0)

    def test_full_spoken_goals_require_each_turn_in_order(self):
        if __package__:
            from .wake_eval import normalized, goal_events
        else:
            from wake_eval import normalized, goal_events
        events = [{"event": "listening"}, {"event": "conversation"}, {"event": "start"},
                  {"event": "transcript", "text": "Write a one-sentence reply."}]
        target = ["conversation", normalized("write a 1 sentence reply")]
        self.assertEqual(goal_events(events), target)
        self.assertNotEqual(goal_events(events[2:]), target)
        self.assertNotEqual(goal_events(events + [{"event": "awake"}]), target)
        self.assertNotEqual(goal_events(events + [events[-1]]), target)
        self.assertNotEqual(normalized("Don't save it."), normalized("Save it."))


class GateTests(unittest.TestCase):
    """The real VAD boundary logic with a controlled sequence of keyword hits."""

    def setUp(self):
        self.detector = Mock()
        self.ready = False
        self.hit = ""
        self.stamp = .24

        def ready(_):
            previous = self.ready
            self.ready = False
            return previous

        self.detector.is_ready.side_effect = ready
        self.detector.keyword_spotter.get_result.side_effect = lambda _: SimpleNamespace(
            keyword=self.hit, timestamps=[self.stamp])
        self.wake = wake.Wake(self.detector, Mock(), SimpleNamespace(
            wav="test.wav", realtime=False, pause=160, vocabulary=""))
        self.zero = np.zeros(speech.FRAME, dtype="float32")
        self.events = []
        for name in ("speech", "wake"):
            context = patch(f"paraglide.{name}.emit", lambda kind, **data: self.events.append((kind, data)))
            context.start()
            self.addCleanup(context.stop)
        context = patch("paraglide.wake.transcribe")
        self.decode = context.start()
        self.addCleanup(context.stop)

    def send(self, n, p):
        for _ in range(n):
            i = self.wake.last+1
            self.wake.feed(i, self.zero, p, i*speech.FRAME/speech.RATE)

    def speak(self, keyword=""):
        self.hit = keyword
        self.ready = bool(keyword)
        self.send(8, .9)
        self.send(6, .05)

    def cuda_turn(self):
        self.wake.args.conversation = True
        self.wake.args.device = "cuda"
        self.wake.args.pause = 704
        self.wake.standby()
        self.hit, self.ready = "wake", True
        self.send(14, .88)
        self.send(9, .02)

    def test_overlap_waits_for_full_pause_and_reuses_clean_decode(self):
        self.decode.return_value = ("Hey Glide, stay with me.", 400)
        self.cuda_turn()
        self.assertEqual(self.decode.call_count, 1)
        self.send(12, .02)
        self.assertFalse(self.wake.conversation)
        self.assertNotIn("conversation", [k for k, _ in self.events])
        self.send(1, .02)
        self.assertTrue(self.wake.conversation)
        self.assertEqual(self.decode.call_count, 1)

    def test_resumed_speech_invalidates_early_words(self):
        self.decode.side_effect = [("Hey Glide, stay with me.", 300),
                                   ("Hey Glide, don't save it.", 320)]
        self.cuda_turn()
        self.send(9, .48)
        self.send(22, .01)
        self.assertFalse(self.wake.conversation)
        self.assertEqual(self.decode.call_count, 2)
        self.assertEqual([v["text"] for k, v in self.events if k == "transcript"], ["don't save it."])

    def test_uncertain_tail_requires_the_full_utterance(self):
        self.decode.side_effect = [("Hey Glide, stay with me.", 300), ("Hey Guide.", 310)]
        self.cuda_turn()
        self.send(1, .2)  # Below the voice activity threshold but not clear silence.
        self.send(12, .01)
        self.assertFalse(self.wake.conversation)
        self.assertEqual(self.decode.call_count, 2)
        self.assertEqual(self.events[-1][0], "standby")

    def test_cancel_or_gap_during_early_pass_never_authorizes_audio(self):
        self.decode.return_value = ("Hey Glide.", 300)
        for reset in ("gap", "disarm"):
            self.cuda_turn()
            if reset == "gap":
                self.wake.feed(self.wake.last+8, self.zero, .01, 11)
            else:
                self.wake.standby(skip=True)
            self.send(35, .02)
            self.speak()
            self.assertIsNone(self.wake.early)
        self.assertFalse({"awake", "transcript", "conversation"} & {k for k, _ in self.events})

    def test_faint_prefix_gets_one_bounded_retry_and_still_needs_whisper(self):
        self.wake.args.conversation = True
        self.zero[:] = .005
        self.decode.return_value = ("Hey Clyde. Stay with me.", 42)
        with patch.object(self.wake, "detect", side_effect=lambda samples, end: samples.max() > .06):
            self.speak()
        self.assertEqual(self.decode.call_count, 1)
        self.assertAlmostEqual(float(np.max(self.decode.call_args.args[1])), .005)
        self.assertEqual(self.detector.create_stream.call_count, 2)
        self.assertFalse(self.wake.conversation)
        self.assertNotIn("transcript", [k for k, _ in self.events])

    def test_no_gain_retry_for_a_late_or_normal_volume_prefix(self):
        self.wake.args.conversation = True
        self.zero[:] = .005
        self.stamp = .95
        self.speak("wake")
        self.zero[:] = .2
        self.speak()
        self.assertEqual(self.detector.create_stream.call_count, 2)
        self.decode.assert_not_called()

    def test_ordinary_speech_bounded_and_never_decoded(self):
        self.send(1200, .90)
        self.assertLessEqual(len(self.wake.gate.frames), 1)
        self.send(10, .01)
        self.stamp = .84
        self.speak("wake")
        self.assertFalse(self.events)
        self.decode.assert_not_called()

    def test_cold_start_has_preroll_and_truncation_needs_silence(self):
        self.hit = "wake"
        self.ready = True
        self.send(2, .9)
        self.assertEqual(len(self.wake.gate.frames), self.wake.gate.pre.maxlen)
        self.send(800, .9)
        self.assertTrue(self.wake.skip_quiet)
        self.assertIn(("skipped", {}), self.events)
        self.decode.assert_not_called()
        self.send(10, .05)
        self.decode.return_value = ("Hey Glide, draw a clock.", 2)
        self.speak("wake")
        self.assertEqual(self.decode.call_count, 1)

    def test_single_turn_and_original_activation_time(self):
        self.decode.side_effect = [("Hey Glide.", 9), ("Draw a clock.", 10)]
        self.speak("wake")
        self.send(30, .05)
        self.speak()
        self.speak()
        awake, = [data for name, data in self.events if name == "awake"]
        event, = [data for name, data in self.events if name == "transcript"]
        self.assertEqual(event["text"], "Draw a clock.")
        self.assertEqual(event["recorded_at"], awake["recorded_at"])
        self.assertEqual(self.decode.call_count, 2)
        self.assertEqual(self.events[-1][0], "standby")

    def test_conversation_requires_explicit_opt_in_and_expires(self):
        self.decode.return_value = ("Hey Glide, stay with me.", 5)
        self.speak("wake")
        self.assertFalse(self.wake.conversation)
        self.assertEqual(self.events[-1][0], "standby")
        self.wake.args.conversation = True
        self.speak("wake")
        self.assertEqual(self.events[-1][0], "conversation")
        self.send(550, .01)
        self.decode.return_value = ("Draft a thank you note.", 5)
        self.speak()
        first = self.events[-1][1]["recorded_at"]
        self.send(500, .01)
        self.decode.return_value = ("Actually, make it short.", 5)
        self.speak()
        self.assertTrue(self.wake.conversation)
        self.assertGreater(self.events[-1][1]["recorded_at"], first)
        self.send(945, .01)
        self.assertEqual(self.events[-1][0], "standby")
        self.assertFalse(self.wake.conversation)
        self.speak()
        self.assertEqual(self.decode.call_count, 4)

    def test_full_retries_open_one_conversation_and_never_reach_the_agent(self):
        self.wake.args.conversation = True
        self.decode.return_value = ("Hey Glide, stay with me. Hey Glide, stay with me.", 8)
        self.speak("wake")
        self.assertTrue(self.wake.conversation)
        self.assertEqual([event for event, _ in self.events], ["start", "end", "conversation"])

    def test_talk_during_speech_only_announces_listening_after_a_clean_gap(self):
        self.wake.args.conversation = True
        self.wake.standby(skip=True)
        self.wake.manual_talk(0.)
        self.assertEqual(self.events[-1][0], "pause-for-talk")
        self.send(3, .03)
        self.send(14, .9)
        self.send(4, .03)
        self.assertFalse(self.wake.conversation)
        self.decode.assert_not_called()
        self.send(1, .03)
        self.assertEqual(self.events[-1], ("conversation", {"recorded_at": 0.}))
        self.assertAlmostEqual(self.wake.deadline, 22*.032+30)
        self.decode.return_value = ("Can you hear my voice?", 8)
        self.speak()
        self.assertEqual([d["text"] for k, d in self.events if k == "transcript"], ["Can you hear my voice?"])

    def test_deferred_talk_expires_or_disarms_without_accepting_a_late_turn(self):
        self.wake.args.conversation = True
        for reset in ("timeout", "cancel", "gap"):
            self.events.clear()
            self.wake.standby(skip=True)
            self.wake.manual_talk(self.wake.last*.032)
            if reset == "timeout":
                self.send(100, .8)
                self.assertIn(("talk-timeout", {}), self.events)
            elif reset == "cancel":
                self.wake.standby(skip=True)
            else:
                i = self.wake.last+7
                self.wake.feed(i, self.zero, .8, i*.032)
            self.send(8, .03)
            self.speak()
            self.assertIsNone(self.wake.talk_at)
            self.assertNotIn("conversation", [k for k, _ in self.events])
            self.decode.assert_not_called()

    def test_only_rejected_prefixes_can_reset_at_a_short_pause(self):
        self.wake.args.conversation = True
        self.wake.args.pause = 704
        self.wake.standby()
        self.send(85, .85)
        self.assertTrue(self.wake.discard)
        self.send(9, .03)
        self.assertTrue(self.wake.discard)
        self.send(1, .03)
        self.assertFalse(self.wake.discard or self.wake.gate.frames)
        self.decode.assert_not_called()
        self.decode.return_value = ("Hey Glide, stay with me.", 5)
        self.hit, self.ready = "wake", True
        self.send(35, .85)
        self.send(10, .03)
        self.assertTrue(self.wake.active)
        self.assertFalse(self.wake.conversation)
        self.send(12, .03)
        self.assertTrue(self.wake.conversation)
        self.decode.assert_called_once()

    def test_live_misses_report_stage_only_and_never_forward_rejected_words(self):
        self.wake.args.conversation = True
        self.wake.args.wav = None
        with patch("paraglide.wake.input_muted", return_value=False):
            self.speak()
            self.decode.assert_not_called()
            self.decode.return_value = ("Hey Clyde, write a note.", 10)
            self.speak("wake")
        self.assertEqual([e for k, e in self.events if k == "wake-missed"],
                         [{"stage": "keyword"}, {"stage": "verification"}])
        self.assertFalse(any("text" in e for _, e in self.events))
        self.assertFalse(self.wake.conversation or self.wake.deadline)

    def test_sleep_cancel_mute_and_capture_error_end_conversation(self):
        self.wake.args.conversation = True
        for stop in ("Cancel the task.", "Go to sleep.", "Mute the microphone.", "Read my lips.", ""):
            self.decode.return_value = ("Hey Glide, keep listening.", 1)
            self.speak("wake")
            self.assertTrue(self.wake.conversation)
            self.decode.return_value = (stop, 1)
            self.speak()
            self.assertEqual(self.events[-1][0], "standby")
            self.assertFalse(self.wake.conversation)
        self.decode.return_value = ("Hey Glide, stay with me.", 5)
        self.speak("wake")
        self.assertTrue(self.wake.conversation)
        self.wake.feed(self.wake.last+5, self.zero, .1, 1000)
        self.assertFalse(self.wake.conversation)

    def test_second_decode_can_only_mute_after_a_verified_name(self):
        self.wake.args.conversation = True
        self.decode.side_effect = [("Hey Guide, meet the microphone.", 2)]
        self.speak("wake")
        self.assertEqual(self.events[-1][0], "standby")
        self.assertEqual(self.decode.call_count, 1)
        for retry, result in (("Hey Glide, mute the microphone.", "mute the microphone."),
                              ("Hey Glide, turn on.", "meet the microphone."),
                              ("Hey Glide, create a note.", "meet the microphone."),
                              ("Mute the microphone.", "meet the microphone.")):
            self.events.clear()
            self.decode.side_effect = [("Hey Glide, meet the microphone.", 1), (retry, 3)]
            self.speak("wake")
            event, = [value for name, value in self.events if name == "transcript"]
            self.assertEqual((event["text"], event["elapsed_ms"]), (result, 4))
            self.assertEqual(self.events[-1][0], "standby")

    def test_timeout_gap_and_rejected_trigger_never_authorize_the_next_turn(self):
        for reset in ("timeout", "gap", "rejected"):
            self.events.clear()
            self.decode.reset_mock()
            self.decode.return_value = ("Hey Clyde." if reset == "rejected" else "Hey Glide.", 5)
            self.speak("wake")
            if reset == "gap":
                self.wake.feed(self.wake.last+8, self.zero, .1, 11)
            elif reset == "timeout":
                self.send(260, .01)
            self.speak()
            self.assertEqual(self.decode.call_count, 1)
            self.assertFalse(any(e == "transcript" for e, _ in self.events))

    def test_follow_up_turn_on_retains_cancellation_boundary(self):
        self.decode.side_effect = [("Hey Glide.", 7), ("Turn on.", 7), ("Draw a clock.", 7)]
        self.speak("wake")
        self.speak()
        self.speak()
        records = [data["recorded_at"] for _, data in self.events if "recorded_at" in data]
        self.assertEqual(len(records), 3)
        self.assertEqual(len(set(records)), 1)

    def test_capture_gap_discards_a_command_already_in_progress(self):
        self.hit, self.ready = "wake", True
        self.send(8, .9)
        self.wake.feed(self.wake.last+4, self.zero, .92, 10)
        self.speak()
        self.decode.assert_not_called()
        self.assertIn(("skipped", {}), self.events)


class SessionTests(unittest.TestCase):
    def test_continuous_mic_reply_expires_before_the_next_result(self):
        s = Session(cli.parse_args(["listen", "--agent"]), Mock(), Mock())
        self.addCleanup(s.stop, True)
        worker = s.voice = Mock()
        s.voice_event(worker, {"event": "listening"})
        s.submit("Can you hear my voice?", source="speech")
        self.assertIn("without a wake phrase", s.scene.state.text)
        s.voice_event(worker, {"event": "start"})
        self.assertFalse(s.scene.state.text)
        s.voice_event(worker, {"event": "end"})
        s.voice_event(worker, {"event": "unclear"})
        self.assertNotIn("heard you", s.scene.state.text)
        s.submit("Can you hear me?", source="speech")
        s.scene.say("Keep the draft")
        s.voice_event(worker, {"event": "start"})
        self.assertEqual(s.scene.state.text, "Keep the draft")

    def test_pause_cue_does_not_claim_to_listen_or_survive_a_mute(self):
        s = Session(cli.parse_args(["wake", "--agent"]), Mock(), Mock())
        self.addCleanup(s.stop, True)
        worker = s.voice = Mock()
        s.voice_event(worker, {"event": "listening"})
        s.voice_event(worker, {"event": "pause-for-talk"})
        self.assertEqual(s.caption(), "Pause…")
        self.assertIn("Pause briefly", s.mic_status())
        self.assertFalse(s.talk())
        s.voice_event(worker, {"event": "conversation", "recorded_at": 1.})
        self.assertEqual(s.caption(), "Listening")
        s.voice_event(worker, {"event": "standby"})
        s.voice_event(worker, {"event": "pause-for-talk"})
        s.voice_event(worker, {"event": "input-muted"})
        self.assertFalse(s.waiting_for_quiet or s.conversing)
        self.assertEqual(s.caption(), "Mic muted")

    def test_voice_status_reports_short_lived_misses_and_busy_states(self):
        s = Session(cli.parse_args(["wake", "--agent"]), Mock(), Mock())
        self.addCleanup(s.stop, True)
        worker = s.voice = Mock()
        s.voice_event(worker, {"event": "listening"})
        with patch("paraglide.session.time.monotonic", return_value=100) as clock:
            s.voice_event(worker, {"event": "wake-missed", "stage": "keyword"})
            self.assertIn("missed", s.mic_status())
            self.assertEqual(s.caption(), "“Hey Glide”")
            self.assertFalse(s.notice)
            clock.return_value = 121
            self.assertNotIn("missed", s.mic_status())
            s.voice_event(worker, {"event": "wake-missed", "stage": "verification"})
            self.assertIn("wasn't confirmed", s.mic_status())
            s.voice_event(worker, {"event": "start"})
            self.assertIn("Processing speech", s.mic_status())
            s.voice_event(worker, {"event": "standby"})
            self.assertNotIn("wasn't confirmed", s.mic_status())
            s.review = "Private pending request"
            self.assertIn("review", s.mic_status())
            self.assertNotIn("Private", s.mic_status())
            self.assertFalse(s.talk())
            worker.send.assert_not_called()

    def test_talk_only_with_a_ready_agent_and_no_review(self):
        for argv in (["wake"], ["agent", "--listen"], ["wake", "--agent"]):
            s = Session(cli.parse_args(argv), Mock(), Mock())
            self.addCleanup(s.stop, True)
            self.assertFalse(s.talk())
            worker = s.voice = Mock()
            self.assertFalse(s.talk())
            s.listening = True
            for field in ("input_muted", "review", "speaking", "decoding", "worker"):
                old = getattr(s, field)
                setattr(s, field, True)
                self.assertFalse(s.talk())
                setattr(s, field, old)
            worker.send.assert_not_called()
            if argv == ["wake", "--agent"]:
                self.assertTrue(s.talk())
                self.assertFalse(s.conversing)
                worker.send.assert_called_once_with("talk")
                s.voice_event(worker, dict(event="conversation", recorded_at=s._speech_cutoff+.02))
                self.assertTrue(s.conversing)
                s.interrupt()
                self.assertFalse(s.conversing)
            else:
                self.assertFalse(s.talk())

    def test_mic_questions_use_real_state_and_skip_the_task_model(self):
        s = Session(cli.parse_args(["wake", "--agent", "--phrase", "Hello Computer"]), Mock(), Mock())
        self.addCleanup(s.stop, True)
        with patch("paraglide.session.Worker") as task:
            s.submit("Can you hear my voice?")
            self.assertIn("microphone is off", s.scene.state.text)
            worker = s.voice = Mock()
            s.voice_event(worker, {"event": "input-muted"})
            s.submit("Are you listening?")
            self.assertIn("Unmute", s.scene.state.text)
            s.voice_event(worker, {"event": "listening"})
            s.submit("Do I need to say Hey Glide every time?")
            self.assertIn("Hello Computer, stay with me", s.scene.state.text)
            s.voice_event(worker, dict(event="conversation", recorded_at=s._speech_cutoff+.01))
            for question in ("Can you hear my voice?", "Can you listen to me?", "Why aren't you listening?",
                             "Can you hear me now?", "Is my microphone working?", "Can you understand me?"):
                s.submit(question, source="speech")
                self.assertIn("I heard you", s.scene.state.text, question)
                self.assertIn("30 seconds", s.scene.state.text)
            task.assert_not_called()
            s.submit("Write a message asking if you can hear my voice.", source="speech")
            task.assert_called_once()

    def test_change_phrase_restarts_only_the_wake_worker(self):
        session = Session(cli.parse_args(["wake"]), Mock(), Mock())
        old = session.voice = Mock()
        with patch("paraglide.session.Worker") as create:
            self.assertFalse(session.enable_wake("bad\nphrase"))
            self.assertTrue(session.enable_wake("Hello Computer"))
            self.assertTrue(session.enable_wake("Hello Computer"))
            self.assertTrue(session.enable_wake())
            self.assertEqual(session.config.phrase, "Hello Computer")
            old.close.assert_called_once_with(wait=True)
            self.assertEqual(create.call_count, 1)
            self.assertIn("Hello Computer", create.call_args.args[0])
        session.stop(force=True)

    def test_no_late_transcript_after_cancel_or_mute(self):
        session = Session(cli.parse_args(["wake"]), Mock(), Mock())
        worker = session.voice = Mock()
        session.interrupt()
        worker.send.assert_called_once_with("disarm")
        with patch.object(session, "submit") as submit:
            session.voice_event(worker, dict(event="transcript", text="Draw a clock", recorded_at=0))
            session.voice_event(worker, dict(event="transcript", text="Mute."))
            worker.close.assert_called_once_with(wait=True)
            session.voice_event(worker, dict(event="transcript", text="Draw a clock"))
            submit.assert_not_called()
        session.stop(force=True)

    def test_forwarded_wake_cannot_bypass_review_policy(self):
        for options in (["--hands-free"], ["--wake", "Other"]):
            s = Session(cli.parse_args(options), Mock(), Mock())
            live = s.voice = Mock()
            with patch("paraglide.session.Worker") as worker:
                self.assertFalse(s.enable_wake())
                worker.assert_not_called()
                live.close.assert_called_once_with(wait=True)
                self.assertIsNone(s.voice)
            s.stop(force=True)


if __name__ == "__main__":
    unittest.main()
