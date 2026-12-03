"""Exploratory Linux x86-64 control, not a registered permanence study."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile
import time
import zipfile


def control(before, after):
    with tempfile.TemporaryDirectory(prefix="bee-cold-") as tmp:
        root = Path(tmp)
        package = root / "fixture.bpack"
        files = []
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for i in range(-1, 1024):
                if i < 0:
                    path, data = "bin/true", Path("/bin/true").read_bytes()
                else:
                    path, data = f"lib/{i // 32:02d}/m{i}.txt", f"data {i}".encode()
                digest = hashlib.sha256(data).hexdigest()
                files.append(dict(path=path, sha256=digest, size=len(data), executable=i < 0))
                archive.writestr("blobs/" + digest, data)
            manifest = dict(format="bpack", version=1, edition="0.37",
                            targets=[dict(os="linux", arch="amd64", entry="bin/true", files=files)])
            archive.writestr("bpack.json", json.dumps(manifest))

        pairs = []
        for i in range(20):
            times = {}
            order = (before, after) if i % 2 == 0 else (after, before)
            for j, exe in enumerate(order):
                cache = root / f"cache-{i}-{j}"
                env = dict(os.environ, BPACK_CACHE=str(cache), GOMAXPROCS="1")
                start = time.perf_counter_ns()
                subprocess.run([exe, package], env=env, capture_output=True, check=True)
                times[exe] = (time.perf_counter_ns() - start) / 1e6
                shutil.rmtree(cache)
            pairs.append({"before_ms": times[before], "after_ms": times[after]})

    return {
        "pairs": pairs,
        "medians_ms": {key: statistics.median(row[key] for row in pairs)
                       for key in ("before_ms", "after_ms")},
        "pairs_faster": sum(row["after_ms"] < row["before_ms"] for row in pairs),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    print(json.dumps(control(args.baseline.resolve(), args.candidate.resolve()), indent=2))
