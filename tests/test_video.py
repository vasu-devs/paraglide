"""Non-destructive editing, private output names and timestamp contracts."""
from pathlib import Path
import unittest

from paraglide.cli import parse_args
from paraglide.film import Edit, Source, Timeline, edit_command, movie_name, seconds, timecode
from paraglide.intent import Problem


class Film(unittest.TestCase):
    def setUp(self):
        self.source = Source(Path("clip.mp4"), (), 1120., 1280, 720, 24., True)
        self.t = Timeline(self.source)

    def test_time(self):
        for words in ("15:50", "fifteen minutes and fifty seconds", "15m 50s", "950.000"):
            self.assertEqual(seconds(words), 950.)
        self.assertEqual(seconds("1 hour, 4 minutes and 9.5 seconds"), 3849.5)
        self.assertEqual(seconds("01:02:03.25"), 3723.25)
        self.assertEqual(timecode(3599.9999), "01:00:00.000")
        self.assertEqual(timecode(950), "15:50.000")
        for text in ("15:61", "-2", "1:200:00", "00:00:60", "12 seconds and", "nan", ""):
            with self.subTest(text=text), self.assertRaises(Problem):
                seconds(text)

    def test_time_pause(self):
        self.assertEqual(parse_args(["--video", "film.mp4"]).pause, 1472)
        self.assertEqual(parse_args(["--video", "film.mp4", "--pause", "384"]).pause, 384)
        self.assertEqual(parse_args(["listen"]).pause, 288)

    def test_natural_edit(self):
        for text in ("Put the playhead at 15 minutes and 50 seconds. Cut there.",
                     "Take what we just cut, and move it to a new sequence.",
                     "Zoom in a little bit.", "Do ten more.",
                     "I want to play with the saturation. Let's put it at 130.",
                     "Let's put the exposure at one.", "Go back.", "Raise audio by two."):
            self.t.change(*edit_command(text, self.t))
        self.assertEqual(self.t.edit, Edit(950., 1120., zoom=120, saturation=130, gain=2))
        self.assertEqual(edit_command('Export this and title it "First flight".', self.t), ("export", "First flight.mp4"))
        self.assertIsNone(edit_command("Click Send", self.t))
        self.assertIsNone(edit_command("start a terminal", self.t))
        self.assertIsNone(edit_command("boost Alex's audio", self.t))

    def test_boundaries(self):
        for text in ("Trim from 00:10 to 00:01", "Seek to 4730", "Set saturation to 500",
                     "Set exposure to -4", "Set volume to 15", "Zoom out 70%", "Keep before"):
            with self.subTest(text=text), self.assertRaises(Problem):
                op, value = edit_command(text, self.t)
                if op == "seek":
                    self.t.seek(value)
                else:
                    self.t.change(op, value)
            self.assertEqual(self.t.edit, Edit(0., 1120.))
        self.assertFalse(self.t.history)

    def test_history(self):
        self.t.change("trim", (3.5, 5.5))
        self.t.seek(4.5)
        self.t.change("cut")
        self.t.change("before")
        self.assertEqual(self.t.edit.length, 1.)
        self.t.change("undo")
        self.assertEqual(self.t.edit.cut, 4.5)
        self.t.change("redo")
        self.assertEqual(self.t.position, 3.5)
        self.t.change("reset")
        self.assertEqual(self.t.edit, Edit(0., 1120.))

    def test_no_path_escapes(self):
        for attack in ("", ".", ".hidden", "../../other", r"..\..\other", "/etc/passwd",
                       "hello\x00world", "a\u202eb", "a"*200):
            with self.assertRaises(Problem):
                movie_name(attack)
        self.assertEqual(movie_name("São Paulo.mp4"), "São Paulo.mp4")
