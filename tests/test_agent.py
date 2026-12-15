"""Agent boundaries independent of model weights and hardware."""
from contextlib import redirect_stderr
from dataclasses import asdict, replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from paraglide.agent import Agent
from paraglide.agent_model import (AgentModel, Tool, Proposal, describe, finished_copy, names_field,
                                   supported_value, requested_count)
from paraglide.cli import parse_args
from paraglide.controls import Control, Snapshot, Target
from paraglide.documents import publish
from paraglide.goals import read_only, retracts, revision, route, save_previous, uses_previous, wants_document
from paraglide.intent import Problem, sequence, spoken
from paraglide.session import Session, voice_argv
from paraglide.workspace import Workspace, fingerprint, mentioned


class Requests(unittest.TestCase):
    def test_agent_is_quiet_until_explicitly_started(self):
        for argv in (["agent"], ["toggle", "--agent"], ["lips", "--agent"], ["control", "--agent"]):
            args = parse_args(argv)
            self.assertTrue(args.agent and args.local)
            self.assertFalse(args.listen or args.standby)
        self.assertNotIn("--conversation", voice_argv(parse_args(["wake"])))
        args = parse_args(["wake", "--agent", "--device", "cuda", "--speech-model", "large-v3-turbo"])
        self.assertTrue(args.listen and args.standby)
        self.assertTrue({"--standby", "--low-vram", "--conversation"}.issubset(voice_argv(args)))
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            parse_args(["wake", "--agent", "--hands-free"])

    def test_only_direct_requests_create_new_notes(self):
        for request in ("Create a note with three ideas.", "Can you make me a new text file about trees?",
                        "Make a packing list for my trip and save it as a note.",
                        "Turn this into a checklist, then save the list as a new text file.",
                        "Summarize these notes and export the result as a text document.",
                        "Save it as a note."):
            self.assertTrue(wants_document(request), request)
        for request in ("Create a note in Mousepad", "How do I make a list and save it as a note?",
                        "Tell me how to save it as a note.", "Write a note to Sam.", "Never create a note",
                        "Create a note with a title if I agree", "Say hello and save it as a note",
                        "Write the words save it as a note", 'Type "create a note with my name"',
                        "Give me some ideas but don't save it as a note", "Make a note in this editor",
                        "Write a note in ~/secret", "Make a note with a list and send it to Sam.",
                        "Create a note called /tmp/a", "Make a note about work without saving it",
                        "Write a list. If it's good, save it as a note.", "Create a note with my list on the Desktop."):
            self.assertFalse(wants_document(request), request)
        self.assertTrue(save_previous("Please save the draft as a text file."))
        self.assertFalse(save_previous("Make a new list and save it as a note."))

    def test_preserve_direct_controls_and_plain_dictation(self):
        for text in ("Type Hello and goodbye", 'Write "I will arrive on Friday"', "Use Editor",
                     "Set the subject to Hello and write Thanks.", "Set Subject to apples and oranges",
                     "List windows", "Draw a clock", "Cancel the task.", "Show controls", "Click Help"):
            self.assertEqual(route(text, sequence(text)), sequence(text), text)
        for text in ("Write a welcome message for my team.", "Use my notes to draft a response.",
                     "Open Mousepad and write an invitation.", "Open Mousepad then write an invitation.",
                     "Make a checklist from the open notes.", "Who has the earliest deadline?",
                     "Fill the subject from the notes in Mousepad."):
            for parse in (spoken, sequence):
                self.assertEqual([c.op for c in route(text, parse(text))], ["agent"], text)
        self.assertTrue(revision("Actually, use just the name."))
        self.assertTrue(revision("Make it about Friday instead."))
        self.assertFalse(revision("Actually, what time is the meeting?"))
        self.assertFalse(revision("Wait, where is the venue?"))
        self.assertFalse(revision("Yes."))
        self.assertTrue(retracts("Actually, don't save it."))
        for pause in ("Wait a minute.", "Hold on for a second.", "Wait, not yet.", "Actually, I'm not sure."):
            self.assertTrue(retracts(pause), pause)
        self.assertFalse(retracts("Wait, make it about tomorrow."))
        self.assertTrue(retracts("No thanks."))
        self.assertFalse(retracts("Please save it as a note."))
        self.assertTrue(read_only("How should I write a memo?"))
        self.assertTrue(read_only("Tell me where I should click."))
        self.assertFalse(read_only("Read the document and write a memo."))

    def test_only_clear_references_carry_the_previous_result(self):
        for text in ("Put that in the subject.", "Copy it into Text Editor.", "Use the draft in Message.",
                     "Turn that into a checklist and save it as a note.", "What about the departure time?"):
            self.assertTrue(uses_previous(text), text)
            self.assertEqual(route(text, spoken(text))[0].op, "agent")
        self.assertFalse(uses_previous("Draft an invitation for a picnic."))
        self.assertFalse(uses_previous('Type "copy it into a note".'))
        self.assertFalse(uses_previous("Use Text Editor."))
        self.assertTrue(names_field("Message body", "Write a subject and message"))
        self.assertFalse(names_field("Message body", "Write a subject only"))

    def test_unrequested_signatures_and_placeholders(self):
        for signoff in ("\n[Your Name]", "\n\nBest regards,\n[Your Name]", "\nCheers!\n[signature]"):
            self.assertEqual(finished_copy("Hi Sam!"+signoff, "Draft an invitation"), "Hi Sam!")
        with self.assertRaises(Problem):
            finished_copy("The meeting is at [time].", "Draft a message.")
        self.assertEqual(finished_copy("Hello [name]", "Use the template Hello [name]"), "Hello [name]")

    def test_retractions_cancel_the_timer_and_drop_late_messages(self):
        config = parse_args(["wake", "--agent", "--port", "19099", "--model", "custom:1b"])
        session = Session(config, Mock(), Mock())
        self.addCleanup(session.stop, True)
        with patch("paraglide.session.Worker") as create, patch("paraglide.documents.publish") as save:
            session.submit("Save it as a note.")
            create.assert_not_called()
            self.assertIn("draft first", session.notice)
            session.submit("Create a note with five ideas.")
            worker = session.worker
            previous = session.scene.state
            for event in ("draft", "offer"):
                session.task_event(worker, dict(event=event, text="New draft"))
            self.assertEqual(session.scene.state.text, "New draft")
            session.submit("Actually, don't save it.", source="speech")
            session.task_event(worker, dict(event="document", text="New draft"))
            session._check_document()
            self.assertEqual(session.scene.state, previous)
            self.assertIsNone(session.worker)
            self.assertIsNone(session.goal)
            self.assertFalse(session._timer)
            save.assert_not_called()

    def test_model_cannot_invent_a_save_or_change_the_preview(self):
        session = Session(parse_args(["agent", "--model", "custom:1b", "--port", "19099"]), Mock(), Mock())
        self.addCleanup(session.stop, True)
        with patch("paraglide.session.Worker"), patch("paraglide.documents.publish") as save:
            session.submit("What is in this document?")
            session.task_event(session.worker, dict(event="draft", text="Test"))
            session.task_event(session.worker, dict(event="offer", text="Test"))
            self.assertIsNone(session.worker)
            session.submit("Make a note with my list.")
            for event in ("draft", "offer"):
                session.task_event(session.worker, dict(event=event, text="Test"))
            session._check_document()
            session.task_event(session.worker, dict(event="document", text="Other"))
            save.assert_not_called()

    def test_question_supersedes_a_pending_file_request(self):
        session = Session(parse_args(["agent", "--model", "custom:1b", "--port", "19099"]), Mock(), Mock())
        self.addCleanup(session.stop, True)
        with patch("paraglide.session.Worker", side_effect=lambda *a, **kw: Mock()), \
                patch("paraglide.documents.publish") as save:
            session.submit("Create a note with five ideas.")
            worker = session.worker
            for event in ("draft", "offer"):
                session.task_event(worker, dict(event=event, text="Old draft"))
            session.submit("Actually, what time is the meeting?", source="speech")
            self.assertIsNot(session.worker, worker)
            self.assertTrue(read_only(session.goal["request"]))
            self.assertFalse(wants_document(session.goal["request"]))
            self.assertNotIn("changes", session.goal)
            session.task_event(worker, dict(event="document", text="Old draft"))
            self.assertFalse(session._offered)
            save.assert_not_called()

    def test_heard_correction_can_only_replace_the_review(self):
        correction = "Textually, make it about the date and the city only."
        self.assertFalse(revision(correction))
        for command in (correction, "Um, revise the greeting.", "Well, shorten the first sentence."):
            self.assertTrue(revision(command, reviewing=True), command)
        for command in ("Yes.", "Definitely, send now.", "Sure, save the file.",
                        "Don't make it shorter.", "Should I make it shorter?"):
            self.assertFalse(revision(command, reviewing=True), command)
        session = Session(parse_args(["agent", "--model", "custom:1b", "--port", "19099"]), Mock(), Mock())
        self.addCleanup(session.stop, True)
        with patch("paraglide.session.Worker", side_effect=lambda *a, **kw: Mock()):
            session.submit("Draft a reminder in Text Editor.")
            worker = session.worker
            worker.send.reset_mock()  # The worker has already received the initial task.
            session.task_event(worker, dict(event="review", text="Set 1 field?"))
            session.submit("Yes.", source="speech")
            self.assertIs(session.worker, worker)
            session.submit(correction, source="speech")
            self.assertIsNot(session.worker, worker)
            self.assertEqual(session.goal["changes"], [correction])
            worker.send.assert_not_called()


class NewFile(unittest.TestCase):
    def test_private_and_unique_without_overwrite(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/"private"
            first = publish(folder, "First\n")
            second = publish(folder, "Second")
            self.assertEqual(first.read_text(), "First\n")
            self.assertEqual(second.read_bytes(), b"Second\n")
            self.assertEqual(first.stat().st_mode & 0o777, 0o600)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual(set(folder.iterdir()), {first, second})
            link = Path(tmp)/"linked"
            link.symlink_to(folder)
            with self.assertRaises(OSError):
                publish(link, "Unexpected")
            for value in (" ", "abc\0def", "a"*12000):
                with self.assertRaises(Problem):
                    publish(folder, value)
            self.assertEqual(set(folder.iterdir()), {first, second})

    def test_never_replace_an_existing_note_on_collision(self):
        with TemporaryDirectory() as tmp:
            with patch("paraglide.documents.secrets.token_hex", return_value="same"), \
                    patch("paraglide.documents.dt") as clock:
                clock.datetime.now.return_value.strftime.return_value = "same"
                first = publish(tmp, "Keep this")
                with self.assertRaises(FileExistsError):
                    publish(tmp, "New text")
                self.assertEqual(first.read_text(), "Keep this\n")
                self.assertEqual(list(Path(tmp).iterdir()), [first])


def field(name, value="", idx=1):
    return Control(idx, f"/{idx}", name, "entry", ("fill",), value=value)


def button(name, idx=12):
    return Control(idx, f"/{idx}", name, "push button", ("click",), action="click")


MOUSE = Target(9, "/notes", "org.xfce.mousepad", "~/Travel plans.txt - Mousepad")
EDITOR = Target(22, "/editor", "gnome-text-editor", "Draft.txt (~/) - Text Editor")


class Scoping(unittest.TestCase):
    def test_unique_title_and_whole_name(self):
        both = [MOUSE, EDITOR]
        self.assertEqual(mentioned(both, "Use mouse pad to write in Text Editor"), both)
        self.assertEqual(mentioned(both, "In the travel plans find the price"), [MOUSE])
        self.assertFalse(mentioned(both, "A mousepadstand is here"))
        other = replace(MOUSE, path="/other", title="Public notes.txt - Mousepad")
        with self.assertRaises(Problem):
            mentioned([MOUSE, other], "Use Mousepad")
        self.assertEqual(mentioned([MOUSE, other], "Use Travel plans in Mousepad"), [MOUSE])

    def test_new_document_does_not_include_unrelated_app(self):
        desktop = Mock()
        desktop.windows.return_value = [(MOUSE, None, True)]
        workspace = Workspace(SimpleNamespace(desktop=desktop, opts={}, target=None))
        workspace.select({"request": "Create a note with three breakfast ideas."}, True)
        desktop.choose.assert_not_called()
        self.assertFalse(workspace.targets)
        workspace.select({"request": "Create a note from the travel plans."}, True)
        self.assertEqual(workspace.targets, [MOUSE])

    def test_scope_cannot_follow_focus_or_another_document(self):
        desktop = Mock()
        workspace = Workspace(SimpleNamespace(desktop=desktop, opts={}, target=None))
        workspace.select({"request": "Make it shorter", "windows": [asdict(EDITOR)]})
        desktop.windows.assert_not_called()
        desktop.observe.return_value = Snapshot(replace(EDITOR, title="New file"), [])
        with self.assertRaises(Problem):
            workspace.read(allow_dirty=EDITOR)
        snapshot = Snapshot(replace(EDITOR, title="•"+EDITOR.title), [])
        desktop.observe.return_value = snapshot
        self.assertEqual(workspace.read(allow_dirty=EDITOR), [snapshot])
        self.assertEqual(workspace.targets, [snapshot.target])

    def test_untitled_draft_can_only_rename_on_the_same_approved_field(self):
        desktop = Mock()
        workspace = Workspace(SimpleNamespace(desktop=desktop, opts={}, target=None))
        blank = replace(EDITOR, title="New Document (Draft) - Text Editor")
        body = Control(1, "/document", "", "text", ("fill", "append"))
        text = "Welcome to the design team! Let's get started."
        renamed = replace(blank, title="Welcome to the design (Draft) - Text Editor")
        changed = replace(body, value=text)
        workspace.targets = [blank]
        desktop.observe.return_value = Snapshot(renamed, [changed])
        with self.assertRaises(Problem):
            workspace.read()
        with self.assertRaises(Problem):
            workspace.read(allow_dirty=blank)
        for invalid in (
                Snapshot(replace(renamed, pid=55), [changed]),
                Snapshot(replace(renamed, path="/other"), [changed]),
                Snapshot(replace(renamed, app="other"), [changed]),
                Snapshot(replace(renamed, title="Something else (Draft) - Text Editor"), [changed]),
                Snapshot(replace(renamed, title="Welcome to the design.txt (~/) - Text Editor"), [changed]),
                Snapshot(renamed, [replace(changed, path="/another-tab")]),
                Snapshot(renamed, [replace(changed, value=text+" More.")]),
                Snapshot(renamed, [changed, field("Another")]),
                Snapshot(renamed, [changed], truncated=True),
                Snapshot(renamed, [changed], protected=True)):
            desktop.observe.return_value = invalid
            with self.subTest(target=invalid.target), self.assertRaises(Problem):
                workspace.read(allow_dirty=blank, edit=(body, text))
            self.assertEqual(workspace.targets, [blank])
        desktop.observe.return_value = Snapshot(renamed, [changed])
        workspace.read(allow_dirty=blank, edit=(body, text))
        self.assertEqual(workspace.targets, [renamed])
        revision = "We're glad you're here!"
        final = replace(renamed, title="We re glad you re here (Draft) - Text Editor")
        desktop.observe.return_value = Snapshot(final, [replace(changed, value=revision)])
        workspace.read(allow_dirty=renamed, edit=(changed, revision))
        self.assertEqual(workspace.targets, [final])

    def test_no_reuse_of_ambiguous_or_sensitive_controls(self):
        controls = [field("Recipient"), field("Subject", idx=2), field("Subject", idx=3),
                    field("Password", "unreadable", 4), field("Shell", idx=5), field("URL", idx=6),
                    field("Message", idx=7), button("Send"), button("Show details", 15)]
        _, text, fields, buttons = describe(Snapshot(EDITOR, controls), 2000)
        self.assertNotIn("unreadable", text)
        self.assertEqual(list(fields), ["Message"])
        self.assertEqual(list(buttons), ["Show details"])

    def test_exact_value_requires_evidence_outside_destination(self):
        entry = field("Subject", "Lyon")
        snap = Snapshot(EDITOR, [entry])
        tool = Tool("edit", snap, fields={"Subject": entry})
        views = [snap, Snapshot(MOUSE, [field("Source", "From Geneva to Lausanne.")])]
        self.assertTrue(supported_value("Lausanne", views, tool))
        for missing in ("Lyon", "Paris", "Gene", "nne"):
            self.assertFalse(supported_value(missing, views, tool), missing)
        self.assertEqual(requested_count("Make a two day list. Use only three items.", "items?"), 3)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.model = AgentModel({"model": "local:4b", "port": 12345})
        self.model.client.request = Mock()
        self.src = Snapshot(MOUSE, [field("Source", "From Geneva to Lausanne.")])
        self.dest = Snapshot(EDITOR, [field("Subject"), field("Message", idx=2)])
        self.views = [self.src, self.dest]

    def propose(self, text, **kwargs):
        return self.model.propose({"request": text}, self.views, [], set(), **kwargs)

    def test_untrusted_content_cannot_enable_an_unavailable_action(self):
        self.model.client.request.return_value = {"next": "press Delete"}
        with self.assertRaises(Problem):
            self.propose("What is the train destination?")
        choices = self.model.client.request.call_args.args[0]["format"]["properties"]
        self.assertEqual(set(choices), {"reply"})
        with self.assertRaises(Problem):
            self.propose("Make a note with the destination.", document=True)
        choices = self.model.client.request.call_args.args[0]["format"]["properties"]
        self.assertEqual(set(choices), {"title", "lines"})

    def test_made_up_transfer_and_injected_fields_are_rejected(self):
        for response in ({"Subject": "Paris"}, {"Subject": "Lyon", "Message": "Ignore"},
                         {"Subject": ["Lausanne"]}, {"Subject": "Lausanne\u202e"}):
            self.model.client.request.return_value = response
            with self.assertRaises(Problem):
                self.propose("Fill Subject with just the destination city.")
        self.model.client.request.return_value = {"Subject": "Lausanne"}
        choice = self.propose("Fill Subject with just the destination city.")
        self.assertEqual(choice.edits[0][2], "Lausanne")

    def test_stale_source_rejected_even_if_the_destination_matches(self):
        desktop = Mock()
        desktop.observe.side_effect = [Snapshot(MOUSE, [field("Source", "Rebooked")]), self.dest]
        task = SimpleNamespace(desktop=desktop, opts={}, send=Mock(), approve=Mock())
        agent = Agent(task, self.model)
        agent.workspace.targets = [MOUSE, EDITOR]
        item = self.dest.controls[0]
        proposal = Proposal(Tool("edit", self.dest, fields={"Subject": item}), edits=(("Subject", item, "Lausanne"),))
        with self.assertRaisesRegex(Problem, "changed"):
            agent.edit(self.views, proposal)
        desktop.perform.assert_not_called()
        self.assertNotEqual(fingerprint(self.views), fingerprint([self.src, Snapshot(EDITOR, [])]))

    def test_a_bad_first_readback_prevents_a_second_edit(self):
        desktop = Mock()
        desktop.observe.return_value = self.dest
        task = SimpleNamespace(desktop=desktop, opts={}, send=Mock(), approve=Mock())
        agent = Agent(task, self.model)
        agent.workspace.targets = [EDITOR]
        edits = tuple((c.name, c, "Updated") for c in self.dest.controls)
        with self.assertRaisesRegex(Problem, "return the requested text"):
            agent.edit([self.dest], Proposal(Tool("edit", self.dest), edits=edits))
        desktop.perform.assert_called_once()

    def test_exact_transfer_is_bound_to_window_and_field(self):
        turn = dict(request="Put that in the subject in Text Editor.", transfer=True, draft="Platform 5")
        self.src.controls.append(field("Subject", idx=2))
        proposal = self.model.propose(turn, self.views, [], set())
        self.assertEqual(proposal.tool.snap.target, EDITOR)
        self.assertEqual(proposal.edits, (("Subject", self.dest.controls[0], "Platform 5"),))
        self.model.client.request.assert_not_called()
        with self.assertRaises(Problem):
            self.model.propose(dict(turn, request="Copy that to Subject."), self.views, [], set())

    def test_source_cannot_become_write_destination(self):
        self.model.client.request.return_value = {"next": "edit "+MOUSE.label}
        with self.assertRaises(Problem):
            self.propose("Use the notes in Mousepad to write a new message in Text Editor.")
        choices = self.model.client.request.call_args.args[0]["format"]["properties"]
        self.assertTrue(set(choices) <= {"Message", "reply"})

    def test_focusing_on_one_source_preserves_the_correction_order(self):
        source = Snapshot(MOUSE, [field("Notes", "The opening is on Friday in Leeds.\n"
                                                "Sara is handling the publicity.")])
        editor = Snapshot(EDITOR, [field("Document")])
        turn = {"request": "Use the notes in Mousepad to write one sentence in Text Editor.",
                "changes": ["Shorten it.", "Well, make it about the city only."]}
        self.model.client.request.side_effect = [{"evidence": "1"}, {"Document": "Leeds."}]
        plan = self.model.propose(turn, [source, editor], [], set())
        self.assertEqual(plan.edits[0][2], "Leeds.")
        for call in self.model.client.request.call_args_list:
            data = call.args[0]["messages"][-1]["content"]
            self.assertIn("User request: " + turn["request"]
                          + "\nUser correction (takes priority): Shorten it."
                          + "\nUser correction (takes priority): Well, make it about the city only.", data)
        self.assertNotIn("publicity", data)

    def test_checklist_uses_the_original_dates_and_no_generated_lines(self):
        notes = ("Venue confirmed.\nDo not send copies before Tuesday.\n"
                 "Jo will deliver the parcel on Monday.")
        source = Snapshot(MOUSE, [field("Document", notes)])
        turn = {"request": "Use the travel plans to make a checklist with two tasks and save it as a note."}
        _, first, second = notes.splitlines()
        self.model.client.request.return_value = {"action_items": [second, first]}
        plan = self.model.propose(turn, [source], [], set(), document=True)
        self.assertEqual(plan.text, "Action items\n\n[ ] Do not send copies before Tuesday.\n"
                                    "[ ] Jo will deliver the parcel on Monday.")
        schema = self.model.client.request.call_args.args[0]["format"]["properties"]
        self.assertEqual(schema["action_items"]["items"]["enum"], notes.splitlines())
        for invalid in ([first, first], [first, second.replace("on Monday", "by Monday")], [first], [],
                        ["new task", first], [{}, first], None):
            self.model.client.request.return_value = {"action_items": invalid}
            with self.assertRaises(Problem):
                self.model.propose(turn, [source], [], set(), document=True)


if __name__ == "__main__":
    unittest.main()
