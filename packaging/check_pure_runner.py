"""Verify the downloadable runner from the recipient's side without a toolchain."""
from hashlib import file_digest
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check(engine, runner):
    receipt = runner.with_name("bvm-pure.sha256")
    if receipt.exists():
        raise ValueError(f"Expected a new receipt: {receipt}")
    runner_hash = sha(runner)
    with tempfile.TemporaryDirectory(prefix="bee-pure-product-") as work:
        root = Path(work)
        env = {**os.environ, "PATH": "", "HOME": work, "BPACK_CACHE": str(root / "private-cache")}
        source = root / "total.bee"
        source.write_text("let quantity: Int = 6\nprint quantity * 7\n", encoding="utf-8")
        suffix = ".exe" if os.name == "nt" else ""
        app = root / ("total" + suffix)
        recovered = root / ("recovered" + suffix)
        snapshot = root / "frozen.hive"

        def run(*args, good=True):
            result = subprocess.run(args, cwd=work, env=env, capture_output=True, timeout=60)
            if good and result.returncode:
                raise RuntimeError(result.stderr.decode(errors="replace"))
            return result

        build = (engine, "build", source, "--edition", "0.39-preview", "--target", "native",
                 "-o", app, "--runner-sha256")
        refused = run(*build, "0" * 64, runner, good=False)
        assert refused.returncode and b"SHA-256 mismatch" in refused.stderr and not app.exists()
        run(*build, runner_hash, runner)
        digest = sha(app)
        source.unlink()
        run(engine, "recover", app, "-o", snapshot, "--executable-snapshot", "--compress", "--expect-sha256", digest)
        app.unlink()
        run(engine, "export-native", snapshot, "-o", recovered, "--expect-sha256", sha(snapshot))
        assert sha(recovered) == digest
        result = run(recovered)
        assert result.stdout.splitlines() == [b"42"] and not result.stderr
    assert sha(runner) == runner_hash
    with receipt.open("x", encoding="ascii", newline="\n") as stream:
        stream.write(f"{runner_hash}  {runner.name}\n")


if __name__ == "__main__":
    check(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
