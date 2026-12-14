"""Non-destructive editing, private output names and timestamp contracts."""
from pathlib import Path
import hashlib
import tempfile
import unittest
from unittest.mock import patch

from paraglide.cli import parse_args
from paraglide.film import Edit, Source, Timeline, edit_command, movie_name, seconds, timecode
from paraglide.intent import Problem
from paraglide.scene_index import rank
from paraglide.clip_model import verify


class Film(unittest.TestCase):
    def setUp(self):
        self.source = Source(Path("clip.mp4"), (), 1120., 1280, 720, 24., True)
        self.t = Timeline(self.source)

    def test_time(self):
        for words in ("15:50", "fifteen minutes and fifty seconds", "15m 50s", "950.000"):
            self.assertEqual(seconds(words), 950.)
        self.assertEqual(seconds("1 hour, 4 minutes and 9.5 seconds"), 3849.5)
        self.assertEqual(seconds("01:02:03.25"), 3723.25)
        self.assertEqual(seconds("nine hundred and fifty seconds"), 950.)
        self.assertEqual(seconds("twenty-three minutes and fifty-nine seconds"), 1439.)
        self.assertEqual(timecode(3599.9999), "01:00:00.000")
        self.assertEqual(timecode(950), "15:50.000")
        for text in ("15:61", "-2", "1:200:00", "00:00:60", "12 seconds and", "nan", ""):
            with self.subTest(text=text), self.assertRaises(Problem):
                seconds(text)

    def test_time_pause(self):
        self.assertEqual(parse_args(["--video", "film.mp4"]).pause, 1472)
        self.assertEqual(parse_args(["--video", "film.mp4", "--pause", "384"]).pause, 384)
        self.assertEqual(parse_args(["listen"]).pause, 288)

    def test_scene_description(self):
        for text in ("Find the spot in the video where there's a yellow kite.",
                     "Look for a shot of a yellow kite", 'Find a frame showing "a yellow kite"',
                     "Show me a scene with a yellow kite"):
            self.assertEqual(edit_command(text, self.t), ("search", "a yellow kite"))
        self.assertEqual(edit_command("Next match", self.t), ("match", "next"))
        self.assertEqual(edit_command("Next scene", self.t), ("scenes", "next"))
        self.assertIsNone(edit_command("Find my bank statement", self.t))
        with self.assertRaises(Problem):
            edit_command("Find a shot of "+"x"*190, self.t)

    def test_nearby_frames(self):
        self.assertEqual(rank([1., 1.1, 100., 200., 201.], [.90, .96, .85, .88, .91], 1200),
                         [1.1, 201., 100.])
        with self.assertRaises(Problem):
            rank([1.], [float("nan")], 5)

    def test_search_checks_weights_before_use(self):
        data = b"model content"
        files = {"onnx/fixture": (len(data), hashlib.sha256(data).hexdigest())}
        with tempfile.TemporaryDirectory() as folder, patch("paraglide.clip_model.FILES", files):
            root = Path(folder)
            self.assertFalse(verify(root))
            (root/"fixture").write_bytes(data)
            self.assertTrue(verify(root))
            (root/"fixture").write_bytes(data[::-1])
            self.assertFalse(verify(root))
            (root/"fixture").rename(root/"elsewhere")
            (root/"elsewhere").write_bytes(data)
            (root/"fixture").symlink_to(root/"elsewhere")
            self.assertFalse(verify(root))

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
