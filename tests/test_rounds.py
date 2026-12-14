"""Scoring, consent and adapter boundaries with no open devices."""
from contextlib import redirect_stderr
import io
import itertools
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from paraglide.cli import parse_args
from paraglide.intent import Problem
from paraglide.rounds import Round, Scoreboard, SIGNS, UNCLEAR, command, from_hand


class Rounds(unittest.TestCase):
    def test_winners(self):
        for l, r in itertools.product(SIGNS, repeat=2):
            expected = ("draw" if l == r else "left" if (l, r) in
                        {("rock","scissors"), ("scissors","paper"), ("paper","rock")} else "right")
            self.assertEqual(Round.from_poses(l, r), Round(expected, l, r))
            self.assertEqual(Round.from_poses(l, r).winning_sign,
                             {"left":l, "right":r, "draw":""}[expected])
            board = Scoreboard()
            board.correct(*command(f"Record left {l} and right {r}."))
            self.assertEqual(board.rounds, [Round(expected, l, r, True)])
            self.assertTrue(board.locked)

    def test_both_manual_signs_required(self):
        for bad in ("record left rock", "record left rock and left scissors", "record rock paper",
                    "left paper and right rock", "record left scissors and right please"):
            with self.assertRaises(Problem):
                command(bad)
        board = Scoreboard()
        for value in (None, ("rock",), ("unknown", "paper")):
            with self.assertRaises(Problem):
                board.correct("signs", value)
        self.assertFalse(board.rounds)

    def test_show_winning_move(self):
        self.assertEqual(Round("right").winning_sign, "")
        self.assertEqual(command("Show winning sign"), ("show_move", True))
        self.assertEqual(command("Let's go again. Can you draw the winning move on screen also?"),
                         ("show_move", True))
        self.assertEqual(command("Hide the winning move"), ("show_move", False))
        for bad in ("Draw a win", "Don't draw the winning sign", "OK. Take a photo if Alex wins",
                    "Try again. Score left", "New round. Start camera"):
            with self.assertRaises(Problem):
                command(bad)

    def test_hold_release_and_repeated_detection(self):
        s = Scoreboard()
        for i in range(3):
            s.observe(i/4, "rock", "paper")
        self.assertFalse(s.rounds)
        s.observe(.75, "rock", "paper")
        self.assertEqual(s.totals, (0, 1))
        for i in range(4, 16):
            s.observe(i/4, "scissors", "paper")
        self.assertEqual(s.totals, (0, 1))
        s.correct("undo")
        self.assertTrue(s.locked)
        for i in range(16, 24):
            s.observe(i/4, "", "paper")
        self.assertTrue(s.locked)
        for i in range(24, 30):
            s.observe(i/4, "", "")
        self.assertFalse(s.locked)
        for i in range(30, 39):
            s.observe(i/4, "paper", "rock")
        self.assertEqual(s.totals, (1, 0))
        s.correct("reset")
        self.assertTrue(s.locked)
        self.assertEqual(s.totals, (0, 0))

    def test_occlusions_discontinuities_and_malformed_poses(self):
        s = Scoreboard()
        for time in (0, .1, .2, .3, .34, .45, 5, 5.1, math.nan, 5.2, 5.3, 4.2):
            s.observe(time, "rock", "paper")
        for stamp in range(6, 10):
            for label in ("", UNCLEAR, "fish"):
                s.observe(stamp+.01, label, "rock")
        self.assertFalse(s.rounds)
        self.assertEqual(from_hand("Open_Palm", .9, [(1,2,3)]*21), UNCLEAR)
        self.assertEqual(from_hand("Victory", .99, [(math.nan,2,3)]*21), UNCLEAR)
        self.assertEqual(from_hand("Victory", .99, []), UNCLEAR)

    def test_corrections(self):
        s = Scoreboard()
        s.correct(*command("Name the left player Robin"))
        s.correct(*command("right is Avery"))
        self.assertEqual(s.names, ["Robin", "Avery"])
        self.assertEqual(command("Seek to one minute and five seconds"), ("seek", 65))
        s.correct(*command("a point for the left"))
        s.correct(*command("Right wins"))
        s.correct(*command("tie"))
        self.assertEqual(s.totals, (1, 1))
        for bad in ("click send", "score left and right", "score me", "run script"):
            with self.assertRaises(Problem):
                command(bad)
        for bad in ("avery", "Right", "x"*23, "x\nz", ""):
            with self.assertRaises(Problem):
                s.correct("name", ("left", bad))

    def test_win_photo_needs_an_exact_named_winner(self):
        s = Scoreboard()
        s.correct("name", ("right", "Lee"))
        for request in ("If Lee wins, take a photo.", "Take a picture if Lee wins",
                        "If Lee wins rock-paper-scissors, save a photo without a countdown",
                        "And then if Lee wins rock, paper, scissors, I want you to take a photo without a countdown."):
            op, name = command(request)
            self.assertEqual((op, s.side_for(name)), ("photo", "right"))
        self.assertEqual(s.side_for("RIGHT"), "right")
        self.assertEqual(command("Cancel the photo"), ("cancel_photo", None))
        for text in ("take a photo", "if Lee loses take a photo", "don't take a photo if Lee wins",
                     "if Lee wins take a photo and email it", "please save photos of Lee"):
            with self.assertRaises(Problem):
                command(text)
        for name in ("le", "Lee or Left", "Leigh", "person on the right"):
            with self.assertRaises(Problem):
                s.side_for(name)

    def test_launch_is_explicit(self):
        self.assertEqual(parse_args(["referee", "--camera", "/dev/video0"]).camera, "/dev/video0")
        self.assertEqual(parse_args(["referee", "--court", "10,12,80,80"]).court, (10,12,80,80))
        for argv in (["--camera", "/dev/video0"], ["referee", "--camera", "/dev/video0", "--video", "clip"],
                     ["referee", "--camera", "/tmp/other"], ["referee", "--camera", "http://example.org"],
                     ["referee", "--court", "3,4,128,128"], ["--court", "10,12,80,80"],
                     ["referee", "--camera", "/dev/video0", "--court", "0,0,128,128"],
                     ["referee", "--web", "https://example.com"], ["referee", "--target", "Browser"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args(argv)

    def test_geometry_and_node_restrictions(self):
        try:
            from paraglide.hand_stream import geometry, camera_input
        except ImportError:
            self.skipTest("GTK bindings required")
        source = SimpleNamespace(width=1280, height=720)
        self.assertEqual(geometry(source, (14, 46, 164, 72)), (164,72))
        for rect in ((0,0,1280,722), (40, 0, 1280, 720), (0, -1, 80, 80)):
            with self.assertRaises(Problem):
                geometry(source, rect)
        import os
        with patch("os.lstat", return_value=SimpleNamespace(st_mode=0o120777, st_rdev=os.makedev(81, 0))):
            with self.assertRaises(Problem):
                camera_input("/dev/video0")
        with patch("os.lstat", return_value=SimpleNamespace(st_mode=0o020660, st_rdev=os.makedev(1, 3))):
            with self.assertRaises(Problem):
                camera_input("/dev/video0")
        with patch("os.lstat", return_value=SimpleNamespace(st_mode=0o020660, st_rdev=os.makedev(81, 2))):
            args = camera_input("/dev/video2")
            self.assertIn("video4linux2", args)
            self.assertIn("/dev/video2", args)
            self.assertEqual(args[-2:], ["-t", "600"])
