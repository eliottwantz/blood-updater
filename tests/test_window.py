"""The window of `updater_window`, opened for real. `SHOTS=dir` leaves pictures of it there, and takes the front for a moment."""
import os, pathlib, subprocess, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Window(unittest.TestCase):
    def test_every_button(self):
        shots = os.environ.get("SHOTS")
        r = subprocess.run([ROOT / "build/window", *([shots] if shots else [])], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
