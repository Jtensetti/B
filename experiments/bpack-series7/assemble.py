"""Produce one immutable artifact per case. Determine size from the entire delivery."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CASES, PLATFORMS, digest, provenance, require, write, native_target


from profiles import PROFILES, Profile


def space(path, name):
    profile = PROFILES[name]
    total = path.stat().st_size
    with path.open("rb") as f:
        header = f.read(6)
    require((header[:2] == b"B2") == (profile is Profile.PORTABLE),
            "delivery does not match registered container")
    if profile is Profile.PORTABLE:
        require(len(header) == 6 and int.from_bytes(header[2:], "little")
                == zlib.crc32(path.read_bytes()[6:]), "invalid portable payload checksum")
        compressed = total - 6
        reference = compressed
    else:
        compressed = reference = 0
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if not info.filename.startswith("blobs/"):
                    continue
                require(
                    info.compress_type == profile.method,
                    f"{name} blob has ZIP method {info.compress_type}, expected {profile.method}",
                )
                compressor = zlib.compressobj(6, zlib.DEFLATED, -15)
                digest_ = hashlib.sha256()
                with archive.open(info) as member:
                    for part in iter(lambda: member.read(1 << 20), b""):
                        digest_.update(part)
                        reference += len(compressor.compress(part))
                require(
                    info.filename == "blobs/" + digest_.hexdigest(),
                    "incorrect content address",
                )
                reference += len(compressor.flush())
                compressed += info.compress_size
    denominator = min(reference, compressed)
    require(denominator > 0 and total >= compressed, "empty or inconsistent delivery")
    return {
        "bytes": total,
        "compressed_payload": compressed,
        "deflate6_reference": reference,
        "framing_bytes": total - compressed,
        "format_fraction": (total - denominator) / denominator,
    }


def main(inputs, out):
    out.mkdir(parents=True, exist_ok=True)
    record = dict(provenance(), seals={}, cases={})
    for platform in PLATFORMS:
        receipt = inputs / ("shard-" + platform) / "seal.json"
        if receipt.is_file():
            r = json.loads(receipt.read_bytes())
            require(
                all(r[k] == v for k, v in provenance().items())
                and r["lane"] == platform,
                "foreign receipt",
            )
            record["seals"][platform] = r
    vm = inputs / "shard-linux-amd64/bvm"
    if vm.exists():
        vm.chmod(0o755)
    for name in CASES:
        case = record["cases"][name] = {"contributors": []}
        try:
            parts = []
            for platform in PLATFORMS:
                seal = record["seals"].get(platform, {})
                entry = seal.get("packages", {}).get(name, {})
                if "sha256" not in entry:
                    continue
                src = inputs / ("shard-" + platform) / (name + ".bpack")
                require(
                    digest(src) == entry["sha256"], "shard digest mismatch " + platform
                )
                if name != "pure":
                    with zipfile.ZipFile(src) as z:
                        targets = json.loads(z.read("bpack.json"))["targets"]
                    require(
                        len(targets) == 1
                        and (targets[0]["os"], targets[0]["arch"])
                        == native_target(platform),
                        "foreign shard " + platform,
                    )
                parts.append(src)
                case["contributors"].append(platform)
            require(parts, "no sealed target")
            dest = out / (name + ".bpack")
            if name == "pure":
                require(
                    len({digest(p) for p in parts}) == 1,
                    "native producers disagree on portable bytes",
                )
                shutil.copyfile(parts[0], dest)
            elif len(parts) == 1:
                shutil.copyfile(parts[0], dest)
            else:
                subprocess.run(
                    [str(vm), "combine", "-o", str(dest), *map(str, parts)], check=True
                )
            case.update(sha256=digest(dest), space=space(dest, name))
        except Exception as exc:
            case["error"] = str(exc)
        write(out / "deliveries.json", record)
        print(name, case, flush=True)


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:]))
