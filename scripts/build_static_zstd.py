"""Build bvm with embedded Zstandard and optional indexed DEFLATE decoders."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def go_words(words):
    # Go's quoted.Split accepts single- or double-quoted whole arguments.
    # Forward slashes also work for the native Windows toolchain.
    result = []
    for word in map(str, words):
        if not any(c.isspace() or c in "'\"" for c in word):
            result.append(word)
        else:
            quote = '"' if '"' not in word else "'"
            if quote in word:
                raise ValueError(f"cannot quote compiler argument for Go: {word!r}")
            result.append(quote + word + quote)
    return " ".join(result)


def build(source, output, zig, test, libdeflate=None):
    engine = ROOT / "b_lang/nativevm"
    source = source.resolve(strict=True)
    output = output.resolve()
    combine = source / "build/single_file_libs"
    goos, arch, default_cc = subprocess.check_output(
        ["go", "env", "GOOS", "GOARCH", "CC"], cwd=engine, text=True
    ).splitlines()
    if zig:
        if goos != "windows" or arch not in {"amd64", "arm64"}:
            raise ValueError("--zig targets windows/amd64 or windows/arm64")
        target = {"amd64": "x86_64", "arm64": "aarch64"}[arch] + "-windows-gnu"
        driver = zig.resolve(strict=True).as_posix()
        cc, ar = [driver, "cc", "-target", target], [driver, "ar"]
    else:
        cc = [default_cc] if Path(default_cc).is_file() else shlex.split(default_cc)
        ar = [os.environ.get("AR", "ar")]
    with tempfile.TemporaryDirectory(prefix="b-zstd-") as work:
        work = Path(work)
        translation_unit = work / "zstddeclib.c"
        obj, archive = work / "decoder.o", work / "libbpackzstd.a"
        subprocess.run(
            [sys.executable, "combine.py", "-r", "../../lib", "-x", "legacy/zstd_legacy.h",
             "-o", str(translation_unit), "zstddeclib-in.c"], cwd=combine, check=True
        )
        options = ["-O3"]
        if goos != "windows":
            options.append("-fPIC")
        subprocess.run([*cc, *options, "-std=c99", "-c", translation_unit, "-o", obj], check=True)
        objects = [obj]
        includes = ["-I" + (source / "lib").as_posix()]
        tags = ["bpack_static_zstd"]
        if libdeflate:
            libdeflate = libdeflate.resolve(strict=True)
            includes.append("-I" + libdeflate.as_posix())
            tags.append("bpack_static_deflate")
            # Upstream decoder-only sources, including both runtime CPU selectors.
            for path in ("lib/utils.c", "lib/deflate_decompress.c",
                         "lib/arm/cpu_features.c", "lib/x86/cpu_features.c"):
                obj = work / (path.replace("/", "_") + ".o")
                subprocess.run([*cc, *options, "-std=gnu99", "-c", libdeflate / path, "-o", obj], check=True)
                objects.append(obj)
        subprocess.run([*ar, "rcs", archive, *objects], check=True)
        env = dict(os.environ, CGO_ENABLED="1", CC=go_words(cc),
                   CGO_CFLAGS=os.environ.get("CGO_CFLAGS", "") + " " + go_words(includes),
                   CGO_LDFLAGS=os.environ.get("CGO_LDFLAGS", "") + " " + go_words([archive.as_posix()]))
        flags = ["-mod=vendor", "-trimpath", "-tags", ",".join(tags)]
        if test:
            subprocess.run(["go", "test", *flags, "./..."], cwd=engine, env=env, check=True)
        subprocess.run(["go", "build", *flags, "-o", output, "."], cwd=engine, env=env, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="local Zstandard source tree")
    parser.add_argument("output", type=Path, help="output bvm executable")
    parser.add_argument("--libdeflate", type=Path, help="local libdeflate source for indexed DEFLATE blocks")
    parser.add_argument("--zig", type=Path, help="Zig compiler for a Windows target")
    parser.add_argument("--test", action="store_true", help="run engine tests on the native build machine")
    args = parser.parse_args()
    build(args.source, args.output, args.zig, args.test, args.libdeflate)
