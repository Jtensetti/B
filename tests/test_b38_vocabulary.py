"""The new source vocabulary must not rewrite the frozen wire operations."""
import json
import subprocess
import sys

from b_lang import native
from b_lang.source_words import aliases


def test_new_source_and_artifact_names(tmp_path):
    source = tmp_path / "round.bee"
    manifest = tmp_path / "b.toml"
    manifest.write_text('[language]\nedition = "0.38"\n', encoding="utf-8")
    source.write_text('let readings: List[Int] = [2, 3, 5]\nprint tally(readings)\nprint total(readings)\n',
                      encoding="utf-8")
    cli = [sys.executable, "-m", "b_lang.cli"]
    vm = native.engine()

    def run(*args, expected=0, **kwargs):
        result = subprocess.run([*map(str, args)], capture_output=True, text=True, **kwargs)
        assert result.returncode == expected, result.stderr
        return result

    assert run(*cli, "run", source).stdout == "3\n10\n"
    assert run(vm, "run", source).stdout == "3\n10\n"
    assert run(*cli, "run", source, "--backend", "native").stdout == "3\n10\n"
    bir = tmp_path / "round.bir"
    run(*cli, "build", source, "--target", "bir", "-o", bir)
    raw = json.loads(bir.read_bytes())
    assert raw["language_edition"] == "0.38"
    assert raw["schema"] == "bir"
    assert run(vm, bir).stdout == "3\n10\n"
    run(vm, "build", source, "--target", "backpack")
    package = source.with_suffix(".backpack")
    run(vm, "verify", package)
    assert run(vm, "run", package).stdout == "3\n10\n"
    package.unlink()
    run(*cli, "build", source, "--target", "backpack")
    assert run(*cli, "run", package).stdout == "3\n10\n"
    legacy = tmp_path / "legacy.bee"
    legacy.write_text('print len("bee")\n', encoding="utf-8")
    assert run(*cli, "run", legacy, "--edition", "0.37").stdout == "3\n"
    assert run(vm, "run", legacy, "--edition", "0.37").stdout == "3\n"
    source.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
    assert "renamed to tally" in run(*cli, "run", source, expected=1).stderr
    assert "renamed to tally" in run(vm, "run", source, expected=1).stderr
    assert "E_NAME" in run(*cli, "build", source, "--target", "bir", expected=1).stderr
    assert run(*cli, "run", source, "--edition", "0.37").stdout == "3\n"


def test_public_word_table_is_unambiguous():
    names = aliases()
    assert len(names) == len(set(names.values()))
    assert not (set(names) & set(names.values()))
