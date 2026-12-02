import ctypes
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from setup_io import EVENTS, reset, setup_operation, write


class SetupTests(unittest.TestCase):
    def test_reset_and_receipt(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            cache = root / "cache"
            for value in (b"first", b"second"):
                reset(cache)
                self.assertFalse(os.path.lexists(cache))
                cache.mkdir()
                (cache / "answer").write_bytes(value)
                write(root / "raw.json", {"value": value.decode()})
            self.assertEqual(json.loads((root / "raw.json").read_bytes()), {"value": "second"})

    def test_permanent_setup_errors_propagate(self):
        def unavailable():
            raise FileNotFoundError("missing receipt directory")

        with self.assertRaises(FileNotFoundError):
            setup_operation("test", unavailable)

    def test_a_persistently_locked_path_fails(self):
        def locked():
            error = PermissionError("locked")
            error.winerror = 32
            raise error

        with patch("setup_io.time.monotonic", side_effect=[100, 106]):
            with self.assertRaises(PermissionError):
                setup_operation("test", locked)

    @unittest.skipUnless(os.name == "nt", "requires Windows share modes")
    def test_real_windows_handle_withholds_delete_sharing(self):
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                           wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        with TemporaryDirectory() as work:
            path = Path(work) / "raw.json"
            write(path, {"original": True})
            handle = create(str(path), 0x80000000, 1, None, 3, 0x80, None)
            self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
            start = len(EVENTS)
            released = False

            def release_on_first_sharing_error(_):
                nonlocal released
                self.assertFalse(released)
                self.assertTrue(close(handle))
                released = True

            try:
                with patch("setup_io.time.sleep", side_effect=release_on_first_sharing_error):
                    write(path, {"updated": True})
            finally:
                if not released:
                    close(handle)
            self.assertEqual(json.loads(path.read_bytes()), {"updated": True})
            self.assertTrue(any(event["operation"] == "checkpoint receipt" for event in EVENTS[start:]))


if __name__ == "__main__":
    unittest.main()
