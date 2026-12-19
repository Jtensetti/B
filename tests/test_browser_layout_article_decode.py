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


def test_article_allocation_profile_separates_document_storage_sources():
    log = """Total: 1000
ROUTINE ======================== b-lang/bvm.(*documentCursor).read
         .          3    102:\tp.small[n] = big.NewInt(n)
         .          7    106:\tp.recent[i] = p.ints.next(n)
         .          5    118:\treturn t.text.boxed(s), true
        30         30    125:\treturn items, true
       600        600    132:\titems = append(items, x)
         .         12     26:\tplan := m.documentPlan(typ, 16, &budget)
         .        953     32:\tv, ok := p.read(plan)
         .        120    135:\titems = p.copyList(items, t.item.kind)
         .         80    133:\treturn slices.Clone(items)
        20         20    134:\treturn items, true
         .        100    181:\trow := p.rows.newRow(t.keys)
"""
    profile = article.parse_allocation_profile(log)
    assert profile == {
        "total_objects": 1000,
        "decoder_objects": 965,
        "categories": {
            "list_storage": 770,
            "record_storage": 100,
            "integer_storage": 10,
            "text_storage": 5,
            "schema_storage": 12,
        },
        "category_parts": {
            "list_storage": {
                "growth": 600,
                "copy_total": 120,
                "clone": 80,
                "int_pack": 40,
                "reserve": 0,
                "return_box": 50,
            },
        },
        "category_percent": {
            "list_storage": 79.793,
            "record_storage": 10.363,
            "integer_storage": 1.036,
            "text_storage": 0.518,
            "schema_storage": 1.244,
        },
        "unclassified_objects": 68,
        "process_unclassified_objects": 103,
        "classified_percent": 92.953,
    }
    parts = profile["category_parts"]["list_storage"]
    assert parts["copy_total"] == parts["clone"] + parts["int_pack"]
    assert profile["categories"]["list_storage"] == (
        parts["growth"] + parts["copy_total"] + parts["reserve"]
        + parts["return_box"]
    )


def test_article_allocation_profile_rejects_clone_outside_copy_total():
    log = """Total: 100
        10         10    132:\titems = append(items, x)
         .          3    135:\titems = p.copyList(items, t.item.kind)
         .          4    133:\treturn slices.Clone(items)
         1          1    134:\treturn items, true
         .          1    181:\trow := p.rows.newRow(t.keys)
         .          1    102:\tp.small[n] = big.NewInt(n)
         .          1    118:\treturn t.text.boxed(s), true
"""
    try:
        article.parse_allocation_profile(log)
    except ValueError as error:
        assert "clone" in str(error)
    else:
        raise AssertionError("overlapping list-copy allocations were accepted")


def test_article_allocation_profile_rejects_overlapping_source_counts():
    log = """Total: 20
         .          1     26:\tplan := m.documentPlan(typ, 16, &budget)
         .         10     32:\tv, ok := p.read(plan)
        10         10    132:\titems = append(items, x)
         .          1    181:\trow := p.rows.newRow(t.keys)
         .          1    102:\tp.small[n] = big.NewInt(n)
         .          1    118:\treturn t.text.boxed(s), true
"""
    try:
        article.parse_allocation_profile(log)
    except ValueError as error:
        assert "overlap" in str(error)
    else:
        raise AssertionError("overlapping allocation categories were accepted")


def test_article_decoder_coverage_ignores_setup_and_output_allocations():
    body = """ROUTINE ======================== b-lang/bvm.(*machine).scanTypedJSONDocument
         .         12     26:\tplan := m.documentPlan(typ, 16, &budget)
         .        988     32:\tv, ok := p.read(plan)
       750        750    132:\titems = append(items, x)
         .        100    135:\titems = p.copyList(items, t.item.kind)
         .         80    133:\treturn slices.Clone(items)
        20         20    134:\treturn items, true
         .        100    181:\trow := p.rows.newRow(t.keys)
         .          8    102:\tp.small[n] = big.NewInt(n)
         .          5    118:\treturn t.text.boxed(s), true
"""
    small = article.parse_allocation_profile("Total: 1100\n" + body)
    large = article.parse_allocation_profile("Total: 9100\n" + body)
    assert small["decoder_objects"] == large["decoder_objects"] == 1000
    assert small["categories"] == large["categories"]
    assert small["category_percent"] == large["category_percent"]
    assert small["classified_percent"] == large["classified_percent"] == 99.5
    assert small["unclassified_objects"] == large["unclassified_objects"] == 5
    assert small["process_unclassified_objects"] == 105
    assert large["process_unclassified_objects"] == 8105


def test_article_decoder_coverage_requires_root_read_total():
    log = """Total: 100
         .          1     26:\tplan := m.documentPlan(typ, 16, &budget)
        90         90    132:\titems = append(items, x)
         .          1    181:\trow := p.rows.newRow(t.keys)
         .          1    102:\tp.small[n] = big.NewInt(n)
         .          1    118:\treturn t.text.boxed(s), true
"""
    try:
        article.parse_allocation_profile(log)
    except ValueError as error:
        assert "decoder total" in str(error)
    else:
        raise AssertionError("profile without the decoder root read was accepted")


def test_article_decoder_classifies_reserved_lists_and_dictionaries_without_overlap():
    log = """Total: 100
         .          1     26:\tplan := m.documentPlan(typ, 16, &budget)
         .         99     32:\tv, ok := p.read(plan)
        70         70    132:\titems = append(items, x)
         .          4    200:\titems = p.reserveList(t, items)
        10         10    134:\treturn items, true
         .         10    181:\trow := p.rows.newRow(t.keys)
         .          3    211:\tdict := p.rows.newRow(nil)
         .          1    102:\tp.small[n] = big.NewInt(n)
         .          1    118:\treturn t.text.boxed(s), true
"""
    profile = article.parse_allocation_profile(log)
    assert profile["categories"] == {
        "list_storage": 84,
        "record_storage": 10,
        "integer_storage": 1,
        "text_storage": 1,
        "schema_storage": 1,
        "dictionary_storage": 3,
    }
    assert profile["category_parts"]["list_storage"]["reserve"] == 4
    assert profile["unclassified_objects"] == 0
    assert profile["classified_percent"] == 100.0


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
