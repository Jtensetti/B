"""Native history membership preserves exact Bee equality."""
import subprocess

from b_lang import native


def test_sealed_history_id_count_keeps_large_ids_and_text_exact(tmp_path):
    bvm = native.engine()
    path = tmp_path / "invoice.bee"
    path.write_text(
        """record Invoice { number: Int }
let ids: List[Int] = [9007199254740992, 9007199254740993, 9007199254740993, 9223372036854775808, -9223372036854775809, 9223372036854775808]
let invoices: List[Invoice] = [Invoice(number: 7), Invoice(number: 9), Invoice(number: 7)]
let references: List[Text] = ["Å", "Å", "Å", ""]
let optional: List[Option[Int]] = [none, 0, none, 0]
let empty: List[Int] = []
print count earlier old, current in ids where old == current
print count earlier before, after in invoices where after.number == before.number
print count earlier prior, seen in references where prior == seen
print count earlier p, q in optional where p == q
print count adjacent p, q in ids where p == q
print count earlier p, q in empty where p == q
""",
        encoding="utf-8",
    )
    archive = tmp_path / "invoice.hive"
    subprocess.run([bvm, "build", path, "--edition", "0.38", "--target", "hive", "-o", archive],
                   check=True, capture_output=True, timeout=30)
    path.unlink()
    out = subprocess.run([bvm, "run", archive], cwd=tmp_path, text=True,
                         capture_output=True, timeout=30)
    assert (out.returncode, out.stdout, out.stderr) == (0, "2\n1\n1\n2\n1\n0\n", ""), out
