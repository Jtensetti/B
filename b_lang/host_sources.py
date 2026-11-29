"""Locate the native host projects in a checkout or a wheel installation."""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

_PROJECTS = {
    "cs": ("dotnet/B.CsHost", ("B.CsHost.csproj", "Program.cs")),
    "net": ("dotnet/B.NetHost", ("B.NetHost.csproj", "Program.cs")),
    "go": ("go/b-go-host", ("go.mod", "main.go")),
    "rs": ("rust/b-rust-host", ("Cargo.toml", "Cargo.lock", "src/main.rs")),
}


def host_directory(name: str) -> Path:
    relative, files = _PROJECTS[name]
    package = Path(__file__).resolve().parent
    installed = package / f"host_{name}"
    if not installed.is_dir():
        return package.parent / relative
    # Native toolchains write build intermediates beside their inputs. Give
    # each installed host version its own writable source tree outside the wheel.
    sources = {file: (installed / file).read_bytes() for file in files}
    digest = hashlib.sha256()
    for file, content in sources.items():
        digest.update(file.encode() + b"\0" + hashlib.sha256(content).digest())
    cache = Path(os.environ.get("B_CACHE_DIR", Path.home() / ".cache" / "b")) / "hosts"
    target = cache / f"{name}-{digest.hexdigest()[:24]}"
    if not target.is_dir():
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            staged = Path(tmp) / "src"
            for file, content in sources.items():
                path = staged / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            try:
                staged.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    return target
