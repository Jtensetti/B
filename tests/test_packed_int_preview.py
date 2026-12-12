"""Both frontends must preserve exact integer reductions across Hive replay."""
import hashlib
import json
from pathlib import Path

from scripts.release_interop import replay
from test_rounding_preview import PREVIEW, frontends, invoke


def test_integer_columns_survive_hive(tmp_path, frontends):
    source = tmp_path / "balances.bee"
    source.write_text("""let rows: List[Int] = read_json(read_input())
let ordered = line_up(rows)
let report = summarize balance in rows {
  negative: count where balance < 0
  debt: sum balance where balance < 0
  credit: sum balance where balance >= 0
}
print write_typed_json(report)
print write_typed_json(ordered)
""", encoding="utf-8")
    packages = []
    for i, cmd in enumerate(frontends):
        hive = tmp_path / f"balances-{i}.hive"
        build = invoke(cmd, source, "build", PREVIEW, "--target", "hive", "-o", hive)
        assert build.returncode == 0, build.stderr
        packages.append((hive, hashlib.sha256(hive.read_bytes()).hexdigest()))
    source.unlink()
    engine = Path(frontends[1][0])
    for hive, pin in packages:
        for rows in ([], [0], [5, -12, 0, -7, 11] * 901, [2**62] * 64,
                     [-2**63, 2**63 - 1, 2**53 + 1], [0] * 300 + [-2**81, 2**96]):
            run = replay(engine, hive, pin, json.dumps(rows).encode())
            assert run.returncode == 0, run.stderr
            negative = [v for v in rows if v < 0]
            assert list(map(json.loads, run.stdout.splitlines())) == [
                dict(negative=len(negative), debt=sum(negative), credit=sum(rows) - sum(negative)),
                sorted(rows),
            ]
        for malformed in (b'[3,true]', b'[0,1.5]', b'[1] trailing'):
            run = replay(engine, hive, pin, b' ' * 600 + malformed)
            assert run.returncode != 0 and not run.stdout, run
