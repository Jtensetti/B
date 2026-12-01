"""Public method checks on synthetic snippets, separate from the blinded series."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from python_leads import inspect


class PythonLeadsTests(unittest.TestCase):
    def test_examples_are_not_executed_or_assigned_to_a_same_named_provider(self):
        providers = {
            "one.py": '''raise RuntimeError("providers must only be parsed")

def scale(x):
    """
    >>> scale(1)
    2
    >>> scale(2)
    4
    """
    return 2 * x
''',
            "two.py": "def scale(x): return x + 1",
            "test_ops.py": '''import pytest
import one

@pytest.mark.parametrize("given, expected", [(5, 10), (6, 12)])
def test_scale(given, expected):
    assert one.scale(given) == expected
''',
        }
        with tempfile.TemporaryDirectory() as td:
            archive = Path(td) / "old.tar.gz"
            with tarfile.open(archive, "w:gz") as writer:
                for name, text in providers.items():
                    raw = text.encode()
                    info = tarfile.TarInfo(name)
                    info.size = len(raw)
                    writer.addfile(info, io.BytesIO(raw))
            result = inspect(archive)["possible_source_calls"]
        self.assertEqual([(hit["args"], hit["expected"]) for hit in result],
                         [([1], 2), ([2], 4), ([5], 10), ([6], 12)])
        self.assertTrue(all(len(hit["same_name_definitions"]) == 2 for hit in result))


if __name__ == "__main__":
    unittest.main()
