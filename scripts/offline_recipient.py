"""Fresh Linux recipient for trusted release tests. Never falls back to PATH-only isolation."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

# Debian/Ubuntu glibc ABI only. In particular no Python, Node, Java, .NET or zlib.
BASE = ("libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "libutil.so.1",
        "libresolv.so.2", "librt.so.1", "libgcc_s.so.1", "libstdc++.so.6")
MANAGED = ("libz.so.1", "libssl.so.3", "libcrypto.so.3", "libicuuc.so.*",
           "libicui18n.so.*", "libicudata.so.*")


def _stage_abi(root: Path, managed: bool):
    machine = platform.machine()
    loader = {"x86_64": "/lib64/ld-linux-x86-64.so.2", "aarch64": "/lib/ld-linux-aarch64.so.1"}[machine]
    source = Path(f"/lib/{machine}-linux-gnu")
    target = root / source.relative_to("/")
    target.mkdir(parents=True)
    (root / loader[1:]).parent.mkdir(exist_ok=True)
    shutil.copy(loader, root / loader[1:])
    # A provider loaded in a fresh linker namespace also needs the loader's SONAME.
    os.link(root / loader[1:], target / Path(loader).name)
    for name in BASE + (MANAGED if managed else ()):
        paths = list(source.glob(name))
        if not paths:
            raise FileNotFoundError(source / name)
        for path in paths:
            if "*" not in name or path.name.count(".") == 2:
                shutil.copy(path, target / path.name)


def run(bvm: Path, hive: Path, *flags: str, stdin: bytes = b"",
        managed: bool = False, publication: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """Run the supplied engine, archive and optional receipt without network or host tools."""
    with tempfile.TemporaryDirectory(prefix="bee-recipient-") as work:
        root = Path(work)
        for name in ("dev", "proc", "tmp", "home"):
            (root / name).mkdir()
        _stage_abi(root, managed)
        shutil.copy(bvm, root / "bvm")
        shutil.copyfile(hive, root / "app.hive")
        if publication is not None:
            (root / "receipt.json").write_bytes(publication)
        # Hosted CI supplies an empty local image when user namespaces are restricted.
        image = os.environ.get("BEE_EMPTY_IMAGE")
        if image:
            argv = ["docker", "run", "--rm", "-i", "--network=none", "--read-only",
                    "--tmpfs", "/cache:exec,mode=0700", "--tmpfs", "/tmp:exec", "--tmpfs", "/home",
                    "-e", "HOME=/home", "-e", "PATH=", "-e", "BPACK_CACHE=/cache",
                    "-e", "LANG=C.UTF-8"]
            for name in ("bvm", "app.hive", "receipt.json", "lib", "lib64"):
                if (root / name).exists():
                    argv.extend(["-v", f"{root / name}:/{name}:ro"])
            return subprocess.run([*argv, image, "/bvm", "run", *flags, "/app.hive"],
                                  input=stdin, capture_output=True, timeout=120)
        return subprocess.run(
            ["unshare", "--user", "--map-root-user", "--net", "--mount", "--pid",
             "--fork", "--kill-child", "--mount-proc", sys.executable, "-IS",
             Path(__file__).resolve(), *flags],
            cwd=root, input=stdin, capture_output=True, timeout=120,
        )


def _enter():
    if os.getpid() != 1 or os.getuid() != 0:
        raise RuntimeError("expected an isolated PID and user namespace")
    interfaces = Path("/proc/net/dev").read_text().splitlines()[2:]
    if any(line.split(":")[0].strip() != "lo" for line in interfaces):
        raise RuntimeError("unexpected network interface")
    for name in ("null", "zero", "random", "urandom"):
        device = Path("dev") / name
        device.touch()
        subprocess.run(["mount", "--bind", f"/dev/{name}", device], check=True)
    subprocess.run(["mount", "-t", "proc", "proc", "proc"], check=True)
    os.chroot(".")
    os.chdir("/")
    os.execve("/bvm", ["/bvm", "run", *sys.argv[1:], "/app.hive"],
              {"HOME": "/home", "PATH": "", "TMPDIR": "/tmp", "BPACK_CACHE": "/cache",
               "LANG": "C.UTF-8"})


if __name__ == "__main__":
    _enter()
