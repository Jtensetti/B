"""Compare Hive receipts from separated builds; explain Windows launcher metadata."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile


EPOCH = 1767225600  # Fixed input of this fixture only, not a product default.


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def pe_clock(exe):
    """Return the COFF TimeDateStamp and the optional header CheckSum."""
    if len(exe) < 64 or exe[:2] != b"MZ":
        raise ValueError("expected a Windows launcher")
    pe, = struct.unpack_from("<I", exe, 60)
    if pe < 64 or pe + 24 > len(exe) or exe[pe:pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE header")
    size, = struct.unpack_from("<H", exe, pe + 20)
    optional = pe + 24
    if size < 68 or optional + size > len(exe) or exe[optional:optional + 2] not in (b"\x0b\x01", b"\x0b\x02"):
        raise ValueError("invalid PE optional header")
    timestamp, = struct.unpack_from("<I", exe, pe + 8)
    checksum, = struct.unpack_from("<I", exe, optional + 64)
    return {"timestamp": timestamp, "checksum": checksum}


def read_receipt(path):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("bpack.json"))
        [target] = manifest["targets"]
        payload = {item["path"]: item["sha256"] for item in target["files"]}
        launcher = "python/bhost.exe" if target["os"] == "windows" else "python/bhost"
        assert target["entry"] == launcher, target["entry"]
        executable = archive.read("blobs/" + payload[launcher])
        assert sha256(executable) == payload[launcher]
        return {
            "hive": sha256(path.read_bytes()),
            "startup_zip": payload["python/_internal/base_library.zip"],
            "launcher": payload[launcher],
            "pe": pe_clock(executable) if target["os"] == "windows" else None,
            "payload": payload,
        }


def compare(a, b):
    left, right = a["payload"], b["payload"]
    return {
        "same_hive": a["hive"] == b["hive"],
        "same_startup_zip": a["startup_zip"] == b["startup_zip"],
        "pe_before": a["pe"],
        "pe_after": b["pe"],
        "changed_payloads": sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k)),
    }


def replay(engine, artifact, digest, recipient, expected):
    recipient.mkdir()
    clean = dict(os.environ, PATH="", BPACK_CACHE=str(recipient / "cache"))
    for key in ("PYTHONPATH", "PYTHONHOME", "SOURCE_DATE_EPOCH", "PYTHONHASHSEED"):
        clean.pop(key, None)
    checked = subprocess.run(
        [engine, "run", "--expect-sha256", digest, artifact],
        cwd=recipient, env=clean, capture_output=True, text=True, timeout=90,
    )
    assert checked.returncode == 0 and not checked.stderr and checked.stdout.strip() == expected, checked


def run(engine, workspace):
    repository = Path(__file__).resolve().parents[1]
    result = {}
    versions = [
        ("clock_one", None, 7, "6173"), ("clock_two", None, 7, "6173"),
        ("epoch_one", EPOCH, 7, "6173"), ("epoch_two", EPOCH, 7, "841"),
        ("changed", EPOCH, 9, "6173"),
    ]
    for name, epoch, fee, seed in versions:
        artifact = workspace / (name + ".hive")
        with tempfile.TemporaryDirectory(prefix=name + "-", dir=workspace) as work:
            folder = Path(work)
            client = folder / "billing.bee"
            client.write_text("use py:billing as bill\nprint bill.price(100)\n", encoding="utf-8")
            (folder / "billing.py").write_text(f"def price(cents: int) -> int: return cents + {fee}\n", encoding="utf-8")
            env = dict(os.environ, BVM=str(engine), PYTHONHASHSEED=seed, B_CACHE_DIR=str(folder / "builder-cache"))
            env.pop("SOURCE_DATE_EPOCH", None)
            if epoch is not None:
                env["SOURCE_DATE_EPOCH"] = str(epoch)
            if name == "clock_two":
                time.sleep(2.0)
            subprocess.run(
                [sys.executable, "-m", "b_lang.cli", "build", client, "--strict", "--edition", "0.38",
                 "--target", "hive", "-o", artifact],
                cwd=repository, env=env, check=True, timeout=180,
            )
        assert not folder.exists()
        metadata = read_receipt(artifact)
        replay(engine, artifact, metadata["hive"], workspace / ("recipient-" + name), str(100 + fee))
        result[name] = metadata
    clock = compare(result["clock_one"], result["clock_two"])
    fixed = compare(result["epoch_one"], result["epoch_two"])
    change = compare(result["epoch_one"], result["changed"])
    print(json.dumps({"wall_clock": clock, "fixed_epoch": fixed, "changed_provider": change}, indent=2))
    if os.name == "nt":
        assert clock["pe_before"]["timestamp"] != clock["pe_after"]["timestamp"], clock
        assert fixed["pe_before"]["timestamp"] == fixed["pe_after"]["timestamp"] == EPOCH, fixed
    # This fixture is pinned to one toolchain per CI job, not a guarantee across toolchains.
    assert fixed["same_hive"] and fixed["same_startup_zip"] and not fixed["changed_payloads"], fixed
    assert not change["same_hive"] and change["changed_payloads"], change
    # A separately rebuilt provider must not alter a delivery already issued.
    replay(engine, workspace / "epoch_one.hive", result["epoch_one"]["hive"],
           workspace / "recipient-original-after-change", "107")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bee-hive-rebuild-") as work:
        run(args.engine.resolve(strict=True), Path(work))


if __name__ == "__main__":
    main()
