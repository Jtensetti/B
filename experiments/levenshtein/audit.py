"""Trace every active lane in a separate, untimed build of the frozen workload."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from run import BEE, PASSES, REFS, ROOT, sha, verify

VM = ROOT.parents[1] / "b_lang/nativevm"


def oracle():
    words = (REFS / "sample.txt").read_bytes().split(b"\n")
    expected = list(map(int, (REFS / "expected.txt").read_text().split(",")))
    pairs = list(zip([b""] + words[:-1], words, [len(words[0])] + expected, strict=True))
    groups, active = [], {}
    for x, y, value in pairs:
        shape = len(x), len(y)
        if shape not in active:
            active[shape] = []
            groups.append(active[shape])
        bucket = active[shape]
        bucket.append((x, y, value))
        if len(bucket) == 16:
            del active[shape]
    # Per batch, include the two matrix axes, number of active lanes, and
    # every returned value in stable order. Ignore padding lanes.
    data = b"".join(bytes([len(g[0][0]), len(g[0][1]), len(g)] + [v for _, _, v in g])
                    for g in groups)
    return data, len(groups), sum(len(x) * len(y) for x, y, _ in pairs), len(pairs)


def instrument(tmp):
    # The tests use Go's source overlay facility. Production code has no
    # telemetry or benchmark hooks. The timing build never uses this overlay.
    path = VM / "row_execute.go"
    code = path.read_text()
    after = "v := rowlanes.Apply(g.x, g.y, b.rule, b.vectors)"
    if code.count(after) != 1 or code.count("import (") != 1:
        raise RuntimeError("update the trace insertion point before auditing")
    code = code.replace("import (", 'import (\n\t"os"')
    code = code.replace(after, after + """
        var record [3+rowlanes.Width]byte
        record[0],record[1],record[2]=byte(len(g.x)),byte(len(g.y)),byte(g.used)
        copy(record[3:],v[:g.used])
        if _,err:=os.Stderr.Write(record[:3+g.used]); err!=nil {panic(err)}
""")
    overlay = tmp / "overlay.json"
    changed = tmp / "trace.go"
    changed.write_text(code)
    overlay.write_text(json.dumps({"Replace": {str(path): str(changed)}}))
    return overlay


def main():
    verify(ROOT, BEE)
    verify(REFS, json.loads((REFS / "manifest.json").read_text())["hashes"])
    expected, groups, cells, pairs = oracle()
    env = dict(os.environ, CGO_ENABLED="0", GOTOOLCHAIN="local", GOWORK="off", GOMAXPROCS="1")
    app_input = (REFS / "sample.txt").read_bytes()
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        overlay = instrument(tmp)
        for tag in ("", "purego"):
            bvm, app = tmp / "bvm", tmp / "bench"
            subprocess.run(["go", "build", "-mod=vendor", "-buildvcs=false", "-trimpath",
                            f"-tags={tag}", "-overlay", overlay, "-o", bvm, "."],
                           check=True, cwd=VM, env=env)
            subprocess.run([bvm, "build", ROOT / "bench-10000.bee", "--edition", "0.39-preview",
                            "--target", "native", "-o", app], check=True, env=env)
            proc = subprocess.run([app], input=app_input, capture_output=True, check=True,
                                  env=env, timeout=60)
            if proc.stdout != b"29520000\n" or proc.stderr != expected * PASSES:
                raise ValueError("lane trace differed from the complete expected sequence")
            print(json.dumps(dict(build=tag or "default", input_sha256=sha(REFS / "sample.txt"),
                                  passes=PASSES, batches=groups * PASSES, active_pairs=pairs * PASSES,
                                  active_cells=cells * PASSES, verified_values=pairs * PASSES,
                                  trace_sha256=hashlib.sha256(proc.stderr).hexdigest(),
                                  checksum=int(proc.stdout))))


if __name__ == "__main__":
    main()
