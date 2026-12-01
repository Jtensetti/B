"""Reconstruct the upstream sampling frame without reading any provider implementation."""

import argparse
import collections
import hashlib
import json
import lzma
from pathlib import Path
import re
import sys


RELEASES = {
    "bookworm": ("20230612T000000Z", "d1d5103c4ddd76196acc292e90fd0ffece1fe0d04408ab544633f25568e6cb19"),
    "trixie": ("20250811T000000Z", "bbf0ca1b794a8b9d717dd67e91de32831c88d295fbb39c6e83ee9bd48d721eb5"),
}
BINARY_PREFIXES = ("python3-", "node-", "golang-", "librust-", "libmono-")
LIMIT = 32 * 1024 * 1024


def paragraphs(lines):
    fields = {}
    key = None
    for line in lines:
        if not line.strip():
            if fields:
                yield fields
                fields = {}
            key = None
        elif line.startswith((" ", "\t")):
            fields[key] += "\n" + line.strip()
        else:
            key, value = line.rstrip("\n").split(":", 1)
            fields[key] = value.strip()
    if fields:
        yield fields


def index(path, suite):
    stamp, expected = RELEASES[suite]
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"{suite} index differs from the signed registration source")
    packages = collections.defaultdict(list)
    with lzma.open(path, "rt", encoding="utf-8") as lines:
        for record in paragraphs(lines):
            name = record["Package"]
            sources = [entry.split() for entry in record["Checksums-Sha256"].splitlines() if entry.strip()]
            archives = [(digest, int(size), filename) for digest, size, filename in sources
                        if re.fullmatch(r".+\.orig(?:-[^.]+)?\.tar\.(?:gz|bz2|xz)", filename)]
            binary = any(n.strip().startswith(BINARY_PREFIXES) for n in record["Binary"].split(","))
            item = None
            if len(archives) == 1 and archives[0][1] <= LIMIT and binary:
                digest, size, filename = archives[0]
                url = f"https://snapshot.debian.org/archive/debian/{stamp}/{record['Directory']}/{filename}"
                item = {"version": record["Version"], "sha256": digest, "size": size, "url": url}
            packages[name].append(item)
    return {name: records[0] for name, records in packages.items() if len(records) == 1 and records[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index_directory", type=Path, help="contains {bookworm,trixie}-Sources.xz")
    parser.add_argument("--out", type=Path, required=True, help="new complete frame JSONL")
    args = parser.parse_args()
    old, new = (index(args.index_directory / f"{suite}-Sources.xz", suite) for suite in RELEASES)
    names = [name for name in old.keys() & new.keys() if old[name]["sha256"] != new[name]["sha256"]]
    names.sort(key=lambda name: (hashlib.sha256(("B-upstream-contracts-1\0" + name).encode()).digest(), name))
    h = hashlib.sha256()
    with args.out.open("xb") as out:
        for name in names:
            row = {"package": name, "old": old[name], "new": new[name]}
            data = (json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
            out.write(data)
            h.update(data)
    print(f"{len(names)} pairs; SHA-256 {h.hexdigest()}", file=sys.stderr)


if __name__ == "__main__":
    main()
