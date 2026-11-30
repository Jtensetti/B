"""Repeat the original Go and Rust client checks on the registered upstream changes."""
import argparse
import json
from pathlib import Path

from replay import SIBLING
from run import measure

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    modules = (SIBLING / "environment/node_modules").resolve()
    rows = [measure(SIBLING / task, language + str(replica), modules)
            for task in ("task-a", "task-b") for language in ("go", "rs") for replica in range(1, 4)]
    args.out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    if any("unresolved" in row["outcomes"].values() for row in rows):
        raise SystemExit("Unresolved compiler check; see the report")
