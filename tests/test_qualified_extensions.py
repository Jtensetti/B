"""Existing positional callers, including their v1 API locks, survive compatible extensions."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from b_lang.qualification import _preserves_interface


def test_qualified_client_with_old_signature(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
    def cli(*args):
        return subprocess.run([sys.executable, "-m", "b_lang.cli", *args], cwd=tmp_path,
                              env=env, capture_output=True, text=True, timeout=60)

    (tmp_path / "main.bee").write_text("use py:sample_price as quote\nforeign quote.price(Int) -> Int\nprint quote.price(7)\n")
    (tmp_path / "inputs.json").write_text(json.dumps({"py:sample_price.price": [[7], [0]]}))
    def replace(params, expr):
        (tmp_path / "sample_price.py").write_text(f"def price({params}) -> int:\n    return {expr}\n")
        (tmp_path / "sample_price.pyi").write_text(f"def price({params}) -> int: ...\n")

    replace("x: int", "2 * x")
    recorded = cli("qualify", "main.bee", "--cases", "inputs.json")
    assert recorded.returncode == 0, recorded.stderr
    lock = tmp_path / "main.bee.api-lock.json"
    archived = lock.read_bytes()
    replace("x: int, factor: int = 2", "factor * x")
    accepted = cli("check", "main.bee", "--strict")
    assert accepted.returncode == 0, accepted.stderr
    assert cli("run", "main.bee").stdout.strip() == "14"
    replace("x: int, factor: int = 3", "factor * x")
    changed = cli("check", "main.bee", "--strict")
    assert changed.returncode and "E_API_BEHAVIOR: py:sample_price.price" in changed.stderr
    replace("x: int, factor: int", "factor * x")
    broken = cli("check", "main.bee", "--strict")
    assert broken.returncode and "py:sample_price.price is known as (Int, Int) -> Int" in broken.stderr
    assert lock.read_bytes() == archived


@pytest.mark.parametrize("edition", ["0.32", "0.33", "0.37"])
def test_frozen_readers_replay_an_older_api_lock(tmp_path, edition):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
    def cli(*args):
        return subprocess.check_output([sys.executable, "-m", "b_lang.cli", *args],
                                       cwd=tmp_path, env=env, text=True, timeout=60)
    (tmp_path / "b.toml").write_text(f'[language]\nedition = "{edition}"\n')
    (tmp_path / "main.bee").write_text("use py:archived_fee as f\nprint f.fee(5)\n")
    (tmp_path / "inputs.json").write_text('{"py:archived_fee.fee":[[5]]}')
    for extension in (False, True):
        params = "x: int, y: int = 0" if extension else "x: int"
        (tmp_path / "archived_fee.py").write_text(f"def fee({params}) -> int:\n    return x\n")
        (tmp_path / "archived_fee.pyi").write_text(f"def fee({params}) -> int: ...\n")
        if not extension:
            cli("qualify", "main.bee", "--cases", "inputs.json")
        assert cli("verify-api", "main.bee").strip() == "Dependency calls verified"


def test_api_lock_retains_all_old_arities_types_semantics_and_overloads():
    def api(params, required, result="Int", scale="cent"):
        return {"signatures": [{"parameters": params, "required": required, "result": result}],
                "semantics": {"scale": scale}}
    old = api(["Int", "Text"], 1)
    extended = api(["Int", "Text", "Bool"], 1)
    assert _preserves_interface(extended, old)
    assert _preserves_interface(api(["Int", "Text"], 0), old)
    for incompatible in (
        api(["Int", "Text", "Bool"], 2),  # Old one-argument calls are no longer valid.
        api(["Int"], 1),                  # Locked clients may supply the former optional argument.
        api(["Int", "Bool"], 1), api(["Int", "Text"], 1, result="Float"),
        api(["Int", "Text"], 1, scale="dollar"),
        {**extended, "signatures": [*extended["signatures"], api(["Int"], 1, result="Bool")["signatures"][0]]},
    ):
        assert not _preserves_interface(incompatible, old)
