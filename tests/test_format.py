"""Contract for formatting. No browser or model required."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from paraglide.cli import parse_args
from paraglide.controls import (Control, Snapshot, Target, needs_review, review_text,
                                validate_action)
from paraglide.intent import Command, Problem, parse, sequence, spoken
from paraglide.planner import parse_step
from paraglide.session import Session


class Formatting(unittest.TestCase):
    def setUp(self):
        self.item = Control(1, "entry", "Message body", "entry", ("format", "append"),
                            value="An orbit and another Orbit.")
        self.snap = Snapshot(Target(1, "id", "Web app", "Draft"), [self.item])

    def test_phrase(self):
        command = Command("format", "Body", "Orbit", "underline")
        self.assertEqual(sequence('Underline every instance of "Orbit" in the email'), [command])
        self.assertEqual(spoken("And then can you underline every instance of Orbit in the email?"), [command])
        self.assertEqual(parse('Bold "a+b" in Subject'), Command("format", "Subject", "a+b", "bold"))
        self.assertEqual(parse("Italicize Gemini in Message"), Command("format", "Message", "Gemini", "italic"))
        self.assertEqual(self.snap.resolve(command), self.item)
        self.assertTrue(needs_review(command, self.item, "speech", True))
        self.assertIn("Orbit", review_text(command, self.item, "Draft"))
        self.assertIn("Underline", review_text(command, self.item, "Draft"))

    def test_family(self):
        for phrase, action in (
            ("Make each paragraph its own font", "fonts"),
            ("Give each paragraph a different size", "sizes"),
            ("Make every paragraph a different font and size", "fonts-sizes"),
            ("Give every paragraph its own font. And a different size? Have fun with it!", "fonts-sizes"),
            ("Use large Comic Sans in the email", "large-comic"),
            ("Could we try some fonts? Let's see monospace in Body. Big monospace.", "large-mono"),
            ("Use monospace in Message", "mono"),
        ):
            cmd = parse(phrase)
            self.assertEqual((cmd.op, cmd.arg), ("format", action))
            self.assertEqual(validate_action(cmd, self.item), cmd)
            self.assertTrue(needs_review(cmd, self.item, "text"))
            self.assertEqual(self.snap.resolve(cmd), self.item)
        self.assertEqual(parse("Sign it, Jo and Sam."), Command("append", "Body", "\n\nJo and Sam"))

    def test_bad_format(self):
        for op, text in (("font: red", ""), ("underline", ""), ("bold", "x"*121),
                         ("italic", "a\nb"), ("mono", "junk")):
            with self.assertRaises(Problem):
                validate_action(Command("format", "Body", text, op), self.item)
        with self.assertRaises(Problem):
            parse_step(dict(id=1, action="format", value="strong"), self.snap)
        self.assertNotEqual(self.item.fingerprint, replace(self.item, revision="2").fingerprint)
        with self.assertRaises(Problem):
            self.snap.recheck(replace(self.item, revision="2"))
        self.assertEqual(parse('Type "Underline Orbit in Message"').op, "append")
        self.assertNotEqual(parse("Use Georgia url(example.org) in Body").op, "format")

    def test_overlap_is_bound_to_one_new_review_in_the_same_field(self):
        for text, start, end, expected in (
                ("Make each paragraph its own font", 9, 12, True),
                ("Make each paragraph its own font", 9, 9.5, False),
                ("Make each paragraph its own font", 4, 11, False),
                ("Make each paragraph its own font in Subject", 9, 12, False),
                ("Underline Orbit in Body then Click Send", 9, 12, False),
                ("Send it", 9, 12, False),
                ("Type a new message", 9, 12, False)):
            s = Session(parse_args([]), lambda: None, lambda: None)
            s.web = object()
            s._speech_cutoff = 10.
            s._format_followup = (10., "Body", "origin-key")
            s.voice = object()
            with patch("paraglide.session.time.monotonic", return_value=13), patch.object(s, "submit") as submit:
                data = dict(event="transcript", text=text, recorded_at=start, recorded_until=end)
                s.voice_event(s.voice, data)
                s.voice_event(s.voice, data)
                self.assertEqual(submit.call_count, int(expected), text)
                if expected:
                    self.assertEqual(submit.call_args.kwargs["expected_field"], "origin-key")
