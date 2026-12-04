"""Engineering probe: seal a JS-lowered npm-only Bee program with Node, not Python."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from b_lang import bpack, bpack_node, editions


def seal(source, output):
    source, output = source.resolve(strict=True), output.resolve()
    bpack._check_outputs(output, None, [source])
    if bpack.package_link.manifest_data(source) or bpack.qualification.sidecar(source).exists():
        raise ValueError("This probe does not replace project manifests or checked API locks")
    # Use the same frozen source edition as the hosted control. This probe is
    # not a new Bee backend or a replacement for the official Hive builder.
    edition = "0.37"
    checked = editions.invoke(source, edition, "ir", ["--strict"], capture=True)
    checked.check_returncode()
    program = json.loads(checked.stdout)
    statements = program["statements"]
    if {stmt["op"] for stmt in statements} - {"import", "foreign", "let", "fn", "print", "assert"}:
        raise ValueError("This probe does not support all of this program's statements")
    imports = [stmt for stmt in statements if stmt["op"] == "import"]
    if not imports or any(stmt["backend"] != "js" for stmt in imports):
        raise ValueError("This probe is only for npm-only Bee sources")
    with tempfile.TemporaryDirectory(prefix="bee-node-only-") as directory:
        root = Path(directory)
        stage = root / "payload"
        bpack_node.snapshot(source, stage, sorted({stmt["target"] for stmt in imports}),
                           edition=edition)
        node = stage / "node"
        manifest = json.loads((node / "snapshot.json").read_text(encoding="utf-8"))
        app = (node / manifest["anchor"]).with_name("program.cjs")
        subprocess.run(
            [sys.executable, "-m", "b_lang.cli", "build", source, "--strict", "--edition", edition,
             "--target", "js", "-o", app],
            check=True,
        )
        system, arch = bpack._platform()
        exe = "node/bin/node.exe" if os.name == "nt" else "node/bin/node"
        args = ["--no-global-search-paths", "--require", "@file:node/guard.cjs",
                "@file:" + app.relative_to(stage).as_posix()]
        bpack._archive(stage, output, edition,
                       {"os": system, "arch": arch, "entry": exe, "args": args},
                       [f"A compatible {system}/{arch} system ABI"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    seal(args.source, args.output)
