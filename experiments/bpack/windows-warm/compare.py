"""Time first-attempt warm launches of the same installed source catalogue."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import zipfile


EXPECTED = "ast Scope,Object,ObjKind"
SOURCE = "dc19333d68256b34ac8c0548730b359bf10bf10fa8a6219bd378a062b7692302"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def measure(base, candidate, client, output):
    goos, cpu = subprocess.check_output(["go", "env", "GOOS", "GOARCH"], text=True).split()
    if goos != "windows" or cpu != os.environ["STUDY_ARCH"]:
        raise ValueError("unexpected native engine")
    sources = Path(subprocess.check_output(["go", "env", "GOROOT"], text=True).strip()) / "src/go"
    if digest((sources / "ast/scope.go").read_bytes()) != SOURCE:
        raise ValueError("unexpected source catalogue")
    archive, cache = output.parent / "catalogue.bpack", output.parent / "catalogue-cache"
    seen, files = set(), []
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        def add(name, data, executable=False):
            key = digest(data)
            if key not in seen:
                z.writestr("blobs/" + key, data)
                seen.add(key)
            files.append(dict(path=name, size=len(data), sha256=key, executable=executable))

        for src in sorted(sources.rglob("*")):
            if src.is_file():
                add("source/" + src.relative_to(sources).as_posix(), src.read_bytes())
        add("bin/catalogue.exe", client.read_bytes(), True)
        target = dict(os=goos, arch=cpu, entry="bin/catalogue.exe", args=["@file:source/ast/scope.go"], files=files)
        z.writestr("bpack.json", json.dumps(dict(format="bpack", version=1, edition="0.37", targets=[target])))
    env = {**os.environ, "BPACK_CACHE": str(cache), "PATH": ""}
    if cache.exists():
        raise ValueError("pre-existing installation")
    engines = {"before": base, "after": candidate}
    record = dict(platform=platform.platform(), cpu=cpu, revision=os.environ["GITHUB_SHA"],
                  run_id=os.environ["GITHUB_RUN_ID"], attempt=os.environ["GITHUB_RUN_ATTEMPT"],
                  archive_sha256=digest(archive.read_bytes()), files=len(files), blobs=len(seen),
                  engines={k: digest(v.read_bytes()) for k, v in engines.items()}, observations=[])

    def save():
        output.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    save()
    subprocess.run([base, "prepare", archive], env=env, check=True, timeout=90)
    for pair in range(8):
        for role in (("after", "before") if pair % 2 == 0 else ("before", "after")):
            row = dict(pair=pair, role=role, warmup=pair == 0)
            record["observations"].append(row)
            try:
                start = time.perf_counter_ns()
                run = subprocess.run([engines[role], "run", archive], env=env, capture_output=True, timeout=90)
                row["elapsed_ms"] = (time.perf_counter_ns() - start) / 1e6
                row["code"] = run.returncode
                row["output"] = run.stdout.decode("utf-8", "replace").strip()
                row["diagnostic"] = run.stderr[-1000:].decode("utf-8", "replace")
                row["correct"] = row["code"] == 0 and row["output"] == EXPECTED
            except Exception as error:
                row["error"] = repr(error)
            finally:
                save()
    if not all(row.get("correct") for row in record["observations"]):
        raise SystemExit("one or more incorrect launches")


if __name__ == "__main__":
    measure(*(Path(p).resolve() for p in sys.argv[1:]))
