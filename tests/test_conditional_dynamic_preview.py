"""A conditional can't infer a concrete type from only one branch."""
import os
import subprocess

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_preserves_untyped_values_in_a_conditional(tmp_path, frontends):
    source = tmp_path / "conditional.bee"
    source.write_text(r'''
let external: Any = read_json("\"external value\"")
let option: Option[Int] = 17
let values: List[Any] = read_json("[\"nested value\"]")
let ranks = if true then values else [17]
print if true then external else option
print ranks[0]
let typed: Int = if false then external else 17
print typed
''', encoding="utf-8")
    expected = "external value\nnested value\n17\n"
    deliveries = []
    for i, frontend in enumerate(frontends):
        direct = invoke(frontend, source, "run")
        assert (direct.returncode, direct.stdout, direct.stderr) == (0, expected, ""), direct
        archive = tmp_path / f"report-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", archive)
        assert sealed.returncode == 0, sealed
        deliveries.append(archive)
    source.unlink()
    clean = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "cache")}
    if os.name == "nt":
        clean.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for archive in deliveries:
        replay = subprocess.run([*frontends[1], "run", archive], cwd=tmp_path, env=clean,
                                capture_output=True, text=True, timeout=30)
        assert (replay.returncode, replay.stdout, replay.stderr) == (0, expected, ""), replay


def test_preview_requires_explicit_types_for_both_conditional_branches(tmp_path, frontends):
    source = tmp_path / "invalid.bee"
    source.write_text(r'let external: Any = read_json("\"external value\"")' + "\n"
                      "print write_typed_json(if true then external else 17)\n", encoding="utf-8")
    for frontend in frontends:
        result = invoke(frontend, source, "check")
        assert result.returncode and "needs a typed value" in result.stderr.lower(), result

    for program in (
        r'let external: Any = read_json("\"external value\"")' + "\n"
        "let typed: Int = if true then external else 17\nprint typed\n",
        r'let values: List[Any] = read_json("[\"external value\"]")' + "\n"
        "let results = if true then values else [17]\n"
        "let typed: Option[Int] = results[0]\nprint typed\n",
    ):
        source.write_text(program, encoding="utf-8")
        for frontend in frontends:
            rejected = invoke(frontend, source, "run")
            assert rejected.returncode and not rejected.stdout and "expected int" in rejected.stderr.lower(), rejected

    # An unannotated 0.38 conditional still uses its historical join.
    source.write_text(r'let external: Any = read_json("\"external value\"")' + "\n"
                      "print if true then external else 17\n", encoding="utf-8")
    historical = invoke(frontends[1], source, "run", "0.38")
    assert historical.returncode and not historical.stdout and "expected Int" in historical.stderr, historical
