"""Exercise the actual production writer, native assembler and registered size auditor."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1]), str(HERE.parent / "bpack-series3")]
from assemble import space
from b_lang.bpack import _archive
from profiles import PROFILES, Profile


class EndToEndStorage(unittest.TestCase):
    def test_writer_combine_audit(self):
        engine = os.environ["BVM"]
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            stage = root / "payload"
            stage.mkdir()
            # The payload is unrelated to every study client.
            data = bytes(range(251)) * 10000
            (stage / "sample").write_bytes(data)
            reference = len(zlib.compress(data, level=6, wbits=-15))
            for profile in (Profile.ZSTD, Profile.DEFLATE):
                parts = []
                for arch in ("amd64", "arm64"):
                    target = dict(os="linux", arch=arch, entry="sample", args=[])
                    output = root / (arch + ".bpack")
                    _archive(stage, output, "0.37", target, [], storage=profile.storage)
                    parts.append(output)
                combined = root / "combined.bpack"
                subprocess.run([engine, "combine", "-o", str(combined), *map(str, parts)], check=True)
                for case, registered in PROFILES.items():
                    with self.subTest(case=case, storage=profile.storage):
                        if registered != profile:
                            with self.assertRaises(ValueError):
                                space(combined, case)
                        else:
                            measured = space(combined, case)
                            self.assertEqual(measured["deflate6_reference"], reference)
                            self.assertEqual(measured["bytes"], combined.stat().st_size)
                combined.unlink()

            source = root / "unrelated.bee"
            source.write_text('print 173\n')
            compact = root / "portable.bpack"
            subprocess.run([engine, "build", str(source), "--target", "bpack", "-o", str(compact)], check=True)
            self.assertEqual(space(compact, "pure")["framing_bytes"], 6)
            for case in set(PROFILES) - {"pure"}:
                with self.assertRaises(ValueError):
                    space(compact, case)
            raw = bytearray(compact.read_bytes())
            raw[-1] ^= 1
            compact.write_bytes(raw)
            with self.assertRaises(ValueError):
                space(compact, "pure")


if __name__ == "__main__":
    unittest.main()
