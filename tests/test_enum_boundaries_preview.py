"""Malformed JSON variants must never escape a typed Preview boundary."""
import json
import os
import subprocess
import sys

from test_rounding_preview import PREVIEW, frontends, invoke


def test_preview_validates_enum_shape_before_publishing_a_report(tmp_path, frontends):
    source = tmp_path / "invoice_status.bee"
    source.write_text('''enum Invoice { Missing, Paid(Int, Option[Text]), Held(Text) }
record Batch { ids: List[Invoice], source: Text }
fn balance(value: Invoice) -> Int =
    match value { Invoice.Missing => 0, Invoice.Paid(amount, note) => amount, Invoice.Held(reason) => -1 }
let batch: Batch = read_json(read_input())
print write_typed_json(batch.ids)
let totals: List[Int] = [balance(row) for row in batch.ids]
print write_typed_json(totals)
''', encoding="utf-8")
    good = [
        {"__tag": "Paid", "__args": [9007199254740993, None], "private": "drop this field"},
        {"__tag": "Missing", "__args": []},
        {"__tag": "Held", "__args": ["Malmö"]},
    ]
    clean = [dict(item) for item in good]
    del clean[0]["private"]

    def verify(cmd, env=None):
        def run(rows):
            return subprocess.run(cmd, input=json.dumps({"source": "receipts", "ids": rows}).encode(),
                                  env=env, capture_output=True, timeout=30)

        accepted = run(good)
        assert not accepted.returncode and not accepted.stderr, accepted
        assert list(map(json.loads, accepted.stdout.splitlines())) == [clean, [9007199254740993, 0, -1]]
        for row in ({"__tag": "Paid", "__args": [1, None, "unexpected"]},
                    {"__tag": "Paid", "__args": [1]},
                    {"__tag": "Paid", "__args": ["must not be text", None]},
                    {"__tag": "Paid", "__args": [1, False]},
                    {"__tag": "Unknown", "__args": []},
                    {"__tag": [], "__args": []},
                    {"__tag": "Missing", "__args": None}):
            denied = run([good[0], row])
            assert denied.returncode and not denied.stdout and b"expected" in denied.stderr.lower(), denied

    archives = []
    for i, frontend in enumerate(frontends):
        verify([*frontend, "run", source, "--edition", PREVIEW])
        if i == 0:
            generated = tmp_path / "exported_invoice_status.py"
            built = invoke(frontend, source, "build", PREVIEW, "--target", "py", "-o", generated)
            assert not built.returncode, built
            verify([sys.executable, generated])
        hive = tmp_path / f"invoice-{i}.hive"
        sealed = invoke(frontend, source, "build", PREVIEW, "--target", "hive", "-o", hive)
        assert not sealed.returncode, sealed
        archives.append(hive)
    source.unlink()
    receiver = {"PATH": "", "HOME": str(tmp_path), "BPACK_CACHE": str(tmp_path / "recipient-cache")}
    if os.name == "nt":
        receiver.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(tmp_path), TMP=str(tmp_path))
    for hive in archives:
        verify([*frontends[1], "run", hive], receiver)
