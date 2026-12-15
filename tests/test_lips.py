"""Fast silent-input checks. No model downloads, microphones or cameras."""
from contextlib import redirect_stderr, redirect_stdout
from collections import Counter
from dataclasses import replace
from itertools import product
import io
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from paraglide import cli, lip_model, lip_stream
from paraglide.controls import Control, needs_review
from paraglide.film import Source, identity
from paraglide.intent import Command, Problem
from paraglide.media import Cancelled, Work
from visual_speech import clips, distance, pairs, segments, update, words

try:
    import numpy as np
    from paraglide.lip_decode import greedy, Prefixes, EOS, untokenize
except ImportError:
    np = None


class SilentInput(unittest.TestCase):
    def test_source_is_unambiguous(self):
        for argv in (["lips", "--listen"], ["lips", "--camera", "/dev/null"],
                     ["lips", "--video", "clip"], ["lips", "--camera", "/tmp/video0"],
                     ["read-lips"], ["read-lips", "one", "two"], ["--json"], ["--check-lips"],
                     ["read-lips", "--camera", "/dev/video1"], ["read-lips", "--listen", "clip"],
                     ["read-lips", "clip", "--web", "https://example.org"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.parse_args(argv)
        config = cli.parse_args(["lips", "--camera", "/dev/video12"])
        self.assertFalse(config.listen)
        self.assertEqual(config.camera, "/dev/video12")
        with self.assertRaises(Problem):
            lip_stream.transcribe(None, device="/dev/video0")
        with self.assertRaises(Problem):
            lip_stream.transcribe(None, path="/dev/video0", device="/dev/video0", turn=lip_stream.Turn())

    def test_missing_model_stops_before_camera_check(self):
        with patch.object(lip_model, "installed", return_value=False), patch.object(lip_stream, "camera_input") as camera:
            with self.assertRaisesRegex(Problem, "setup-lips"):
                lip_stream.transcribe(None, device="/dev/video0", turn=lip_stream.Turn())
        camera.assert_not_called()

    def test_only_explicit_worker_gets_two_math_threads(self):
        job = Work(None, None)
        argv = [sys.executable, "-IS", "-c", "import os; print(os.environ['OPENBLAS_NUM_THREADS'])"]
        with patch.dict(os.environ, OPENBLAS_NUM_THREADS="2"):
            for options, expected in (({}, b"1"), ({"env": {"OPENBLAS_NUM_THREADS": "16"}}, b"1"),
                                      ({"env": lip_stream.environment("/tmp")}, b"2")):
                with job.process(argv, stdout=subprocess.PIPE, **options) as child:
                    output, _ = child.communicate(timeout=5)
                    self.assertEqual(child.returncode, 0)
                    self.assertEqual(output.strip(), expected)

    def test_file_receives_only_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"a b.mp4"
            path.write_bytes(b"local")
            source = Source(path, identity(path), 3., 800, 450, 25., True)
            argv = lip_stream.video_args(source, None)
            self.assertEqual(argv[argv.index("-map")+1], "0:V:0")
            self.assertEqual(argv[argv.index("-i")+1], str(path))
            self.assertEqual(argv[argv.index("-protocol_whitelist")+1], "file,pipe")
            self.assertIn("-an", argv[:argv.index("-i")])
            self.assertIn("-an", argv[argv.index("-i")+2:])
            self.assertIn("-sn", argv)
            self.assertIn("-dn", argv)
            self.assertEqual(argv[-1], "pipe:1")
            for invalid in (replace(source, fps=10), replace(source, duration=.23), replace(source, duration=16.2)):
                with self.assertRaises(Problem):
                    lip_stream.video_args(invalid, None)
            path.write_bytes(b"replacement")
            with self.assertRaisesRegex(Problem, "changed"):
                lip_stream.video_args(source, None)

    def test_no_streams_or_devices_as_file_inputs(self):
        with patch.object(lip_model, "installed", return_value=True), \
                patch("paraglide.film.shutil.which", return_value="/usr/bin/ffprobe"), \
                patch.object(subprocess, "Popen") as spawn:
            for path in ("https://example.org/clip.mp4", "/dev/null", "/dev/video0", "pipe:1"):
                with self.subTest(path=path), self.assertRaises(Problem):
                    lip_stream.transcribe(Work(None, None), path=path)
            spawn.assert_not_called()

    def test_camera_arguments_reject_other_devices_and_disable_audio(self):
        device = "/dev/video3"
        info = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(81, 3))
        with patch("paraglide.hand_stream.os.lstat", return_value=info):
            args = lip_stream.video_args(None, device)
            self.assertEqual(args[args.index("-framerate")+1], "25")
            self.assertEqual(args[args.index("-i")+1], device)
            self.assertEqual(args[args.index("-map")+1], "0:V:0")
            self.assertIn("-an", args[:args.index("-i")])
            self.assertIn("-an", args[args.index("-i")+2:])
            info.st_rdev = os.makedev(1, 3)
            with self.assertRaises(Problem):
                lip_stream.video_args(None, device)
            info.st_mode = stat.S_IFLNK
            info.st_rdev = os.makedev(81, 3)
            with self.assertRaises(Problem):
                lip_stream.video_args(None, device)

    def test_cli_prints_but_cannot_submit(self):
        with patch.object(lip_stream, "transcribe", return_value=["turn right", "turn left"]) as read:
            for formatting in ([], ["--json"]):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli.main(["read-lips", "input.mp4", *formatting]), 0)
                self.assertEqual(read.call_args.kwargs, {"path": "input.mp4"})
                self.assertIsNone(read.call_args.args[0].owner)
                if formatting:
                    self.assertEqual(json.loads(output.getvalue()), {"readings": read.return_value})
                else:
                    self.assertEqual(output.getvalue(), "turn right\n")

    def test_model_check_uses_pixels_only_and_requires_success(self):
        for code, payload, valid in ((0, {"available": True}, True), (1, {"available": True}, False),
                                     (0, {"error": "missing"}, False), (0, {}, False)):
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], code, stdout=json.dumps(payload).encode())) as run:
                self.assertEqual(lip_stream.check()[0], valid)
                command = run.call_args.args[0]
                self.assertEqual(command[1:], ["-I", lip_stream.WORKER, "--check"])
                self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
                env = run.call_args.kwargs["env"]
                self.assertEqual(env["ORT_DISABLE_TELEMETRY"], "1")
                self.assertFalse(set(env) & {"DISPLAY", "WAYLAND_DISPLAY", "PIPEWIRE_REMOTE",
                                              "PULSE_SERVER", "DBUS_SESSION_BUS_ADDRESS", "HF_TOKEN"})
                self.assertFalse(os.path.exists(env["HOME"]))

    def test_headless_diagnostics_still_check_the_reader(self):
        with (patch.object(cli.importlib.util, "find_spec", return_value=None),
              patch.object(lip_stream, "check", return_value=(True, "verified")) as check,
              redirect_stdout(io.StringIO()) as out):
            self.assertEqual(cli.main(["doctor", "--check-lips"]), 1)  # The GUI is missing.
        check.assert_called_once_with()
        self.assertIn("verified", out.getvalue())
        with patch.object(lip_stream.shutil, "which", return_value=None), patch.object(subprocess, "run") as spawn:
            self.assertFalse(lip_stream.check()[0])
        spawn.assert_not_called()

    def test_checked_files_have_known_length_and_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"file"
            path.write_bytes(b"abc")
            spec = (3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
            self.assertTrue(lip_model.matches(path, spec))
            path.write_bytes(b"abd")
            self.assertFalse(lip_model.matches(path, spec))
            path.write_bytes(b"1abc")
            self.assertFalse(lip_model.matches(path, spec))
            self.assertTrue(lip_model.matches(path, spec, 1))
            link = Path(tmp)/"link"
            link.symlink_to(path)
            self.assertFalse(lip_model.matches(link, spec, 1))

    def test_pipe_stalls_are_bounded(self):
        job = Work(None, None)
        rx, tx = os.pipe()
        with os.fdopen(rx, "rb", buffering=0) as read, os.fdopen(tx, "wb", buffering=0) as write:
            os.set_blocking(tx, False)
            proc = SimpleNamespace(stdout=read)
            lip_stream.send_packet(job, write, b'{"face":', b'"ok"}\n')
            self.assertEqual(lip_stream.read_event(proc, 1), {"face": "ok"})
            write.write(b'{"face":')
            with self.assertRaisesRegex(Problem, "stopped responding"):
                lip_stream.read_event(proc, .03)
            with self.assertRaisesRegex(Problem, "stopped accepting"):
                lip_stream.send_packet(job, write, b"F", bytes(2_000_000), timeout=.03)
            job.stopped.set()
            with self.assertRaises(Cancelled):
                lip_stream.send_packet(job, write, b"D")
            with self.assertRaises(Cancelled):
                lip_stream.read_frame(job, read, 0.)

    def test_a_partial_frame_is_not_a_successful_reading(self):
        job = Work(None, None)
        rx, tx = os.pipe()
        with os.fdopen(rx, "rb", buffering=0) as read:
            with os.fdopen(tx, "wb", buffering=0) as write:
                write.write(b"only a few pixels")
            with self.assertRaisesRegex(Problem, "middle of a frame"):
                lip_stream.read_frame(job, read, float("inf"))

    def test_camera_cutoff_beats_a_stalled_frame(self):
        job = Work(None, None)
        rx, tx = os.pipe()
        with os.fdopen(rx, "rb", buffering=0) as read, os.fdopen(tx, "wb", buffering=0) as write:
            write.write(b"partial")
            started = time.monotonic()
            self.assertIsNone(lip_stream.read_frame(job, read, started+2, cutoff=started+.04))
            self.assertLess(time.monotonic()-started, 1)

    def test_invalid_clip_is_rejected_before_model_startup(self):
        source = Source(Path("unopened"), (), 22., 640, 480, 30., True)
        with (patch.object(lip_model, "installed", return_value=True),
              patch.object(lip_stream, "probe", return_value=source),
              patch("paraglide.lip_stream.shutil.which", return_value="/bin/ffmpeg"),
              patch.object(subprocess, "Popen") as spawn):
            with self.assertRaisesRegex(Problem, "16 seconds"):
                lip_stream.transcribe(Work(None, None), path=source.path)
            spawn.assert_not_called()

    def test_hands_free_cannot_skip_lip_draft_review(self):
        item = Control(1, "field", "Subject", "text", ("fill",))
        cmd = Command("fill", "Subject", "Flight plan")
        self.assertFalse(needs_review(cmd, item, "speech", hands_free=True))
        self.assertTrue(needs_review(cmd, item, "lips", hands_free=True))


class Measurements(unittest.TestCase):
    def test_exact_and_all_errors_include_rejections(self):
        result = Counter()
        update(result, ["It's yellow!"], "IT’S YELLOW")
        update(result, [], "three missing words")
        update(result, ["the blue square", "a blue circle"], "a blue circle")
        self.assertEqual(result, Counter(examples=3, words=8, errors=5, exact=1, in_three=2,
                                         rejected=1, best_of_three_errors=3))
        self.assertEqual(distance(words("one two"), words("one more two")), 1)

    def test_video_references_are_one_to_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("a.MP4", "b.webm", "a.txt", "readme.md"):
                (folder/name).touch()
            with self.assertRaises(ValueError):
                clips(folder)
            (folder/"b.txt").touch()
            self.assertEqual([(p.name, t.name) for p, t in clips(folder)],
                             [("a.MP4", "a.txt"), ("b.webm", "b.txt")])
            (folder/"a.mov").touch()
            with self.assertRaises(ValueError):
                clips(folder)

    def test_boundaries_use_milliseconds_and_sentence_ends(self):
        cues = ("1\n00:00:01,7 --> 00:00:02,050\nThe President: Hello\n\n"
                "2\n00:00:02,050 --> 00:00:03,9\nworld!\n\n"
                "3\n00:00:03,9 --> 00:00:12,550\nA long\n\n"
                "4\n00:00:12,600 --> 00:00:18,500\nphrase.")
        self.assertEqual(segments(cues), [[1.007, 3.009, "Hello world!"], [3.009, 12.55, "A long"],
                                           [12.6, 18.5, "phrase."]])

    @unittest.skipIf(np is None, "Needs the optional reader's NumPy")
    def test_count_duplicate_pixels_once_even_if_the_labels_disagree(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, level in (("c", 1), ("b", 2), ("a", 1)):
                np.savez(folder/(name+".npz"), crops=np.full((25, 96, 96), level, dtype=np.uint8))
                (folder/(name+".txt")).write_text(name)
            rows = list(pairs(folder))
        self.assertEqual([first.stem for _, first, _ in rows], ["a", "b", "a"])


@unittest.skipIf(np is None, "NumPy is installed with the optional reader")
class CTC(unittest.TestCase):
    def test_repeated_subwords(self):
        path = [2, 2, 0, 2, 0, 3, 3, 1]
        self.assertEqual(greedy(np.eye(4)[path]), (2, 2, 3))
        self.assertEqual(untokenize([2, 3, 4, EOS], ["", "", "▁READ", "▁LI", "PS"]), "read lips")

    def test_exact_and_prefix_scores_against_every_path(self):
        # Independent enumeration includes repeats, intervening blanks
        # and distinct paths collapsing to the same output sequence.
        probs = np.array([[.2, .1, .3, .4], [.6, .1, .2, .1],
                          [.5, .2, .1, .2], [.1, .2, .3, .4]])
        masses = {}
        for path in product(range(4), repeat=4):
            prob = math.prod(probs[i, token] for i, token in enumerate(path))
            label = tuple(t for i, t in enumerate(path) if t and (i == 0 or path[i-1] != t))
            masses[label] = masses.get(label, 0.)+prob
        scorer = Prefixes(np.log(probs))
        prefixes = [()]
        for _ in range(3):
            options = np.tile([2, 3], (len(prefixes), 1))
            prev = np.array([x[-1] if x else EOS for x in prefixes])
            values = np.exp(scorer.scores(prev, options))
            for i, seq in enumerate(prefixes):
                self.assertAlmostEqual(math.exp(scorer.exact()[i]), masses.get(seq, 0.))
                for j, last in enumerate([2, 3]):
                    want = seq+(last,)
                    mass = sum(p for label, p in masses.items() if label[:len(want)] == want)
                    self.assertAlmostEqual(values[i, j], mass)
            scorer.extend(np.repeat(np.arange(len(prefixes)), 2), np.tile([0, 1], len(prefixes)))
            prefixes = [seq+(token,) for seq in prefixes for token in (2, 3)]
        for i, seq in enumerate(prefixes):
            self.assertAlmostEqual(math.exp(scorer.exact()[i]), masses.get(seq, 0.))


if __name__ == "__main__":
    unittest.main()
