"""Private-control grammar, coordinates, isolation and approval checks."""
from contextlib import redirect_stderr
from dataclasses import replace
import io
import os
from pathlib import Path
from types import SimpleNamespace
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from paraglide.actions import fill_private_entry, key_names, operate, prepare, prompt
from paraglide.agent import Agent
from paraglide.cli import parse_args
from paraglide.controls import Control, Rect, Snapshot, Target, needs_review, validate_action
from paraglide.desk import DesktopSession, line_from, private_app, subprocess_env, write_authority
from paraglide.desktop import A, S, browser_entry, chromium_tab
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


class Browser(unittest.TestCase):
    def setUp(self):
        self.window = Target(71, "/window", "Brave", "Lake travel - Brave")
        self.field = Control(1, "/city", "Destination", "entry", ("fill",), Rect(5, 25, 120, 36),
                             private_paste=True)
        self.snap = Snapshot(self.window, [self.field], Rect(0, 0, 640, 480))
        self.cmd = Command("fill", "Destination", "Lisbon")
        self.desktop = Mock(private=True)
        self.desktop.observe.return_value = replace(self.snap, controls=[replace(self.field, focused=True)])
        self.task = Task(self.desktop, dict(screen=[0, 0, 640, 480], control=True, hands_free=True),
                         send=Mock(), approve=Mock())

    def test_only_new_private_browser_process_gets_accessibility_options(self):
        env = {"HOME": "/test"}
        for app in ("/usr/bin/brave", "chromium", "google-chrome-stable"):
            args, guest = private_app([app, "--guest"], env)
            self.assertEqual(args, [app, "--force-renderer-accessibility=complete", "--guest"])
            self.assertEqual(guest["ACCESSIBILITY_ENABLED"], "1")
            existing = [app, "--force-renderer-accessibility=basic"]
            self.assertEqual(private_app(existing, env)[0], existing)
        for args in (["brave", "--disable-renderer-accessibility"], ["editor"], ["not-brave"]):
            self.assertEqual(private_app(args, env), (args, env))
        self.assertEqual(env, {"HOME": "/test"})

    def test_matching_tab_memory_updates_only(self):
        name = "Lake travel - Memory usage - 20.7 MB"
        self.assertEqual(chromium_tab(name, self.window.title), "Lake travel")
        for other in ("Road trip - Brave", "Lake travel", "Lake travel - Editor"):
            self.assertEqual(chromium_tab(name, other), name)
        for changed in ("Lake travel - Passwords", "Lake travel - Memory usage - 20.7 MB edited"):
            self.assertEqual(chromium_tab(changed, self.window.title), changed)

    def test_limited_to_empty_single_line_page_inputs(self):
        node = Mock()
        node.get_character_count.return_value = 0
        node.get_parent.return_value.get_role.return_value = A.Role.DOCUMENT_WEB
        attrs = {"tag": "input", "text-input-type": "text"}
        node.get_attributes.return_value = attrs
        states = {S.EDITABLE, S.FOCUSABLE, S.SINGLE_LINE, S.SHOWING}

        def allowed(name="Destination", st=states):
            return browser_entry(node, st, name, self.field.rect)

        self.assertTrue(allowed())
        for label in ("", "Password", "Access token", "Pay", "PIN"):
            self.assertFalse(allowed(label))
        for state in states:
            self.assertFalse(allowed(st=states - {state}))
        self.assertFalse(allowed(st=states | {S.READ_ONLY}))
        for extra in ({"tag": "textarea"}, {"text-input-type": "password"}, {"id": "credit-card"},
                      {"text-input-type": "email"}, {"autocomplete": "one-time-code"}):
            node.get_attributes.return_value = attrs | extra
            self.assertFalse(allowed(), extra)
        node.get_attributes.return_value = attrs
        node.get_character_count.return_value = 4
        self.assertFalse(allowed())
        node.get_character_count.return_value = 0
        node.get_parent.return_value = None
        self.assertFalse(allowed())

    def test_no_bypass_and_one_verified_paste(self):
        for source in ("speech", "text", "model", "lips"):
            self.assertTrue(needs_review(self.cmd, self.field, source, hands_free=True))
        for value in ("", " ", "x"*601, "line\nbreak", "a\tb", "a\u202eb"):
            with self.assertRaises(Problem):
                validate_action(replace(self.cmd, text=value), self.field)
        with patch("paraglide.actions.control_query", side_effect=[{"token": "one"}, {}]) as query:
            self.task.act(self.snap, self.field, self.cmd, "speech")
        self.task.approve.assert_called_once()
        self.assertIn("private clipboard", self.task.approve.call_args.args[0])
        self.assertEqual([call.args[1] for call in query.call_args_list], ["preview", "apply"])
        self.assertEqual(query.call_args.kwargs, {"token": "one"})
        self.assertEqual(self.desktop.check_entry.call_args.args[1], "Lisbon")
        self.desktop.perform.assert_not_called()

    def test_reject_changed_target_or_focus_without_delivery(self):
        for modified in (self.snap, replace(self.snap, protected=True), replace(self.snap, truncated=True),
                         replace(self.snap, target=replace(self.window, pid=9)),
                         replace(self.snap, controls=[replace(self.field, value="Paris", focused=True)]),
                         replace(self.snap, controls=[replace(self.field, focused=True, rect=Rect(5, 50, 120, 36))])):
            self.desktop.observe.return_value = modified
            with patch("paraglide.actions.control_query", return_value={"token": "one"}) as query:
                with self.assertRaises(Problem):
                    fill_private_entry(self.task, self.snap, self.field, self.cmd)
                self.assertEqual([call.args[1] for call in query.call_args_list], ["preview"])
        self.task.opts["control"] = False
        with patch("paraglide.actions.control_query") as query, self.assertRaises(Problem):
            fill_private_entry(self.task, self.snap, self.field, self.cmd)
        query.assert_not_called()

    def test_live_access_answer_has_no_values_or_screenshot(self):
        for question in ("Can you see my screen?", "Can you use this window?",
                         "Do you have full access to my laptop?", "What can you click here?"):
            self.assertEqual(spoken(question), [Command("access")])
        for phrase in ('Type "Can you see my screen?"', "Use this window", "Can you see my screen and click Send?"):
            self.assertNotEqual(spoken(phrase), [Command("access")])
        self.task.opts["vision"] = True
        with patch("paraglide.planner.window_pixels") as capture:
            self.task.execute(Command("access"))
        capture.assert_not_called()
        answer = self.task.send.call_args.kwargs["text"]
        self.assertIn("1 editable field", answer)
        self.assertNotIn(self.field.name, answer)
        self.assertNotIn(self.window.title, answer)
        protected = replace(self.snap, protected=True)
        self.desktop.observe.return_value = protected
        self.assertIn("protected fields", self.task.access())
        model = Mock()
        with self.assertRaisesRegex(Problem, "protected fields"):
            Agent(self.task, model).decide({"request": "Fill the city"}, [protected], False)
        model.propose.assert_not_called()
        self.task.opts["control"] = False
        self.desktop.observe.side_effect = Problem("No matching app")
        self.task.execute(Command("access"))
        self.assertIn("ParaGlide Control", self.task.send.call_args.kwargs["text"])
        self.task.approve.assert_not_called()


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
