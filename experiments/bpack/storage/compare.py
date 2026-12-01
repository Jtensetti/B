"""Measure first use of the same installed runtime image under two storage policies."""
import argparse
import copy
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
from zipfile import ZIP_STORED, ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from measure import digest_file, measure, reconstruct

sys.path.insert(0, str(HERE.parents[2]))
from b_lang.bpack import _archive


def variants(original, folder, vm, exploratory):
    with ZipFile(original) as src:
        manifest = json.loads(src.read("bpack.json"))
        if exploratory:
            destination = folder / "elf_stored.bpack"
            with ZipFile(destination, "w") as archive:
                for info in src.infolist():
                    data = src.read(info)
                    member = copy.copy(info)
                    if info.filename.startswith("blobs/") and data.startswith(b"\x7fELF"):
                        member.compress_type = ZIP_STORED
                    archive.writestr(member, data)
            return {"deflate": original, "elf_stored": destination}
    stage = folder / "stage"
    reconstruct(original, stage, vm)
    target = {k: v for k, v in manifest["targets"][0].items() if k != "files"}
    packages = {}
    for mode in ("compact", "fast-start"):
        packages[mode] = folder / (mode + ".bpack")
        _archive(stage, packages[mode], manifest["edition"], target, manifest["external_requirements"], mode)
    return packages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", required=True, type=Path)
    parser.add_argument("--bvm", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--exploratory", action="store_true", help="Repeat the original, all-ELF probe")
    args = parser.parse_args()
    vm = args.bvm.resolve()
    raw = {"revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip(),
           "platform": platform.platform(), "engine_sha256": digest_file(vm), "experiments": []}
    env = {"HOME": "/tmp", "LANG": "C.UTF-8", "PATH": "/no-apps", "OPENBLAS_NUM_THREADS": "1",
           "OMP_NUM_THREADS": "1"}
    for case in ("dynamic", "numpy_dot"):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            baseline = args.packages / (case + ".bpack")
            packages = variants(baseline, folder, vm, args.exploratory)
            case_data = {"case": case, "input_sha256": digest_file(baseline), "packages": {
                mode: {"size": path.stat().st_size, "sha256": digest_file(path)} for mode, path in packages.items()
            }, "runs": []}
            for sample in range(3):
                order = list(packages) if sample % 2 == 0 else list(reversed(packages))
                for mode in order:
                    with tempfile.TemporaryDirectory() as run:
                        obs = measure([str(vm), "run", str(packages[mode])], run,
                                      {**env, "BPACK_CACHE": str(Path(run) / "cache")}, case)
                        case_data["runs"].append({**obs, "trial": sample, "mode": mode})
            for mode in packages:
                values = [r["startup_ms"] for r in case_data["runs"] if r["mode"] == mode and r["correct"]]
                if len(values) == 3:
                    case_data["packages"][mode]["median_first_ms"] = statistics.median(values)
            raw["experiments"].append(case_data)
    args.out.write_text(json.dumps(raw, indent=2) + "\n")
    return int(any(not row["correct"] for case in raw["experiments"] for row in case["runs"]))


if __name__ == "__main__":
    raise SystemExit(main())
