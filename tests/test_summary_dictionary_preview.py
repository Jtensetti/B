"""Only homogeneous summaries are dictionaries. Field evidence is lexical."""
from test_rounding_preview import frontends, invoke


def test_inferred_summary_aliases_and_dictionary_iteration(tmp_path, frontends):
    src = tmp_path / "invoice.bee"
    src.write_text("""let report = summarize units in [1, 2, 3] {
    sold: sum units
    n: count
}
let same = let alias = report in alias
let local = let report = summarize x in [9] { other: sum x } in report.other
let typed: Dict[Text, Int] = report
print local
print same.sold
print total(contents(same))
print write_typed_json(contents(typed))
print total([value for key, value in same])
print report.n
""")
    for cli in frontends:
        run = invoke(cli, src, "run")
        assert (run.returncode, run.stdout, run.stderr) == (0, "9\n6\n9\n[6, 3]\n9\n3\n", ""), run


def test_summary_labels_never_propagate_to_unrelated_dictionaries(tmp_path, frontends):
    src = tmp_path / "invoice.bee"
    for suffix in (
        "print report.typo",
        'print let report = {"sold": 0} in report.sold',
        "let plain: Dict[Text, Int] = report\nprint plain.sold",
        "let mixed = summarize x in [0.5] { n: count\n fraction: sum x }\nprint contents(mixed)",
    ):
        src.write_text("let report = summarize x in [2,3] { sold: sum x }\n" + suffix + "\n")
        for cli in frontends:
            result = invoke(cli, src, "check")
            assert result.returncode and "E_" in result.stderr, (suffix, result)
