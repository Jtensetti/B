"""Exercise the embedded BIR tools from a single relocated Bee executable."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


SOURCE = b"""record Pair { z: Int, a: Int }
enum Change { Keep, Shift(Int) }
let start = 7
fn plus(x: Int) -> Int pure requires x >= 0 ensures result > x = x + 1
let base = Pair(a: plus(start), z: 2)
fn apply(change: Change) -> Int = match change {
    Change.Keep => base.a,
    Change.Shift(start) => plus(start)
}
fn again(n: Int) -> Int = if n > 0 then again(n - 1) else apply(Change.Keep)
let note = read_input()
print again(2)
print note
assert again(2) < 0
"""
# SHA-256 of exact stdout (including LF) from index.bee on the Preview Comb
# and compact.bee on that index. The test itself needs no external Bee tools.
INDEX = "18af0c3eb661e188fc70e2dee43a245ac9454c9f25eea30e03e1a8cd8ce47df7"
ROWS = "b270c9caf364ab84bf0fae301efe61dbbc371b898426bf5cff390a957ded47e4"
# Hand-derived statement positions, independent of the reported dependency graph.
NODES = {2: ("let", "start"), 3: ("fn", "plus"), 4: ("let", "base"), 5: ("fn", "apply"),
         6: ("fn", "again"), 7: ("let", "note"), 8: ("print", ""), 9: ("print", ""), 10: ("assert", "")}
IMPACTS = {("start",): [2, 4, 5, 6, 8, 10], ("apply",): [5, 6, 8, 10], ("note",): [7, 9],
           ("plus", "note"): [3, 4, 5, 6, 7, 8, 9, 10]}
LIMIT = 65536


def require(ok, *message):
    if not ok:
        raise AssertionError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    files = {}
    for p in root.iterdir():
        require(p.is_file() and not p.is_symlink(), "unexpected path", p.name)
        stat = p.stat()
        files[p.name] = (stat.st_size, stat.st_mtime_ns, stat.st_mode, digest(p.read_bytes()))
    return files


def check(bee, work):
    exe = work / ("bee.exe" if bee.suffix.lower() == ".exe" else "bee")
    shutil.copy(bee, exe)
    env = {"PATH": "", "HOME": str(work), "TMPDIR": str(work), "TEMP": str(work), "TMP": str(work)}

    def invoke(*args, reject=False, creates=None):
        before = snapshot(work)
        # Keep stdin open but send no data. Analysis must never wait for the
        # target's read_input(). Drain both pipes concurrently with a hard cap.
        with ThreadPoolExecutor(2) as pool, subprocess.Popen(
                [exe, *args], cwd=work, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            futures = [pool.submit(stream.read, LIMIT + 1) for stream in (proc.stdout, proc.stderr)]
            try:
                code = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            out, err = (future.result(timeout=5) for future in futures)
        require(max(len(out), len(err)) <= LIMIT, args, "output limit")
        after = snapshot(work)
        if creates:
            require(creates not in before and after.pop(creates)[0] > 0, args, creates)
        require(after == before, args, "unexpected file changes")
        if reject:
            ok = code == 1 and not out and err.startswith(b"E_") and b"panic" not in err.lower()
        else:
            ok = code == 0 and not err
        require(ok, args, code, out[:200], err[:200])
        return out

    def bir(*args, **kwargs):
        return invoke("bir", *args, **kwargs)

    source, comb, rows = "input file.bee", "detached.comb", "rows.json"
    (work / source).write_bytes(SOURCE)
    require(not invoke("build", source, "--edition", "0.39-preview", "--target", "comb",
                       "-o", comb, creates=comb), "unexpected build stdout")
    # Separate the source from the compiled input to rule out sidecar dependence.
    compiled = (work / comb).read_bytes()
    (work / comb).unlink()
    for path in (source, comb):
        if path == comb:
            (work / source).unlink()
            (work / comb).write_bytes(compiled)
        index = bir("index", path)
        packed = bir("rows", path)
        require(digest(index) == INDEX and digest(packed) == ROWS, path, digest(index), digest(packed))
        for roots, selected in IMPACTS.items():
            expected = dict(schema="bir.impact/1", changed=sorted(roots),
                            affected=[[i, *NODES[i]] for i in selected])
            actual = bir("impact", path, *roots)
            require(actual == json.dumps(expected, separators=(",", ":")).encode() + b"\n",
                    path, roots, expected, actual[:400])
    (work / comb).unlink()
    (work / rows).write_bytes(packed)
    require(bir("expand", rows) == index, "index did not round-trip")

    (work / source).write_bytes(SOURCE)
    (work / comb).write_bytes(compiled)
    (work / "broken.bee").write_bytes(b"print unknown\n")
    (work / "broken.comb").write_bytes(b"{}")
    (work / "wrong.json").write_bytes(index)
    (work / "bad.json").write_bytes(packed.replace(b"bir.rows/1", b"bir.rows/2"))
    invalid = [(), ("other", source), ("expand", rows, "extra"), ("expand", "wrong.json"),
               ("expand", "bad.json"), ("expand", "missing.json"), ("index", source, "-o", "out"),
               ("rows", comb, "extra"), ("impact", source), ("impact", comb, "unknown"),
               ("impact", source, "plus", "plus"), ("impact", source, "plus", "unknown"),
               ("impact", comb, "Pair"), ("impact", source, "")]
    for op in ("index", "rows", "impact", "expand"):
        invalid.append((op,))
        if op != "expand":
            for bad in ("missing.bee", "broken.bee", "broken.comb", rows):
                invalid.append((op, bad, "plus") if op == "impact" else (op, bad))
    for args in invalid:
        bir(*args, reject=True)
    print("BIR source and detached Comb matched, exact expansion,", 2 * len(IMPACTS),
          "impact queries,", len(invalid), "rejections")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bee-linked-bir-") as dirname:
        check(args.bee.resolve(strict=True), Path(dirname).resolve())


if __name__ == "__main__":
    main()
