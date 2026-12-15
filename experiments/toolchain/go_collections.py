"""Compare Go directly with the hosted and source-free Preview executions."""
import argparse
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from go_hive_size import answers, digest, inspect, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIXTURES = HERE / "go_results"


def cases():
    tails = [[], [""], ["a", "..", "å"], ["🐝", "."], ["a%2Fb", "x y", ""]]
    seps = [[], [0], [58], [195, 165], [255]]
    limits = [-1, 0, 1, 2, 4]
    i = 0
    for length in range(4):
        for raw in product((0, 32, 58, 165, 195, 255), repeat=length):
            for sep, count in product(seps, limits):
                yield dict(raw=raw, sep=sep, count=count, path=tails[i % len(tails)])
                i += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a fresh report path")
    sys.path.insert(0, str(ROOT))
    from scripts.release_interop import replay

    requests = list(cases())
    data = json.dumps(requests, ensure_ascii=False, separators=(",", ":")).encode()
    engine = args.engine.resolve(strict=True)
    env = dict(os.environ, GOWORK="off", CGO_ENABLED="0", GOPROXY="off",
               GOTOOLCHAIN="local", GOFLAGS="", PYTHONPATH=str(ROOT))

    def checked(proc):
        if proc.returncode or proc.stderr:
            raise RuntimeError(f"exit {proc.returncode}: {proc.stderr[-1500:]!r}")
        result = answers(proc.stdout)
        require(len(result) == 4, "expected four rows of answers")
        for line in result:
            row = json.loads(line)
            require(isinstance(row, list) and len(row) == len(requests), "incomplete result batch")
        return result

    def compare(result):
        actual = checked(result)
        for label, wanted, got in zip(("Cut", "SplitN", "TrimSpace", "JoinPath"), reference, actual, strict=True):
            if wanted != got:
                for i, (a, b) in enumerate(zip(json.loads(wanted), json.loads(got), strict=True)):
                    require(json.dumps(a) == json.dumps(b), f"{label} case {i} {requests[i]}: {a} versus {b}")
                raise ValueError(f"{label} has a different canonical encoding")
        return sum(len(json.loads(line)) for line in actual)

    with tempfile.TemporaryDirectory(prefix="bee-collection-") as work:
        source = Path(work) / "project"
        source.mkdir()
        hive = Path(work) / "collections.hive"
        bee = source / "collections.bee"
        go = source / "collections.go"
        for path in (bee, go):
            shutil.copyfile(FIXTURES / path.name, path)
        opts = dict(cwd=source, env=env, capture_output=True, timeout=300)
        reference = checked(subprocess.run(["go", "run", go], input=data, **opts))
        report = dict(go=subprocess.check_output(["go", "version"], env=env, text=True).strip(),
                      engine=digest(engine), direct=digest(go), bee=digest(bee), inputs=sha256(data).hexdigest(),
                      reference=sha256("\n".join(reference).encode()).hexdigest(), requests=len(requests),
                      operations=["bytes.Cut", "bytes.SplitN", "bytes.TrimSpace", "net/url.JoinPath"],
                      distinct=[len({json.dumps(x) for x in json.loads(row)}) for row in reference])
        cli = [sys.executable, "-m", "b_lang.cli"]
        flags = [bee, "--edition", "0.39-preview", "--strict"]
        report["live"] = compare(subprocess.run([*cli, "run", *flags], input=data, **opts))
        built = subprocess.run([*cli, "build", *flags, "--target", "hive", "--go-native", "-o", hive], **opts)
        require(built.returncode == 0 and hive.is_file(), f"build failed: {built.stderr[-1000:]!r}")
        report["archive"] = inspect(hive)
        shutil.rmtree(source)
        report["native"] = compare(replay(engine, hive, report["archive"]["sha256"], data, managed=True))
        require(digest(hive) == report["archive"]["sha256"], "archive changed")
        report["recipient"] = "isolated" if os.environ.get("BEE_CLEAN_RECIPIENT") == "1" else "relocated"
    print(json.dumps(report, indent=2))
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
