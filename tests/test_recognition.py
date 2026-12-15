"""Opt-in text targeting and image-input boundaries."""
from io import BytesIO
import unittest
from unittest.mock import patch

from paraglide.controls import Rect, Snapshot, Target
from paraglide.intent import Command, Problem, parse
from paraglide.planner import Planner, allowed_actions, checked_box, parse_step, visual_targets, window_pixels
from paraglide.recognition import check_pixels, image_gesture, match_words, solid_target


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

    def test_mismatched_capture_size(self):
        from PIL import Image
        wm = {"pid": 40, "title": "App", "at": [60, 90], "size": [101, 201]}
        buf = BytesIO()
        Image.new("RGB", (202, 402)).save(buf, format="PNG")
        with patch.dict("os.environ", WAYLAND_DISPLAY="test-only"), \
                patch("paraglide.desktop.hypr_window", return_value=wm), \
                patch("paraglide.planner.subprocess.check_output", return_value=buf.getvalue()), \
                self.assertRaisesRegex(Problem, "display scale"):
            window_pixels(self.snap, Rect(0, 0, 1920, 1080))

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

    def test_flat_target_adjustment_is_local_and_checks_the_margin(self):
        from PIL import Image, ImageDraw
        from types import SimpleNamespace
        client = Rect(17, 20, 200, 200)
        pixels = Image.new("RGB", (200, 200), "#202532")
        draw = ImageDraw.Draw(pixels)
        draw.rounded_rectangle((40, 60, 89, 99), radius=9, fill="#dceaff")
        guess = Rect(46, 57, 50, 40)
        actual, guard = solid_target(pixels, guess)
        self.assertEqual(actual, Rect(40, 60, 50, 40))
        self.assertEqual(guard.intersect(guess), guess)
        self.assertEqual(guard.intersect(actual), actual)
        target = Command("tap_at", text="355,385")
        step, boxes = image_gesture(target, client, pixels, (Rect(230,285,250,200),))
        self.assertEqual(step.arg, "82,100")
        self.assertIn(guard, boxes)
        task = SimpleNamespace(screen=Rect(0, 0, 500, 500), observe=lambda: self.snap)
        changed = pixels.copy()
        changed.putpixel((guard.x, guard.y), (0, 0, 0))
        with patch("paraglide.recognition.window_pixels", return_value=changed), self.assertRaises(Problem):
            check_pixels(task, self.snap, pixels, boxes)
        with self.assertRaises(Problem):
            image_gesture(Command("drag_between", text="355,385,315,405"), client, pixels,
                          (Rect(230,285,250,200), Rect(190,305,250,200)))

    def test_do_not_snap_a_busy_partial_or_distant_target(self):
        from PIL import Image, ImageDraw
        guess = Rect(46, 57, 50, 40)
        for case in ("blank", "label", "outline", "other", "low contrast", "shift", "two", "texture"):
            with self.subTest(case=case):
                pixels = Image.new("RGB", (200, 200), "white")
                draw = ImageDraw.Draw(pixels)
                if case == "shift":
                    draw.rectangle((34, 60, 83, 99), fill="black")
                elif case == "two":
                    draw.rectangle((40, 60, 55, 99), fill="black")
                    draw.rectangle((60, 60, 89, 99), fill="black")
                elif case == "low contrast":
                    draw.rectangle((40, 60, 89, 99), fill="#dedede")
                elif case != "blank":
                    draw.rectangle((40, 60, 89, 99), fill="black")
                    if case == "label":
                        draw.text((43, 63), "Hi", fill="white")
                    elif case == "outline":
                        draw.rectangle((42, 62, 87, 97), fill="white")
                    elif case == "other":
                        draw.rectangle((98, 60, 124, 99), fill="#348bbe")
                    else:
                        draw.line((30, 45, 111, 109), fill="#888888", width=2)
                self.assertEqual(solid_target(pixels, guess), (guess, guess))
        for box in (Rect(0, 0, 40, 50), Rect(120,130,9,14), Rect(10,10,1500,800)):
            self.assertEqual(solid_target(pixels, box), (box, box))

    def test_corner_geometry_needs_one_unambiguous_box(self):
        self.assertEqual(checked_box([{"bbox_2d": [30, 40, 90, 210]}]), Rect(30, 40, 60, 170))
        for data in ([], [1,2], {}, [{"bbox_2d": [1,2,6,7], "action":"click"}],
                     [{"bbox_2d": [True,0,4,4]}], [{"bbox_2d": [0,0,1000,1000]}],
                     [{"bbox_2d": [-1,0,4,5]}], [{"bbox_2d": [700,800,50,20]}],
                     [{"bbox_2d": [10,10,1200,20]}], [{"bbox_2d": [1,2,3]}]):
            with self.subTest(data=data), self.assertRaises(Problem):
                checked_box(data)

    def test_grounding_uses_the_user_action(self):
        goal = "Drag the handle onto the track"
        self.assertFalse(visual_targets(goal, allowed_actions(goal, True, False)))
        self.assertEqual(visual_targets(goal, allowed_actions(goal, True, True)),
                         ("drag_between", ("the handle", "the track")))
        fake = Planner("qwen3-vl:2b-instruct", vision=True, private=True)
        a, b = [{"bbox_2d": [30, 40, 90, 210]}], [{"bbox_2d": [400, 500, 600, 700]}]
        with patch("paraglide.planner.window_pixels", return_value=object()), \
                patch("paraglide.planner.encode_image", return_value="test"), \
                patch.object(fake, "request", side_effect=[a, b, a, a, a]):
            move = fake.step(goal, self.snap, [], [], self.snap.bounds)
            self.assertEqual((move.op, move.text), ("drag_between", "60,125,500,600"))
            point = fake.step("Where is the handle?", self.snap, [], [], self.snap.bounds)
            self.assertEqual((point.op, point.text), ("region", "30,40,60,170"))
            with self.assertRaises(Problem):
                fake.step(goal, self.snap, [], [], self.snap.bounds)
