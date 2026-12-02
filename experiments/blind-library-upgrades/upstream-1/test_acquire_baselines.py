import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from acquire_baselines import fetch


class BaselineArchiveTests(unittest.TestCase):
    def setUp(self):
        self.payload = b"original"
        self.record = {
            "url": "https://snapshot.debian.org/archive/debian/20230612T000000Z/pool/main/a/a/a.tar.xz",
            "size": len(self.payload),
            "sha256": hashlib.sha256(self.payload).hexdigest(),
        }

    def test_pool_must_match_original_bytes(self):
        with tempfile.TemporaryDirectory() as work, patch(
            "acquire_baselines.urlopen",
            side_effect=[io.BytesIO(b"X" * len(self.payload)), io.BytesIO(self.payload)],
        ) as server:
            cache = Path(work)
            self.assertEqual(fetch(self.record, cache), "verified")
            self.assertEqual(fetch(self.record, cache), "cached")
            self.assertEqual(server.call_count, 2)
            self.assertEqual(server.call_args_list[1].args[0].full_url,
                             "https://deb.debian.org/debian/pool/main/a/a/a.tar.xz")
            self.assertEqual((cache / self.record["sha256"]).read_bytes(), self.payload)

    def test_all_unverified_sources_leave_no_object(self):
        with tempfile.TemporaryDirectory() as work, patch(
            "acquire_baselines.urlopen", side_effect=lambda *a, **k: io.BytesIO(b"wrong")
        ):
            cache = Path(work)
            with self.assertRaisesRegex(ValueError, "No matching old source archive"):
                fetch(self.record, cache)
            self.assertEqual(list(cache.iterdir()), [])
