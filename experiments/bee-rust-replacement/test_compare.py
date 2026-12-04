"""Regression for a Linux measurement artifact, not for benchmark rankings."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from compare import build_meter, observe


@unittest.skipUnless(sys.platform == "linux" and shutil.which("cc"), "Linux and cc required")
class MeterTest(unittest.TestCase):
    def test_driver_memory_does_not_count_as_child_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            meter = build_meter(root)
            payload = root / "input"
            payload.write_bytes(b"")
            binary = Path(shutil.which("true") or "/bin/true")
            baseline = observe(meter, binary, payload, root)
            ballast = bytearray(80 * 1024 * 1024)
            measured = observe(meter, binary, payload, root)
            self.assertEqual(len(ballast), 80 * 1024 * 1024)
            self.assertEqual(baseline[:3], (0, b"", b""))
            self.assertEqual(measured[:3], baseline[:3])
            self.assertLess(abs(measured[3]["peak_process_rss_kib"]
                                - baseline[3]["peak_process_rss_kib"]), 16 * 1024)
