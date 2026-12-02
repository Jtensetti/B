"""Populate a custodian's old-source cache from the committed, ordered release frame."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


FRAME_SHA256 = "c1343f443e371272d71ec609ab13c44bb587c8ed8a0714e90f8a31e96dec178a"


def read_frame(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FRAME_SHA256:
        raise ValueError("Frame differs from the published sampling plan")
    return [json.loads(line)["old"] for line in raw.splitlines()]


def matches(path, record):
    if not path.is_file() or path.stat().st_size != record["size"]:
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == record["sha256"]


def download(record, path, url):
    # Sources.xz encodes archive names as text, not URL-escaped strings.
    request = Request(quote(url, safe=":/+~"), headers={"User-Agent": "B-upstream-contract-study/1"})
    partial = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
            partial = Path(target.name)
            with urlopen(request, timeout=60) as source:
                remaining = record["size"]
                while remaining:
                    chunk = source.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        break
                    target.write(chunk)
                    remaining -= len(chunk)
                if remaining or source.read(1):
                    raise ValueError("Source archive size mismatch")
        if not matches(partial, record):
            raise ValueError("Source archive SHA-256 mismatch")
        os.replace(partial, path)
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)


def fetch(record, directory):
    path = directory / record["sha256"]
    if matches(path, record):
        return "cached"
    origin = record["url"]
    urls = [origin]
    if "/pool/" in origin:
        relative = origin.split("/pool/", 1)[1]
        urls += [base + relative for base in (
            "https://deb.debian.org/debian/pool/", "https://archive.debian.org/debian/pool/")]
    failures = []
    for url in urls:
        for attempt in range(3):
            try:
                download(record, path, url)
                return "verified"
            except ValueError as error:
                failures.append(f"{url}: {error}")
                break
            except (URLError, TimeoutError, ConnectionError, HTTPException) as error:
                if attempt == 2:
                    failures.append(f"{url}: {error}")
                else:
                    time.sleep(2**attempt)
    raise ValueError("No matching old source archive: " + " | ".join(failures))


def trim_cache(directory, allowed_names, budget):
    entries = [(p.stat(), p) for p in directory.iterdir() if p.name in allowed_names and p.is_file()]
    used = sum(stat.st_size for stat, _ in entries)
    for stat, path in sorted(entries, key=lambda pair: pair[0].st_mtime_ns):
        if used <= budget:
            break
        path.unlink()
        used -= stat.st_size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--first", type=int, default=1, help="first one-based rank")
    parser.add_argument("--cache-mib", type=int, default=512, help="maximum retained old archives in MiB")
    parser.add_argument("--through", type=int, help="last one-based frame rank to acquire")
    args = parser.parse_args()
    records = read_frame(args.frame)
    limit = len(records) if args.through is None else args.through
    if not 1 <= args.first <= limit <= len(records) or args.cache_mib < 32:
        parser.error("Use an inclusive rank interval within the frame and a cache of at least 32 MiB")
    args.cache.mkdir(parents=True, exist_ok=True)
    allowed_names = {rec["sha256"] for rec in records}
    budget = args.cache_mib * 1024**2
    failures = 0

    def acquire(record):
        try:
            return fetch(record, args.cache)
        except (OSError, ValueError, HTTPException) as error:
            return f"unavailable: {type(error).__name__}: {error}"

    with ThreadPoolExecutor(max_workers=4) as executor:
        # Four in-flight downloads can temporarily occupy at most another 128 MiB.
        for offset in range(args.first - 1, limit, 4):
            chunk = records[offset:min(offset + 4, limit)]
            for rank, (record, status) in enumerate(zip(chunk, executor.map(acquire, chunk)), offset + 1):
                print(json.dumps({"rank": rank, "old_sha256": record["sha256"], "status": status}), flush=True)
                if status not in {"verified", "cached"}:
                    failures += 1
            trim_cache(args.cache, allowed_names, budget)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
