"""Single-attempt comparison of the two cold publishers on six native platforms."""

import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import zipfile


ZONE_HASH = "58b3770b2c2216eaa856c18464dcac90bcb8547764e40ef660ef3b0f19cd43d0"
EXPECTED = ["19800", "-14400", "7200"]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def seal(output, client, zones, goos, arch):
    if digest(zones) != ZONE_HASH:
        raise ValueError("unregistered Go timezone data")
    written = set()
    files = []
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as dest:
        def append(path, data, executable=False):
            key = hashlib.sha256(data).hexdigest()
            files.append(dict(path=path, sha256=key, size=len(data), executable=executable))
            if key not in written:
                dest.writestr("blobs/" + key, data)
                written.add(key)

        with zipfile.ZipFile(zones) as source:
            for name in sorted(source.namelist()):
                append("zones/" + name, source.read(name))
        if len(files) != 597 or len(written) != 340:
            raise ValueError("unexpected timezone inventory")
        entry = "zones-client.exe" if goos == "windows" else "zones-client"
        append(entry, client.read_bytes(), True)
        target = dict(os=goos, arch=arch, entry=entry, args=[], files=files)
        dest.writestr("bpack.json", json.dumps(dict(
            format="bpack", version=1, edition="0.37", targets=[target], external_requirements=[]
        ), separators=(",", ":")))


def measure(before, after, client, zones, out):
    label = os.environ["STUDY_PLATFORM"]
    system, arch = label.split("-")
    goos = "darwin" if system == "macos" else system
    expected_cpu = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
    if expected_cpu[platform.machine().lower()] != arch or subprocess.check_output(
        ["go", "env", "GOOS", "GOARCH"], text=True
    ).split() != [goos, arch]:
        raise ValueError("incorrect native runner")
    work = out.parent / "staged-object-trial"
    work.mkdir()
    archive = work / "zones.bpack"
    seal(archive, client, zones, goos, arch)
    record = dict(platform=label, revision=os.environ["GITHUB_SHA"], run_id=int(os.environ["GITHUB_RUN_ID"]),
                  attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]), archive_sha256=digest(archive),
                  zoneinfo_sha256=ZONE_HASH, source_files=597, unique_zone_blobs=340,
                  engines={"before": digest(before), "after": digest(after)}, observations=[])
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    for pair in range(1, 8):
        order = [("before", before), ("after", after)]
        if pair % 2 == 0:
            order.reverse()
        for role, engine in order:
            cache = work / f"{pair}-{role}"
            row = {"pair": pair, "role": role}
            record["observations"].append(row)
            try:
                if os.path.lexists(cache):
                    raise ValueError("cache already exists")
                env = dict(os.environ, BPACK_CACHE=str(cache), PATH="")
                start = time.perf_counter_ns()
                run = subprocess.run([engine, "run", archive], env=env, cwd=work,
                                     capture_output=True, timeout=90)
                row["elapsed_ms"] = (time.perf_counter_ns() - start) / 1e6
                row["exit"] = run.returncode
                row["output"] = run.stdout.decode("utf-8", "replace").splitlines()
                row["diagnostic"] = run.stderr[-1000:].decode("utf-8", "replace")
                [tree] = [p for p in (cache / "targets").iterdir() if p.is_dir()]
                row["alias_shared"] = (tree / "zones/US/Eastern").samefile(tree / "zones/America/New_York")
                row["correct"] = row["exit"] == 0 and row["output"] == EXPECTED
            except Exception as error:
                row["error"] = repr(error)
            finally:
                out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    measure(*(Path(value).resolve() for value in sys.argv[1:]))
