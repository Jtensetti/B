"""Alternate two installed compilers in one process with a shared Bee cache."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-bin", type=Path, required=True, help="directory with Go 1.27")
    parser.add_argument("--old-bin", type=Path, required=True, help="directory with Go 1.24")
    args = parser.parse_args()
    roots = [p.resolve(strict=True) for p in (args.new_bin, args.old_bin)]
    search = os.environ["PATH"]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    with tempfile.TemporaryDirectory(prefix="bee-toolchain-switch-") as work:
        os.environ.pop("GOROOT", None)
        os.environ.update(GOTOOLCHAIN="local", GOWORK="off", GOPROXY="off", B_CACHE_DIR=work)
        from b_lang import goadapter

        entries = {}
        for i in [0, 1, 0, 1]:
            os.environ["PATH"] = str(roots[i]) + os.pathsep + search
            release = subprocess.check_output(["go", "env", "GOVERSION"], text=True).strip()
            if not release.startswith(("go1.27." if i == 0 else "go1.24.")):
                raise ValueError(f"Unexpected Go version {release}")
            visible = "CutLast" in goadapter.describe("strings")
            if visible != (i == 0):
                raise ValueError(f"Wrong CutLast availability in {release}")
            live = goadapter.host("strings")
            sealed = goadapter.host_for_snapshot("strings", members=frozenset({"Cut"}))
            for exe in (live, sealed):
                data = subprocess.check_output([exe], input=b'{"fn":"Cut","args":["k=v","="]}\n', timeout=30)
                if json.loads(data) != {"ok": True, "value": {"v0": "k", "v1": "v", "v2": True}}:
                    raise ValueError("Wrong result from strings.Cut")
            row = dict(go=release, cut_last=visible, live=live.parent.name,
                       sealed=hashlib.sha256(sealed.read_bytes()).hexdigest())
            if row != entries.setdefault(i, row):
                raise ValueError("Changing back to the same compiler changed the result")
            print(json.dumps(row), flush=True)
        for key in ("live", "sealed"):
            if entries[0][key] == entries[1][key]:
                raise ValueError(f"Different compilers unexpectedly shared a {key} artifact")


if __name__ == "__main__":
    main()
