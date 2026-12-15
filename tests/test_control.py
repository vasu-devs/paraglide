"""Private-control grammar, coordinates, isolation and approval checks."""
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
from types import SimpleNamespace
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paraglide.actions import key_names, operate, prepare, prompt
from paraglide.cli import parse_args
from paraglide.desk import DesktopSession, line_from, subprocess_env, write_authority
from paraglide.intent import Command, Problem, parse, spoken
from paraglide.scene import Scene
from paraglide.task import Task


class Input(unittest.TestCase):
    def test_coordinates(self):
        def points(text):
            return prepare(parse(text), 1280, 800)["points"]
        self.assertEqual(points("click 50%, 50%"), [640, 400])
        self.assertEqual(points("right click at 0 100"), [0, 799])
        self.assertEqual(points("drag from 1279 799 to 4 2 px"), [1279, 799, 4, 2])
        self.assertEqual(points("move the pointer to 5, 20"), [64, 160])
        self.assertEqual(parse("click Send"), Command("click", "Send"))
        for value in ("click 101 4", "click 1280 500 pixels", "drag from 11 12", "click 1 1 to 2 2"):
            with self.subTest(value=value), self.assertRaises(Problem):
                points(value)
        with self.assertRaises(Problem):
            prepare(Command("gesture", "drag", "px", "-1,22,64,10"), 640, 480)

    def test_shortcuts(self):
        self.assertEqual(key_names("CTRL plus Shift + S"), ["Control_L", "Shift_L", "s"])
        self.assertEqual(key_names("Ctrl Page Up"), ["Control_L", "Page_Up"])
        self.assertEqual(prepare(parse("press F12"), 640, 480)["keys"], ["F12"])
        self.assertEqual(parse("press Delete").op, "shortcut")
        self.assertEqual(parse("press Submit").op, "click")
        self.assertEqual(parse("click Control-Panel"), Command("click", "Control-Panel"))
        self.assertEqual(parse("press Sign-in"), Command("click", "Sign-in"))
        for value in ("Ctrl + Shift", "Ctrl+Ctrl+a", "alt key S", "F25", "a b", "Super"):
            with self.subTest(value=value), self.assertRaises(Problem):
                key_names(value)

    def test_spoken_positions(self):
        for phrase, equivalent in (
                ("Click at thirty percent, fifty percent.", "click at 30 50"),
                ("Right, click at, 30%, 50%.", "right click at 30 50"),
                ("Press Control, Shift, S.", "press ctrl+shift+s"),
                ("Press Ctrl-S.", "press ctrl+s"),
                ("Press Ctrl‑Shift–S.", "press ctrl+shift+s"),
                ("Press Control - S.", "press ctrl+s"),
                ("Right-click at zero, one hundred.", "right click 0 100"),
                ("Drag from ten, forty to seventy two, fifty.", "drag 10 40 to 72 50"),
                ("Double click at two hundred and six, twenty-four pixels.", "double click 206 24 px"),
                ("Press Control Shift S.", "press ctrl+shift+s")):
            with self.subTest(phrase=phrase):
                cmd, = spoken(phrase)
                self.assertEqual(prepare(cmd, 1280, 800), prepare(parse(equivalent), 1280, 800))
        self.assertEqual(parse("click twenty one"), Command("click", "twenty one"))
        for phrase in ("Click at twenty one.", "Drag from 10, 40 to 70 to 50.",
                       "Click at 30% 40 pixels.", "Click at five minus two.",
                       "Click at 50-40.", "Click at 30%.", "Click at 30.2, 50."):
            with self.subTest(phrase=phrase), self.assertRaises(Problem):
                spoken(phrase)

    def test_paste(self):
        action = prepare(parse('type "Tōkyō → Zurich"'), 640, 480)
        self.assertIn("Tōkyō → Zurich", prompt(action, "Guest"))
        for value in ("a"*601, "\x00xyz", ""):
            with self.assertRaises(Problem):
                prepare(Command("append", text=value), 640, 480)

    def test_grid(self):
        scene = Scene()
        for text, expected in (("show grid", True), ("hide grid", False), ("undo", True)):
            scene.do(parse(text))
            self.assertEqual(scene.state.grid, expected)

    def test_no_global_input(self):
        for opts in ({}, {"web": True}):
            task = Task(None, dict(screen=[0, 0, 900, 600], **opts))
            for text in ("press Ctrl+S", "click at 12 34", "drag 10 11 to 40 41"):
                with self.assertRaisesRegex(Problem, "private desktop"):
                    task.execute(parse(text))
        task = Task(None, dict(screen=[0, 0, 640, 480], control=True))
        with self.assertRaisesRegex(Problem, "inside the private app"):
            task.execute(parse("open https://example.org/"))

    def test_review(self):
        reviews = []
        task = Task(None, dict(screen=[0, 0, 640, 480], control=True, hands_free=True),
                    send=lambda *a, **kwargs: None, approve=reviews.append)
        for text, source, review in (("left", "speech", False), ("click at 55 66", "speech", True),
                                     ("press Ctrl+Enter", "text", True), ("type Test", "text", True),
                                     ("scroll up", "model", True), ("right", "model", True)):
            with self.subTest(text=text), patch("paraglide.actions.control_query",
                    side_effect=[dict(window="Test", token="xyz"), dict(text="Sent")]) as send:
                reviews.clear()
                operate(task, parse(text), source)
                self.assertEqual(len(reviews), int(review))
                self.assertEqual(send.call_args.kwargs, dict(token="xyz"))


class Isolation(unittest.TestCase):
    def test_cli(self):
        args = parse_args(["control", "--listen", "--", "editor", "--new-window", "file name"])
        self.assertEqual(args.control, ["editor", "--new-window", "file name"])
        self.assertTrue(args.listen)
        self.assertEqual(args.size, (1280, 800))
        self.assertEqual(args.pause, 448)
        self.assertEqual(parse_args(["control", "--pause", "352"]).pause, 352)
        self.assertEqual(parse_args(["control"]).control, [])
        for value in (["control", "--"], ["control", "--target", "other", "--", "app"],
                      ["control", "--web", "https://example.org", "--", "editor"],
                      ["control", "--size", "4000x9999", "--", "app"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args(value)

    def test_server_verification(self):
        server = DesktopSession.__new__(DesktopSession)
        sock, other = socket.socketpair()
        with sock, other:
            server.display = SimpleNamespace(display=SimpleNamespace(socket=sock))
            server.server = SimpleNamespace(poll=lambda: None, pid=os.getpid()+1)
            with self.assertRaises(Problem):
                server.check_server()
            server.server.pid = os.getpid()
            server.check_server()
            server.server.poll = lambda: 0
            with self.assertRaises(Problem):
                server.check_server()

    def test_startup_requires_one_complete_receipt(self):
        with patch("paraglide.desk.select.select", return_value=([20], [], [])):
            with patch("paraglide.desk.os.read", side_effect=[b"1", b"23\n"]):
                self.assertEqual(line_from(20, "server"), "123")
            for chunks in ([b"1", b""], [b"1\n2\n"], [b"x"*4096], [b"\n"]):
                with patch("paraglide.desk.os.read", side_effect=chunks), self.assertRaises(Problem):
                    line_from(20, "server")
        r, w = os.pipe()
        try:
            os.write(w, b"1")
            with self.assertRaisesRegex(Problem, "Timed out"):
                line_from(r, "server", timeout=.02)
        finally:
            os.close(r)
            os.close(w)

    def test_fresh_credentials_and_profile(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            auth = root/"auth"
            write_authority(auth)
            write_authority(root/"second")
            self.assertEqual(auth.stat().st_mode & 0o777, 0o600)
            self.assertNotEqual(auth.read_bytes(), (root/"second").read_bytes())
            env = subprocess_env(root, root, auth)
            for name in ("WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "AT_SPI_BUS_ADDRESS",
                         "SSH_AUTH_SOCK", "GITHUB_TOKEN", "LD_PRELOAD"):
                self.assertNotIn(name, env)
            self.assertEqual(env["XAUTHORITY"], str(auth))
            self.assertEqual(env["HOME"], str(root))
