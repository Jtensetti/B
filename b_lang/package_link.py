"""Link already checked modules without reinterpreting source in another edition."""
import json
from pathlib import Path
import subprocess
import tempfile
import tomllib

from .types import BError


def configuration(file):
    for directory in file.resolve().parents:
        path = directory / "b.toml"
        if path.is_file():
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            options = []
            for key, option in (("libraries", "--library"), ("bindings", "--bind")):
                values = data.get(key, {})
                if not isinstance(values, dict):
                    raise BError("E_LIBRARY", f"{path}: {key} must be a table")
                for name, value in values.items():
                    if not isinstance(value, str):
                        raise BError("E_LIBRARY", f"{path}: {name} must be a string")
                    options.extend([option, f"{name}={directory / value if key == 'libraries' else value}"])
            compatibility = data.get("compatibility", {})
            if not isinstance(compatibility, dict):
                raise BError("E_LIBRARY", f"{path}: compatibility must be a table")
            tests = compatibility.get("examples")
            if tests is not None and not isinstance(tests, str):
                raise BError("E_LIBRARY", f"{path}: compatibility.examples requires a file path")
            if tests:
                options.extend(["--examples", str(directory / tests)])
            return options
    return []


def link(artifact, options):
    from .native import engine
    with tempfile.TemporaryDirectory(prefix="b-link-") as tmp:
        src = Path(tmp) / "app.bir"
        dest = Path(tmp) / "linked.bir"
        src.write_text(json.dumps(artifact, allow_nan=False), encoding="utf-8")
        cmd = [engine(), "build", str(src), "--target", "bir", "-o", str(dest), *options]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise BError("E_LIBRARY", result.stderr.decode("utf-8", "replace").strip())
        return json.loads(dest.read_bytes())


def hosted(file, edition, options, flags, *, run):
    """Validate only the client's checked ABI; keep foreign dependencies on their original hosts."""
    from . import editions, native
    original = editions.invoke(file, edition, "link-ir", flags, capture=True)
    if original.returncode:
        return original.returncode
    artifact = json.loads(original.stdout)
    facade = {k: artifact[k] for k in ("schema", "version", "execution_rules", "language_edition", "records") if k in artifact}
    facade["statements"] = [
        {**{k: s[k] for k in ("op", "name", "type", "parameters", "api_types") if k in s},
         "expression": {"op": "literal", "value": None}}
        for s in artifact["statements"] if s["op"] == "fn"
    ]
    product = link(facade, options)
    if not run:
        return 0
    with tempfile.TemporaryDirectory(prefix="b-linked-host-") as tmp:
        path = Path(tmp) / "interfaces.bir"
        path.write_text(json.dumps(product, ensure_ascii=False), encoding="utf-8")
        return editions.invoke(file, edition, "linked-run",
                               [str(path), native.engine(), json.dumps(list(product["links"])), *flags]).returncode
