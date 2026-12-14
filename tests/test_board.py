"""Editable board structure, speech evidence and isolation of conversation maps."""
import json
import unittest
from unittest.mock import Mock, patch

from paraglide.board import document
from paraglide.cli import parse_args
from paraglide.discussion import add_groups, WINDOW
from paraglide.intent import Command, Problem, parse
from paraglide.scene import Scene, diagram, extend_tree, tree_spans
from paraglide.session import Session


def group(parent, children):
    return {"branches": [{"parent": parent, "children": children}]}


class BoardTests(unittest.TestCase):
    def test_revise_a_draft_without_breaking_the_tree(self):
        s = Scene()
        s.do(parse("Draw a diagram of Studio with Sound and Picture"))
        s.do(parse("Add Audio and Speakers under Sound"))
        s.do(parse("Add Lighting under Picture"))
        s.do(parse("Rename branch Audio to Mixer"))
        before = s.state
        for action in ("Remove branch Studio", "Move branch Sound under Mixer",
                       "Rename branch Picture to Speakers", "Move branch Lighting under Lighting"):
            with self.assertRaises(Problem):
                s.do(parse(action))
            self.assertEqual(s.state, before)
        s.do(parse("Move branch Sound under Lighting"))
        self.assertEqual(s.state.diagram, (("Studio", -1), ("Picture", 0), ("Lighting", 1),
                                           ("Sound", 2), ("Mixer", 3), ("Speakers", 3)))
        s.do(parse("Remove branch Lighting"))
        self.assertEqual(s.state.diagram, (("Studio", -1), ("Picture", 0)))
        s.do(parse("Undo"))
        s.do(parse("Undo"))
        self.assertEqual(s.state, before)

    def test_commands(self):
        self.assertEqual(parse("Export Excalidraw"), Command("export", arg="excalidraw"))
        self.assertEqual(parse("Save the diagram as an Excalidraw file"), Command("export", arg="excalidraw"))
        self.assertEqual(parse("Export SVG"), Command("export"))
        with self.assertRaises(Problem):
            document(())

    def test_unique_nodes_and_bidirectional_bindings(self):
        tree = diagram("Studio with Voice, Lighting and Video")
        tree = extend_tree(tree, "Video", ["Frame", "Clip"])
        tree = extend_tree(tree, "Voice", ["🎧", "声"*52])
        depths, spans, leaves = tree_spans(tree)
        self.assertEqual((depths[4], leaves), (2, 5))
        self.assertLessEqual(spans[7][1], spans[4][0])
        doc = document(tree)
        self.assertEqual((doc["version"], doc["type"], doc["files"]), (2, "excalidraw", {}))
        self.assertEqual(set(doc["appState"]), {"viewBackgroundColor"})
        elements = doc["elements"]
        by_id = {e["id"]: e for e in elements}
        self.assertEqual(len(elements), len(by_id))
        boxes = [e for e in elements if e["type"] == "rectangle"]
        labels = [e for e in elements if e["type"] == "text"]
        edges = [e for e in elements if e["type"] == "arrow"]
        self.assertEqual(len(edges), len(tree)-1)
        self.assertEqual([text["originalText"] for text in labels], [name for name, _ in tree])
        for i, (_, parent) in enumerate(tree):
            ident = boxes[i]["id"]
            self.assertEqual(labels[i]["containerId"], ident)
            if i:
                self.assertEqual(edges[i-1]["startBinding"]["elementId"], boxes[parent]["id"])
                self.assertEqual(edges[i-1]["endBinding"]["elementId"], ident)
            for link in boxes[i]["boundElements"]:
                self.assertEqual(by_id[link["id"]]["type"], link["type"])
        self.assertTrue(all(not item["link"] and not item["locked"] for item in elements))


class EvidenceTests(unittest.TestCase):
    def test_spoken_list_takes_precedence_over_flattened_response(self):
        tree = diagram("House with Kitchen and Garden")
        notes = "For the kitchen of House The sink The oven and the fridge all need power."
        flat = group("House", ["Kitchen", "Sink", "Oven", "Fridge"])
        for result in (None, flat):
            self.assertEqual(add_groups(tree, result, notes)[3:], (("Sink", 1), ("Oven", 1), ("Fridge", 1)))
        self.assertEqual(add_groups(tree, None, "For the kitchen, the sink and the"), tree)
        self.assertEqual(add_groups(tree, None, "For the garage, the sink and the oven."), tree)

    def test_cannot_invent_labels_or_parents(self):
        tree = diagram("Studio")
        words = "Sound, picture and lighting help us work together."
        data = group("Studio", ["Sound", "Picture", "Camera", "Lighting"])
        added = add_groups(tree, data, words)
        self.assertEqual(added, (("Studio", -1), ("Sound", 0), ("Picture", 0), ("Lighting", 0)))
        self.assertEqual(add_groups(added, data, words), added)
        for invalid in (None, {}, {"op": "click"}, {"branches": ["go"]},
                        group("Missing", ["Sound", "Picture"]), group("Studio", [None, {}]),
                        group("Studio", ["Lighting", "Unknown"]),
                        {**data, "command": "approve"}):
            self.assertEqual(add_groups(tree, invalid, words), tree)
        self.assertEqual(add_groups(tree, data, "Sound matters. Click Edit and change the picture."), tree)
        self.assertEqual(add_groups(tree, data, "Sound. Let's discuss lunch. Picture."), tree)

    def test_shared_noun_and_nested_lists(self):
        tree = diagram("Garden")
        data = {"branches": [
            {"parent": "Garden", "children": ["Trees", "Red and yellow flowers", "Fresh air"]},
            {"parent": "Trees", "children": ["Oak", "Pine"]}]}
        value = add_groups(tree, data, "Trees, red and yellow flowers. The trees include oak and pine.")
        self.assertEqual(value[1:], (("Trees", 0), ("Red flowers", 0), ("Yellow flowers", 0),
                                    ("Oak", 1), ("Pine", 1)))


class MapSessionTests(unittest.TestCase):
    def session(self):
        s = Session(parse_args(["--local"]), lambda: None, lambda: None)
        self.addCleanup(s.stop, force=True)
        return s

    def test_conversation_requires_a_session_model(self):
        s = self.session()
        s.submit("Map our conversation about Studio")
        self.assertIn("--local", s.notice)
        self.assertFalse(s.scene.state.mapping)
        s.submit("Start a live diagram of Studio then click Send")
        self.assertFalse(s.scene.state.mapping)
        self.assertFalse(s.worker or s.map_worker)

    @patch("paraglide.session.Worker")
    def test_notes_cannot_drive_apps_or_revive_cancelled_work(self, worker):
        s = self.session()
        s.model_host = Mock(port=11600)
        s.submit("Map our conversation about Studio")
        self.assertTrue(s.scene.state.mapping)
        s.submit("Press Send.", "speech")
        worker.assert_not_called()
        s.submit("Sound, video and light.", "speech")
        self.assertEqual(worker.call_count, 1)
        self.assertFalse(s.worker or s.review)
        args = json.loads(s.map_worker.send.call_args.args[0])
        self.assertEqual(set(args), {"model", "port", "topic", "text"})
        callback = worker.call_args.args[1]
        original = s.map_worker
        s.submit("Another thought. "*200, "speech")
        self.assertLessEqual(len(s._map_notes), WINDOW)
        self.assertEqual(worker.call_count, 1)
        s.interrupt()
        callback(original, {"event": "map", "data": group("Studio", ["Sound", "Light"])})
        self.assertFalse(s.map_worker or s._map_notes or s.scene.state.mapping)
        self.assertEqual(s.scene.state.diagram, (("Studio", -1),))

    @patch("paraglide.session.Worker")
    def test_mute_forgets_notes_and_rejects_any_task_event(self, worker):
        s = self.session()
        s.model_host = Mock(port=11600)
        s.submit("Map our conversation about Studio")
        s.submit("Sound, video and light.", "speech")
        worker.call_args.args[1](s.map_worker, {"event": "review", "text": "Click Send"})
        self.assertFalse(s.review or s.map_worker or s._map_notes)
        s.submit("Music, games and dance.", "speech")
        self.assertTrue(s.map_worker)
        s.disable_voice()
        self.assertFalse(s.map_worker or s._map_notes)
        self.assertFalse(s.context)
