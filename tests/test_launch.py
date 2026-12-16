"""Only the user's own requests can invoke a reviewed launcher."""
from dataclasses import dataclass
import unittest
from unittest.mock import Mock, patch

from paraglide.agent import Agent
from paraglide.cli import parse_args
from paraglide.controls import Target
from paraglide.goals import capability_question, route
from paraglide.intent import Command, Problem, sequence, spoken, voice_text
from paraglide.launch import dictation, launch_text, open_address, open_apps, plan, site_address
from paraglide.session import Session
from paraglide.task import Task


@dataclass
class MenuEntry:
    name: str
    slug: str
    terminal: bool = False

    def get_name(self):
        return self.name

    get_display_name = get_name

    def get_id(self):
        return self.slug + ".desktop"

    def get_boolean(self, key):
        return self.terminal and key == "Terminal"

    def get_executable(self):
        return "gnome-" + self.name.casefold().replace(" ", "-")

    def launch(self, files, context):
        raise AssertionError("No real launches in unit tests")


EDITOR = MenuEntry("Text Editor", "org.gnome.TextEditor")
CALC = MenuEntry("Calculator", "org.gnome.Calculator")
BRAVE = MenuEntry("Brave", "brave-browser")
CODE = MenuEntry("Visual Studio Code", "com.microsoft.VSCode")
CHROME = MenuEntry("Google Chrome", "google-chrome")
MENU = [EDITOR, CALC, BRAVE, CODE, CHROME]


class Language(unittest.TestCase):
    def test_launch_while_already_listening(self):
        for text in ("Open Calculator.", "Glide, open Calculator.", "Hey Glide. Open Calculator.",
                     "HeyGlide, open calculator.", "Hey Glide, HeyGlide, open Calculator.",
                     "Hey, Glide, can you open Calculator?", "Can you hear me? Open Calculator.",
                     "Hey Glide, can you hear my voice and open Calculator?"):
            with self.subTest(text=text):
                raw = voice_text(text)
                self.assertEqual(route(raw, spoken(text)), [Command("agent", text=raw)])
                steps, work = plan(launch_text(raw), MENU)
                self.assertEqual([step.app for step in steps], [CALC])
                self.assertFalse(work)
        self.assertEqual(spoken("Hey Glide, open Calculator.", "Hello Computer"), [])
        for text in ("Can you hear my voice?", "I said Hey Glide, open Calculator.",
                     "Hey Glide, don't open Calculator.", 'Type "Can you hear me? Open Calculator."'):
            self.assertFalse(launch_text(voice_text(text)))
        self.assertEqual(spoken("Hey Glide, open Calculator then stop"), [Command("stop")])

    def test_menu_names_and_counts(self):
        cases = [
            ("Can you open up a Brave browser window for me?", [BRAVE], True),
            ("Launch two new Text Editor windows.", [EDITOR, EDITOR], True),
            ("Open 2 windows of Chrome.", [CHROME, CHROME], True),
            ("Open a couple of Calculator windows please.", [CALC, CALC], True),
            ("Open a new window in VS Code.", [CODE], True),
            ("Please open the calculator and a text editor.", [CALC, EDITOR], False),
            ("Open Calculator, Chrome, and then open VS Code.", [CALC, CHROME, CODE], False),
            ("Open two windows, Calculator and Text Editor.", [CALC, EDITOR], False),
            ("Bring up V S Code.", [CODE], False),
        ]
        for text, expected, new in cases:
            with self.subTest(text=text):
                self.assertEqual(route(text, spoken(text)), [Command("agent", text=text)])
                apps, work = plan(launch_text(text), MENU)
                self.assertEqual([x.app for x in apps], expected)
                self.assertTrue(all(x.new == new for x in apps))
                self.assertEqual(work, "")

    def test_never_choose_an_ambiguous_or_unspecified_app(self):
        duplicate = MenuEntry("Brave", "second")
        for name in ("an app", "a new window", "two windows", "some windows", "four Calculator windows",
                     "Calculator and Brave", "Calculator and No Such App", "6 Calculator windows", "Command",
                     "Chrome and Calculator and Text Editor and VS Code", "Calculator or Chrome",
                     "Chrome --no-sandbox", "Calculator and don't open Chrome"):
            with self.subTest(text=name), self.assertRaises(Problem):
                plan(name, MENU + [duplicate, MenuEntry("Command", "command", True)])

    def test_dictation_and_questions_cannot_become_launch_authority(self):
        for text in ("How do I open Calculator?", "Don't open Calculator.", "I said open Calculator.",
                     'Type "open Calculator and Text Editor"', "Tell me how to open Chrome",
                     "What happens if I ask you to open an app?"):
            self.assertFalse(launch_text(text))
        text = 'Open Text Editor then type "Please open Chrome and then open Calculator"'
        self.assertEqual(route(text, sequence(text)), [Command("agent", text=text)])
        items, task = plan(launch_text(text), MENU)
        self.assertEqual([x.app for x in items], [EDITOR])
        self.assertEqual(dictation(task, text, False), "Please open Chrome and then open Calculator")
        self.assertEqual(route("Open Chrome then stop", spoken("Open Chrome then stop")), [Command("stop")])
        for text, result in (("type Hello?", "Hello"), ("type Are we there yet?", "Are we there yet?"),
                             ('write "Hello?"', "Hello?"), ("write a welcome note", None)):
            self.assertEqual(dictation(text, "Can you open Text Editor and " + text, True), result)
        self.assertEqual(dictation("type Hello?", "Open Text Editor and type Hello?", False), "Hello?")

    def test_help_uses_the_actual_mode(self):
        for text in ("Which apps can you open?", "Show installed apps", "What programs can you launch?"):
            self.assertEqual(route(text, spoken(text)), [Command("launchers")])
        for text in ("What can you actually do for me on my computer?", "What are your capabilities?",
                     "Can you open apps and do things on my laptop?", "Do you run system commands?"):
            self.assertTrue(capability_question(text), text)
        for text in ("Can you open Calculator?", "Can you open two browser windows?",
                     'Write "What can you do?"', "Can you open my browser?"):
            self.assertFalse(capability_question(text), text)
        session = Session(parse_args(["agent", "--model", "custom:1b", "--port", "19099"]), Mock(), Mock())
        self.addCleanup(session.stop, True)
        with patch("paraglide.session.Worker") as worker:
            session.submit("What can you actually do for me?", "speech")
            self.assertIn("open apps", session.scene.state.text)
            session.desk = Mock()
            session.submit("What can you do?", "speech")
            self.assertIn("private desktop", session.scene.state.text)
            worker.assert_not_called()


class Launches(unittest.TestCase):
    def setUp(self):
        self.desktop = Mock()
        self.windows = []
        self.desktop.windows.side_effect = lambda: list(self.windows)
        self.events = []
        self.reviews = []
        self.task = Task(self.desktop, dict(screen=[0, 0, 800, 600], source="speech"),
                         send=lambda event, **data: self.events.append((event, data)),
                         approve=self.reviews.append)
        for target, result in (("_visible", MENU), ("_mapped", set())):
            p = patch("paraglide.launch."+target, return_value=result)
            p.start()
            self.addCleanup(p.stop)

    def test_each_app_needs_approval_and_verified_windows_avoid_the_model(self):
        model = Mock()

        def show(step):
            self.assertIn(step.app.get_id(), self.reviews[-1])
            self.assertEqual(len(self.reviews), len(self.windows)+1)
            self.windows.append((Target(10, str(len(self.windows)), step.app.get_executable(), "Window"), None, True))

        with patch("paraglide.launch.Launch.start", show):
            Agent(self.task, model).run("Open Calculator and Text Editor.")
        self.assertEqual(len(self.windows), 2)
        self.assertIn("1 of 2", self.reviews[0])
        self.assertIn("2 of 2", self.reviews[1])
        self.assertIn(("say", {"text": "Opened Calculator. Opened Text Editor."}), self.events)
        model.propose.assert_not_called()
        self.desktop.observe.assert_not_called()

    def test_decline_and_invalid_second_name(self):
        with patch("paraglide.launch.Launch.start") as start:
            with self.assertRaises(Problem):
                open_apps(self.task, "Text Editor and Invalid App")
            self.assertFalse(self.reviews)
            self.task.approve = Mock(side_effect=Problem("Skipped"))
            with self.assertRaisesRegex(Problem, "Skipped"):
                open_apps(self.task, "Calculator and Text Editor")
            start.assert_not_called()

    def test_named_window_only_and_fail_closed_on_redirect(self):
        # A title can impersonate a launcher. Require a matching application.
        self.windows.append((Target(30, "/p", "unrelated", "Text Editor"), None, True))
        with patch("paraglide.launch.Launch.start"), patch("paraglide.launch.time.monotonic", side_effect=[0, 8]):
            with self.assertRaisesRegex(Problem, "stopped before"):
                open_apps(self.task, "Text Editor and type Hello", allow_work=True)
        self.assertIsNone(self.task.target)
        self.desktop.observe.assert_not_called()
        self.desktop.perform.assert_not_called()

    def test_never_fall_back_to_old_window_when_new_one_requested(self):
        original = Target(4, "/original", "gnome-text-editor", "Notes")
        self.windows.append((original, None, True))
        with patch("paraglide.launch.Launch.start"), patch("paraglide.launch.time.monotonic", side_effect=[0, 7]):
            with self.assertRaisesRegex(Problem, "stopped before"):
                open_apps(self.task, "a new Text Editor window and type Hi", allow_work=True)
        self.desktop.observe.assert_not_called()
        self.assertEqual(len(self.reviews), 1)

    def test_desktop_limits_and_no_unreviewed_urls(self):
        for opt in ("control", "web", "pinned"):
            self.task.opts = {opt: True}
            with self.assertRaises(Problem):
                open_apps(self.task, "Calculator")
        for url in ("https://a@b.org", "https://x y", "https://[::1", "file:///etc", "http:///foo"):
            with self.assertRaises(Problem):
                open_address(url, self.reviews.append)
        self.assertFalse(self.reviews)

    def test_open_an_address_with_one_named_browser(self):
        self.assertEqual(site_address("example dot org."), "https://example.org")
        self.assertEqual(site_address("YouTube"), "https://www.youtube.com")
        for name in ("look up example.org", "Watch a video", "foo@bar.com", "javaScript:alert(1)",
                     "example dot org and open Chrome", "file:///documents", "type example.com"):
            self.assertFalse(site_address(name))
        with patch.object(BRAVE, "supports_uris", create=True, return_value=True), \
                patch.object(BRAVE, "get_supported_types", create=True, return_value=["x-scheme-handler/https"]), \
                patch.object(BRAVE, "launch_uris", create=True, return_value=True) as launch:
            open_apps(self.task, "the Brave browser and go to example dot org.", allow_work=True)
            self.assertEqual(len(self.reviews), 1)
            self.assertIn("brave-browser.desktop\nhttps://example.org", self.reviews[0])
            launch.assert_called_once_with(["https://example.org"], None)
            self.task.approve = Mock(side_effect=Problem("Skipped"))
            with self.assertRaisesRegex(Problem, "Skipped"):
                open_apps(self.task, "Brave and open YouTube", allow_work=True)
            with self.assertRaises(Problem):
                open_apps(self.task, "Brave and go to file:///home", allow_work=True)
            self.assertEqual(launch.call_count, 1)

    def test_active_window_requires_an_advertised_action(self):
        active = {"pid": 5, "class": "brave-browser"}
        with patch("paraglide.desktop.hypr_window", return_value=active):
            with self.assertRaises(Problem):
                plan("a new window", MENU, desktop=self.desktop)
            with patch.object(MenuEntry, "list_actions", return_value=["new-window"], create=True):
                steps, _ = plan("a new window", MENU, desktop=self.desktop)
                self.assertEqual([s.app for s in steps], [BRAVE])
                self.assertTrue(steps[0].new)

    def test_compositor_visibility_does_not_authorise_an_edit(self):
        with patch("paraglide.launch.Launch.start"), \
                patch("paraglide.launch._mapped", side_effect=[set(), {(32, "0x30")}]), \
                patch("paraglide.launch.time.monotonic", side_effect=[0, 7]):
            with self.assertRaisesRegex(Problem, "stopped before"):
                open_apps(self.task, "Brave and type hello", allow_work=True)
        self.desktop.observe.assert_not_called()
        self.desktop.perform.assert_not_called()
