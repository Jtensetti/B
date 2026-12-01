"""Explicit Python modules must exist when replacing a previously sealed program."""
import pytest

from b_lang.bpack import build
from b_lang.types import BError


def test_missing_dynamic_module_preserves_original_pack(tmp_path):
    pytest.importorskip("PyInstaller")
    source = tmp_path / "main.bee"
    source.write_text("use py:math as m\nprint m.sqrt(4.0)\n", encoding="utf-8")
    pack = tmp_path / "program.bpack"
    pack.write_bytes(b"previous delivery")
    with pytest.raises(BError, match="missing_bpack_dynamic_provider"):
        build(source, pack, modules=["missing_bpack_dynamic_provider"])
    assert pack.read_bytes() == b"previous delivery"
