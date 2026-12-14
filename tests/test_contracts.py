"""Offline contracts. The separate Broadway tests exercise real processes."""
import queue
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from paraglide.controls import (Control, Rect, Snapshot, Target, needs_review,
                                validate_action)
from paraglide.intent import Command, Problem, parse, sequence, spoken
from paraglide.planner import Planner, parse_step
from paraglide.scene import Scene, State
from paraglide.speech import Gate, decode_queue
from paraglide.task import Task, mark_for
from paraglide.web import origin


class Words(unittest.TestCase):
    def test_demo(self):
        scene = Scene()
        for phrase, op in (
            ("Hey ParaGlide, can you hear me?", "hear"),
            ("Cool, can you actually write that in red?", "style"),
            ("Can you make it way bigger?", "size"),
        ):
            cmd, = spoken(phrase)
            self.assertEqual(cmd.op, op)
            scene.do(cmd)
        self.assertGreater(scene.state.scale, 2)
        self.assertEqual(scene.state.ink, "#FF5263")
        self.assertTrue(scene.state.text)
        scene.do(spoken("Okay, nice. Get rid of that. As you can see, here we are.")[0])
        self.assertEqual(scene.state, State())

    def test_quote_boundaries(self):
        steps = sequence('Set Subject to "Ping then wait" then type "A and then B" in Message')
        self.assertEqual(steps, [Command("fill", "Subject", "Ping then wait"), Command("fill", "Message", "A and then B")])
        self.assertEqual(sequence("Write See you then click send")[0].text, "See you then click send")
        self.assertEqual(parse("Type “three in a row”").text, "three in a row")
        self.assertEqual(parse("type ¡Hola!").text, "¡Hola!")
        self.assertEqual(parse('Type "in a row" in Message'), Command("fill", "Message", "in a row"))
        self.assertEqual(sequence("Set Body to 'go then stop' then click Send"),
                         [Command("fill", "Body", "go then stop"), Command("click", "Send")])

    def test_natural_requests(self):
        self.assertEqual(parse("What I'd like you to do is draw a school clock.").op, "clock")
        self.assertEqual(parse("Could you use the word hello in a poem?").op, "ask")
        self.assertEqual(parse("Make a file. I want it to be a square.").op, "ask")
        self.assertEqual(parse("Write it to Jo."), Command("fill", "Recipient", "Jo"))
        self.assertEqual(parse("Send it."), Command("click", "Send"))
        self.assertEqual(sequence("Make the subject Update and write, Hi Jo, then click send."),
                         [Command("fill", "Subject", "Update"), Command("fill", "Body", "Hi Jo, then click send.")])
        self.assertEqual(sequence('Set Subject to "Project and write a story"'),
                         [Command("fill", "Subject", "Project and write a story")])

    def test_wake_phrase(self):
        self.assertFalse(spoken("set Subject to hello", "glide"))
        self.assertFalse(spoken("glider launch", "glide"))
        self.assertEqual(spoken("Hey, Glide, please draw a clock.", "glide")[0].op, "clock")
        self.assertEqual(spoken("Stop!", "glide")[0].op, "stop")
        self.assertEqual(spoken("Please end the session.", "glide"), [Command("quit")])
        self.assertEqual(spoken("End the call, please!", "glide"), [Command("quit")])

    def test_interrupt_precedes_action(self):
        self.assertEqual(sequence("click send then stop"), [Command("stop")])
        for text in ("Cancel the task.", "Please stop.", "Stop, please!", "Cancel this task"):
            self.assertEqual(spoken(text, "glide"), [Command("stop")])
        for text in ("Please don't click the yellow circle.", "Do not send this message",
                     "Wait, don’t continue.", "Click Send then never press Enter"):
            self.assertEqual(spoken(text), [Command("stop")])
        self.assertEqual(sequence('Type "Do not click Send"'), [Command("append", "", "Do not click Send")])
        self.assertFalse(spoken("Please don't click", "glide"))
        self.assertEqual(sequence("click send then some ambiguous clause")[0].op, "ask")
        with self.assertRaises(Problem):
            sequence(" then ".join(["click Send"]*13))

    def test_no_implicit_shell(self):
        for text in ("$(touch nope)", "run sudo reboot", "os.system()", "yes send it"):
            self.assertEqual(parse(text).op, "ask")

    def test_web_origins(self):
        self.assertEqual(origin("https://Example.test/form"), ("example.test", 443))
        self.assertEqual(origin("https://example.test:8443/"), ("example.test", 8443))
        for address in ("https://u:pass@example.test", "https://foo\\bar.test/", "file:///tmp/doc",
                        "https://example.test:0", "http://example.test", "data:text/plain,hello", "https:///"):
            with self.assertRaises(Problem):
                origin(address)

    def test_readable_colors(self):
        scene = Scene()
        scene.do(parse("say hello"))
        scene.do(parse("make the background white"))
        self.assertNotEqual(scene.state.ink, scene.state.paper)
        scene.do(parse("make it red"))
        scene.do(parse("undo"))
        self.assertEqual(scene.state.paper, "#FFFFFF")

    def test_geometry_and_undo(self):
        scene = Scene()
        for text in ("label Draft at 35 25", "arrow from 35 26 to 78 80", "circle at 78 80"):
            scene.do(parse(text))
        self.assertEqual([m.kind for m in scene.state.marks], ["label","arrow","circle"])
        scene.do(parse("undo"))
        self.assertEqual(len(scene.state.marks), 2)
        with self.assertRaises(Problem):
            scene.do(parse("circle at 120 80"))

    def test_edit_diagram(self):
        s = Scene()
        s.do(parse("Draw a diagram of Client with Voice, Text and Vision"))
        s.do(parse("Add microphone and model under Voice"))
        self.assertEqual(s.state.diagram[-1], ("model", 1))
        with self.assertRaises(Problem):
            s.do(parse("add monitor under network"))

    def test_railway(self):
        s = Scene()
        s.do(parse("Draw a clock"))
        s.do(parse("Show ideas for a Swiss railway clock"))
        s.do(parse("Apply those"))
        self.assertTrue(s.advance())
        self.assertTrue(s.advance())
        self.assertFalse(s.advance())
        self.assertEqual(s.state.clock, "railway")

    def test_live_map(self):
        s = Scene()
        s.do(parse("Start a live mind map of Shipping"))
        s.listen_to_map("The two stages are build and release. Build requires some thought.")
        s.listen_to_map("Build includes tests and packaging. Under release we have tags and notes.")
        self.assertEqual(s.state.diagram[-4:], (("tests", 1), ("packaging", 1), ("tags", 2), ("notes", 2)))
        s.listen_to_map("Build includes tests. Unknown includes secrets.")
        self.assertEqual(len(s.state.diagram), 7)
        s.do(parse("Finish the diagram"))
        s.listen_to_map("Release includes announcements.")
        self.assertEqual(len(s.state.diagram), 7)

    def test_checklist(self):
        s = Scene()
        s.do(parse("Make a checklist of prepare, draft and review"))
        s.do(parse("Check off draft"))
        self.assertEqual(s.state.checklist, (("prepare", False), ("draft", True), ("review", False)))


class Grounding(unittest.TestCase):
    def setUp(self):
        self.field = Control(1, "field", "Subject", "text", ("fill","append"), Rect(500,30,40,50))
        self.send = Control(2, "send", "Send", "button", ("click",), Rect(200,100,100,40))
        self.snap = Snapshot(Target(100,"root","Example","Draft"), [self.field,self.send], Rect(0,0,640,480))
        self.screen = Rect(0,0,800,600)

    def test_no_fuzzy_mutation(self):
        self.assertEqual(self.snap.resolve(parse("click the Send button")), self.send)
        with self.assertRaises(Problem):
            self.snap.resolve(parse("click Sen"))
        self.snap.controls.append(replace(self.send, path="other", id=3))
        with self.assertRaises(Problem):
            self.snap.resolve(parse("click Send"))

    def test_numbers_vs_digits(self):
        digit = Control(3,"key","2","button",("click",))
        self.snap.controls.append(digit)
        self.assertEqual(self.snap.resolve(parse("press 2")), digit)
        self.assertEqual(self.snap.resolve(parse("press #2")), self.send)
        self.assertEqual(self.snap.resolve(parse("press number two")), self.send)
        self.assertEqual(spoken("Show the controls."), [Command("inspect")])
        self.assertEqual(spoken('Type "number one, then twenty-three."'),
                         [Command("append", "", "number one, then twenty-three.")])
        self.assertEqual(spoken('Set number one to "number two"'),
                         [Command("fill", "number one", "number two")])

    def test_numbers_are_bound_to_the_visible_document(self):
        self.snap.truncated = True
        fake = SimpleNamespace(observe=lambda _: self.snap, perform=lambda *args: "activated")
        updates = []
        task = Task(fake, {"screen":[0,0,800,600]}, lambda *a, **k:None, updates.append)
        for label in ("number two", "# 2", "NumbER   2", "＃２"):
            with self.subTest(label=label), self.assertRaisesRegex(Problem, "numbers changed"):
                task.execute(parse(f"click {label}"))
        self.assertFalse(updates)
        task.run(spoken("Show the controls."))
        self.snap.target = replace(self.snap.target, title="Other draft")
        with self.assertRaisesRegex(Problem, "numbers changed"):
            task.run(spoken("Click number two."))
        self.assertFalse(updates)
        task.run(spoken("Show the controls."))
        task.run(spoken("Click number two."))
        self.assertEqual(len(updates), 1)
        self.assertIn("Send", updates[0])
        with self.assertRaisesRegex(Problem, "numbers changed"):
            task.run(spoken("Click number two."))

    def test_compose_field_aliases(self):
        target = replace(self.field, name="Message body")
        self.snap.controls.append(target)
        self.assertEqual(self.snap.resolve(parse("Set Body to hello")), target)
        self.snap.controls.append(replace(self.field, name="Message"))
        with self.assertRaises(Problem):
            self.snap.resolve(parse("Set Body to hello"))

    def test_recheck_catches_relabel_and_replacement(self):
        for change in (dict(name="Other"), dict(value="typing"), dict(path="other"), dict(ops=())):
            with self.assertRaises(Problem):
                self.snap.recheck(replace(self.field, **change))

    def test_permissions(self):
        for source in ("model", "text", "speech"):
            for name in ("send", "Publish", "place order", "confirm", "Delete draft", "Accept", "unknown"):
                self.assertTrue(needs_review(Command("click"), replace(self.send, name=name), source, True))
        self.assertTrue(needs_review(parse("set Subject to new"), self.field, "model", True))
        self.assertTrue(needs_review(parse("set Subject to new"), self.field, "speech"))
        self.assertFalse(needs_review(parse("set Subject to new"), self.field, "text"))
        self.assertTrue(needs_review(parse("set Subject to new"), replace(self.field, value="old"), "text"))

    def test_slider_bounds(self):
        slider = replace(self.field, ops=("set",))
        for val in ("nan", "-inf", "garbage"):
            with self.assertRaises(Problem):
                validate_action(Command("set", text=val), slider)

    def test_screen_transform(self):
        shifted = Rect(480,-20,800,500)
        mark = mark_for(self.field, shifted)
        self.assertEqual(mark["box"], [.025, .1, .05, .1])
        with self.assertRaises(Problem):
            mark_for(self.send, shifted)

    def test_control_characters(self):
        with self.assertRaises(Problem):
            validate_action(Command("fill", text="x\x1by"), self.field)

    def test_model_schema(self):
        for result in (None, {}, ["click",2], {"action":"shell","id":0,"value":"echo"},
                       {"action":"click","id":2,"value":"","extra":1},
                       {"action":"click","id":1,"value":""}, {"action":"fill","id":True,"value":"x"},
                       {"action":"click","id":-1,"value":""},{"action":"click","id":999,"value":""},
                       {"action":"region","id":0,"value":"0,20,20,20"}):
            with self.assertRaises(Problem):
                parse_step(result, self.snap)
        self.assertEqual(parse_step({"action":"fill","id":1,"value":"Hi"}, self.snap),
                         Command("fill","#1","Hi"))
        self.assertEqual(parse_step({"action":"set","id":1,"value":"Hi"}, self.snap),
                         Command("fill","#1","Hi"))
        with self.assertRaises(Problem):
            parse_step({"action":"set","id":2,"value":"Hi"}, self.snap)

    def test_guidance_cannot_write(self):
        p = Planner("model")
        with patch.object(p, "request", return_value={"action":"click","id":2,"value":""}):
            for goal in ("Where do I submit?", "What is selected?", "Could you point to Send?"):
                with self.assertRaises(Problem):
                    p.step(goal, self.snap, [], [], self.screen)

    def test_images_are_opt_in_and_bounded(self):
        result = {"action":"region","id":0,"value":"30,50,500,200"}
        self.assertEqual(parse_step(result, self.snap, True).op, "region")
        for value in ("0,0,12", "-1,0,2,2", "900,0,500,200", "0,0,nan,2", "100,200,0,0"):
            with self.assertRaises(Problem):
                parse_step({**result,"value":value}, self.snap, True)

    def test_model_cannot_repeat_append(self):
        class Fake:
            def __init__(self, snap):
                self.snap, self.changes = snap, 0
            def observe(self, target):
                return self.snap
            def perform(self, cmd, control):
                self.changes += 1
                self.snap.controls[0] = replace(control, value=control.value+cmd.text)
                return "ok"
        fake = Fake(self.snap)
        task = Task(fake, {"screen":[0,0,800,600], "model":"local"}, lambda *a,**k:None, lambda _:None)
        with patch.object(Planner,"step",return_value=Command("append","#1","hello")):
            with self.assertRaises(Problem):
                task.execute(Command("ask",text="Draft a subject"))
        self.assertEqual(fake.changes, 1)


class VoiceBoundary(unittest.TestCase):
    def queued(self, text):
        pending = queue.Queue()
        for i in range(3):
            pending.put(([i], float(i), time.monotonic(), float(i)+.5))
        pending.put(None)
        cfg = SimpleNamespace(wav=False, realtime=False)
        with patch("paraglide.speech.transcribe", side_effect=[(s, 100) for s in text]), \
             patch("paraglide.speech.publish") as publish:
            decode_queue(pending, None, cfg)
        return [(call.args[0], call.args[1]) for call in publish.call_args_list]

    def test_queued_directions(self):
        self.assertEqual(self.queued(["Up.", "Left, right."]), [("Up.", 0), ("Left, right.", 1)])
        self.assertEqual(self.queued(["Left.", "Down stop.", "Down.", "Stop."]),
                         [("Left.", 0), ("Down.", 1), ("Stop.", 2)])

    def test_unrelated_speech_stays_separate(self):
        self.assertEqual(self.queued(["Type", "hello", "there"]), [("Type", 0), ("hello", 1), ("there", 2)])

    def test_stale_audio_never_decoded(self):
        pending = queue.Queue()
        pending.put(([1], 0, time.monotonic()-10, 1))
        pending.put(None)
        with patch("paraglide.speech.emit") as emit:
            decode_queue(pending, None, SimpleNamespace(wav=False))
            emit.assert_called_once_with("skipped")

    def test_silence_and_noise(self):
        gate = Gate()
        for p in [.01,.95,.01,.1] * 50:
            self.assertEqual(gate.feed(b"",p), (None,None))

    def test_preroll_and_short_pause(self):
        gate = Gate(192)
        events = []
        for i, prob in enumerate([0.]*6+[.99]*6+[.1]*4+[.89]*4+[.1]*6):
            event, frames = gate.feed(i,prob)
            if event:
                events.append((event,frames))
        self.assertEqual(events, [("start",None),("end",list(range(26)))])
        self.assertIsNone(gate.finish())


if __name__ == "__main__":
    unittest.main()
