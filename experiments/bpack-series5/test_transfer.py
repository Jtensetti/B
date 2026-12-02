import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from transfer import CASES, stage


class TransferTests(unittest.TestCase):
    def test_partial_and_corrupt_copies_never_reach_the_client(self):
        env = {"GITHUB_RUN_ID": "9", "GITHUB_SHA": "a" * 40,
               "STUDY_PLATFORM": "test", "GITHUB_REPOSITORY": "example/repo"}
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, env):
            root = Path(work)
            data = b"sealed bytes"
            cases = {name: {"space": {"bytes": len(data)}, "sha256": hashlib.sha256(data).hexdigest()}
                     for name in CASES}
            (root / "deliveries.json").write_text(json.dumps(
                {"run_id": 9, "revision": env["GITHUB_SHA"], "attempt": 1, "cases": cases}))
            for name in CASES:
                (root / (name + ".bpack")).write_bytes(data)
            (root / "scipy.bpack").unlink()
            (root / "rust.bpack").write_bytes(b"X" * len(data))

            def download(args, **kwargs):
                name = args[args.index("--name") + 1].removeprefix("sealed-program-")
                destination = Path(args[args.index("--dir") + 1]) / (name + ".bpack")
                destination.write_bytes(data if name == "scipy" else b"short")
                return type("Exit", (), {"returncode": 0})()

            receipt = root / "transfer.json"
            with patch("transfer.subprocess.run", side_effect=download) as calls:
                stage(root, receipt)
            rows = json.loads(receipt.read_bytes())["cases"]
            self.assertEqual(calls.call_count, 3)
            self.assertEqual((root / "scipy.bpack").read_bytes(), data)
            self.assertFalse((root / "rust.bpack").exists())
            self.assertEqual([x for x in CASES if not rows[x]["received"]], ["rust"])
            self.assertEqual(len(rows["numpy"]["transfer_attempts"]), 1)
