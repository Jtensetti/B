"""Both preview compilers reject closed Euclidean zero divisors before launch."""
import pytest

from test_rounding_preview import PREVIEW, frontends, invoke


@pytest.mark.parametrize("word", ["divide_euclidean", "euclidean_leftover", "signed_leftover"])
def test_preview_rejects_a_guaranteed_zero_divisor(tmp_path, frontends, word):
    source = tmp_path / "zero.bee"
    source.write_text(f"print {word}(20, 7 - 7)\n", encoding="utf-8")
    archive = tmp_path / "kept.hive"
    archive.write_bytes(b"prior output")
    for cmd in frontends:
        issue = invoke(cmd, source, "check", PREVIEW)
        assert issue.returncode == 1 and "E_DIV_ZERO:" in issue.stderr, issue
        built = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert built.returncode == 1 and "E_DIV_ZERO:" in built.stderr, built
        assert archive.read_bytes() == b"prior output"
    frozen = invoke(frontends[1], source, "check", "0.38")
    assert frozen.returncode == 0, frozen


def test_preview_still_runs_euclidean_operations_with_runtime_divisor(tmp_path, frontends):
    source = tmp_path / "divide.bee"
    source.write_text(
        "fn quotient(d: Int) -> Int = divide_euclidean(-7, d)\n"
        "print quotient(3)\n"
        "print euclidean_leftover(-7, 3)\n"
        "print signed_leftover(-7, 3)\n",
        encoding="utf-8",
    )
    for cmd in frontends:
        result = invoke(cmd, source, "run", PREVIEW)
        assert (result.returncode, result.stdout, result.stderr) == (0, "-3\n2\n-1\n", ""), result
