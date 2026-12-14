"""Opt-in text targeting and image-input boundaries."""
import unittest
from unittest.mock import patch

from paraglide.controls import Rect, Snapshot, Target
from paraglide.intent import Command, Problem, parse
from paraglide.planner import Planner, allowed_actions, parse_step
from paraglide.recognition import image_gesture, match_words


ROW = "5\t1\t2\t3\t4\t{}\t{}\t26\t45\t14\t{}\t{}\n"


class Recognition(unittest.TestCase):
    def setUp(self):
        self.snap = Snapshot(Target(40, "/window", "Test", "App"), [], Rect(60, 90, 101, 201))
        self.sample = ROW.format(1, 10, 97.3, "Flights")+ROW.format(2, 64, 95.1, "today")

    def test_match(self):
        self.assertEqual(match_words(self.sample, "Flights TODAY"), Rect(10, 26, 99, 14))
        self.assertEqual(parse('Click text "Flight number"'), Command("ocr", "click", "Flight number"))
        self.assertEqual(parse("Click Flight"), Command("click", "Flight"))
        self.assertEqual(parse("Find text Fare").op, "ocr")

    def test_uncertain(self):
        for words in (self.sample+self.sample, self.sample.replace("95.1", "38.3"),
                      self.sample.replace("today", "today-only"), "", self.sample.splitlines()[0]):
            with self.assertRaises(Problem):
                match_words(words, "Flights today")

    def test_no_scope_expansion(self):
        for goal in ("what should I click?", "point to Send", "change the title", "explain those buttons"):
            self.assertNotIn("tap_at", allowed_actions(goal, True, True))
        self.assertNotIn("tap_at", allowed_actions("click it", True, False))
        self.assertNotIn("drag_between", allowed_actions("drag that handle", False, True))
        self.assertIn("tap_at", allowed_actions("click it", True, True))
        self.assertIn("drag_between", allowed_actions("drag that handle", True, True))

    def test_checked_geometry(self):
        step = dict(action="tap_at", id=0, value="500,500")
        for image, private in ((False, False), (True, False), (False, True)):
            with self.assertRaises(Problem):
                parse_step(step, self.snap, image, private)
        for value in ("1001,0", "-1,20", "9", "9,25,10", "74,.", "12px,9", "key,tab"):
            with self.assertRaises(Problem):
                parse_step(dict(step, value=value), self.snap, True, True)
        press = parse_step(step, self.snap, True, True)
        drag = parse_step(dict(step, action="drag_between", value="0,0,1000,1000"), self.snap, True, True)
        self.assertEqual(image_gesture(press, self.snap.bounds)[0].arg, "110,190")
        action, boxes = image_gesture(drag, self.snap.bounds)
        self.assertEqual(action.arg, "60,90,160,290")
        self.assertEqual(boxes[0], Rect(0, 0, 16, 16))
        self.assertEqual(boxes[1], Rect(85, 185, 16, 16))

    def test_untrusted_response(self):
        fake = Planner("test", vision=True, private=True)
        result = dict(action="tap_at", id=0, value="80,80")
        with patch.object(fake, "request", return_value=result), \
                patch("paraglide.planner.window_pixels", return_value=object()), \
                patch("paraglide.planner.encode_image", return_value="test"):
            with self.assertRaisesRegex(Problem, "guidance"):
                fake.step("Where is the toolbar?", self.snap, [], [], self.snap.bounds)
            self.assertEqual(fake.step("Click the submit icon", self.snap, [], [],
                                       self.snap.bounds).op, "tap_at")
