"""Generate and build a typed client for all eligible standard operations. Never execute it."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

from go_hive_size import inspect, require

ROOT = Path(__file__).resolve().parents[2]


def placeholder(t):
    return {"Int": "1", "Bool": "false", "Text": '"a"', "List": "[]"}[t.name]


def build(root):
    sys.path.insert(0, str(ROOT))
    from b_lang import bpack_go_linked as adapter
    from b_lang import goadapter, gometa

    packages = sorted(adapter._GO_VALUE_PACKAGES | {"net/url"})
    imports, calls, included = [], [], {}
    for i, path in enumerate(packages):
        registered = {s["name"] for s in gometa.manifest()["packages"].get(path, ())}
        names = []
        for name, binding in goadapter.describe(path).items():
            if name in registered or not all(adapter._supported(w) for w in binding.params + binding.results):
                continue
            if path == "net/url" and name.rsplit(".", 1)[-1] not in adapter._URL_OPERATIONS:
                continue
            args = ", ".join(placeholder(t) for t in binding.signature.params)
            calls.append(f"let sample{len(calls)} = lib{i}.{name}({args})")
            names.append(name)
        if names:
            imports.append(f'use go:"{path}" as lib{i}')
            included[path] = names
    source = root / "inventory.bee"
    source.write_text("\n".join([*imports, *calls, ""]), encoding="utf-8")
    hive = root / "inventory.hive"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "b_lang.cli",
            "build",
            source,
            "--strict",
            "--edition",
            "0.39-preview",
            "--target",
            "hive",
            "--go-linked",
            "-o",
            hive,
        ],
        check=True,
        cwd=ROOT,
        timeout=600,
    )
    artifact = inspect(hive)
    require(set(artifact["hosts"]) == {"hosts/hosts.json"}, "unexpected external worker")
    return {
        "go": subprocess.check_output(["go", "version"], text=True).strip(),
        "only_build": True,
        "source_sha256": sha256(source.read_bytes()).hexdigest(),
        "archive": artifact,
        "scope": packages,
        "imported": len(included),
        "calls": len(calls),
        "distinct_functions": sum(len({n.rsplit(".", 1)[-1] for n in group}) for group in included.values()),
        "bindings": included,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a fresh report path")
    with tempfile.TemporaryDirectory() as work:
        os.environ.update(
            GOWORK="off",
            CGO_ENABLED="0",
            GOPROXY="off",
            GOTOOLCHAIN="local",
            B_CACHE_DIR=work,
            PYTHONPATH=str(ROOT),
        )
        report = build(Path(work))
    print({k: report[k] for k in ("go", "imported", "calls", "distinct_functions")})
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
