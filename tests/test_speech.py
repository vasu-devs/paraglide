"""Voice startup and decoder errors must reach the launcher before another command."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from paraglide import cli, speech


class DecoderFailureTests(unittest.TestCase):
    def invoke(self, *arguments, error=None, stream=False):
        whisper = Mock()
        modules = {"onnxruntime": Mock(), "numpy": Mock(), "faster_whisper": whisper}
        output = io.StringIO()
        with (patch.dict(os.environ), patch.dict(sys.modules, modules),
              patch.object(sys, "argv", ["speech.py", *arguments]),
              patch.object(speech, "cuda_libraries") as cuda,
              patch.object(speech, "transcribe", side_effect=error) as decode,
              patch.object(speech, "source", return_value=contextlib.nullcontext(None)) as source,
              patch.object(speech, "probabilities", return_value=[(b"", .9), (b"", .9)]),
              contextlib.redirect_stdout(output)):
            code = speech.main()
        self.assertEqual(source.called, stream)
        self.assertEqual(cuda.called, "cuda" in arguments)
        whisper.WhisperModel.assert_called_once()
        self.assertTrue(whisper.WhisperModel.call_args.kwargs["local_files_only"])
        decode.assert_called_once()
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_doctor_exercises_the_decoder_without_requesting_input(self):
        for device in ("cpu", "cuda"):
            with self.subTest(device=device):
                code, events = self.invoke("--device", device, "--load-only")
                self.assertEqual((code, events), (0, [{"event": "available"}]))

    def test_missing_gpu_runtime_never_opens_input(self):
        code, events = self.invoke("--device", "cuda", error=RuntimeError("libcublas.so.12 missing"))
        self.assertEqual(code, 1)
        self.assertEqual([e["event"] for e in events], ["error"])
        self.assertIn("bin/setup-cuda", events[0]["text"])

    def test_gpu_memory_error_keeps_the_diagnostic_actionable(self):
        code, events = self.invoke("--device", "cuda", "--load-only",
                                   error=RuntimeError("CUDA out of memory"))
        self.assertEqual(code, 1)
        self.assertIn("--device cpu", events[0]["text"])
        self.assertIn("memory", events[0]["text"])

    def test_thread_failure_on_last_segment_exits_nonzero_once(self):
        code, events = self.invoke("--wav", "clip.wav", error=RuntimeError("sensitive"), stream=True)
        self.assertEqual(code, 1)
        self.assertEqual([e["event"] for e in events], ["listening", "start", "error"])
        self.assertNotIn("sensitive", events[-1]["text"])


class DoctorTests(unittest.TestCase):
    def test_positive_receipt_and_exit_code_are_both_required(self):
        cfg = cli.parse_args(["doctor", "--device", "cuda", "--check-voice"])
        for code, output, expected in (
            (0, '{"event":"available"}', True),
            (1, '{"event":"available"}', False),
            (0, '{"event":"error","text":"miss"}', False),
            (0, '', False),
        ):
            with self.subTest(code=code, output=output), patch(
                    "paraglide.cli.subprocess.run",
                    return_value=subprocess.CompletedProcess([], code, output)) as runner:
                self.assertEqual(cli.check_voice(cfg)[0], expected)
                argv = runner.call_args.args[0]
                self.assertEqual(argv[argv.index("--device")+1], "cuda")
                self.assertIn("--load-only", argv)
