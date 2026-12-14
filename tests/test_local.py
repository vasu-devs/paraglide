"""Local model discovery cannot construct a registry request or path from a prompt."""
from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from paraglide.cli import parse_args
from paraglide.intent import Problem
from paraglide.local import DEFAULT_MODEL, manifest_name, prepare


TEXT = "custom:local"


class Models(unittest.TestCase):
    def test_options(self):
        self.assertFalse(parse_args([]).local)
        with patch.dict("os.environ", PARAGLIDE_MODEL=""):
            self.assertEqual(parse_args(["--local"]).model, DEFAULT_MODEL)
            self.assertEqual(parse_args(["control", "--vision", "--local"]).model, DEFAULT_MODEL)
        self.assertEqual(parse_args(["--port", "12345", "--model", "custom"]).port, 12345)
        for argv in (["--local", "--port", "11434"], ["--local", "--video", "film.mp4"],
                     ["--local", "--model", "no-tag"], ["--local", "--model", "large:cloud"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args(argv)
        for name in ("../models", "../open:1", "a:..", "a:-cloud", "http://outside", "a:1\x00",
                     "a:cloud", "model:large-cloud", "host/name:latest"):
            with self.assertRaises(Problem):
                manifest_name(name)

    def test_expose_one_manifest_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, dest = root/"source", root/"dest"
            path = manifest_name(TEXT)
            data = b"model data"
            digest = hashlib.sha256(data).hexdigest()
            layer = {"digest":"sha256:"+digest, "size":len(data)}
            doc = {"schemaVersion":2, "config":layer, "layers":[layer]}
            (source/path).parent.mkdir(parents=True)
            (source/path).write_text(json.dumps(doc))
            (source/path).with_name("unrelated").write_text("other")
            blob = Path("blobs")/("sha256-"+digest)
            (source/blob).parent.mkdir()
            (source/blob).write_bytes(data)
            prepare(TEXT, dest, [source])
            self.assertEqual((dest/path).read_bytes(), (source/path).read_bytes())
            self.assertFalse((dest/path).with_name("unrelated").exists())
            self.assertTrue((dest/blob).is_symlink())
            self.assertEqual((dest/blob).resolve(), source/blob)
            (dest/blob).unlink()
            self.assertEqual((source/blob).read_bytes(), data)
            (source/blob).write_bytes(b"short")
            with self.assertRaises(Problem):
                prepare(TEXT, root/"truncated", [source])
            doc["layers"] = [{"digest":"../config", "size":1}]
            (source/path).write_text(json.dumps(doc))
            with self.assertRaises(Problem):
                prepare(TEXT, root/"bad", [source])
            with self.assertRaises(Problem):
                prepare(DEFAULT_MODEL, root/"absent", [source])
