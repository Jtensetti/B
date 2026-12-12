"""Rustup-style proxies dispatch on the executable basename."""
from pathlib import Path
import runpy
import shlex
import shutil
import sys

import pytest


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("rustc"), reason="Linux rustc required")
def test_ledger_compiles_through_rustc_symlink(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "experiments/ledger-workflow/compare.py"
    proxy = tmp_path / "rustup"
    proxy.write_text('#!/bin/sh\n[ "${0##*/}" = rustc ] || exit 64\n'
                     'exec ' + shlex.quote(shutil.which("rustc")) + ' "$@"\n')
    proxy.chmod(0o755)
    (tmp_path / "rustc").symlink_to(proxy)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    result = runpy.run_path(str(script))["compare"]("rustc", "rs", tmp_path)
    assert result["version"].startswith("rustc ")
    assert not result["phases"]["reject"]["published"]
    assert result["phases"]["replace"]["published"]
