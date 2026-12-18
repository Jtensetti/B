import importlib.util
from pathlib import Path
from unittest.mock import patch


HERE = Path(__file__).resolve().parents[1] / "experiments" / "browser-layout"
spec = importlib.util.spec_from_file_location("browser_layout_article_decode", HERE / "article_decode.py")
article = importlib.util.module_from_spec(spec)
spec.loader.exec_module(article)


def test_article_statistics_keep_median_tail_and_aa_separate():
    rows = [{"ns": value, "clock": value / 10} for value in (10, 20, 90, 40, 50)]
    assert article.summarize_rows(rows, ["ns", "clock"]) == {
        "ns": {"median": 40, "p95": 90},
        "clock": {"median": 4, "p95": 9},
    }


def test_article_benchmark_parser_keeps_allocations_and_bytes_per_operation():
    log = """goos: linux
BenchmarkRuntimeProgram-168  21  12345 ns/op  456789 B/op  321 allocs/op
BenchmarkRuntimeProgram-168  21  12000 ns/op  456700 B/op  320 allocs/op
PASS
"""
    assert article.parse_benchmarks(log) == [
        {"ns_per_op": 12345.0, "bytes_per_op": 456789, "allocations_per_op": 321},
        {"ns_per_op": 12000.0, "bytes_per_op": 456700, "allocations_per_op": 320},
    ]


def test_article_fixture_rejects_shape_drift_even_with_matching_digest():
    model = {"nodes": [None] * article.ARTICLE_NODES,
             "atoms": [None] * article.ARTICLE_ATOMS, "css": "", "palette": {}}
    with patch.object(article, "fixtures", return_value=[("article", model)]), \
            patch.object(article, "digest", return_value=article.ARTICLE_SHA256):
        observed, raw = article.fixed_article(Path("unused"))
    assert observed is model
    assert raw
    model["nodes"].pop()
    with patch.object(article, "fixtures", return_value=[("article", model)]), \
            patch.object(article, "digest", return_value=article.ARTICLE_SHA256):
        try:
            article.fixed_article(Path("unused"))
        except ValueError as error:
            assert "differs" in str(error)
        else:
            raise AssertionError("shape drift was accepted")
