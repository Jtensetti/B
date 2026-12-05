"""Replay a portable Hive with only the exact archive and a recipient Bee engine."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def replay(engine, hive, digest):
    packaged = hive.read_bytes()
    if hashlib.sha256(packaged).hexdigest() != digest:
        raise ValueError("Hive differs from the Linux-built delivery")
    cases = (
        (b'[]', {"rows": 0, "settled_count": 0, "settled_cents": 0,
                 "pending_count": 0, "pending_cents": 0}),
        (b'[{"amount_cents":1275,"status":"settled"},{"amount_cents":250,"status":"pending"},'
         b'{"amount_cents":55,"status":"settled"}]',
         {"rows": 3, "settled_count": 2, "settled_cents": 1330, "pending_count": 1, "pending_cents": 250}),
        (b'[{"status":"p\\u0065nding","amount_cents":1000000000000}]',
         {"rows": 1, "settled_count": 0, "settled_cents": 0,
          "pending_count": 1, "pending_cents": 1000000000000}),
        (b'[{"amount_cents":"1","status":"settled"}]', None),
        (b'[{"amount_cents":-1,"status":"settled"}]', None),
        (b'[{"amount_cents":10,"status":"unknown"}]', None),
        (b'[] []', None),
    )
    engine = engine.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bee-hive-recipient-") as directory:
        root = Path(directory)
        local_hive = root / "invoice.hive"
        local_hive.write_bytes(packaged)
        empty = root / "empty-path"
        empty.mkdir()
        env = {"PATH": str(empty), "HOME": str(root), "BPACK_CACHE": str(root / "cache")}
        if os.name == "nt":
            env.update(SystemRoot=os.environ["SystemRoot"], USERPROFILE=str(root), TMP=str(root), TEMP=str(root))
        subprocess.run([engine, "verify", "--no-declared-externals", local_hive], check=True, cwd=root, env=env, timeout=30)
        for payload, expected in cases:
            result = subprocess.run([engine, "run", local_hive], input=payload, capture_output=True,
                                    cwd=root, env=env, timeout=30)
            if expected is None:
                assert result.returncode == 1 and not result.stdout and result.stderr, result
            else:
                assert result.returncode == 0 and not result.stderr, result
                assert json.loads(result.stdout) == expected, result
        assert hashlib.sha256(local_hive.read_bytes()).hexdigest() == digest
    print(f"Same Hive: {digest}; {len(cases)} acceptance cases passed")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("engine", type=Path)
    p.add_argument("hive", type=Path)
    p.add_argument("hash_file", type=Path)
    args = p.parse_args()
    digest = args.hash_file.read_text(encoding="ascii").strip()
    replay(args.engine, args.hive, digest)
