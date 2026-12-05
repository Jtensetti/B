from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from b_lang.bpack_python import _stable_base_library
from b_lang.types import BError


def write_base(path, names):
    with ZipFile(path, "w") as archive:
        archive.comment = b"python startup"
        for name in names:
            meta = ZipInfo(name, (2025, 1, 2, 3, 4, 6))
            meta.external_attr = 0o640 << 16
            meta.compress_type = ZIP_DEFLATED
            archive.writestr(meta, name.encode())


def test_startup_zip_order_is_stable_without_changing_content(tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    names = ["w.pyc", "a/__init__.pyc", "a/later.pyc"]
    write_base(a, names)
    write_base(b, reversed(names))
    assert a.read_bytes() != b.read_bytes()
    for path in (a, b):
        _stable_base_library(path)
    assert a.read_bytes() == b.read_bytes()
    exact = a.read_bytes()
    _stable_base_library(a)
    assert a.read_bytes() == exact
    with ZipFile(a) as archive:
        assert archive.comment == b"python startup"
        assert archive.namelist() == sorted(names)
        for meta in archive.infolist():
            assert meta.date_time == (2025, 1, 2, 3, 4, 6)
            assert meta.external_attr == 0o640 << 16
            assert meta.compress_type == ZIP_DEFLATED
            assert archive.read(meta) == meta.filename.encode()


def test_startup_zip_with_duplicate_names_keeps_original_order(tmp_path):
    path = tmp_path / "base_library.zip"
    with pytest.warns(UserWarning, match="Duplicate name"):
        write_base(path, ["w.pyc", "a.pyc", "w.pyc"])
    exact = path.read_bytes()
    _stable_base_library(path)
    assert path.read_bytes() == exact

def test_invalid_startup_zip_is_reported_without_replacement(tmp_path):
    path = tmp_path / "base_library.zip"
    path.write_bytes(b"not a zip file")
    with pytest.raises(BError, match="Could not read Python startup archive"):
        _stable_base_library(path)
    assert path.read_bytes() == b"not a zip file"
