import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from firminspector.cli import main
from firminspector import guest_probe, runtime_observation as monitor


def test_rebuilt_input_cannot_change_guest_after_hash(tmp_path, monkeypatch):
    original = tmp_path / "target.elf"
    original.write_bytes(b"firmware before the rebuild")
    expected = hashlib.sha256(original.read_bytes()).hexdigest()
    observed = {}

    def configure(snapshot):
        original.write_bytes(b"new firmware")
        observed["config"] = snapshot.read_bytes()
        return {"pair": {}, "code": [], "ram": []}

    class Emulator:
        def __init__(self, argv, **kwargs):
            kernel = Path(argv[argv.index("-kernel") + 1])
            observed["guest"] = kernel.read_bytes()
            (kernel.parent / "gdb.sock").touch()
            self.status = None

        def poll(self):
            return self.status

        def terminate(self):
            self.status = 0

        def wait(self, **kwargs):
            return self.status

    def debugger(argv, env, **kwargs):
        Path(env["FIRMINSPECTOR_PROBE_OUTPUT"]).write_text('{"status":"completed_window"}')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(monitor, "_config", configure)
    monkeypatch.setattr(monitor.shutil, "which", lambda name: name)
    monkeypatch.setattr(guest_probe.subprocess, "Popen", Emulator)
    monkeypatch.setattr(guest_probe.subprocess, "run", debugger)
    result = monitor.observe_tasks(original)
    assert observed["config"] == observed["guest"] == b"firmware before the rebuild"
    assert result["input_sha256"] == expected
    assert result["status"] == "completed_window"


def test_unsupported_input_writes_structured_report(tmp_path):
    image, output = tmp_path / "input.elf", tmp_path / "result.json"
    image.write_bytes(b"truncated")
    assert main(["observe-tasks", str(image), "-o", str(output)]) == 2
    report = json.loads(output.read_text())
    assert report["status"] == "unsupported"
    assert report["input_sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
