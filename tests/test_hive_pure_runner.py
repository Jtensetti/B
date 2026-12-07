"""Pack and recover a reduced runner without starting it during packaging."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess

import pytest

from b_lang import native


def test_pinned_pure_runner_preserves_output_and_exact_recovery(tmp_path):
    go = shutil.which("go")
    if (go is None or platform.system() not in ("Linux", "Darwin", "Windows")
            or platform.machine().lower() not in ("x86_64", "amd64", "aarch64", "arm64")):
        pytest.skip("needs Go and a supported 64-bit platform")
    bvm = Path(native.engine()).resolve(strict=True)
    src = Path(__file__).resolve().parents[1] / "b_lang/nativevm"
    suffix = ".exe" if os.name == "nt" else ""
    runner = tmp_path / ("bvm-pure" + suffix)
    env = {**os.environ, "CGO_ENABLED": "0", "GOTOOLCHAIN": "local"}
    env.pop("GOOS", None)
    env.pop("GOARCH", None)
    subprocess.run([go, "build", "-buildvcs=false", "-trimpath", "-tags", "bee_pure_runner", "-o", runner, "."],
                   cwd=src, env=env, check=True, capture_output=True, timeout=90)
    bee = tmp_path / "report.bee"
    bee.write_text('print show_decimals(1.125, 2)\n')
    hive = tmp_path / "report.hive"
    output = tmp_path / ("report" + suffix)
    restored = tmp_path / ("restored" + suffix)
    history = tmp_path / "history.hive"

    def sha(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def run(*cmd):
        return subprocess.run(cmd, cwd=tmp_path, env={**os.environ, "BPACK_CACHE": str(tmp_path / "private")},
                              capture_output=True, timeout=30)

    assert run(bvm, "build", bee, "--edition", "0.39-preview", "--target", "hive", "-o", hive).returncode == 0
    prefix = (bvm, "pack", "--expect-sha256", sha(hive), hive, output, "--runner-sha256")
    wrong = run(*prefix, "0" * 64, runner)
    assert wrong.returncode and b"SHA-256 mismatch" in wrong.stderr and not output.exists()
    full = run(*prefix, sha(bvm), bvm)
    assert full.returncode and b"pure runner" in full.stderr and not output.exists()
    external = tmp_path / "external.hive"
    assert run(bvm, "build", bee, "--edition", "0.39-preview", "--target", "hive",
               "--requires", "a separately managed service", "-o", external).returncode == 0
    denied = run(bvm, "pack", "--expect-sha256", sha(external), external, output,
                 "--runner-sha256", sha(runner), runner)
    assert denied.returncode and b"Hive declares external requirements" in denied.stderr
    assert not output.exists()
    packed = run(*prefix, sha(runner), runner)
    assert packed.returncode == 0, packed
    assert output.read_bytes().startswith(runner.read_bytes())
    denied = run(bvm, "pack", "--expect-sha256", sha(hive), hive, restored, "--runner-sha256", sha(output), output)
    assert denied.returncode and b"already has an embedded delivery" in denied.stderr
    assert not restored.exists()
    direct = tmp_path / ("direct" + suffix)
    arguments = (bvm, "build", bee, "--edition", "0.39-preview", "--target", "native",
                 "-o", direct, "--runner-sha256")
    invalid = run(*arguments, "0" * 64, runner)
    assert invalid.returncode and b"SHA-256 mismatch" in invalid.stderr and not direct.exists()
    missing = run(*arguments, sha(runner), "")
    assert missing.returncode and b"--runner-sha256" in missing.stderr and not direct.exists()
    built = run(*arguments, sha(runner), runner)
    assert built.returncode == 0, built
    assert direct.read_bytes() == output.read_bytes()
    again = run(*arguments, sha(runner), runner)
    assert again.returncode and direct.read_bytes() == output.read_bytes()
    bee.unlink()
    assert run(bvm, "recover", output, "-o", history, "--executable-snapshot", "--compress",
               "--expect-sha256", sha(output)).returncode == 0
    assert run(bvm, "export-native", history, "-o", restored, "--expect-sha256", sha(history)).returncode == 0
    assert restored.read_bytes() == output.read_bytes()
    answer = run(restored)
    assert (answer.returncode, answer.stdout.strip(), answer.stderr) == (0, b"1.12", b""), answer
