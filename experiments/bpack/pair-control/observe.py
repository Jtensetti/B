"""One fixed identical-command control for the post-readiness timing comparison."""

from pathlib import Path
import platform
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bpack-series3"))
from common import digest, lane, provenance, require, write
from recipient import TOOLS, observe

EXPECTED = "281e519df3077b557c6b03f5da83c4e8d397219259615dd7c3308f89cae8f2a6"


def collect(program, output):
    label = lane()
    machine = label.split("-")[1]
    require(machine in TOOLS.binary_arch(program), "wrong probe architecture")
    record = dict(provenance(), platform=label, os=platform.platform(),
                  binary_sha256=digest(program), expected=EXPECTED, pairs=[])
    with tempfile.TemporaryDirectory() as work:
        cwd = Path(work).resolve()
        env = TOOLS.client_env(cwd, cwd / "cache")
        for number in range(1, 15):
            order = ["reference", "comparison"]
            if number % 2 == 0:
                order.reverse()
            pair = dict(number=number, order=order)
            for role in order:
                pair[role] = observe([str(program)], cwd, env, "digest")
            valid = all(pair[role].get("complete") is True
                        and pair[role].get("ready") == "digest-ready"
                        and pair[role].get("output") == EXPECTED
                        for role in order)
            pair["valid"] = valid
            pair["comparison_over_one_percent"] = (
                pair["comparison"]["steady_ms"] > pair["reference"]["steady_ms"] * 1.01
                if valid else None
            )
            record["pairs"].append(pair)
            write(output, record)


if __name__ == "__main__":
    collect(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
