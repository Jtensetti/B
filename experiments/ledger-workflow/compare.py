"""Public ledger lifecycle smoke test. Never runs a registered study."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time


# Reuse the published threshold change in tests/test_hive_library_replacement.py.
CASES = [("125\n", "259\n"), ("-8\n", "-7\n"), ("600\n", "1209\n")]
PROGRAMS = {
    "bee": 'let n: Int = read_json(next_line())\nprint rates.rate(n) + 9\n',
    "rs": '''mod rates;
fn main() {
    let mut s = String::new();
    std::io::stdin().read_line(&mut s).unwrap();
    println!("{}", rates::rate(s.trim().parse().unwrap()) + 9);
}
''',
    "cjs": '''const rate = require('./rates.cjs');
console.log(rate(JSON.parse(require('node:fs').readFileSync(0, 'utf8'))) + 9);
''',
}
PROVIDERS = {
    "bee": "fn rate(n: Int) -> Int pure = %s\n",
    "rs": "pub fn rate(n: i64) -> i64 { %s }\n",
    "cjs": "module.exports = n => %s;\n",
}
CHANGED = {"bee": "if n >= 500 then n * 3 else n * 2",
           "rs": "if n >= 500 { n * 3 } else { n * 2 }",
           "cjs": "n >= 500 ? n * 3 : n * 2"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(folder):
    return {f.name: digest(f) for f in sorted(folder.iterdir())}


def elapsed(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


def compare(tool, extension, workspace):
    # Rustup dispatches on argv[0]. Query in the same directory as the build.
    binary = Path(shutil.which(tool)).absolute()
    src = workspace / "src"
    src.mkdir()
    version = subprocess.check_output([binary, "--version"], cwd=src, text=True, timeout=30).strip()
    client = f"ledger.{extension}"
    lib = f"rates.{extension}"
    (src / client).write_text(PROGRAMS[extension])
    (src / "examples.json").write_text(json.dumps({"rates.rate": [
        {"args": [125], "output": 250}, {"args": [-8], "output": -16}]}))
    (src / "cases.json").write_text(json.dumps([{"stdin": i, "stdout": o} for i, o in CASES]))
    releases, phases = {}, {}
    old = workspace / "build"
    launch = {"bee": ["./bvm", "run", "ledger.hive"], "rs": ["./ledger"],
              "cjs": ["./" + tool, "ledger.cjs"]}[extension]

    def invoke(folder, cmd, stdin="", expect=0):
        phase["external_commands"] += 1
        p = subprocess.run(cmd, input=stdin, cwd=folder, capture_output=True, timeout=60, text=True,
                           env={"PATH": "/no-tools", "HOME": str(folder)} if folder != src else None)
        require(p.returncode == expect, (cmd, p.stdout, p.stderr))
        return p

    def differences(folder):
        errors = []
        for stdin, stdout in CASES:
            p = invoke(folder, launch, stdin)
            require(not p.stderr, (tool, p.stderr))
            if p.stdout != stdout:
                errors.append((stdin, p.stdout))
        return errors

    for name, expr in [("build", "n * 2"), ("reject", CHANGED[extension]), ("replace", "n + n")]:
        phase = phases[name] = {"external_commands": 0}
        (src / lib).write_text(PROVIDERS[extension] % expr)
        stage = workspace / "staging"
        start = time.perf_counter_ns()
        stage.mkdir()
        refused = False
        if name != "build":
            require(inventory(old) == releases["build"]["files"], "Changed original")
        if extension == "bee":
            invoke(src, [binary, "build", lib, "--edition", "0.38", "--target", "comb", "-o", "rates.comb"])
            output = stage / "ledger.hive"
            if name == "build":
                invoke(src, [binary, "build", client, "--edition", "0.38", "--target", "hive",
                             "--examples", "examples.json", "--library", "rates=rates.comb", "-o", output])
                (src / client).unlink()  # Subsequent releases use only the sealed client.
            else:
                cmd = [binary, "replace-hive-library", "--expect-sha256", releases["build"]["files"]["ledger.hive"],
                       old / "ledger.hive", "--library", "rates=rates.comb", "--expect-library-sha256",
                       "rates=" + digest(src / "rates.comb"), "--verify-stdio",
                       digest(src / "cases.json") + "=cases.json", "-o", output]
                p = invoke(src, cmd, expect=int(name == "reject"))
                refused = p.returncode != 0
                if refused:
                    require("case 3: replacement stdout differs" in p.stderr and not output.exists(), p.stderr)
            if not refused:
                shutil.copy2(binary, stage / tool)
        elif extension == "rs":
            invoke(src, [binary, "-O", "-C", "strip=symbols", client, "-o", stage / "ledger"])
        else:
            for file in (binary, src / client, src / lib):
                shutil.copy2(file, stage / (tool if file == binary else file.name))
        # The Hive replacement command already runs both releases against the same three cases.
        if extension != "bee" or name == "build":
            if name != "build":
                require(not differences(old), "Baseline failed")
            errors = differences(stage)
            refused = bool(errors)
            if refused:
                require(errors == [("600\n", "1809\n")], errors)
        require(refused == (name == "reject"), f"Unexpected {tool} decision: {name}")
        phase["published"] = not refused
        if refused:
            shutil.rmtree(stage)
            require(not (workspace / "reject").exists() and inventory(old) == releases["build"]["files"],
                    "Drift changed the published delivery")
        else:
            releases[name] = {"files": inventory(stage), "provider_sha256": digest(src / lib),
                              "bytes": sum(f.stat().st_size for f in stage.iterdir())}
            stage.rename(workspace / name)
        phase["ms"] = elapsed(start)

    shutil.rmtree(src)
    for name, receipt in releases.items():
        phase = phases["restore_" + name] = {"external_commands": 0}
        recipient = workspace / ("recipient_" + name)
        start = time.perf_counter_ns()
        shutil.copytree(workspace / name, recipient)
        require(inventory(recipient) == receipt["files"], "Delivery receipt mismatch")
        require(not differences(recipient), "Restored output changed")
        phase["ms"] = elapsed(start)
    return {"version": version, "tool_sha256": digest(binary), "releases": releases, "phases": phases,
            "total_ms": round(sum(p["ms"] for p in phases.values()), 3),
            "external_commands": sum(p["external_commands"] for p in phases.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "Use a fresh output file")
    lanes = {"bvm": "bee", "rustc": "rs", "node": "cjs", "bun": "cjs"}
    for tool in lanes:
        require(shutil.which(tool), f"Missing {tool} on PATH")
    result = {"platform": platform.platform(), "driver_sha256": digest(Path(__file__)),
              "scope": "public ledger, single local run, trusted in-memory receipts, no study claim",
              "versions": {}, "lanes": {}}
    for tool, ext in lanes.items():
        with tempfile.TemporaryDirectory() as tmp:
            lane = compare(tool, ext, Path(tmp))
            result["versions"][tool] = lane.pop("version")
            result["lanes"][tool] = lane
    with args.out.open("x") as f:
        json.dump(result, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
