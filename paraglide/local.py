"""Optional per-session Ollama host using one already-installed model."""
from __future__ import annotations

from contextlib import suppress
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time

from .intent import Problem

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "qwen3-vl:2b-instruct"
VISION_STORE = ROOT/".paraglide"/"vision"
AGENT_MODEL = "qwen3:4b-instruct"
AGENT_STORE = ROOT/".paraglide"/"agent"


def manifest_name(model):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,95}:[a-z0-9][a-z0-9._-]{0,79}", model):
        raise Problem("Use an installed Ollama library name with a tag, like qwen2.5:3b-instruct.")
    if model.endswith(("-cloud", ":cloud")):
        raise Problem("Choose a locally installed model.")
    return Path("manifests/registry.ollama.ai/library").joinpath(*model.split(":"))


def locations():
    if os.getenv("OLLAMA_MODELS"):
        yield Path(os.environ["OLLAMA_MODELS"]).expanduser().absolute()
    yield VISION_STORE
    yield AGENT_STORE
    yield Path.home()/".ollama/models"


def prepare(model, dest, stores=None):
    """Expose only the selected manifest. All server writes go to a temporary home."""
    name = manifest_name(model)
    for store in locations() if stores is None else stores:
        if (store/name).is_file():
            break
    else:
        if model == AGENT_MODEL:
            raise Problem("Install the local agent with bin/setup-model --agent first.")
        raise Problem(f"Install {model} first. See README.md for local models.")
    source = store/name
    try:
        if source.stat().st_size > 65536:
            raise ValueError
        raw = source.read_bytes()
        doc = json.loads(raw)
        if doc["schemaVersion"] != 2 or not 1 <= len(doc["layers"]) <= 40:
            raise ValueError
        (dest/"blobs").mkdir(parents=True, mode=0o700)
        for entry in [doc["config"], *doc["layers"]]:
            digest = entry["digest"]
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise ValueError
            relative = Path("blobs")/digest.replace(":", "-")
            blob = (store/relative).resolve(strict=True)
            if not blob.is_file() or blob.stat().st_size != entry["size"]:
                raise ValueError
            if not (dest/relative).exists():
                (dest/relative).symlink_to(blob)
        (dest/name).parent.mkdir(parents=True, mode=0o700)
        (dest/name).write_bytes(raw)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        raise Problem(f"Couldn't verify the installed files for {model}. Check the model store.") from None
    return "sha256:"+hashlib.sha256(raw).hexdigest()


class ModelHost:
    """Own a loopback process group for this app only. No daemon discovery or pulls."""
    def __init__(self, model, device="auto"):
        binary = shutil.which("ollama")
        if not binary:
            raise Problem("Install Ollama to run a local model.")
        self.process = self.temp = None
        self.model = model
        self._warming = None
        try:
            self.temp = tempfile.TemporaryDirectory(prefix="paraglide-model-")
            home = Path(self.temp.name)
            digest = prepare(model, home/"models")
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self.port = probe.getsockname()[1]
            env = {
                "HOME": str(home), "TMPDIR": str(home), "XDG_CACHE_HOME": str(home/"cache"),
                "PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8",
                "OLLAMA_HOST": f"127.0.0.1:{self.port}", "OLLAMA_MODELS": str(home/"models"),
                "OLLAMA_NO_CLOUD": "1", "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_NOPRUNE": "1",
                "OLLAMA_MAX_LOADED_MODELS": "1", "OLLAMA_KEEP_ALIVE": "2m",
                "OMP_NUM_THREADS": "2",
            }
            for key in ("CUDA_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES",
                        "GGML_VK_VISIBLE_DEVICES"):
                if device == "cpu":
                    env[key] = "-1"
                elif key in os.environ:
                    env[key] = os.environ[key]
            self.process = subprocess.Popen([binary, "serve"], env=env, cwd=home,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, start_new_session=True)
            cpus = sorted(os.sched_getaffinity(0))
            if len(cpus) > 2:
                os.sched_setaffinity(self.process.pid, cpus[::2][:2])
            self.wait_until_ready(model, digest)
        except BaseException as exc:
            self.close()
            if isinstance(exc, OSError):
                raise Problem(f"Couldn't start local inference. {exc}") from None
            raise

    def running(self):
        return self.process and self.process.poll() is None

    def warm(self):
        """Begin loading during a conversation, without sending a prompt or any user data."""
        if not self.running() or (self._warming and self._warming.is_alive()):
            return

        def load():
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
            try:
                request = {"model": self.model, "stream": False,
                           "options": {"num_ctx": 4096, "num_thread": 2}}
                conn.request("POST", "/api/generate", json.dumps(request),
                             {"Content-Type": "application/json"})
                conn.getresponse().read(4096)
            except (http.client.HTTPException, OSError):
                pass  # A normal request still reports any model errors.
            finally:
                conn.close()

        self._warming = threading.Thread(target=load, name="map-load", daemon=True)
        self._warming.start()

    def wait_until_ready(self, name, digest):
        deadline = time.monotonic()+9
        while self.running() and time.monotonic() < deadline:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=.45)
            try:
                conn.request("GET", "/api/tags")
                response = conn.getresponse()
                models = json.loads(response.read(65536))["models"]
                if (response.status == 200 and self.running() and len(models) == 1
                        and models[0]["name"] == name
                        and models[0]["digest"].removeprefix("sha256:") == digest.split(":")[1]):
                    return
                break
            except (OSError, http.client.HTTPException):
                time.sleep(.08)
            except (AttributeError, TypeError, ValueError, KeyError, IndexError):
                break
            finally:
                conn.close()
        raise Problem("The temporary Ollama server didn't confirm the selected local model.")

    def close(self):
        if self.running():
            with suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGTERM)
            try:
                self.process.wait(3)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()
        self.process = None
        if self._warming:
            self._warming.join(timeout=1)
            self._warming = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None
